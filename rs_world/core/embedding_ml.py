# -*- coding: utf-8 -*-
"""Clasificación supervisada low-shot y clustering no supervisado sobre Satellite Embeddings."""

import json
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsProject,
    QgsRasterLayer,
    QgsVectorLayer,
    QgsWkbTypes,
)

from .aoi_manager import AOIResult, qgs_geom_to_2d_geojson
from .embedding_core import (
    EMBEDDING_BANDS,
    adaptive_summary_scale,
    build_annual_mosaic,
)
from .gee_manager import GEEManager

CATEGORICAL_PALETTE: List[str] = [
    "#ef4444",
    "#0284c7",
    "#16a34a",
    "#eab308",
    "#a855f7",
    "#f97316",
    "#14b8a6",
    "#ec4899",
    "#6366f1",
    "#84cc16",
    "#06b6d4",
    "#dc2626",
    "#ca8a04",
    "#2563eb",
    "#059669",
    "#9333ea",
    "#ea580c",
    "#0d9488",
    "#db2777",
    "#4f46e5",
]

CLASSIFIER_LABELS: Dict[str, str] = {
    "rf": "Random Forest (smileRandomForest)",
    "knn": "k-NN (smileKNN — Low-Shot)",
    "gtb": "Gradient Boosting (smileGradientTreeBoost)",
    "cart": "Árbol de Decisión (smileCart)",
}

CLUSTERER_LABELS: Dict[str, str] = {
    "kmeans": "K-Means (wekaKMeans)",
    "xmeans": "X-Means automático (wekaXMeans)",
    "lvq": "LVQ (wekaLVQ)",
}


@dataclass
class ClassificationResult:
    """Resultado de clasificación supervisada multiclase."""

    layer: QgsRasterLayer
    classifier_type: str
    sample_count: int
    class_summary: List[Tuple[int, str, str, float, float]]  # (id, label, hex, ha, km2)
    output_path: Optional[str] = None


@dataclass
class ClusteringResult:
    """Resultado de clustering no supervisado."""

    layer: QgsRasterLayer
    algorithm: str
    n_clusters_found: int
    cluster_summary: List[Tuple[int, str, float, float]]  # (id, hex, ha, km2)
    output_path: Optional[str] = None


def _extract_labeled_features_4326(
    layer: QgsVectorLayer, class_field: str, selected_only: bool = False
) -> Tuple[List[Tuple[dict, int]], Dict[int, str]]:
    """Extrae geometrías GeoJSON + class_id entero (incluye edit buffer sin guardar)."""
    if layer is None or not layer.isValid():
        raise ValueError("La capa de entrenamiento multiclase no es válida.")
    if layer.geometryType() not in (
        QgsWkbTypes.GeometryType.PolygonGeometry,
        QgsWkbTypes.GeometryType.PointGeometry,
    ):
        raise ValueError("La capa de entrenamiento debe ser de tipo Polígono o Punto.")
    if not class_field or layer.fields().indexOf(class_field) < 0:
        raise ValueError(f"No se encontró el campo de clase '{class_field}'.")

    crs_src = layer.crs()
    crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
    xform = None
    if crs_src.isValid() and crs_src != crs_4326:
        xform = QgsCoordinateTransform(crs_src, crs_4326, QgsProject.instance())

    feats = layer.selectedFeatures() if selected_only else layer.getFeatures()
    raw_items: List[Tuple[dict, str]] = []
    for feat in feats:
        geom = feat.geometry()
        if geom is None or geom.isEmpty():
            continue
        raw_label = feat.attribute(class_field)
        if raw_label is None:
            continue
        label = str(raw_label).strip()
        if not label or label.upper() == "NULL":
            continue
        geom_copy = type(geom)(geom)
        if xform is not None:
            geom_copy.transform(xform)
        if geom_copy.isEmpty():
            continue
        raw_items.append(
            (
                qgs_geom_to_2d_geojson(
                    geom_copy,
                    force_polygon=(
                        layer.geometryType() == QgsWkbTypes.GeometryType.PolygonGeometry
                    ),
                ),
                label,
            )
        )

    unique_labels = sorted({lbl for _, lbl in raw_items})
    if len(unique_labels) < 2:
        raise ValueError(
            f"Se necesitan al menos 2 clases distintas en el campo '{class_field}' "
            f"(encontradas: {len(unique_labels)})."
        )

    label_to_id = {lbl: idx for idx, lbl in enumerate(unique_labels)}
    id_to_label = {idx: lbl for lbl, idx in label_to_id.items()}
    items = [(gj, label_to_id[lbl]) for gj, lbl in raw_items]
    return items, id_to_label


