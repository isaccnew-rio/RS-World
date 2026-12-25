# -*- coding: utf-8 -*-
"""Núcleo de Google Satellite Embeddings (AlphaEarth Foundations, 10 m, 64-D).

Incluye:
- Construcción de mosaicos anuales de GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL (sin recortar
  antes de los reductores para evitar artefactos de borde por máscara fraccional).
- Módulo 1: Explorador semántico RGB (combinaciones de bandas A00-A63).
- Módulo 2: Búsqueda de similitud y análogos ambientales (Coseno, Multi-prototipo, Euclidiana).
- Utilidades de creación de capas de entrenamiento y estaciones de campo.
- Métodos `compute_*_payload` seguros para ejecutarse en segundo plano (QThread).
"""

import json
import logging
import math
import os
import tempfile
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsDefaultValue,
    QgsEditFormConfig,
    QgsProject,
    QgsRasterLayer,
    QgsSimpleFillSymbolLayer,
    QgsSimpleMarkerSymbolLayer,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.PyQt.QtGui import QColor

from .aoi_manager import AOIResult, qgs_geom_to_2d_geojson
from .gee_manager import GEEManager

EMBEDDING_COLLECTION = "GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL"
EMBEDDING_BANDS: List[str] = [f"A{i:02d}" for i in range(64)]
_LOG = logging.getLogger(__name__)

RGB_PRESETS: Dict[str, Tuple[str, str, str]] = {
    "Contraste General (A01, A16, A09)": ("A01", "A16", "A09"),
    "Componentes Base (A00, A01, A02)": ("A00", "A01", "A02"),
    "Hídrico / Criósfera (A03, A12, A25)": ("A03", "A12", "A25"),
    "Morfología Urbana (A05, A18, A32)": ("A05", "A18", "A32"),
    "Dosel y Biomasa (A08, A21, A44)": ("A08", "A21", "A44"),
    "Personalizado": ("A01", "A16", "A09"),
}

CLASS_PRESETS: Dict[str, str] = {
    "Zonas Urbanas": "#ef4444",
    "Lagos / Cuerpos de Agua": "#0284c7",
    "Nieve / Glaciares": "#38bdf8",
    "Vegetación / Páramo": "#16a34a",
    "Suelo Desnudo / Árido": "#d97706",
    "Personalizado": "#a855f7",
}

SIMILARITY_PALETTE: List[str] = [
    "#1e1b4b",
    "#3b82f6",
    "#22c55e",
    "#eab308",
    "#ef4444",
]


@dataclass
class SimilarityResult:
    """Resultado de búsqueda de similitud / análogos ambientales."""

    mask_layer: QgsRasterLayer
    similarity_layer: Optional[QgsRasterLayer]
    vector_layer: Optional[QgsVectorLayer]
    class_name: str
    threshold: float
    area_ha: float
    area_km2: float
    sample_count: int
    metric: str
    output_path: Optional[str] = None


def adaptive_summary_scale(aoi: AOIResult) -> int:
    """Escala adaptativa (m) SOLO para resúmenes estadísticos/áreas; las capas y muestras siguen a 10 m."""
    area_km2 = aoi.approx_area_km2()
    if area_km2 < 100.0:
        return 10
    if area_km2 < 500.0:
        return 20
    if area_km2 < 2500.0:
        return 30
    return 60


def normalize_vector(raw_values: List[float]) -> List[float]:
    """Normaliza un vector 64-D a norma L2 unitaria."""
    norm = math.sqrt(sum(float(v) * float(v) for v in raw_values))
    if norm <= 1e-12:
        raise ValueError(
            "El vector de embedding extraído tiene norma cero; verifique que "
            "las muestras estén sobre píxeles válidos."
        )
    return [float(v) / norm for v in raw_values]


