# -*- coding: utf-8 -*-
"""Detección de cambios interanual (Annual Vector Drift) con Satellite Embeddings."""

import json
import os
import tempfile
from dataclasses import dataclass
from typing import Dict, List, Optional

from qgis.core import (
    QgsProject,
    QgsRasterLayer,
    QgsSimpleFillSymbolLayer,
    QgsVectorLayer,
)
from qgis.PyQt.QtGui import QColor

from .aoi_manager import AOIResult
from .embedding_core import build_annual_mosaic
from .gee_manager import GEEManager

CHANGE_PALETTE: List[str] = [
    "#0f172a",  # Sin cambio
    "#1d4ed8",  # Cambio muy bajo
    "#7c3aed",  # Bajo-moderado
    "#ec4899",  # Moderado
    "#f97316",  # Alto
    "#facc15",  # Cambio extremo
]

CHANGE_METRICS: Dict[str, str] = {
    "cosine_distance": "Distancia Coseno (1 − u₁·u₂)",
    "euclidean_distance": "Distancia Euclidiana (‖u₂ − u₁‖₂)",
}


@dataclass
class ChangeDetectionResult:
    """Resultado de detección de cambios entre dos años (T1 vs T2)."""

    magnitude_layer: Optional[QgsRasterLayer]
    mask_layer: QgsRasterLayer
    vector_layer: Optional[QgsVectorLayer]
    year1: int
    year2: int
    metric: str
    threshold: float
    stats: Dict[str, Optional[float]]
    changed_ha: float
    changed_km2: float
    changed_pct: float
    output_path: Optional[str] = None