def compute_accuracy_metrics_from_matrix(
    matrix: List[List[float]],
    id_to_label: Dict[int, str],
) -> dict:
    """Calcula OA (%), Kappa y métricas PA / UA / F1 por clase desde una matriz de confusión."""
    n_classes = len(id_to_label)
    total = float(sum(sum(row) for row in matrix))
    if total <= 0.0:
        return {"oa_pct": 0.0, "kappa": 0.0, "per_class": []}

    diag = 0.0
    expected = 0.0
    per_class = []
    for cid in range(n_classes):
        if cid >= len(matrix):
            per_class.append((cid, id_to_label[cid], 0.0, 0.0, 0.0))
            continue
        tp = float(matrix[cid][cid]) if cid < len(matrix[cid]) else 0.0
        row_sum = float(sum(matrix[cid]))
        col_sum = float(sum(r[cid] for r in matrix if cid < len(r)))
        diag += tp
        expected += (row_sum * col_sum) / total
        pa = (tp / row_sum) * 100.0 if row_sum > 0 else 0.0
        ua = (tp / col_sum) * 100.0 if col_sum > 0 else 0.0
        f1 = (2.0 * pa * ua / (pa + ua)) / 100.0 if (pa + ua) > 0 else 0.0
        per_class.append((cid, id_to_label[cid], pa, ua, f1))

    oa = diag / total
    denom = total - expected
    kappa = (diag - expected) / denom if denom > 1e-12 else 0.0
    return {
        "oa_pct": oa * 100.0,
        "kappa": kappa,
        "per_class": per_class,
    }


def _compute_grouped_areas(
    ee_module, classified_img, band_name: str, aoi_ee, scale: int = 10
) -> Dict[int, float]:
    """Calcula m² por clase/clúster mediante Reducer.sum().group()."""
    area_img = ee_module.Image.pixelArea().addBands(classified_img.rename(band_name))
    info = (
        area_img.reduceRegion(
            reducer=ee_module.Reducer.sum().group(groupField=1, groupName=band_name),
            geometry=aoi_ee,
            scale=int(scale),
            maxPixels=1e9,
            bestEffort=True,
            tileScale=4,
        ).getInfo()
        or {}
    )
    areas: Dict[int, float] = {}
    for entry in info.get("groups", []):
        cid = int(entry.get(band_name, -1))
        if cid >= 0:
            areas[cid] = float(entry.get("sum") or 0.0)
    return areas