def build_annual_mosaic(
    ee_module,
    year: int,
    aoi_ee,
    check_size: bool = True,
    clip_to_aoi: bool = False,
) -> Tuple[object, int]:
    """Filtra GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL por año y AOI.

    Por defecto NO recorta (`clip_to_aoi=False`) para evitar que `.clip()` introduzca
    máscaras fraccionales en los bordes que sesgan los reductores ponderados en GEE.
    El recorte debe aplicarse una sola vez al resultado final.
    """
    start = f"{int(year)}-01-01"
    end = f"{int(year) + 1}-01-01"
    col = (
        ee_module.ImageCollection(EMBEDDING_COLLECTION)
        .filterDate(start, end)
        .filterBounds(aoi_ee)
    )
    count = -1
    if check_size:
        count = int(col.size().getInfo())
        if count <= 0:
            raise ValueError(
                f"No hay teselas de {EMBEDDING_COLLECTION} para el año {year} en el AOI. "
                "Pruebe con un año entre 2017 y 2024."
            )
    mosaic = col.mosaic().select(EMBEDDING_BANDS)
    if clip_to_aoi:
        mosaic = mosaic.clip(aoi_ee)
    return mosaic, count


def hard_aoi_mask(ee_module, aoi_ee):
    """Máscara binaria estricta (sin antialiasing fraccional en el borde del polígono)."""
    return ee_module.Image.constant(1).clip(aoi_ee).mask().gte(0.5)


def extract_geometries_4326(
    layer: QgsVectorLayer, selected_only: bool = False
) -> Tuple[List[dict], str]:
    """Extrae geometrías GeoJSON 2D en EPSG:4326 (incluye entidades aún sin guardar en edición)."""
    if layer is None or not layer.isValid():
        raise ValueError("La capa vectorial seleccionada no es válida.")

    gtype = layer.geometryType()
    if gtype not in (
        QgsWkbTypes.GeometryType.PolygonGeometry,
        QgsWkbTypes.GeometryType.PointGeometry,
    ):
        raise ValueError("La capa vectorial debe ser de tipo Polígono o Punto.")

    crs_src = layer.crs()
    crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
    xform = None
    if crs_src.isValid() and crs_src != crs_4326:
        xform = QgsCoordinateTransform(crs_src, crs_4326, QgsProject.instance())

    feats = layer.selectedFeatures() if selected_only else layer.getFeatures()
    geojsons: List[dict] = []
    for feat in feats:
        geom = feat.geometry()
        if geom is None or geom.isEmpty():
            continue
        geom_copy = type(geom)(geom)
        if xform is not None:
            geom_copy.transform(xform)
        if geom_copy.isEmpty():
            continue
        geojsons.append(
            qgs_geom_to_2d_geojson(
                geom_copy,
                force_polygon=(gtype == QgsWkbTypes.GeometryType.PolygonGeometry),
            )
        )

    if not geojsons:
        raise ValueError(
            "La capa no contiene geometrías válidas. Digitalice al menos una entidad "
            "sobre la vista previa RGB del embedding."
        )

    kind = "polygon" if gtype == QgsWkbTypes.GeometryType.PolygonGeometry else "point"
    return geojsons, kind


def _resolve_geom_label(geom_type: str) -> str:
    txt = (geom_type or "Polygon").strip().lower()
    if txt.startswith("point") or txt.startswith("punto"):
        return "Point"
    return "Polygon"


def style_training_layer(layer: QgsVectorLayer, color_hex: str) -> None:
    """Aplica estilo semitransparente con contorno visible a una capa vectorial."""
    base_color = QColor(color_hex)
    if not base_color.isValid():
        base_color = QColor("#ef4444")
    fill_color = QColor(base_color)
    fill_color.setAlpha(65)

    renderer = layer.renderer()
    if renderer and renderer.symbol():
        sym_layer = renderer.symbol().symbolLayer(0)
        if isinstance(sym_layer, QgsSimpleFillSymbolLayer):
            sym_layer.setFillColor(fill_color)
            sym_layer.setStrokeColor(base_color)
            sym_layer.setStrokeWidth(0.85)
        elif isinstance(sym_layer, QgsSimpleMarkerSymbolLayer):
            sym_layer.setColor(fill_color)
            sym_layer.setStrokeColor(base_color)
            sym_layer.setStrokeWidth(0.6)
            sym_layer.setSize(4.2)


# Alias privado por compatibilidad
_style_training_layer = style_training_layer


def _activate_digitizing(
    layer: QgsVectorLayer, iface=None, add_to_project: bool = True
) -> None:
    if add_to_project:
        QgsProject.instance().addMapLayer(layer)
    layer.startEditing()
    if iface is not None:
        try:
            iface.setActiveLayer(layer)
            if iface.actionAddFeature() is not None:
                iface.actionAddFeature().trigger()
        except Exception as exc:
            _LOG.debug("No se pudo activar la herramienta de digitalización: %s", exc)