class EmbeddingChangeProcessor:
    """Calcula deriva vectorial interanual entre dos mosaicos de Satellite Embedding V1."""

    def __init__(self, gee_manager: GEEManager) -> None:
        self.gee = gee_manager
        self._cache_key: Optional[tuple] = None
        self._cached_change_img = None
        self._cached_stats: Optional[Dict[str, Optional[float]]] = None

    @staticmethod
    def build_change_image(ee_module, emb1, emb2, metric: str = "cosine_distance"):
        """Construye la imagen continua de magnitud de cambio entre T1 y T2."""
        if metric == "euclidean_distance":
            return (
                emb2.subtract(emb1)
                .pow(2)
                .reduce(ee_module.Reducer.sum())
                .sqrt()
                .rename("change_magnitude")
            )
        # Distancia coseno para vectores unitarios: 1 - dot(u1, u2) ∈ [0, 2]
        dot = emb1.multiply(emb2).reduce(ee_module.Reducer.sum())
        return (
            ee_module.Image(1.0)
            .subtract(dot)
            .clamp(0.0, 2.0)
            .rename("change_magnitude")
        )

    def detect_changes(
        self,
        aoi: AOIResult,
        year1: int = 2019,
        year2: int = 2024,
        metric: str = "cosine_distance",
        threshold: float = 0.25,
        show_magnitude_layer: bool = True,
        vectorize_result: bool = False,
        save_geotiff_path: Optional[str] = None,
        use_cache: bool = False,
        log_fn=None,
    ) -> ChangeDetectionResult:
        """Detecta cambios ambientales o urbanos comparando dos años de Embedding V1."""
        if int(year1) == int(year2):
            raise ValueError("El año inicial (T1) y el año final (T2) deben ser distintos.")

        ee = self.gee.ensure_ee_imported()
        if not self.gee.is_initialized():
            raise RuntimeError("GEE no está conectado. Pulse 'Conectar GEE' primero.")

        aoi_ee = aoi.to_ee_geometry(ee)
        cache_key = (
            int(year1),
            int(year2),
            metric,
            round(aoi.rect_4326.xMinimum(), 5),
            round(aoi.rect_4326.yMinimum(), 5),
            round(aoi.rect_4326.xMaximum(), 5),
            round(aoi.rect_4326.yMaximum(), 5),
        )

        if (
            use_cache
            and self._cache_key == cache_key
            and self._cached_change_img is not None
            and self._cached_stats is not None
        ):
            if log_fn:
                log_fn(f"Reutilizando deriva en caché; umbral ≥ {threshold:.2f}...")
            change_img = self._cached_change_img
            stats = self._cached_stats
        else:
            if log_fn:
                log_fn(f"Cargando mosaicos Embedding V1 ({year1} vs {year2})...")
            emb1, _ = build_annual_mosaic(ee, year1, aoi_ee, check_size=True)
            emb2, _ = build_annual_mosaic(ee, year2, aoi_ee, check_size=True)

            change_img = self.build_change_image(ee, emb1, emb2, metric=metric).clip(
                aoi_ee
            )
            if log_fn:
                log_fn("Calculando estadísticas de deriva vectorial...")
            reducer = (
                ee.Reducer.mean()
                .combine(ee.Reducer.max(), sharedInputs=True)
                .combine(ee.Reducer.percentile([2, 98]), sharedInputs=True)
            )
            raw_stats = (
                change_img.reduceRegion(
                    reducer=reducer,
                    geometry=aoi_ee,
                    scale=30,
                    maxPixels=1e8,
                    bestEffort=True,
                ).getInfo()
                or {}
            )

            def _get(k: str) -> Optional[float]:
                val = raw_stats.get(f"change_magnitude_{k}")
                if val is None:
                    val = raw_stats.get(k)
                return float(val) if val is not None else None

            stats = {
                "mean": _get("mean"),
                "max": _get("max"),
                "p2": _get("p2"),
                "p98": _get("p98"),
            }
            self._cache_key = cache_key
            self._cached_change_img = change_img
            self._cached_stats = stats

        vmin = stats["p2"] if stats["p2"] is not None else 0.0
        vmax = stats["p98"] if stats["p98"] is not None else 0.5
        if vmax <= vmin:
            vmax = vmin + 0.2

        mag_layer = None
        if show_magnitude_layer:
            mag_layer = self.gee.add_ee_image_layer(
                ee_image=change_img,
                vis_params={
                    "min": round(vmin, 3),
                    "max": round(vmax, 3),
                    "palette": CHANGE_PALETTE,
                },
                name=f"Magnitud_Cambio_{year1}_{year2}",
                aoi_rect_4326=aoi.rect_4326,
                opacity=0.88,
                shown=True,
            )

        mask_img = change_img.gte(float(threshold)).selfMask().rename("cambio")
        mask_layer = self.gee.add_ee_image_layer(
            ee_image=mask_img,
            vis_params={"min": 0, "max": 1, "palette": ["#ef4444", "#ef4444"]},
            name=f"Cambio_Detectado_{year1}_{year2}",
            aoi_rect_4326=aoi.rect_4326,
            opacity=0.78,
            shown=True,
        )

        if log_fn:
            log_fn("Calculando superficie con cambio significativo...")
        area_info = (
            ee.Image.pixelArea()
            .updateMask(mask_img)
            .reduceRegion(
                reducer=ee.Reducer.sum(),
                geometry=aoi_ee,
                scale=10,
                maxPixels=1e9,
                bestEffort=True,
            )
            .getInfo()
            or {}
        )
        changed_m2 = float(area_info.get("area") or 0.0)
        changed_ha = changed_m2 / 10000.0
        changed_km2 = changed_m2 / 1e6
        total_km2 = max(1e-6, aoi.approx_area_km2())
        changed_pct = min(100.0, (changed_km2 / total_km2) * 100.0)

        vector_layer = None
        if vectorize_result:
            if log_fn:
                log_fn("Vectorizando áreas de cambio en GEE...")
            vec_fc = mask_img.toInt().reduceToVectors(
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
                    tempfile.gettempdir(), f"Cambio_{year1}_{year2}.geojson"
                )
                with open(out_geojson, "w", encoding="utf-8") as fh:
                    json.dump(geojson, fh)
                vector_layer = QgsVectorLayer(
                    out_geojson, f"Poligonos_Cambio_{year1}_{year2}", "ogr"
                )
                if vector_layer.isValid():
                    r = vector_layer.renderer()
                    if r and r.symbol():
                        sl = r.symbol().symbolLayer(0)
                        if isinstance(sl, QgsSimpleFillSymbolLayer):
                            c = QColor("#ef4444")
                            fc = QColor(c)
                            fc.setAlpha(70)
                            sl.setFillColor(fc)
                            sl.setStrokeColor(c)
                            sl.setStrokeWidth(0.5)
                    QgsProject.instance().addMapLayer(vector_layer)

        saved_path = None
        if save_geotiff_path:
            saved_path = self.gee.download_ee_geotiff(
                ee_image=change_img,
                aoi_rect_4326=aoi.rect_4326,
                scale=10.0,
                out_path=save_geotiff_path,
                crs="EPSG:4326",
                log_fn=log_fn,
            )

        return ChangeDetectionResult(
            magnitude_layer=mag_layer,
            mask_layer=mask_layer,
            vector_layer=vector_layer,
            year1=int(year1),
            year2=int(year2),
            metric=metric,
            threshold=float(threshold),
            stats=stats,
            changed_ha=changed_ha,
            changed_km2=changed_km2,
            changed_pct=changed_pct,
            output_path=saved_path,
        )