class EmbeddingMLProcessor:
    """Clasificación supervisada low-shot y clustering no supervisado en GEE."""

    def __init__(self, gee_manager: GEEManager) -> None:
        self.gee = gee_manager

    @staticmethod
    def build_classifier(ee_module, classifier_type: str, hyperparam: int = 100):
        key = (classifier_type or "rf").lower()
        if key == "knn":
            return ee_module.Classifier.smileKNN(k=max(1, int(hyperparam)))
        if key == "gtb":
            return ee_module.Classifier.smileGradientTreeBoost(
                numberOfTrees=max(10, int(hyperparam))
            )
        if key == "cart":
            return ee_module.Classifier.smileCart()
        return ee_module.Classifier.smileRandomForest(
            numberOfTrees=max(10, int(hyperparam))
        )

    @staticmethod
    def build_clusterer(ee_module, algorithm: str, n_clusters: int = 6):
        key = (algorithm or "kmeans").lower()
        k = max(2, int(n_clusters))
        if key == "xmeans":
            return ee_module.Clusterer.wekaXMeans(minClusters=2, maxClusters=max(3, k))
        if key == "lvq":
            return ee_module.Clusterer.wekaLVQ(numClusters=k)
        return ee_module.Clusterer.wekaKMeans(nClusters=k)

    def compute_classification_payload(
        self,
        aoi: AOIResult,
        items: List[Tuple[dict, int]],
        id_to_label: Dict[int, str],
        year: int = 2024,
        classifier_type: str = "rf",
        hyperparam: int = 100,
        validate_accuracy: bool = True,
        save_geotiff_path: Optional[str] = None,
        log_fn=None,
    ) -> dict:
        """Entrena, valida (70/30 holdout opcional) y clasifica en GEE (seguro para QThread)."""
        ee = self.gee.ensure_ee_imported()
        if not self.gee.is_initialized():
            raise RuntimeError("GEE no está conectado. Pulse 'Conectar GEE' primero.")

        n_classes = len(id_to_label)
        aoi_ee = aoi.to_ee_geometry(ee)

        if log_fn:
            log_fn(
                f"Cargando Embedding V1 ({year}) y muestreando {len(items)} entidades en {n_classes} clases..."
            )
        emb_img, _ = build_annual_mosaic(
            ee, year, aoi_ee, check_size=True, clip_to_aoi=False
        )
        train_fc = ee.FeatureCollection(
            [ee.Feature(ee.Geometry(gj), {"class_id": cid}) for gj, cid in items]
        )
        samples = emb_img.sampleRegions(
            collection=train_fc,
            properties=["class_id"],
            scale=10,
            tileScale=4,
            geometries=False,
        )
        sample_count = int(samples.size().getInfo())
        if sample_count < n_classes:
            raise ValueError(
                f"No hay suficientes píxeles de entrenamiento válidos ({sample_count} encontrados)."
            )

        accuracy_info = None
        if validate_accuracy:
            try:
                if log_fn:
                    log_fn("Evaluando precisión (split Holdout 70/30: OA, Kappa, PA, UA, F1)...")
                with_rand = samples.randomColumn("rand", 42)
                train_split = with_rand.filter(ee.Filter.lt("rand", 0.7))
                val_split = with_rand.filter(ee.Filter.gte("rand", 0.7))
                n_tr = int(train_split.size().getInfo())
                n_va = int(val_split.size().getInfo())
                if n_tr >= n_classes and n_va >= n_classes:
                    clf_val = self.build_classifier(ee, classifier_type, hyperparam=hyperparam)
                    trained_val = clf_val.train(train_split, "class_id", EMBEDDING_BANDS)
                    err_mat = val_split.classify(trained_val).errorMatrix(
                        "class_id", "classification"
                    )
                    mat = err_mat.array().getInfo() or []
                    metrics = compute_accuracy_metrics_from_matrix(mat, id_to_label)
                    metrics["mode"] = f"Holdout 70/30 ({n_tr} train / {n_va} val)"
                    accuracy_info = metrics
                else:
                    clf_tmp = self.build_classifier(ee, classifier_type, hyperparam=hyperparam)
                    trained_tmp = clf_tmp.train(samples, "class_id", EMBEDDING_BANDS)
                    mat = trained_tmp.confusionMatrix().array().getInfo() or []
                    metrics = compute_accuracy_metrics_from_matrix(mat, id_to_label)
                    metrics["mode"] = f"Resustitución ({sample_count} muestras)"
                    accuracy_info = metrics
            except Exception as exc:
                if log_fn:
                    log_fn(f"Aviso: no se pudo completar validación de precisión ({exc}).")

        if log_fn:
            log_fn(
                f"Entrenando modelo final {CLASSIFIER_LABELS.get(classifier_type, classifier_type)} con {sample_count} píxeles..."
            )
        clf = self.build_classifier(ee, classifier_type, hyperparam=hyperparam)
        trained = clf.train(samples, "class_id", EMBEDDING_BANDS)
        classified = emb_img.classify(trained).rename("class_id").clip(aoi_ee)

        palette = [CATEGORICAL_PALETTE[i % len(CATEGORICAL_PALETTE)] for i in range(n_classes)]
        vis_params = {
            "min": 0,
            "max": max(1, n_classes - 1),
            "palette": palette,
        }
        name = f"Clasif_{classifier_type.upper()}_{year}_{n_classes}clases"
        layer_spec = self.gee.prepare_ee_layer_spec(
            ee_image=classified,
            vis_params=vis_params,
            name=name,
            aoi_rect_4326=aoi.rect_4326,
            opacity=0.82,
        )

        sum_scale = adaptive_summary_scale(aoi)
        if log_fn:
            log_fn(f"Calculando superficie por clase en GEE (resumen {sum_scale} m)...")
        area_map = _compute_grouped_areas(
            ee, classified, "class_id", aoi_ee, scale=sum_scale
        )
        summary: List[Tuple[int, str, str, float, float]] = []
        for cid in range(n_classes):
            m2 = area_map.get(cid, 0.0)
            summary.append(
                (cid, id_to_label[cid], palette[cid], m2 / 10000.0, m2 / 1e6)
            )

        saved_path = None
        if save_geotiff_path:
            saved_path = self.gee.download_ee_geotiff(
                ee_image=classified.toInt16(),
                aoi_rect_4326=aoi.rect_4326,
                scale=10.0,
                out_path=save_geotiff_path,
                crs="EPSG:4326",
                log_fn=log_fn,
            )

        return {
            "layer_spec": layer_spec,
            "classifier_type": classifier_type,
            "sample_count": sample_count,
            "class_summary": summary,
            "accuracy": accuracy_info,
            "output_path": saved_path,
        }

    def run_supervised_classification(
        self,
        aoi: AOIResult,
        training_layer: QgsVectorLayer,
        class_field: str,
        year: int = 2024,
        classifier_type: str = "rf",
        hyperparam: int = 100,
        selected_only: bool = False,
        save_geotiff_path: Optional[str] = None,
        log_fn=None,
    ) -> ClassificationResult:
        """Ejecuta clasificación multiclase low-shot sobre las 64 bandas del embedding."""
        items, id_to_label = _extract_labeled_features_4326(
            training_layer, class_field, selected_only=selected_only
        )
        payload = self.compute_classification_payload(
            aoi=aoi,
            items=items,
            id_to_label=id_to_label,
            year=year,
            classifier_type=classifier_type,
            hyperparam=hyperparam,
            save_geotiff_path=save_geotiff_path,
            log_fn=log_fn,
        )
        layer = self.gee.materialize_ee_layer_spec(payload["layer_spec"])
        return ClassificationResult(
            layer=layer,
            classifier_type=payload["classifier_type"],
            sample_count=payload["sample_count"],
            class_summary=payload["class_summary"],
            output_path=payload.get("output_path"),
        )

    def compute_clustering_payload(
        self,
        aoi: AOIResult,
        year: int = 2024,
        algorithm: str = "kmeans",
        n_clusters: int = 6,
        n_samples: int = 2500,
        save_geotiff_path: Optional[str] = None,
        log_fn=None,
    ) -> dict:
        """Ejecuta clustering no supervisado devolviendo spec de capa (seguro para QThread)."""
        ee = self.gee.ensure_ee_imported()
        if not self.gee.is_initialized():
            raise RuntimeError("GEE no está conectado. Pulse 'Conectar GEE' primero.")

        aoi_ee = aoi.to_ee_geometry(ee)
        area_km2 = aoi.approx_area_km2()
        sample_scale = 10 if area_km2 < 250 else (30 if area_km2 < 2500 else 100)

        if log_fn:
            log_fn(
                f"Muestreando {n_samples} píxeles (escala {sample_scale} m) para "
                f"{CLUSTERER_LABELS.get(algorithm, algorithm)}..."
            )
        emb_img, _ = build_annual_mosaic(
            ee, year, aoi_ee, check_size=True, clip_to_aoi=False
        )
        train_pts = emb_img.sample(
            region=aoi_ee,
            scale=sample_scale,
            numPixels=int(n_samples),
            seed=42,
            tileScale=4,
        )

        clusterer = self.build_clusterer(ee, algorithm, n_clusters=n_clusters)
        trained = clusterer.train(train_pts, EMBEDDING_BANDS)
        clustered = emb_img.cluster(trained).rename("cluster_id").clip(aoi_ee)

        sum_scale = adaptive_summary_scale(aoi)
        if log_fn:
            log_fn(f"Calculando áreas por clúster en GEE (resumen {sum_scale} m)...")
        area_map = _compute_grouped_areas(
            ee, clustered, "cluster_id", aoi_ee, scale=sum_scale
        )
        cluster_ids = sorted(area_map.keys())
        n_found = len(cluster_ids) if cluster_ids else int(n_clusters)
        max_id = max(cluster_ids) if cluster_ids else max(1, int(n_clusters) - 1)
        palette = [
            CATEGORICAL_PALETTE[i % len(CATEGORICAL_PALETTE)] for i in range(max_id + 1)
        ]

        vis_params = {
            "min": 0,
            "max": max(1, max_id),
            "palette": palette,
        }
        name = f"Clusters_{algorithm.upper()}_{year}_{n_found}grupos"
        layer_spec = self.gee.prepare_ee_layer_spec(
            ee_image=clustered,
            vis_params=vis_params,
            name=name,
            aoi_rect_4326=aoi.rect_4326,
            opacity=0.82,
        )

        summary: List[Tuple[int, str, float, float]] = []
        for cid in cluster_ids:
            m2 = area_map.get(cid, 0.0)
            summary.append(
                (cid, palette[cid % len(palette)], m2 / 10000.0, m2 / 1e6)
            )

        saved_path = None
        if save_geotiff_path:
            saved_path = self.gee.download_ee_geotiff(
                ee_image=clustered.toInt16(),
                aoi_rect_4326=aoi.rect_4326,
                scale=10.0,
                out_path=save_geotiff_path,
                crs="EPSG:4326",
                log_fn=log_fn,
            )

        return {
            "layer_spec": layer_spec,
            "algorithm": algorithm,
            "n_clusters_found": n_found,
            "cluster_summary": summary,
            "output_path": saved_path,
        }

    def run_unsupervised_clustering(
        self,
        aoi: AOIResult,
        year: int = 2024,
        algorithm: str = "kmeans",
        n_clusters: int = 6,
        n_samples: int = 2500,
        save_geotiff_path: Optional[str] = None,
        log_fn=None,
    ) -> ClusteringResult:
        """Ejecuta clustering no supervisado (tipologías del paisaje) sobre las 64 bandas."""
        payload = self.compute_clustering_payload(
            aoi=aoi,
            year=year,
            algorithm=algorithm,
            n_clusters=n_clusters,
            n_samples=n_samples,
            save_geotiff_path=save_geotiff_path,
            log_fn=log_fn,
        )
        layer = self.gee.materialize_ee_layer_spec(payload["layer_spec"])
        return ClusteringResult(
            layer=layer,
            algorithm=payload["algorithm"],
            n_clusters_found=payload["n_clusters_found"],
            cluster_summary=payload["cluster_summary"],
            output_path=payload.get("output_path"),
        )
