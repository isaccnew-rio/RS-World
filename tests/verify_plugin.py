# -*- coding: utf-8 -*-
"""Verificación integral automatizada de RS World v2.0.0 (100% Satellite Embeddings)."""

import configparser
import importlib
import math
import os
import sys
import tempfile

WORKSPACE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PLUGIN_DIR = os.path.join(WORKSPACE, "rs_world")
if WORKSPACE not in sys.path:
    sys.path.insert(0, WORKSPACE)

import numpy as np
from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsGeometry,
    QgsPointXY,
    QgsRectangle,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor, QImage, QPainter
from qgis.PyQt.QtWidgets import QMainWindow


class _MockMessageBar:
    def __init__(self):
        self.messages = []

    def pushMessage(self, title, msg, level=0, duration=5):
        self.messages.append((title, msg, level))


class _MockMapSettings:
    def destinationCrs(self):
        return QgsCoordinateReferenceSystem("EPSG:32717")


class _MockCanvas:
    def __init__(self):
        self._extent = QgsRectangle(755000, 9810000, 775000, 9825000)
        self._tool = None

    def extent(self):
        return self._extent

    def setExtent(self, rect):
        self._extent = rect

    def refresh(self):
        pass

    def mapSettings(self):
        return _MockMapSettings()

    def mapTool(self):
        return self._tool

    def setMapTool(self, tool):
        self._tool = tool


class _MockAction:
    def __init__(self):
        self.triggered_count = 0

    def trigger(self):
        self.triggered_count += 1


class _MockIface:
    def __init__(self):
        self._win = QMainWindow()
        self._bar = _MockMessageBar()
        self._canvas = _MockCanvas()
        self._active_layer = None
        self._add_feature_action = _MockAction()
        self.toolbar_actions = []
        self.raster_menu_actions = []
        self.dock_widgets = []

    def mainWindow(self):
        return self._win

    def messageBar(self):
        return self._bar

    def mapCanvas(self):
        return self._canvas

    def addToolBarIcon(self, action):
        self.toolbar_actions.append(action)

    def removeToolBarIcon(self, action):
        if action in self.toolbar_actions:
            self.toolbar_actions.remove(action)

    def addPluginToRasterMenu(self, menu, action):
        self.raster_menu_actions.append((menu, action))

    def removePluginRasterMenu(self, menu, action):
        self.raster_menu_actions = [
            x for x in self.raster_menu_actions if x != (menu, action)
        ]

    def addDockWidget(self, area, dock):
        self.dock_widgets.append(dock)
        self._win.addDockWidget(area, dock)

    def removeDockWidget(self, dock):
        if dock in self.dock_widgets:
            self.dock_widgets.remove(dock)
        self._win.removeDockWidget(dock)

    def setActiveLayer(self, layer):
        self._active_layer = layer

    def actionAddFeature(self):
        return self._add_feature_action


def render_icon_png() -> str:
    svg_path = os.path.join(PLUGIN_DIR, "icon.svg")
    png_path = os.path.join(PLUGIN_DIR, "icon.png")
    img = QImage(QSize(64, 64), QImage.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing, True)
    try:
        from qgis.PyQt.QtSvg import QSvgRenderer

        renderer = QSvgRenderer(svg_path)
        assert renderer.isValid(), f"SVG inválido: {svg_path}"
        renderer.render(painter)
    except Exception:
        painter.fillRect(4, 4, 56, 56, QColor("#1e3a8a"))
    painter.end()
    assert img.save(png_path, "PNG")
    assert os.path.isfile(png_path) and os.path.getsize(png_path) > 100
    print(f"[OK] icon.png GeoAI 64-D generado ({os.path.getsize(png_path)} bytes)")
    return png_path


