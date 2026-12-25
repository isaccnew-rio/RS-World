# -*- coding: utf-8 -*-
"""Predicción espacial continua (calidad del aire / variables ambientales) con estaciones en tierra.

Basado en la metodología de:
Alvarez, C. I., Ulloa Vaca, C. A., & Echeverria Llumipanta, N. A. (2025).
"Machine Learning for Urban Air Quality Prediction Using Google AlphaEarth Foundations
Satellite Embeddings: A Case Study of Quito, Ecuador".
Remote Sensing, 17(20), 3472. https://doi.org/10.3390/rs17203472
"""

import csv
import json
import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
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

REGRESSION_PALETTE: List[str] = [
    "#2b83ba",
    "#80cdc1",
    "#abdda4",
    "#ffffbf",
    "#fdae61",
    "#f46d43",
    "#d7191c",
]

REGRESSION_MODELS: Dict[str, str] = {
    "svr": "SVR Radial RBF (LibSVM — óptimo Quito 2025)",
    "ridge": "RidgeCV Lineal (Linear Probing regularizado)",
    "rf": "Random Forest Regressor (smileRandomForest)",
    "gtb": "Gradient Boosting Regressor (smileGradientTreeBoost)",
}
_LOG = logging.getLogger(__name__)


@dataclass
class CrossValidationReport:
    """Métricas de validación cruzada (LOOCV / K-Fold) y bandas más correlacionadas."""

    n_stations: int
    cv_scheme: str
    r2_cv: float
    rmse_cv: float
    mae_cv: float
    r2_train: float
    top_bands: List[Tuple[str, float]]  # [(band_name, abs_pearson_r), ...]
    y_obs: List[float]
    y_pred_cv: List[float]


@dataclass
class RegressionResult:
    """Resultado completo de predicción espacial desde estaciones de monitoreo."""

    layer: QgsRasterLayer
    model_type: str
    target_field: str
    buffer_m: float
    cv_report: CrossValidationReport
    stats: Dict[str, Optional[float]]
    csv_path: Optional[str] = None
    output_path: Optional[str] = None