def create_single_class_sample_layer(
    class_name: str,
    color_hex: str = "#ef4444",
    geom_type: str = "Polygon",
    iface=None,
    add_to_project: bool = True,
) -> QgsVectorLayer:
    """Crea una capa de muestras de una sola clase con formulario suprimido para dibujo rápido."""
    safe_class = (class_name or "Clase_Interes").strip()
    clean_suffix = safe_class.replace(" ", "_").replace("/", "_").replace("\\", "_")
    geom_label = _resolve_geom_label(geom_type)
    uri = f"{geom_label}?crs=EPSG:4326&field=id:integer&field=clase:string(80)"
    layer = QgsVectorLayer(uri, f"Muestras_{clean_suffix}", "memory")
    if not layer.isValid():
        raise RuntimeError("No se pudo crear la capa temporal de entrenamiento.")

    escaped = safe_class.replace("'", "''")
    layer.setDefaultValueDefinition(1, QgsDefaultValue(f"'{escaped}'"))

    form_cfg = layer.editFormConfig()
    form_cfg.setSuppress(QgsEditFormConfig.FeatureFormSuppress.SuppressOn)
    layer.setEditFormConfig(form_cfg)

    style_training_layer(layer, color_hex)
    _activate_digitizing(layer, iface=iface, add_to_project=add_to_project)
    return layer


def create_multiclass_template_layer(
    geom_type: str = "Polygon",
    iface=None,
    add_to_project: bool = True,
) -> QgsVectorLayer:
    """Crea una capa multiclase (formulario ACTIVO) para digitalizar varias etiquetas."""
    geom_label = _resolve_geom_label(geom_type)
    uri = f"{geom_label}?crs=EPSG:4326&field=id:integer&field=clase:string(80)"
    layer = QgsVectorLayer(uri, "Muestras_Multiclase", "memory")
    if not layer.isValid():
        raise RuntimeError("No se pudo crear la capa plantilla multiclase.")

    form_cfg = layer.editFormConfig()
    form_cfg.setSuppress(QgsEditFormConfig.FeatureFormSuppress.SuppressOff)
    layer.setEditFormConfig(form_cfg)

    style_training_layer(layer, "#0284c7")
    _activate_digitizing(layer, iface=iface, add_to_project=add_to_project)
    return layer


def create_station_template_layer(
    var_name: str = "valor",
    iface=None,
    add_to_project: bool = True,
) -> QgsVectorLayer:
    """Crea una capa de puntos plantilla para estaciones de monitoreo en tierra."""
    clean_var = (var_name or "valor").strip().replace(" ", "_")
    uri = f"Point?crs=EPSG:4326&field=estacion:string(60)&field={clean_var}:double"
    layer = QgsVectorLayer(uri, f"Estaciones_{clean_var}", "memory")
    if not layer.isValid():
        raise RuntimeError("No se pudo crear la capa plantilla de estaciones.")

    form_cfg = layer.editFormConfig()
    form_cfg.setSuppress(QgsEditFormConfig.FeatureFormSuppress.SuppressOff)
    layer.setEditFormConfig(form_cfg)

    style_training_layer(layer, "#f97316")
    _activate_digitizing(layer, iface=iface, add_to_project=add_to_project)
    return layer