def run_tests() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    qgs = QgsApplication([], False)
    qgs.initQgis()
    try:
        render_icon_png()

        # 0. Verificar metadata.txt y limpieza de LST
        assert not os.path.exists(
            os.path.join(PLUGIN_DIR, "core", "lst_processor.py")
        ), "lst_processor.py debe estar eliminado"
        cfg = configparser.ConfigParser()
        cfg.read(os.path.join(PLUGIN_DIR, "metadata.txt"), encoding="utf-8")
        assert cfg.get("general", "name") == "RS World (Remote Sensing World)"
        assert cfg.get("general", "author") == "Pedro Inca - Geo-DASST"
        assert "/" not in cfg.get("general", "author")
        assert cfg.get("general", "version") == "2.3.4"
        assert cfg.get("general", "supportsQt6") == "True"
        assert cfg.get("general", "changelog").strip(), "metadata.txt debe incluir changelog="
        assert "Google Earth Engine" in cfg.get("general", "about")
        assert cfg.get("general", "homepage") == "https://github.com/isaccnew-rio/RS-World"
        assert os.path.isfile(os.path.join(PLUGIN_DIR, "LICENSE"))
        assert os.path.isfile(os.path.join(PLUGIN_DIR, "README.md"))
        print("[OK] metadata.txt (v2.3.4, supportsQt6, changelog, externo) y archivos plugins.qgis.org verificados")

        # 0b. Auditoría estática Bandit B110/B112 y Qt6 enums sobre rs_world/
        import ast as _ast
        import glob as _glob
        import re as _re

        py_files = sorted(_glob.glob(os.path.join(PLUGIN_DIR, "**", "*.py"), recursive=True))
        b110_hits = []
        b112_hits = []
        qt5_hits = []
        qt5_pat = _re.compile(
            r"\b("
            r"Qt\.(LeftDockWidgetArea|RightDockWidgetArea|ScrollBarAsNeeded|Horizontal|CrossCursor|LeftButton|DashLine)\b|"
            r"QTabWidget\.North\b|"
            r"QgsMapLayerProxyModel\.(PolygonLayer|PointLayer|RasterLayer)\b|"
            r"QgsFieldProxyModel\.Numeric\b|"
            r"Qgis\.(Info|Success|Warning|Critical)\b|"
            r"QgsWkbTypes\.(PolygonGeometry|PointGeometry|GeometryCollection)\b|"
            r"QgsEditFormConfig\.(SuppressOn|SuppressOff)\b|"
            r"QgsColorRampShader\.(Exact|Interpolated)\b|"
            r"QLineEdit\.Normal\b|"
            r"QMessageBox\.(Yes|No)\b"
            r")"
        )
        for pf in py_files:
            src = open(pf, encoding="utf-8").read()
            tree = _ast.parse(src, filename=pf)
            for node in _ast.walk(tree):
                if isinstance(node, _ast.ExceptHandler) and len(node.body) == 1:
                    if isinstance(node.body[0], _ast.Pass):
                        b110_hits.append((pf, node.lineno))
                    elif isinstance(node.body[0], _ast.Continue):
                        b112_hits.append((pf, node.lineno))
            for lno, line in enumerate(src.splitlines(), 1):
                m = qt5_pat.search(line)
                if m:
                    qt5_hits.append((pf, lno, m.group(0)))
        assert not b110_hits, f"Bandit B110 detectado: {b110_hits}"
        assert not b112_hits, f"Bandit B112 detectado: {b112_hits}"
        assert not qt5_hits, f"Enums Qt5 sin ámbito Qt6: {qt5_hits}"
        print(f"[OK] Auditoría estática plugins.qgis.org OK ({len(py_files)} archivos: 0 B110, 0 B112, 0 Qt5 enums)")

        # 1. Importar 'rs_world' e instanciar dock con 7 pestañas
        rs_mod = importlib.import_module("rs_world")
        gee_mod = importlib.import_module("rs_world.core.gee_manager")
        aoi_mod = importlib.import_module("rs_world.core.aoi_manager")
        core_mod = importlib.import_module("rs_world.core.embedding_core")
        ml_mod = importlib.import_module("rs_world.core.embedding_ml")
        chg_mod = importlib.import_module("rs_world.core.embedding_change")
        reg_mod = importlib.import_module("rs_world.core.embedding_regression")
        rep_mod = importlib.import_module("rs_world.core.report_exporter")
        exp_mod = importlib.import_module("rs_world.core.raster_exporter")

        assert gee_mod.bootstrap_ee_path()
        gee_mgr = gee_mod.GEEManager()
        ee = gee_mgr.ensure_ee_imported()

        iface = _MockIface()
        plugin = rs_mod.classFactory(iface)
        plugin.initGui()
        assert len(iface.toolbar_actions) == 1
        assert len(iface.raster_menu_actions) == 1
        plugin.toggle_dock(True)
        dock = plugin.dock
        assert dock is not None
        assert dock.tabs.count() == 7
        assert dock.cmb_band_r.count() == 64
        assert dock.lbl_header_author.text() == "Geo-DASST  •  v2.3.4"
        assert "Pedro Inca" not in dock.lbl_header_author.text()
        assert dock.chk_exp_crop_valid.isChecked() is True
        print("[OK] RS World v2.3.4 cargado con 7 pestañas y encabezado Geo-DASST limpio")

        # 1a. Verificar mitigación ERR-007 y ERR-008 en RasterExporter
        assert exp_mod.MAX_TILE_PIXELS == 640_000
        assert exp_mod.DEFAULT_MAX_WORKERS == 2
        assert exp_mod._is_recoverable_tile_error(
            503, "GEE HTTP 503: Earth Engine memory capacity exceeded."
        ) is True
        assert exp_mod._is_recoverable_tile_error(
            403, "GEE HTTP 403: Permission denied."
        ) is False
        assert exp_mod.is_binary_mask_vis(
            {"min": 0, "max": 1, "palette": ["#ef4444", "#ef4444"]}
        ) is True
        assert exp_mod.is_binary_mask_vis(
            {"min": 0, "max": 2, "palette": ["#ff0000", "#00ff00", "#0000ff"]}
        ) is False
        assert exp_mod.is_binary_mask_vis(
            {"min": 0.3, "max": 1.0, "palette": ["#000000", "#ffffff"]}
        ) is False
        print("[OK] RasterExporter ERR-007/ERR-008 (640k px, 2 hilos, HTTP 503, binario) verificado")

        # 1a-bis. Verificar BuildVRT con huecos rellena con NoData=-9999 y NO 0.0 (ERR-008)
        from osgeo import gdal as _gdal
        with tempfile.TemporaryDirectory() as tmp_vrt:
            p1 = os.path.join(tmp_vrt, "t1.tif")
            p2 = os.path.join(tmp_vrt, "t2.tif")
            vp = os.path.join(tmp_vrt, "m.vrt")
            op = os.path.join(tmp_vrt, "out.tif")
            drv = _gdal.GetDriverByName("GTiff")
            ds1 = drv.Create(p1, 10, 10, 1, _gdal.GDT_Float32)
            ds1.SetGeoTransform((0, 1, 0, 10, 0, -1))
            a1 = np.full((10, 10), -9999.0, dtype=np.float32)
            a1[2:5, 2:5] = 1.0
            ds1.GetRasterBand(1).WriteArray(a1)
            ds1.GetRasterBand(1).SetNoDataValue(-9999.0)
            ds1 = None
            ds2 = drv.Create(p2, 10, 10, 1, _gdal.GDT_Float32)
            ds2.SetGeoTransform((20, 1, 0, 10, 0, -1))
            a2 = np.full((10, 10), -9999.0, dtype=np.float32)
            ds2.GetRasterBand(1).WriteArray(a2)
            ds2.GetRasterBand(1).SetNoDataValue(-9999.0)
            ds2 = None
            vrt_ds = _gdal.BuildVRT(
                vp,
                [p1, p2],
                options=_gdal.BuildVRTOptions(srcNodata=-9999.0, VRTNodata=-9999.0),
            )
            out_ds = _gdal.Translate(
                op, vrt_ds, options=_gdal.TranslateOptions(format="GTiff", noData=-9999.0)
            )
            arr_vrt = out_ds.GetRasterBand(1).ReadAsArray()
            assert 0.0 not in np.unique(arr_vrt), f"VRT filtró 0.0: {np.unique(arr_vrt)}"
            assert -9999.0 in np.unique(arr_vrt) and 1.0 in np.unique(arr_vrt)
            out_ds = vrt_ds = None
        print("[OK] BuildVRT con VRTNodata=-9999.0 sin valores 0.0 fantasma (ERR-008)")

        # 1b. Probar GEEWorkerThread en segundo plano
        worker_mod = importlib.import_module("rs_world.core.worker")
        from qgis.PyQt.QtCore import QEventLoop, QTimer

        loop = QEventLoop()
        got = {}
        wt = worker_mod.GEEWorkerThread(lambda log: (log("hola"), {"val": 42})[1])
        wt.log_message.connect(lambda m: got.setdefault("log", []).append(m))
        wt.succeeded.connect(lambda res: (got.update(res), loop.quit()))
        wt.failed.connect(lambda err: (got.update({"err": err}), loop.quit()))
        QTimer.singleShot(5000, loop.quit)
        wt.start()
        loop.exec_()
        wt.wait(2000)
        assert got.get("val") == 42 and "hola" in got.get("log", []), f"Worker fallo: {got}"
        print("[OK] GEEWorkerThread asíncrono verificado")

        # 2. AOIManager
        aoi_geo = aoi_mod.AOIManager.from_coordinates(
            -78.70, -1.73, -78.55, -1.60, QgsCoordinateReferenceSystem("EPSG:4326")
        )
        aoi_utm = aoi_mod.AOIManager.from_coordinates(
            755000, 9810000, 775000, 9825000, QgsCoordinateReferenceSystem("EPSG:32717")
        )
        assert aoi_geo.approx_area_km2() > 100
        assert -79.0 < aoi_utm.rect_4326.xMinimum() < -78.4
        print("[OK] AOIManager (4326 y UTM 17S) OK")

        # 3. Capas de entrenamiento y estaciones (edit buffer sin commit)
        sim_layer = core_mod.create_single_class_sample_layer(
            "Lagos", "#0284c7", "Polygon", iface=iface, add_to_project=False
        )
        assert sim_layer.isEditable()
        f = QgsFeature(sim_layer.fields())
        f.setAttribute("clase", "Lagos")
        f.setGeometry(
            QgsGeometry.fromPolygonXY(
                [[
                    QgsPointXY(-78.65, -1.68),
                    QgsPointXY(-78.64, -1.68),
                    QgsPointXY(-78.64, -1.67),
                    QgsPointXY(-78.65, -1.67),
                    QgsPointXY(-78.65, -1.68),
                ]]
            )
        )
        assert sim_layer.addFeature(f)
        gjs, kind = core_mod.extract_geometries_4326(sim_layer)
        assert len(gjs) == 1 and kind == "polygon"

        clf_layer = core_mod.create_multiclass_template_layer(
            "Point", iface=iface, add_to_project=False
        )
        for i, (x, y, lbl) in enumerate(
            [(-78.65, -1.67, "Agua"), (-78.64, -1.66, "Urbano"), (-78.63, -1.65, "Bosque")]
        ):
            cf = QgsFeature(clf_layer.fields())
            cf.setAttribute("id", i)
            cf.setAttribute("clase", lbl)
            cf.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
            assert clf_layer.addFeature(cf)
        items, id_map = ml_mod._extract_labeled_features_4326(clf_layer, "clase")
        assert len(items) == 3 and len(id_map) == 3

        st_layer = core_mod.create_station_template_layer(
            "NO2", iface=iface, add_to_project=False
        )
        for i in range(6):
            sf = QgsFeature(st_layer.fields())
            sf.setAttribute("estacion", f"Est_{i}")
            sf.setAttribute("NO2", 12.0 + i * 3.5)
            sf.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(-78.52 + i * 0.01, -0.22 + i * 0.01)))
            assert st_layer.addFeature(sf)
        recs = reg_mod.StationRegressionProcessor.extract_station_records(st_layer, "NO2")
        assert len(recs) == 6
        print("[OK] Plantillas de similitud, multiclase y estaciones (edit buffer) OK")

        # 4. Validación cruzada scikit-learn (Alvarez et al., 2025) + exportación CSV
        rng = np.random.default_rng(42)
        X = rng.normal(0.0, 0.12, size=(10, 64))
        norms = np.linalg.norm(X, axis=1, keepdims=True)
        X = X / norms
        y = 20.0 + 45.0 * X[:, 5] - 30.0 * X[:, 18] + rng.normal(0, 0.2, size=10)

        rep_ridge, r_coef, r_int = reg_mod.evaluate_cv_sklearn(X, y, model_type="ridge")
        rep_svr, _, _ = reg_mod.evaluate_cv_sklearn(X, y, model_type="svr")
        assert rep_ridge.n_stations == 10 and r_coef is not None and len(r_coef) == 64
        assert len(rep_ridge.top_bands) == 5
        assert rep_svr.r2_cv is not None and math.isfinite(rep_svr.rmse_cv)

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_out = os.path.join(tmpdir, "stations_test.csv")
            rows = []
            for i in range(10):
                rows.append({
                    "idx": i + 1, "name": f"Q{i+1}", "lon": -78.5 + i * 0.01,
                    "lat": -0.2 + i * 0.01, "value": float(y[i]), "bands": X[i].tolist()
                })
            reg_mod.write_stations_csv(csv_out, "NO2", rows, rep_ridge.y_pred_cv)
            assert os.path.isfile(csv_out) and os.path.getsize(csv_out) > 200
        print(
            f"[OK] Regresión LOOCV OK (Ridge R²_cv={rep_ridge.r2_cv:.3f}, "
            f"RMSE={rep_ridge.rmse_cv:.3f}; SVR R²_cv={rep_svr.r2_cv:.3f})"
        )

        # 4b. Probar métricas de matriz de confusión (OA, Kappa, PA, UA, F1) y exportación HTML
        sample_mat = [[18, 2, 0], [1, 17, 2], [0, 1, 19]]
        acc = ml_mod.compute_accuracy_metrics_from_matrix(
            sample_mat, {0: "Urbano", 1: "Agua", 2: "Bosque"}
        )
        assert abs(acc["oa_pct"] - 90.0) < 0.01, acc
        assert 0.80 < acc["kappa"] < 0.90, acc
        assert len(acc["per_class"]) == 3
        with tempfile.TemporaryDirectory() as tmpdir_html:
            hp = os.path.join(tmpdir_html, "report.html")
            rep_mod.export_session_html_report(hp, ["[OK] OA=90.0% | Kappa=0.850"], "pedroinca19", "Riobamba", "2.2.0")
            assert os.path.isfile(hp) and "OA=90.0%" in open(hp, encoding="utf-8").read()
        print(f"[OK] Precisión OA={acc['oa_pct']:.1f}%, Kappa={acc['kappa']:.3f} y reporte HTML5 verificados")

        # 5. Serialización real en GEE para todos los módulos
        ok_gee, msg_gee = gee_mgr.try_silent_init()
        if ok_gee:
            assert gee_mgr.is_initialized() is True, "is_initialized() debe ser True tras try_silent_init()"
            # Probar vector AOI con coordenadas 3D/4D MultiPolygonZM (caso real de shapefiles)
            zm_layer = QgsVectorLayer("MultiPolygonZM?crs=EPSG:4326", "area_zm", "memory")
            zm_feat = QgsFeature()
            zm_feat.setGeometry(
                QgsGeometry.fromWkt(
                    "MultiPolygonZM (((-78.70 -1.73 2750 1, -78.55 -1.73 2750 1, "
                    "-78.55 -1.60 2750 1, -78.70 -1.60 2750 1, -78.70 -1.73 2750 1)))"
                )
            )
            zm_layer.dataProvider().addFeatures([zm_feat])
            zm_layer.updateExtents()
            aoi_zm = aoi_mod.AOIManager.from_vector_layer(zm_layer)

            emb_core = core_mod.EmbeddingCoreProcessor(gee_mgr)
            rgb_layer = emb_core.load_rgb_preview(aoi_zm, year=2024)
            assert rgb_layer is not None and rgb_layer.isValid(), "load_rgb_preview() con MultiPolygonZM falló"
            print(f"[OK] load_rgb_preview() live con MultiPolygonZM OK ({rgb_layer.name()})")

            # Probar PCA 64-D híbrido live
            pca_payload = emb_core.compute_pca_payload(aoi_zm, year=2024, n_samples=1000)
            assert pca_payload["total_var_pct"] > 30.0
            print(
                f"[OK] PCA 64-D live OK: PC1-PC3={pca_payload['var_pct']} "
                f"(Total={pca_payload['total_var_pct']:.1f}%)"
            )

            # Probar detección de cambios live 2023->2024 sobre polígono diagonal (verificar CERO borde falso)
            diag_layer = QgsVectorLayer("Polygon?crs=EPSG:4326", "diag_aoi", "memory")
            diag_feat = QgsFeature()
            diag_feat.setGeometry(
                QgsGeometry.fromPolygonXY(
                    [[
                        QgsPointXY(-78.68, -1.70),
                        QgsPointXY(-78.58, -1.72),
                        QgsPointXY(-78.56, -1.62),
                        QgsPointXY(-78.66, -1.60),
                        QgsPointXY(-78.68, -1.70),
                    ]]
                )
            )
            diag_layer.dataProvider().addFeatures([diag_feat])
            diag_layer.updateExtents()
            aoi_diag = aoi_mod.AOIManager.from_vector_layer(diag_layer)

            chg_proc = chg_mod.EmbeddingChangeProcessor(gee_mgr)
            chg_payload = chg_proc.compute_change_payload(
                aoi=aoi_diag,
                year1=2023,
                year2=2024,
                metric="cosine_distance",
                threshold=0.08,
                auto_threshold_p95=True,
                show_magnitude_layer=True,
            )
            st = chg_payload["stats"]
            assert st["p50"] is not None and st["p95"] is not None
            assert 0.5 < chg_payload["changed_pct"] < 15.0, f"Porcentaje inesperado: {chg_payload['changed_pct']}"
            print(
                f"[OK] Cambios 2023→2024 live sin borde falso: "
                f"p50={st['p50']:.3f}, p95={st['p95']:.3f}, p98={st['p98']:.3f}, "
                f"cambiado={chg_payload['changed_pct']:.2f}%"
            )

            # Probar exportación GeoTIFF real (ERR-005): Float32 y RGBA en EPSG:32717
            from osgeo import gdal
            from qgis.core import QgsProject, QgsRasterLayer

            chg_mask_layer = gee_mgr.materialize_ee_layer_spec(chg_payload["mask_spec"])
            linfo = exp_mod.extract_ee_layer_info(chg_mask_layer)
            exporter = exp_mod.RasterExporter(gee_mgr)
            with tempfile.TemporaryDirectory() as tmp_exp:
                raw_tif = os.path.join(tmp_exp, "test_raw_f32.tif")
                rgba_tif = os.path.join(tmp_exp, "test_rgba.tif")
                res_raw = exporter.export_to_geotiff_payload(
                    layer_info=linfo,
                    rect_4326=aoi_diag.rect_4326,
                    out_path=raw_tif,
                    scale=60.0,
                    crs_authid="EPSG:32717",
                    mode="raw",
                )
                res_rgba = exporter.export_to_geotiff_payload(
                    layer_info=linfo,
                    rect_4326=aoi_diag.rect_4326,
                    out_path=rgba_tif,
                    scale=60.0,
                    crs_authid="EPSG:32717",
                    mode="rgba",
                )
                d1 = gdal.Open(raw_tif)
                d2 = gdal.Open(rgba_tif)
                assert d1 is not None and d1.RasterCount == 1
                d1_type = gdal.GetDataTypeName(d1.GetRasterBand(1).DataType)
                d1_nodata = d1.GetRasterBand(1).GetNoDataValue()
                raw_arr = d1.GetRasterBand(1).ReadAsArray()
                assert d2 is not None and d2.RasterCount == 4
                d2_type = gdal.GetDataTypeName(d2.GetRasterBand(1).DataType)
                d1 = d2 = None

                assert d1_type == "Float32"
                assert d1_nodata == -9999.0
                raw_unique = np.unique(raw_arr)
                assert 0.0 not in raw_unique, f"Clase 0 fantasma en exportación binaria: {raw_unique}"
                assert res_raw.get("cropped_to_valid") is True
                assert d2_type == "Byte"

                local_lyr = QgsRasterLayer(raw_tif, "local_raw", "gdal")
                assert local_lyr.isValid()
                exp_mod.apply_vis_palette_to_local_raster(local_lyr, res_raw["vis_params"])
                ramp_items = (
                    local_lyr.renderer().shader().rasterShaderFunction().colorRampItemList()
                )
                assert len(ramp_items) == 1 and ramp_items[0].value == 1.0, (
                    f"La leyenda binaria debe contener solo clase 1 (sin Clase 0): "
                    f"{[(it.value, it.label) for it in ramp_items]}"
                )
                del local_lyr
                print(
                    f"[OK] Exportación GeoTIFF live OK (ERR-005/ERR-008 resueltos, sin Clase 0): "
                    f"Float32={res_raw['size_kb']:.1f} KB, RGBA={res_rgba['size_kb']:.1f} KB"
                )
            QgsProject.instance().removeMapLayer(chg_mask_layer.id())

            # Probar caso real ERR-006: exportación 10 m de capa derivada wekaLVQ con poda AOI
            lvq_aoi_rect = QgsRectangle(-78.72, -1.74, -78.58, -1.60)
            lvq_poly = QgsGeometry.fromPolygonXY(
                [[
                    QgsPointXY(-78.72, -1.74),
                    QgsPointXY(-78.58, -1.74),
                    QgsPointXY(-78.58, -1.60),
                    QgsPointXY(-78.72, -1.74),
                ]]
            )
            lvq_layer = QgsVectorLayer("Polygon?crs=EPSG:4326", "lvq_aoi", "memory")
            lf = QgsFeature()
            lf.setGeometry(lvq_poly)
            lvq_layer.dataProvider().addFeatures([lf])
            lvq_layer.updateExtents()
            aoi_lvq = aoi_mod.AOIManager.from_vector_layer(lvq_layer)
            ml_proc = ml_mod.EmbeddingMLProcessor(gee_mgr)
            lvq_payload = ml_proc.compute_clustering_payload(
                aoi=aoi_lvq, year=2024, algorithm="lvq", n_clusters=3, n_samples=400
            )
            lvq_map_layer = gee_mgr.materialize_ee_layer_spec(lvq_payload["layer_spec"])
            lvq_info = exp_mod.extract_ee_layer_info(lvq_map_layer)
            with tempfile.TemporaryDirectory() as tmp_lvq:
                lvq_tif = os.path.join(tmp_lvq, "lvq_10m.tif")
                res_lvq = exporter.export_to_geotiff_payload(
                    layer_info=lvq_info,
                    rect_4326=lvq_aoi_rect,
                    out_path=lvq_tif,
                    scale=10.0,
                    crs_authid="EPSG:32717",
                    mode="raw",
                    aoi_wkt_4326=aoi_lvq.geometry_4326.asWkt(),
                )
                assert os.path.isfile(lvq_tif) and res_lvq["size_kb"] > 1.0
                print(
                    f"[OK] Exportación 10 m LVQ live OK (ERR-006 resuelto): "
                    f"{res_lvq['n_tiles']} tesela(s) ({res_lvq['pruned_tiles']} podadas), "
                    f"{res_lvq['size_kb']:.1f} KB"
                )
            QgsProject.instance().removeMapLayer(lvq_map_layer.id())

            aoi_ee = aoi_zm.to_ee_geometry(ee)
            emb24, _ = core_mod.build_annual_mosaic(ee, 2024, aoi_ee, check_size=False)
            emb19, _ = core_mod.build_annual_mosaic(ee, 2019, aoi_ee, check_size=False)
            uv = core_mod.normalize_vector(X[0].tolist())
            sim_c = core_mod.EmbeddingCoreProcessor.build_similarity_image(ee, emb24, [uv], "mean_cosine")
            sim_e = core_mod.EmbeddingCoreProcessor.build_similarity_image(ee, emb24, [uv], "euclidean_similarity")
            chg_c = chg_mod.EmbeddingChangeProcessor.build_change_image(ee, emb19, emb24, "cosine_distance")
            chg_e = chg_mod.EmbeddingChangeProcessor.build_change_image(ee, emb19, emb24, "euclidean_distance")
            reg_ridge = reg_mod.StationRegressionProcessor.build_gee_regression_image(
                ee, emb24, X, y, "ridge", r_coef, r_int, smooth_radius_m=30.0
            )
            reg_svr = reg_mod.StationRegressionProcessor.build_gee_regression_image(
                ee, emb24, X, y, "svr"
            )
            clf_rf = ml_mod.EmbeddingMLProcessor.build_classifier(ee, "rf", 50)
            clu_km = ml_mod.EmbeddingMLProcessor.build_clusterer(ee, "kmeans", 5)
            clu_xm = ml_mod.EmbeddingMLProcessor.build_clusterer(ee, "xmeans", 8)
            for obj in (emb24, sim_c, sim_e, chg_c, chg_e, reg_ridge, reg_svr, clf_rf, clu_km, clu_xm):
                assert ee.serializer.toJSON(obj)
            print(f"[OK] Todos los grafos GEE serializados con éxito ({msg_gee})")
        else:
            print(f"[INFO] Prueba live GEE omitida ({msg_gee})")

        plugin.unload()
        assert len(iface.toolbar_actions) == 0
        assert len(iface.raster_menu_actions) == 0
        print("[OK] plugin.unload() limpio")
        print("ALL TESTS PASSED")
    finally:
        qgs.exitQgis()


if __name__ == "__main__":
    run_tests()