def evaluate_cv_sklearn(
    X: np.ndarray, y: np.ndarray, model_type: str = "svr"
) -> Tuple[CrossValidationReport, Optional[np.ndarray], Optional[float]]:
    """Evalúa validación cruzada LOOCV (N<=25) o 5-Fold con scikit-learn y retorna pesos si es Ridge."""
    from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
    from sklearn.linear_model import RidgeCV
    from sklearn.model_selection import KFold, LeaveOneOut
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.svm import SVR

    n = len(y)
    if n < 4:
        raise ValueError(
            f"Se requieren al menos 4 estaciones válidas para validación cruzada (actuales: {n})."
        )

    def _make_est():
        if model_type == "ridge":
            return RidgeCV(alphas=np.logspace(-3, 3, 25))
        if model_type == "rf":
            return RandomForestRegressor(n_estimators=100, random_state=42)
        if model_type == "gtb":
            return GradientBoostingRegressor(n_estimators=80, random_state=42)
        return make_pipeline(StandardScaler(), SVR(kernel="rbf", C=10.0, epsilon=0.1))

    if n <= 25:
        splitter = LeaveOneOut()
        cv_scheme = f"LOOCV ({n} estaciones)"
    else:
        splitter = KFold(n_splits=5, shuffle=True, random_state=42)
        cv_scheme = f"5-Fold CV ({n} estaciones)"

    y_pred_cv = np.zeros(n, dtype=np.float64)
    for train_idx, test_idx in splitter.split(X):
        est = _make_est()
        est.fit(X[train_idx], y[train_idx])
        y_pred_cv[test_idx] = est.predict(X[test_idx])

    ss_res = float(np.sum((y - y_pred_cv) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r2_cv = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-12 else 0.0
    rmse_cv = float(np.sqrt(np.mean((y - y_pred_cv) ** 2)))
    mae_cv = float(np.mean(np.abs(y - y_pred_cv)))

    full_est = _make_est()
    full_est.fit(X, y)
    y_train_pred = full_est.predict(X)
    ss_res_tr = float(np.sum((y - y_train_pred) ** 2))
    r2_train = 1.0 - (ss_res_tr / ss_tot) if ss_tot > 1e-12 else 0.0

    # Top-5 bandas más correlacionadas (|r| de Pearson)
    corrs: List[Tuple[str, float]] = []
    y_std = float(np.std(y))
    for i, bname in enumerate(EMBEDDING_BANDS):
        col = X[:, i]
        c_std = float(np.std(col))
        if c_std > 1e-12 and y_std > 1e-12:
            r_val = float(np.corrcoef(col, y)[0, 1])
            corrs.append((bname, abs(r_val)))
        else:
            corrs.append((bname, 0.0))
    corrs.sort(key=lambda t: t[1], reverse=True)
    top_bands = corrs[:5]

    ridge_coef = None
    ridge_intercept = None
    if model_type == "ridge":
        ridge_coef = np.asarray(full_est.coef_, dtype=np.float64)
        ridge_intercept = float(full_est.intercept_)

    report = CrossValidationReport(
        n_stations=n,
        cv_scheme=cv_scheme,
        r2_cv=r2_cv,
        rmse_cv=rmse_cv,
        mae_cv=mae_cv,
        r2_train=r2_train,
        top_bands=top_bands,
        y_obs=[float(v) for v in y],
        y_pred_cv=[float(v) for v in y_pred_cv],
    )
    return report, ridge_coef, ridge_intercept


def write_stations_csv(
    csv_path: str,
    target_field: str,
    station_rows: List[dict],
    y_pred_cv: List[float],
) -> str:
    """Exporta tabla de estaciones, predicción CV, residual y las 64 bandas A00-A63."""
    fieldnames = ["station_idx", "station_name", "lon", "lat", target_field, "pred_cv", "residual"] + EMBEDDING_BANDS
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row, pred in zip(station_rows, y_pred_cv):
            obs = float(row["value"])
            out = {
                "station_idx": row["idx"],
                "station_name": row["name"],
                "lon": round(float(row["lon"]), 6),
                "lat": round(float(row["lat"]), 6),
                target_field: obs,
                "pred_cv": round(float(pred), 4),
                "residual": round(float(obs - pred), 4),
            }
            for b, v in zip(EMBEDDING_BANDS, row["bands"]):
                out[b] = round(float(v), 6)
            writer.writerow(out)
    return csv_path


class StationRegressionProcessor:
    """Entrena modelos ML sobre embeddings 64-D a partir de estaciones en tierra y mapea a 10 m."""

    def __init__(self, gee_manager: GEEManager) -> None:
        self.gee = gee_manager

    @staticmethod
    def extract_station_records(
        layer: QgsVectorLayer,
        target_field: str,
        selected_only: bool = False,
    ) -> List[dict]:
        """Extrae estaciones con valor numérico válido en EPSG:4326 (incluye edit buffer)."""
        if layer is None or not layer.isValid():
            raise ValueError("La capa de estaciones no es válida.")
        if layer.geometryType() not in (
            QgsWkbTypes.GeometryType.PointGeometry,
            QgsWkbTypes.GeometryType.PolygonGeometry,
        ):
            raise ValueError("La capa de estaciones debe ser de tipo Punto o Polígono.")
        if not target_field or layer.fields().indexOf(target_field) < 0:
            raise ValueError(f"No se encontró el campo numérico '{target_field}'.")

        name_idx = -1
        for candidate in ("estacion", "station", "nombre", "name", "id"):
            idx = layer.fields().indexOf(candidate)
            if idx >= 0:
                name_idx = idx
                break

        crs_src = layer.crs()
        crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
        xform = None
        if crs_src.isValid() and crs_src != crs_4326:
            xform = QgsCoordinateTransform(crs_src, crs_4326, QgsProject.instance())

        feats = layer.selectedFeatures() if selected_only else layer.getFeatures()
        records: List[dict] = []
        for idx, feat in enumerate(feats, start=1):
            geom = feat.geometry()
            if geom is None or geom.isEmpty():
                continue
            raw_val = feat.attribute(target_field)
            try:
                val = float(raw_val)
            except (TypeError, ValueError) as exc:
                _LOG.debug("Valor no numérico omitido en estación %d: %s", idx, exc)
                continue
            if not np.isfinite(val):
                continue

            geom_copy = type(geom)(geom)
            if xform is not None:
                geom_copy.transform(xform)
            if geom_copy.isEmpty():
                continue
            centroid = geom_copy.centroid().asPoint()
            st_name = (
                str(feat.attribute(name_idx))
                if (name_idx >= 0 and feat.attribute(name_idx) is not None)
                else f"E{idx}"
            )
            records.append(
                {
                    "idx": idx,
                    "name": st_name,
                    "lon": float(centroid.x()),
                    "lat": float(centroid.y()),
                    "value": val,
                    "geojson": qgs_geom_to_2d_geojson(
                        geom_copy,
                        force_polygon=(
                            layer.geometryType() == QgsWkbTypes.GeometryType.PolygonGeometry
                        ),
                    ),
                    "is_point": layer.geometryType() == QgsWkbTypes.GeometryType.PointGeometry,
                }
            )

        if len(records) < 4:
            raise ValueError(
                f"Se necesitan al menos 4 estaciones con valor numérico válido en '{target_field}' "
                f"(encontradas: {len(records)})."
            )
        return records

    @staticmethod
    def build_gee_regression_image(
        ee_module,
        emb_img,
        X: np.ndarray,
        y: np.ndarray,
        model_type: str = "svr",
        ridge_coef: Optional[np.ndarray] = None,
        ridge_intercept: Optional[float] = None,
        smooth_radius_m: float = 0.0,
    ):
        """Construye la imagen de predicción continua 10 m en GEE."""
        if model_type == "ridge" and ridge_coef is not None and ridge_intercept is not None:
            w_img = ee_module.Image.constant([float(w) for w in ridge_coef]).rename(
                EMBEDDING_BANDS
            )
            pred_img = (
                emb_img.multiply(w_img)
                .reduce(ee_module.Reducer.sum().unweighted())
                .add(float(ridge_intercept))
            )
        else:
            ee_feats = []
            for i in range(len(y)):
                props = {b: float(X[i, j]) for j, b in enumerate(EMBEDDING_BANDS)}
                props["target_val"] = float(y[i])
                ee_feats.append(
                    ee_module.Feature(ee_module.Geometry.Point([0.0, 0.0]), props)
                )
            train_fc = ee_module.FeatureCollection(ee_feats)

            if model_type == "rf":
                est = ee_module.Classifier.smileRandomForest(
                    numberOfTrees=100
                ).setOutputMode("REGRESSION")
            elif model_type == "gtb":
                est = ee_module.Classifier.smileGradientTreeBoost(
                    numberOfTrees=80
                ).setOutputMode("REGRESSION")
            else:
                est = ee_module.Classifier.libsvm(
                    svmType="EPSILON_SVR", kernelType="RBF", cost=10.0
                ).setOutputMode("REGRESSION")

            trained = est.train(train_fc, "target_val", EMBEDDING_BANDS)
            pred_img = emb_img.classify(trained)

        if smooth_radius_m and float(smooth_radius_m) > 0:
            pred_img = pred_img.focalMean(
                radius=float(smooth_radius_m), units="meters"
            )
        return pred_img

    def compute_regression_payload(
        self,
        aoi: AOIResult,
        records: List[dict],
        target_field: str,
        year: int = 2024,
        buffer_m: float = 100.0,
        model_type: str = "svr",
        smooth_radius_m: float = 0.0,
        export_csv_path: Optional[str] = None,
        save_geotiff_path: Optional[str] = None,
        log_fn=None,
    ) -> dict:
        """Extrae embeddings por estación, valida con CV y prepara el spec 10 m (seguro para QThread)."""
        ee = self.gee.ensure_ee_imported()
        if not self.gee.is_initialized():
            raise RuntimeError("GEE no está conectado. Pulse 'Conectar GEE' primero.")

        aoi_ee = aoi.to_ee_geometry(ee)

        if log_fn:
            log_fn(
                f"Extrayendo embeddings 64-D ({year}) para {len(records)} estaciones "
                f"(buffer {buffer_m:.0f} m)..."
            )
        emb_img, _ = build_annual_mosaic(
            ee, year, aoi_ee, check_size=True, clip_to_aoi=False
        )

        ee_feats = []
        for rec in records:
            geom = ee.Geometry(rec["geojson"])
            if rec["is_point"] and float(buffer_m) > 0:
                geom = geom.buffer(float(buffer_m))
            ee_feats.append(ee.Feature(geom, {"idx": rec["idx"]}))

        fc = ee.FeatureCollection(ee_feats)
        reduced = emb_img.reduceRegions(
            collection=fc, reducer=ee.Reducer.mean(), scale=10
        ).getInfo()

        idx_to_rec = {r["idx"]: r for r in records}
        valid_rows: List[dict] = []
        for feat in reduced.get("features", []):
            props = feat.get("properties", {})
            ridx = props.get("idx")
            vals = [props.get(b) for b in EMBEDDING_BANDS]
            if ridx in idx_to_rec and all(v is not None for v in vals):
                row = dict(idx_to_rec[ridx])
                row["bands"] = [float(v) for v in vals]
                valid_rows.append(row)

        if len(valid_rows) < 4:
            raise ValueError(
                f"Solo {len(valid_rows)} estación(es) cayeron sobre píxeles válidos del embedding "
                "(se requieren al menos 4)."
            )

        X = np.asarray([r["bands"] for r in valid_rows], dtype=np.float64)
        y = np.asarray([r["value"] for r in valid_rows], dtype=np.float64)

        if log_fn:
            log_fn(
                f"Validación cruzada ({REGRESSION_MODELS.get(model_type, model_type)})..."
            )
        cv_report, ridge_coef, ridge_intercept = evaluate_cv_sklearn(
            X, y, model_type=model_type
        )

        csv_saved = None
        if export_csv_path:
            csv_saved = write_stations_csv(
                export_csv_path, target_field, valid_rows, cv_report.y_pred_cv
            )
            if log_fn:
                log_fn(f"CSV de estaciones y embeddings exportado: {csv_saved}")

        if log_fn:
            log_fn("Generando mapa continuo de predicción (10 m) en GEE...")
        pred_img = self.build_gee_regression_image(
            ee_module=ee,
            emb_img=emb_img,
            X=X,
            y=y,
            model_type=model_type,
            ridge_coef=ridge_coef,
            ridge_intercept=ridge_intercept,
            smooth_radius_m=smooth_radius_m,
        )
        band_out = f"Pred_{target_field}"
        pred_img = pred_img.rename(band_out).clip(aoi_ee)

        sum_scale = adaptive_summary_scale(aoi)
        reducer = (
            ee.Reducer.minMax()
            .combine(ee.Reducer.mean(), sharedInputs=True)
            .combine(ee.Reducer.percentile([2, 98]), sharedInputs=True)
        )
        raw_stats = (
            pred_img.reduceRegion(
                reducer=reducer,
                geometry=aoi_ee,
                scale=sum_scale,
                maxPixels=1e8,
                bestEffort=True,
                tileScale=4,
            ).getInfo()
            or {}
        )

        def _get(k: str) -> Optional[float]:
            val = raw_stats.get(f"{band_out}_{k}")
            if val is None:
                val = raw_stats.get(k)
            return float(val) if val is not None else None

        stats = {
            "min": _get("min"),
            "mean": _get("mean"),
            "max": _get("max"),
            "p2": _get("p2"),
            "p98": _get("p98"),
        }
        vmin = stats["p2"] if stats["p2"] is not None else float(np.min(y))
        vmax = stats["p98"] if stats["p98"] is not None else float(np.max(y))
        if vmax <= vmin:
            vmin, vmax = vmin - 1.0, vmax + 1.0

        vis_params = {
            "min": round(vmin, 3),
            "max": round(vmax, 3),
            "palette": REGRESSION_PALETTE,
        }
        layer_spec = self.gee.prepare_ee_layer_spec(
            ee_image=pred_img,
            vis_params=vis_params,
            name=f"Pred_{target_field}_{model_type.upper()}_{year}",
            aoi_rect_4326=aoi.rect_4326,
            opacity=0.88,
        )

        saved_path = None
        if save_geotiff_path:
            saved_path = self.gee.download_ee_geotiff(
                ee_image=pred_img,
                aoi_rect_4326=aoi.rect_4326,
                scale=10.0,
                out_path=save_geotiff_path,
                crs="EPSG:4326",
                log_fn=log_fn,
            )

        return {
            "layer_spec": layer_spec,
            "model_type": model_type,
            "target_field": target_field,
            "buffer_m": float(buffer_m),
            "cv_report": cv_report,
            "stats": stats,
            "csv_path": csv_saved,
            "output_path": saved_path,
        }

    def run_station_prediction(
        self,
        aoi: AOIResult,
        station_layer: QgsVectorLayer,
        target_field: str,
        year: int = 2024,
        buffer_m: float = 100.0,
        model_type: str = "svr",
        smooth_radius_m: float = 0.0,
        selected_only: bool = False,
        export_csv_path: Optional[str] = None,
        save_geotiff_path: Optional[str] = None,
        log_fn=None,
    ) -> RegressionResult:
        """Ejecuta extracción con buffer, validación cruzada y predicción espacial 10 m en GEE."""
        records = self.extract_station_records(
            station_layer, target_field=target_field, selected_only=selected_only
        )
        payload = self.compute_regression_payload(
            aoi=aoi,
            records=records,
            target_field=target_field,
            year=year,
            buffer_m=buffer_m,
            model_type=model_type,
            smooth_radius_m=smooth_radius_m,
            export_csv_path=export_csv_path,
            save_geotiff_path=save_geotiff_path,
            log_fn=log_fn,
        )
        layer = self.gee.materialize_ee_layer_spec(payload["layer_spec"])
        return RegressionResult(
            layer=layer,
            model_type=payload["model_type"],
            target_field=payload["target_field"],
            buffer_m=payload["buffer_m"],
            cv_report=payload["cv_report"],
            stats=payload["stats"],
            csv_path=payload.get("csv_path"),
            output_path=payload.get("output_path"),
        )