class EmbeddingCoreProcessor:
    """Gestiona exploración RGB y búsqueda de similitud / análogos ambientales."""

    def __init__(self, gee_manager: GEEManager) -> None:
        self.gee = gee_manager
        self._sim_cache_key: Optional[tuple] = None
        self._cached_similarity = None
        self._cached_sample_count: int = 0

    def compute_rgb_payload(
        self,
        aoi: AOIResult,
        year: int = 2024,
        band_r: str = "A01",
        band_g: str = "A16",
        band_b: str = "A09",
        vmin: float = -0.30,
        vmax: float = 0.30,
        log_fn=None,
    ) -> dict:
        """Prepara el spec de capa RGB (seguro para ejecutar en QThread)."""
        ee = self.gee.ensure_ee_imported()
        if not self.gee.is_initialized():
            raise RuntimeError("GEE no está conectado. Pulse 'Conectar GEE' primero.")

        aoi_ee = aoi.to_ee_geometry(ee)
        if log_fn:
            log_fn(f"Consultando teselas de Embedding V1 para el año {year}...")
        emb_img, count = build_annual_mosaic(
            ee, year, aoi_ee, check_size=True, clip_to_aoi=True
        )

        vis_params = {
            "bands": [band_r, band_g, band_b],
            "min": float(vmin),
            "max": float(vmax),
        }
        name = f"Embedding_{year}_RGB_{band_r}_{band_g}_{band_b}"
        spec = self.gee.prepare_ee_layer_spec(
            ee_image=emb_img,
            vis_params=vis_params,
            name=name,
            aoi_rect_4326=aoi.rect_4326,
            opacity=1.0,
        )
        return {
            "layer_spec": spec,
            "count": count,
            "year": int(year),
            "bands": (band_r, band_g, band_b),
        }

    def load_rgb_preview(
        self,
        aoi: AOIResult,
        year: int = 2024,
        band_r: str = "A01",
        band_g: str = "A16",
        band_b: str = "A09",
        vmin: float = -0.30,
        vmax: float = 0.30,
        log_fn=None,
    ) -> QgsRasterLayer:
        """Carga vista previa RGB anual de GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL."""
        payload = self.compute_rgb_payload(
            aoi=aoi,
            year=year,
            band_r=band_r,
            band_g=band_g,
            band_b=band_b,
            vmin=vmin,
            vmax=vmax,
            log_fn=log_fn,
        )
        layer = self.gee.materialize_ee_layer_spec(payload["layer_spec"])
        if log_fn:
            log_fn(
                f"Vista previa cargada ({payload['count']} tesela(s)): "
                f"{band_r}/{band_g}/{band_b} ({year})."
            )
        return layer

    def compute_pca_payload(
        self,
        aoi: AOIResult,
        year: int = 2024,
        n_samples: int = 1500,
        log_fn=None,
    ) -> dict:
        """Calcula una composición PCA automática (PC1, PC2, PC3) sobre las 64 bandas en GEE + NumPy."""
        ee = self.gee.ensure_ee_imported()
        if not self.gee.is_initialized():
            raise RuntimeError("GEE no está conectado. Pulse 'Conectar GEE' primero.")

        aoi_ee = aoi.to_ee_geometry(ee)
        area_km2 = aoi.approx_area_km2()
        sample_scale = 100 if area_km2 > 500.0 else max(30, adaptive_summary_scale(aoi))

        if log_fn:
            log_fn(
                f"Muestreando {n_samples} píxeles ({sample_scale} m) para PCA 64-D ({year})..."
            )
        emb_img, count = build_annual_mosaic(
            ee, year, aoi_ee, check_size=True, clip_to_aoi=False
        )
        samp_fc = emb_img.sample(
            region=aoi_ee,
            scale=sample_scale,
            numPixels=int(n_samples),
            seed=42,
            tileScale=4,
        ).getInfo() or {}

        rows = []
        for feat in samp_fc.get("features", []):
            props = feat.get("properties", {})
            vals = [props.get(b) for b in EMBEDDING_BANDS]
            if all(v is not None for v in vals):
                rows.append([float(v) for v in vals])

        if len(rows) < 20:
            raise ValueError(
                f"Muy pocos píxeles válidos para calcular PCA ({len(rows)} encontrados)."
            )

        X = np.asarray(rows, dtype=np.float64)
        mu = X.mean(axis=0)
        Xc = X - mu
        _, S, Vt = np.linalg.svd(Xc, full_matrices=False)
        denom = float(np.sum(S ** 2))
        if denom <= 1e-12:
            raise ValueError("La varianza total del muestreo PCA es nula.")

        var_pct = [float((S[i] ** 2 / denom) * 100.0) for i in range(3)]
        W = Vt[:3]
        scores = Xc @ W.T
        mins = [round(float(np.percentile(scores[:, i], 2)), 4) for i in range(3)]
        maxs = [round(float(np.percentile(scores[:, i], 98)), 4) for i in range(3)]
        for i in range(3):
            if maxs[i] <= mins[i]:
                mins[i], maxs[i] = -0.3, 0.3

        if log_fn:
            log_fn(
                f"Proyectando PC1-PC3 en GEE (varianza acumulada: {sum(var_pct):.1f}%)..."
            )
        centered = emb_img.subtract(
            ee.Image.constant(mu.tolist()).rename(EMBEDDING_BANDS)
        )
        unweighted_sum = ee.Reducer.sum().unweighted()
        pcs = [
            centered.multiply(ee.Image.constant(W[i].tolist()).rename(EMBEDDING_BANDS))
            .reduce(unweighted_sum)
            .rename(f"PC{i + 1}")
            for i in range(3)
        ]
        pca_img = ee.Image.cat(pcs).clip(aoi_ee)
        vis_params = {
            "bands": ["PC1", "PC2", "PC3"],
            "min": mins,
            "max": maxs,
        }
        name = f"Embedding_{year}_PCA_PC1_PC2_PC3"
        spec = self.gee.prepare_ee_layer_spec(
            ee_image=pca_img,
            vis_params=vis_params,
            name=name,
            aoi_rect_4326=aoi.rect_4326,
            opacity=1.0,
        )
        return {
            "layer_spec": spec,
            "count": count,
            "year": int(year),
            "n_samples": len(rows),
            "var_pct": [round(v, 2) for v in var_pct],
            "total_var_pct": round(sum(var_pct), 2),
        }

    @staticmethod
    def build_similarity_image(
        ee_module,
        emb_img,
        unit_vectors: List[List[float]],
        metric: str = "mean_cosine",
    ):
        """Construye imagen de similitud coseno o euclidiana normalizada sin ponderar por máscara."""
        if not unit_vectors:
            raise ValueError("Se requiere al menos un vector prototipo normalizado.")

        unweighted_sum = ee_module.Reducer.sum().unweighted()
        sim_imgs = []
        for uv in unit_vectors:
            ref_img = ee_module.Image.constant(uv).rename(EMBEDDING_BANDS)
            if metric == "euclidean_similarity":
                dist = (
                    emb_img.subtract(ref_img)
                    .pow(2)
                    .reduce(unweighted_sum)
                    .sqrt()
                )
                sim = (
                    ee_module.Image(1.0)
                    .subtract(dist.divide(2.0))
                    .clamp(0.0, 1.0)
                    .rename("similarity")
                )
            else:
                # Producto punto sin ponderar = similitud coseno exacta incluso junto a bordes
                sim = (
                    emb_img.multiply(ref_img)
                    .reduce(unweighted_sum)
                    .rename("similarity")
                )
            sim_imgs.append(sim)

        if len(sim_imgs) == 1:
            return sim_imgs[0]
        return ee_module.ImageCollection.fromImages(sim_imgs).max().rename("similarity")

    def clear_cache(self) -> None:
        self._sim_cache_key = None
        self._cached_similarity = None
        self._cached_sample_count = 0

    def compute_similarity_payload(
        self,
        aoi: AOIResult,
        geojsons: List[dict],
        kind: str,
        layer_id: str,
        year: int = 2024,
        class_name: str = "Zonas Urbanas",
        color_hex: str = "#ef4444",
        threshold: float = 0.82,
        metric: str = "mean_cosine",
        selected_only: bool = False,
        show_similarity_layer: bool = True,
        vectorize_result: bool = False,
        save_geotiff_path: Optional[str] = None,
        use_cache: bool = False,
        log_fn=None,
    ) -> dict:
        """Ejecuta cálculos en GEE y prepara specs de capas (seguro para QThread)."""
        ee = self.gee.ensure_ee_imported()
        if not self.gee.is_initialized():
            raise RuntimeError("GEE no está conectado. Pulse 'Conectar GEE' primero.")

        aoi_ee = aoi.to_ee_geometry(ee)
        feat_count = len(geojsons)
        cache_key = (
            year,
            layer_id,
            feat_count,
            metric,
            selected_only,
            round(aoi.rect_4326.xMinimum(), 5),
            round(aoi.rect_4326.yMinimum(), 5),
            round(aoi.rect_4326.xMaximum(), 5),
            round(aoi.rect_4326.yMaximum(), 5),
        )

        if (
            use_cache
            and self._sim_cache_key == cache_key
            and self._cached_similarity is not None
        ):
            if log_fn:
                log_fn(f"Reutilizando similitud en caché; umbral ≥ {threshold:.2f}...")
            similarity = self._cached_similarity
            sample_count = self._cached_sample_count
        else:
            sample_count = feat_count
            # Sin recorte previo para evitar bordes fraccionales
            emb_img, _ = build_annual_mosaic(
                ee, year, aoi_ee, check_size=True, clip_to_aoi=False
            )
            ee_geoms = [ee.Geometry(gj) for gj in geojsons]

            if metric == "multi_prototype" and len(ee_geoms) > 1:
                if log_fn:
                    log_fn(
                        f"Extrayendo prototipos individuales ({min(len(ee_geoms), 25)} muestra(s))..."
                    )
                fc = ee.FeatureCollection(
                    [ee.Feature(g, {"idx": i}) for i, g in enumerate(ee_geoms[:25])]
                )
                reduced = emb_img.reduceRegions(
                    collection=fc, reducer=ee.Reducer.mean(), scale=10
                ).getInfo()
                unit_vectors: List[List[float]] = []
                for feat in reduced.get("features", []):
                    props = feat.get("properties", {})
                    vals = [props.get(b) for b in EMBEDDING_BANDS]
                    if all(v is not None for v in vals):
                        unit_vectors.append(normalize_vector([float(v) for v in vals]))
                if not unit_vectors:
                    raise ValueError(
                        "Ninguna muestra cayó sobre píxeles válidos del embedding."
                    )
            else:
                if log_fn:
                    log_fn(
                        f"Extrayendo firma promedio 64-D desde {sample_count} muestra(s) ({kind})..."
                    )
                train_fc = ee.FeatureCollection([ee.Feature(g) for g in ee_geoms])
                stats = (
                    emb_img.reduceRegion(
                        reducer=ee.Reducer.mean(),
                        geometry=train_fc.geometry(),
                        scale=10,
                        maxPixels=1e8,
                        bestEffort=True,
                        tileScale=4,
                    ).getInfo()
                    or {}
                )
                vals = [stats.get(b) for b in EMBEDDING_BANDS]
                if any(v is None for v in vals):
                    raise ValueError(
                        "No se pudo extraer el vector completo de 64 bandas. "
                        "Asegúrese de que las muestras estén dentro del AOI."
                    )
                unit_vectors = [normalize_vector([float(v) for v in vals])]

            similarity = self.build_similarity_image(
                ee, emb_img, unit_vectors, metric=metric
            ).clip(aoi_ee)
            self._sim_cache_key = cache_key
            self._cached_similarity = similarity
            self._cached_sample_count = sample_count

        safe_cls = class_name.strip().replace(" ", "_").replace("/", "_")
        sim_spec = None
        if show_similarity_layer:
            sim_spec = self.gee.prepare_ee_layer_spec(
                ee_image=similarity,
                vis_params={
                    "min": 0.30,
                    "max": 1.0,
                    "palette": SIMILARITY_PALETTE,
                },
                name=f"Similitud_{safe_cls}_{year}",
                aoi_rect_4326=aoi.rect_4326,
                opacity=0.82,
                shown=False,
            )

        interior = hard_aoi_mask(ee, aoi_ee)
        segmented = (
            similarity.gte(float(threshold))
            .updateMask(interior)
            .selfMask()
            .rename("cuerpo_interes")
        )
        mask_spec = self.gee.prepare_ee_layer_spec(
            ee_image=segmented,
            vis_params={"min": 0, "max": 1, "palette": [color_hex, color_hex]},
            name=f"Segmentacion_{safe_cls}_{year}",
            aoi_rect_4326=aoi.rect_4326,
            opacity=0.78,
            shown=True,
        )

        sum_scale = adaptive_summary_scale(aoi)
        if log_fn:
            log_fn(f"Calculando superficie detectada en GEE (resumen {sum_scale} m)...")
        area_info = (
            ee.Image.pixelArea()
            .updateMask(segmented)
            .reduceRegion(
                reducer=ee.Reducer.sum(),
                geometry=aoi_ee,
                scale=sum_scale,
                maxPixels=1e9,
                bestEffort=True,
                tileScale=4,
            )
            .getInfo()
            or {}
        )
        area_m2 = float(area_info.get("area") or 0.0)
        area_ha = area_m2 / 10000.0
        area_km2 = area_m2 / 1e6

        vector_info = None
        if vectorize_result:
            if log_fn:
                log_fn("Vectorizando polígonos en GEE...")
            vec_fc = segmented.toInt().reduceToVectors(
                geometry=aoi_ee,
                scale=10,
                geometryType="polygon",
                eightConnected=True,
                maxPixels=1e8,
                bestEffort=True,
            )
            geojson = vec_fc.getInfo()
            if geojson and geojson.get("features"):
                out_geojson = os.path.join(
                    tempfile.mkdtemp(prefix="rs_world_"),
                    f"Segmentacion_{safe_cls}_{year}.geojson",
                )
                with open(out_geojson, "w", encoding="utf-8") as fh:
                    json.dump(geojson, fh)
                vector_info = {
                    "path": out_geojson,
                    "name": f"Poligonos_{safe_cls}_{year}",
                    "color_hex": color_hex,
                }

        saved_path = None
        if save_geotiff_path:
            saved_path = self.gee.download_ee_geotiff(
                ee_image=similarity,
                aoi_rect_4326=aoi.rect_4326,
                scale=10.0,
                out_path=save_geotiff_path,
                crs="EPSG:4326",
                log_fn=log_fn,
            )

        return {
            "mask_spec": mask_spec,
            "sim_spec": sim_spec,
            "vector_info": vector_info,
            "class_name": class_name,
            "threshold": float(threshold),
            "area_ha": area_ha,
            "area_km2": area_km2,
            "sample_count": sample_count,
            "metric": metric,
            "output_path": saved_path,
        }

    def materialize_similarity_payload(self, payload: dict) -> SimilarityResult:
        """Materializa en el hilo principal las capas generadas por `compute_similarity_payload`."""
        sim_layer = (
            self.gee.materialize_ee_layer_spec(payload["sim_spec"])
            if payload.get("sim_spec") is not None
            else None
        )
        mask_layer = self.gee.materialize_ee_layer_spec(payload["mask_spec"])
        vector_layer = None
        vinfo = payload.get("vector_info")
        if vinfo:
            vector_layer = QgsVectorLayer(vinfo["path"], vinfo["name"], "ogr")
            if vector_layer.isValid():
                style_training_layer(vector_layer, vinfo["color_hex"])
                QgsProject.instance().addMapLayer(vector_layer)

        return SimilarityResult(
            mask_layer=mask_layer,
            similarity_layer=sim_layer,
            vector_layer=vector_layer,
            class_name=payload["class_name"],
            threshold=payload["threshold"],
            area_ha=payload["area_ha"],
            area_km2=payload["area_km2"],
            sample_count=payload["sample_count"],
            metric=payload["metric"],
            output_path=payload.get("output_path"),
        )

    def segment_similarity(
        self,
        aoi: AOIResult,
        training_layer: QgsVectorLayer,
        year: int = 2024,
        class_name: str = "Zonas Urbanas",
        color_hex: str = "#ef4444",
        threshold: float = 0.82,
        metric: str = "mean_cosine",
        selected_only: bool = False,
        show_similarity_layer: bool = True,
        vectorize_result: bool = False,
        save_geotiff_path: Optional[str] = None,
        use_cache: bool = False,
        log_fn=None,
    ) -> SimilarityResult:
        """Segmenta cuerpos de interés / análogos ambientales por similitud y umbral."""
        geojsons, kind = extract_geometries_4326(
            training_layer, selected_only=selected_only
        )
        payload = self.compute_similarity_payload(
            aoi=aoi,
            geojsons=geojsons,
            kind=kind,
            layer_id=training_layer.id(),
            year=year,
            class_name=class_name,
            color_hex=color_hex,
            threshold=threshold,
            metric=metric,
            selected_only=selected_only,
            show_similarity_layer=show_similarity_layer,
            vectorize_result=vectorize_result,
            save_geotiff_path=save_geotiff_path,
            use_cache=use_cache,
            log_fn=log_fn,
        )
        return self.materialize_similarity_payload(payload)
