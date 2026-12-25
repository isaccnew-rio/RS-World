# -*- coding: utf-8 -*-
"""Panel acoplable (QDockWidget) de RS World (Remote Sensing World) — 100 % Satellite Embeddings.

v2.3.4:
- Ejecución asíncrona en segundo plano (QThread) para evitar que QGIS se congele.
- Encabezado limpio mostrando únicamente `Geo-DASST  •  v2.3.4`.
- Pestaña 5 (Cambios) con umbrales calibrados (0.08 coseno / 0.35 euclidiana) y auto-umbral P95.
"""

import os
from datetime import datetime
from typing import Callable, Optional

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFieldProxyModel,
    QgsMapLayerProxyModel,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
)
from qgis.gui import (
    QgsColorButton,
    QgsFieldComboBox,
    QgsMapLayerComboBox,
    QgsProjectionSelectionWidget,
)
from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtGui import QColor, QFont
from qgis.PyQt.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..core.aoi_manager import AOIManager, AOIResult, CanvasRectMapTool, qgs_geom_to_2d_geojson
from ..core.embedding_change import (
    CHANGE_METRICS,
    DEFAULT_THRESHOLDS,
    EmbeddingChangeProcessor,
)
from ..core.embedding_core import (
    CLASS_PRESETS,
    EMBEDDING_BANDS,
    RGB_PRESETS,
    EmbeddingCoreProcessor,
    create_multiclass_template_layer,
    create_single_class_sample_layer,
    create_station_template_layer,
    extract_geometries_4326,
)
from ..core.embedding_ml import (
    CLASSIFIER_LABELS,
    CLUSTERER_LABELS,
    EmbeddingMLProcessor,
    _extract_labeled_features_4326,
)
from ..core.embedding_regression import (
    REGRESSION_MODELS,
    StationRegressionProcessor,
)
from ..core.gee_manager import GEEManager
from ..core.raster_exporter import (
    RasterExporter,
    apply_vis_palette_to_local_raster,
    extract_ee_layer_info,
    is_exportable_ee_raster,
)
from ..core.report_exporter import export_session_html_report
from ..core.worker import GEEWorkerThread


class RSWorldDock(QDockWidget):
    """Suite GeoAI en español para GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL (AlphaEarth Foundations)."""

    def __init__(self, iface, parent=None) -> None:
        super().__init__("RS World (Remote Sensing World)", parent)
        self.iface = iface
        self.setObjectName("RSWorldDock")
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )

        self.gee = GEEManager()
        self.core_proc = EmbeddingCoreProcessor(self.gee)
        self.ml_proc = EmbeddingMLProcessor(self.gee)
        self.change_proc = EmbeddingChangeProcessor(self.gee)
        self.reg_proc = StationRegressionProcessor(self.gee)
        self.exporter = RasterExporter(self.gee)

        self._rect_tool: Optional[CanvasRectMapTool] = None
        self._prev_map_tool = None
        self._worker: Optional[GEEWorkerThread] = None

        self._build_ui()
        self._wire_signals()
        self._init_defaults()

    # ------------------------------------------------------------------
    # Construcción de la UI
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        container = QWidget()
        root = QVBoxLayout(container)
        root.setSpacing(7)
        root.setContentsMargins(8, 8, 8, 8)

        root.addWidget(self._build_header())
        root.addWidget(self._build_connection_group())
        root.addWidget(self._build_aoi_group())

        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.TabPosition.North)
        self.tabs.addTab(self._build_rgb_tab(), "1. RGB")
        self.tabs.addTab(self._build_similarity_tab(), "2. Similitud")
        self.tabs.addTab(self._build_supervised_tab(), "3. Clasificar")
        self.tabs.addTab(self._build_clustering_tab(), "4. Clustering")
        self.tabs.addTab(self._build_change_tab(), "5. Cambios")
        self.tabs.addTab(self._build_regression_tab(), "6. Estaciones ML")
        self.tabs.addTab(self._build_export_tab(), "7. Exportar")
        root.addWidget(self.tabs)

        prog_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(9)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.btn_cancel_job = QPushButton("Cancelar")
        self.btn_cancel_job.setMaximumWidth(78)
        self.btn_cancel_job.setVisible(False)
        self.btn_cancel_job.setStyleSheet(
            "QPushButton { background-color: #64748b; color: white; padding: 2px 6px; border-radius: 3px; font-size: 8pt; }"
            "QPushButton:hover { background-color: #475569; }"
        )
        prog_row.addWidget(self.progress, 1)
        prog_row.addWidget(self.btn_cancel_job)
        root.addLayout(prog_row)

        root.addWidget(self._build_log_group())
        root.addStretch(1)

        scroll.setWidget(container)
        self.setWidget(scroll)

    def _build_header(self) -> QWidget:
        frame = QWidget()
        frame.setStyleSheet(
            "background-color: #0f172a; border-radius: 6px; padding: 4px;"
        )
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(2)

        title = QLabel("RS World (Remote Sensing World)")
        f = QFont()
        f.setPointSize(11)
        f.setBold(True)
        title.setFont(f)
        title.setStyleSheet("color: #f8fafc;")

        sub = QLabel(
            "AlphaEarth Foundations • GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL (10 m, 64-D)"
        )
        sub.setStyleSheet("color: #38bdf8; font-size: 8.5pt;")
        sub.setWordWrap(True)

        self.lbl_header_author = QLabel("Geo-DASST  •  v2.3.4")
        self.lbl_header_author.setStyleSheet("color: #94a3b8; font-size: 7.9pt;")

        layout.addWidget(title)
        layout.addWidget(sub)
        layout.addWidget(self.lbl_header_author)
        return frame

    def _build_connection_group(self) -> QGroupBox:
        box = QGroupBox("Conexión a Google Earth Engine")
        layout = QVBoxLayout(box)
        layout.setSpacing(5)

        self.lbl_gee_status = QLabel("● Sin conectar")
        self.lbl_gee_status.setStyleSheet("color: #b45309; font-weight: bold;")
        self.lbl_gee_status.setWordWrap(True)
        layout.addWidget(self.lbl_gee_status)

        proj_row = QHBoxLayout()
        proj_row.addWidget(QLabel("Project ID:"))
        self.edit_project_id = QLineEdit()
        self.edit_project_id.setPlaceholderText("ej. ee-miusuario o mi-proyecto-gee")
        proj_row.addWidget(self.edit_project_id, 1)
        layout.addLayout(proj_row)

        btn_row = QHBoxLayout()
        self.btn_connect = QPushButton("Conectar GEE")
        self.btn_connect.setStyleSheet(
            "QPushButton { background-color: #1d4ed8; color: white; font-weight: bold; padding: 5px 10px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #1e40af; }"
        )
        self.btn_reauth = QPushButton("Iniciar sesión / Cambiar cuenta")
        btn_row.addWidget(self.btn_connect)
        btn_row.addWidget(self.btn_reauth)
        layout.addLayout(btn_row)
        return box

    def _build_aoi_group(self) -> QGroupBox:
        box = QGroupBox("Área de Estudio (AOI)")
        layout = QVBoxLayout(box)
        layout.setSpacing(5)

        radio_row = QHBoxLayout()
        self.rb_aoi_canvas = QRadioButton("Vista actual")
        self.rb_aoi_coords = QRadioButton("Coordenadas")
        self.rb_aoi_vector = QRadioButton("Vector")
        self.rb_aoi_canvas.setChecked(True)

        self.aoi_mode_group = QButtonGroup(self)
        self.aoi_mode_group.addButton(self.rb_aoi_canvas, 0)
        self.aoi_mode_group.addButton(self.rb_aoi_coords, 1)
        self.aoi_mode_group.addButton(self.rb_aoi_vector, 2)

        radio_row.addWidget(self.rb_aoi_canvas)
        radio_row.addWidget(self.rb_aoi_coords)
        radio_row.addWidget(self.rb_aoi_vector)
        layout.addLayout(radio_row)

        self.aoi_stack = QStackedWidget()

        p_canvas = QWidget()
        lc = QVBoxLayout(p_canvas)
        lc.setContentsMargins(0, 2, 0, 2)
        lbl_c = QLabel("Usa la extensión visible del mapa (convertida a EPSG:4326).")
        lbl_c.setWordWrap(True)
        lbl_c.setStyleSheet("color: #475569; font-size: 8.2pt;")
        lc.addWidget(lbl_c)
        self.aoi_stack.addWidget(p_canvas)

        p_coords = QWidget()
        lco = QVBoxLayout(p_coords)
        lco.setContentsMargins(0, 2, 0, 2)
        lco.setSpacing(4)
        crs_row = QHBoxLayout()
        crs_row.addWidget(QLabel("CRS:"))
        self.aoi_crs_widget = QgsProjectionSelectionWidget()
        self.aoi_crs_widget.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        crs_row.addWidget(self.aoi_crs_widget, 1)
        lco.addLayout(crs_row)

        grid = QGridLayout()
        self.spin_xmin = self._make_coord_spin(-78.70)
        self.spin_xmax = self._make_coord_spin(-78.55)
        self.spin_ymin = self._make_coord_spin(-1.73)
        self.spin_ymax = self._make_coord_spin(-1.60)
        grid.addWidget(QLabel("X min:"), 0, 0)
        grid.addWidget(self.spin_xmin, 0, 1)
        grid.addWidget(QLabel("X max:"), 0, 2)
        grid.addWidget(self.spin_xmax, 0, 3)
        grid.addWidget(QLabel("Y min:"), 1, 0)
        grid.addWidget(self.spin_ymin, 1, 1)
        grid.addWidget(QLabel("Y max:"), 1, 2)
        grid.addWidget(self.spin_ymax, 1, 3)
        lco.addLayout(grid)

        coord_btns = QHBoxLayout()
        self.btn_draw_rect = QPushButton("Dibujar rectángulo en mapa")
        self.btn_use_canvas_coords = QPushButton("Copiar vista actual")
        coord_btns.addWidget(self.btn_draw_rect)
        coord_btns.addWidget(self.btn_use_canvas_coords)
        lco.addLayout(coord_btns)
        self.aoi_stack.addWidget(p_coords)

        p_vec = QWidget()
        lv = QVBoxLayout(p_vec)
        lv.setContentsMargins(0, 2, 0, 2)
        lv.setSpacing(4)
        self.cmb_aoi_layer = QgsMapLayerComboBox()
        self.cmb_aoi_layer.setFilters(QgsMapLayerProxyModel.Filter.PolygonLayer)
        self.cmb_aoi_layer.setAllowEmptyLayer(True)
        lv.addWidget(self.cmb_aoi_layer)
        self.chk_aoi_selected = QCheckBox("Usar solo entidades seleccionadas")
        lv.addWidget(self.chk_aoi_selected)
        file_row = QHBoxLayout()
        self.edit_aoi_file = QLineEdit()
        self.edit_aoi_file.setPlaceholderText("O seleccione .shp / .gpkg / .geojson...")
        self.btn_browse_aoi = QPushButton("...")
        self.btn_browse_aoi.setMaximumWidth(32)
        file_row.addWidget(self.edit_aoi_file, 1)
        file_row.addWidget(self.btn_browse_aoi)
        lv.addLayout(file_row)
        self.aoi_stack.addWidget(p_vec)

        layout.addWidget(self.aoi_stack)

        preview_row = QHBoxLayout()
        self.btn_preview_aoi = QPushButton("Previsualizar AOI")
        self.lbl_aoi_info = QLabel("")
        self.lbl_aoi_info.setStyleSheet("color: #0369a1; font-size: 8.5pt;")
        preview_row.addWidget(self.btn_preview_aoi)
        preview_row.addWidget(self.lbl_aoi_info, 1)
        layout.addLayout(preview_row)
        return box

    # ---------------- TAB 1: Explorador Semántico RGB ----------------
    def _build_rgb_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(6)

        info = QLabel(
            "Visualiza combinaciones de las 64 dimensiones latentes (A00–A63) a 10 m "
            "para inspeccionar el paisaje y digitalizar muestras de entrenamiento encima."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #334155; font-size: 8.2pt;")
        form.addRow(info)

        self.spin_rgb_year = self._make_year_spin(2024)
        form.addRow("Año:", self.spin_rgb_year)

        self.cmb_rgb_preset = QComboBox()
        self.cmb_rgb_preset.addItems(list(RGB_PRESETS.keys()))
        form.addRow("Combinación rápida:", self.cmb_rgb_preset)

        brow = QHBoxLayout()
        self.cmb_band_r = QComboBox()
        self.cmb_band_g = QComboBox()
        self.cmb_band_b = QComboBox()
        for cmb in (self.cmb_band_r, self.cmb_band_g, self.cmb_band_b):
            cmb.addItems(EMBEDDING_BANDS)
        brow.addWidget(QLabel("R:"))
        brow.addWidget(self.cmb_band_r)
        brow.addWidget(QLabel("G:"))
        brow.addWidget(self.cmb_band_g)
        brow.addWidget(QLabel("B:"))
        brow.addWidget(self.cmb_band_b)
        form.addRow("Bandas:", brow)

        mm_row = QHBoxLayout()
        self.spin_rgb_min = QDoubleSpinBox()
        self.spin_rgb_min.setRange(-1.0, 1.0)
        self.spin_rgb_min.setSingleStep(0.05)
        self.spin_rgb_min.setValue(-0.30)
        self.spin_rgb_max = QDoubleSpinBox()
        self.spin_rgb_max.setRange(-1.0, 1.0)
        self.spin_rgb_max.setSingleStep(0.05)
        self.spin_rgb_max.setValue(0.30)
        mm_row.addWidget(QLabel("Min:"))
        mm_row.addWidget(self.spin_rgb_min)
        mm_row.addWidget(QLabel("Max:"))
        mm_row.addWidget(self.spin_rgb_max)
        form.addRow("Estiramiento:", mm_row)

        self.btn_load_rgb = QPushButton("Cargar vista previa RGB")
        self.btn_load_rgb.setStyleSheet(
            "QPushButton { background-color: #0284c7; color: white; font-weight: bold; padding: 6px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #0369a1; }"
        )
        form.addRow(self.btn_load_rgb)

        self.btn_load_pca = QPushButton("Cargar composición PCA automática (PC1–PC3)")
        self.btn_load_pca.setToolTip(
            "Calcula PCA (SVD sobre 64 bandas) y proyecta los 3 componentes principales "
            "para maximizar el contraste visual e inspeccionar coberturas sin elegir bandas."
        )
        self.btn_load_pca.setStyleSheet(
            "QPushButton { background-color: #1e3a8a; color: white; font-weight: bold; padding: 5px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #1d4ed8; }"
        )
        form.addRow(self.btn_load_pca)
        return w

    # ---------------- TAB 2: Similitud y Análogos ----------------
    def _build_similarity_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(5)

        self.spin_sim_year = self._make_year_spin(2024)
        form.addRow("Año:", self.spin_sim_year)

        self.cmb_class_preset = QComboBox()
        self.cmb_class_preset.addItems(list(CLASS_PRESETS.keys()))
        form.addRow("Cuerpo de interés:", self.cmb_class_preset)

        cls_row = QHBoxLayout()
        self.edit_class_name = QLineEdit("Zonas Urbanas")
        self.btn_class_color = QgsColorButton()
        self.btn_class_color.setColor(QColor(CLASS_PRESETS["Zonas Urbanas"]))
        self.btn_class_color.setMaximumWidth(54)
        cls_row.addWidget(self.edit_class_name, 1)
        cls_row.addWidget(self.btn_class_color)
        form.addRow("Nombre / Color:", cls_row)

        self.cmb_sim_geom = QComboBox()
        self.cmb_sim_geom.addItem("Polígonos", "Polygon")
        self.cmb_sim_geom.addItem("Puntos", "Point")
        form.addRow("Geometría muestra:", self.cmb_sim_geom)

        self.btn_create_sim_layer = QPushButton("Nueva capa y digitalizar muestras")
        form.addRow(self.btn_create_sim_layer)

        self.cmb_sim_layer = QgsMapLayerComboBox()
        self.cmb_sim_layer.setFilters(
            QgsMapLayerProxyModel.Filter.PolygonLayer
            | QgsMapLayerProxyModel.Filter.PointLayer
        )
        self.cmb_sim_layer.setAllowEmptyLayer(True)
        form.addRow("Capa de muestras:", self.cmb_sim_layer)

        self.chk_sim_selected = QCheckBox("Usar solo muestras seleccionadas")
        form.addRow(self.chk_sim_selected)

        self.cmb_sim_metric = QComboBox()
        self.cmb_sim_metric.addItem("Similitud Coseno (prototipo promedio)", "mean_cosine")
        self.cmb_sim_metric.addItem("Máx. Similitud Coseno por muestra (≤25)", "multi_prototype")
        self.cmb_sim_metric.addItem("Similitud Euclidiana normalizada", "euclidean_similarity")
        form.addRow("Métrica:", self.cmb_sim_metric)

        thr_row = QHBoxLayout()
        self.slider_sim_thr = QSlider(Qt.Orientation.Horizontal)
        self.slider_sim_thr.setRange(0, 100)
        self.slider_sim_thr.setValue(82)
        self.spin_sim_thr = QDoubleSpinBox()
        self.spin_sim_thr.setRange(0.0, 1.0)
        self.spin_sim_thr.setSingleStep(0.01)
        self.spin_sim_thr.setValue(0.82)
        thr_row.addWidget(self.slider_sim_thr, 1)
        thr_row.addWidget(self.spin_sim_thr)
        form.addRow("Umbral:", thr_row)

        self.chk_show_sim_map = QCheckBox("Cargar mapa continuo de similitud")
        self.chk_show_sim_map.setChecked(True)
        self.chk_sim_vectorize = QCheckBox("Vectorizar polígonos resultantes")
        form.addRow(self.chk_show_sim_map)
        form.addRow(self.chk_sim_vectorize)

        btns = QHBoxLayout()
        self.btn_run_sim = QPushButton("Segmentar")
        self.btn_run_sim.setStyleSheet(
            "QPushButton { background-color: #16a34a; color: white; font-weight: bold; padding: 6px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #15803d; }"
        )
        self.btn_rethreshold_sim = QPushButton("Actualizar umbral")
        btns.addWidget(self.btn_run_sim, 2)
        btns.addWidget(self.btn_rethreshold_sim, 1)
        form.addRow(btns)
        return w

    # ---------------- TAB 3: Clasificación Supervisada Low-Shot ----------------
    def _build_supervised_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(5)

        info = QLabel(
            "Clasificación multiclase con pocas muestras (Brown et al., 2025 — AlphaEarth). "
            "Use una capa con al menos 2 clases distintas."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #334155; font-size: 8.2pt;")
        form.addRow(info)

        self.spin_clf_year = self._make_year_spin(2024)
        form.addRow("Año:", self.spin_clf_year)

        self.cmb_clf_geom = QComboBox()
        self.cmb_clf_geom.addItem("Polígonos", "Polygon")
        self.cmb_clf_geom.addItem("Puntos", "Point")
        form.addRow("Nueva plantilla:", self.cmb_clf_geom)

        self.btn_create_clf_layer = QPushButton("Crear capa multiclase y digitalizar")
        form.addRow(self.btn_create_clf_layer)

        self.cmb_clf_layer = QgsMapLayerComboBox()
        self.cmb_clf_layer.setFilters(
            QgsMapLayerProxyModel.Filter.PolygonLayer
            | QgsMapLayerProxyModel.Filter.PointLayer
        )
        self.cmb_clf_layer.setAllowEmptyLayer(True)
        form.addRow("Capa entrenamiento:", self.cmb_clf_layer)

        self.cmb_clf_field = QgsFieldComboBox()
        form.addRow("Campo de clase:", self.cmb_clf_field)

        self.chk_clf_selected = QCheckBox("Usar solo entidades seleccionadas")
        form.addRow(self.chk_clf_selected)

        self.cmb_clf_algo = QComboBox()
        for k, lbl in CLASSIFIER_LABELS.items():
            self.cmb_clf_algo.addItem(lbl, k)
        form.addRow("Algoritmo:", self.cmb_clf_algo)

        self.spin_clf_param = QSpinBox()
        self.spin_clf_param.setRange(1, 500)
        self.spin_clf_param.setValue(100)
        self.lbl_clf_param = QLabel("N.º árboles:")
        form.addRow(self.lbl_clf_param, self.spin_clf_param)

        self.chk_clf_validate = QCheckBox("Validar precisión (70/30 — OA, Kappa, F1)")
        self.chk_clf_validate.setChecked(True)
        form.addRow(self.chk_clf_validate)

        self.btn_run_clf = QPushButton("Ejecutar clasificación multiclase")
        self.btn_run_clf.setStyleSheet(
            "QPushButton { background-color: #7c3aed; color: white; font-weight: bold; padding: 6px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #6d28d9; }"
        )
        form.addRow(self.btn_run_clf)
        return w

    # ---------------- TAB 4: Clustering No Supervisado ----------------
    def _build_clustering_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(6)

        info = QLabel(
            "Agrupa automáticamente tipologías urbanas, ecológicas o hidrológicas "
            "en el espacio 64-D sin necesidad de etiquetas previas."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #334155; font-size: 8.2pt;")
        form.addRow(info)

        self.spin_clu_year = self._make_year_spin(2024)
        form.addRow("Año:", self.spin_clu_year)

        self.cmb_clu_algo = QComboBox()
        for k, lbl in CLUSTERER_LABELS.items():
            self.cmb_clu_algo.addItem(lbl, k)
        form.addRow("Algoritmo:", self.cmb_clu_algo)

        self.spin_clu_k = QSpinBox()
        self.spin_clu_k.setRange(2, 20)
        self.spin_clu_k.setValue(6)
        self.lbl_clu_k = QLabel("N.º clústeres (K):")
        form.addRow(self.lbl_clu_k, self.spin_clu_k)

        self.spin_clu_samples = QSpinBox()
        self.spin_clu_samples.setRange(200, 10000)
        self.spin_clu_samples.setSingleStep(500)
        self.spin_clu_samples.setValue(2500)
        form.addRow("Píxeles muestra:", self.spin_clu_samples)

        self.btn_run_clu = QPushButton("Ejecutar clustering no supervisado")
        self.btn_run_clu.setStyleSheet(
            "QPushButton { background-color: #0d9488; color: white; font-weight: bold; padding: 6px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #0f766e; }"
        )
        form.addRow(self.btn_run_clu)
        return w

    # ---------------- TAB 5: Detección de Cambios (T1 vs T2) ----------------
    def _build_change_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(5)

        info = QLabel(
            "Mide la deriva vectorial entre dos años (Annual Vector Drift) sin artefactos "
            "de borde. Para 1 año consecutivo (ej. 2023→2024) use ~0.06–0.10 en Coseno "
            "o active Auto-umbral (Percentil 95)."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #334155; font-size: 8.2pt;")
        form.addRow(info)

        yrow = QHBoxLayout()
        self.spin_chg_y1 = self._make_year_spin(2019)
        self.spin_chg_y2 = self._make_year_spin(2024)
        yrow.addWidget(QLabel("T1:"))
        yrow.addWidget(self.spin_chg_y1)
        yrow.addWidget(QLabel("T2:"))
        yrow.addWidget(self.spin_chg_y2)
        form.addRow("Años a comparar:", yrow)

        self.cmb_chg_metric = QComboBox()
        for k, lbl in CHANGE_METRICS.items():
            self.cmb_chg_metric.addItem(lbl, k)
        form.addRow("Métrica de cambio:", self.cmb_chg_metric)

        cthr_row = QHBoxLayout()
        self.slider_chg_thr = QSlider(Qt.Orientation.Horizontal)
        self.slider_chg_thr.setRange(1, 200)
        self.slider_chg_thr.setValue(8)
        self.spin_chg_thr = QDoubleSpinBox()
        self.spin_chg_thr.setRange(0.01, 2.00)
        self.spin_chg_thr.setSingleStep(0.01)
        self.spin_chg_thr.setValue(0.08)
        cthr_row.addWidget(self.slider_chg_thr, 1)
        cthr_row.addWidget(self.spin_chg_thr)
        form.addRow("Umbral de cambio:", cthr_row)

        self.chk_chg_auto_p95 = QCheckBox("Usar auto-umbral (Percentil 95 del AOI)")
        self.chk_chg_auto_p95.setChecked(False)
        self.chk_chg_mag = QCheckBox("Mostrar mapa continuo de magnitud")
        self.chk_chg_mag.setChecked(True)
        self.chk_chg_vec = QCheckBox("Vectorizar polígonos de cambio")
        form.addRow(self.chk_chg_auto_p95)
        form.addRow(self.chk_chg_mag)
        form.addRow(self.chk_chg_vec)

        cbtns = QHBoxLayout()
        self.btn_run_chg = QPushButton("Detectar cambios")
        self.btn_run_chg.setStyleSheet(
            "QPushButton { background-color: #ea580c; color: white; font-weight: bold; padding: 6px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #c2410c; }"
        )
        self.btn_rethreshold_chg = QPushButton("Actualizar umbral")
        cbtns.addWidget(self.btn_run_chg, 2)
        cbtns.addWidget(self.btn_rethreshold_chg, 1)
        form.addRow(cbtns)
        return w

    # ---------------- TAB 6: Estaciones en Tierra / Calidad del Aire (ML) ----------------
    def _build_regression_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(5)

        info = QLabel(
            "Basado en Alvarez, Ulloa Vaca & Echeverria Llumipanta (Remote Sensing 2025, Quito). "
            "Empareja estaciones en tierra (NO₂, SO₂, PM₂.₅, etc.) con embeddings 64-D, valida "
            "con LOOCV/K-Fold y genera mapas continuos a 10 m."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #334155; font-size: 8.1pt;")
        form.addRow(info)

        self.spin_reg_year = self._make_year_spin(2024)
        form.addRow("Año:", self.spin_reg_year)

        self.btn_create_station_layer = QPushButton("Crear capa plantilla de estaciones")
        form.addRow(self.btn_create_station_layer)

        self.cmb_reg_layer = QgsMapLayerComboBox()
        self.cmb_reg_layer.setFilters(
            QgsMapLayerProxyModel.Filter.PointLayer
            | QgsMapLayerProxyModel.Filter.PolygonLayer
        )
        self.cmb_reg_layer.setAllowEmptyLayer(True)
        form.addRow("Capa estaciones:", self.cmb_reg_layer)

        self.cmb_reg_field = QgsFieldComboBox()
        self.cmb_reg_field.setFilters(QgsFieldProxyModel.Filter.Numeric)
        form.addRow("Variable (campo):", self.cmb_reg_field)

        self.chk_reg_selected = QCheckBox("Usar solo estaciones seleccionadas")
        form.addRow(self.chk_reg_selected)

        self.spin_reg_buffer = QSpinBox()
        self.spin_reg_buffer.setRange(0, 2000)
        self.spin_reg_buffer.setSingleStep(50)
        self.spin_reg_buffer.setValue(100)
        self.spin_reg_buffer.setSuffix(" m")
        form.addRow("Buffer estación:", self.spin_reg_buffer)

        self.cmb_reg_model = QComboBox()
        for k, lbl in REGRESSION_MODELS.items():
            self.cmb_reg_model.addItem(lbl, k)
        form.addRow("Modelo ML:", self.cmb_reg_model)

        self.spin_reg_smooth = QSpinBox()
        self.spin_reg_smooth.setRange(0, 300)
        self.spin_reg_smooth.setSingleStep(20)
        self.spin_reg_smooth.setValue(0)
        self.spin_reg_smooth.setSuffix(" m")
        form.addRow("Suavizado espacial:", self.spin_reg_smooth)

        csv_row = QHBoxLayout()
        self.edit_reg_csv = QLineEdit()
        self.edit_reg_csv.setPlaceholderText("Exportar CSV estaciones + 64 bandas (opcional)...")
        self.btn_browse_reg_csv = QPushButton("...")
        self.btn_browse_reg_csv.setMaximumWidth(32)
        csv_row.addWidget(self.edit_reg_csv, 1)
        csv_row.addWidget(self.btn_browse_reg_csv)
        form.addRow("Tabla CSV:", csv_row)

        self.btn_run_reg = QPushButton("Entrenar, validar y mapear (10 m)")
        self.btn_run_reg.setStyleSheet(
            "QPushButton { background-color: #dc2626; color: white; font-weight: bold; padding: 6px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #b91c1c; }"
        )
        form.addRow(self.btn_run_reg)
        return w

    # ---------------- TAB 7: Exportar Ráster (GeoTIFF / Google Drive) ----------------
    def _build_export_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setSpacing(6)

        info = QLabel(
            "Las capas en streaming de GEE no admiten 'Guardar como...' nativo de QGIS "
            "(error 'proveedor destino'). Exporte aquí cualquier capa RS World a GeoTIFF "
            "real comprimido (LZW) o a Google Drive para áreas extensas."
        )
        info.setWordWrap(True)
        info.setStyleSheet(
            "background-color: #eff6ff; color: #1e3a8a; padding: 6px; border-radius: 4px; font-size: 8.1pt;"
        )
        layout.addWidget(info)

        form = QFormLayout()
        form.setSpacing(5)

        self.cmb_exp_layer = QgsMapLayerComboBox()
        self.cmb_exp_layer.setFilters(QgsMapLayerProxyModel.Filter.RasterLayer)
        self.cmb_exp_layer.setAllowEmptyLayer(True)
        form.addRow("Capa RS World / GEE:", self.cmb_exp_layer)

        self.cmb_exp_mode = QComboBox()
        self.cmb_exp_mode.addItem(
            "Datos científicos (Float32, NoData=-9999)", "raw"
        )
        self.cmb_exp_mode.addItem(
            "Imagen visualizada RGBA (colores + transparencia)", "rgba"
        )
        form.addRow("Formato de píxel:", self.cmb_exp_mode)

        dest_row = QHBoxLayout()
        self.rb_exp_local = QRadioButton("GeoTIFF local (.tif)")
        self.rb_exp_drive = QRadioButton("Google Drive (áreas grandes)")
        self.rb_exp_local.setChecked(True)
        self.exp_dest_group = QButtonGroup(self)
        self.exp_dest_group.addButton(self.rb_exp_local, 0)
        self.exp_dest_group.addButton(self.rb_exp_drive, 1)
        dest_row.addWidget(self.rb_exp_local)
        dest_row.addWidget(self.rb_exp_drive)
        form.addRow("Destino:", dest_row)

        self.spin_exp_scale = QSpinBox()
        self.spin_exp_scale.setRange(10, 1000)
        self.spin_exp_scale.setSingleStep(10)
        self.spin_exp_scale.setValue(10)
        self.spin_exp_scale.setSuffix(" m")
        self.spin_exp_scale.setToolTip(
            "10 m = resolución nativa de AlphaEarth Foundations. Use 20–30 m para descargas rápidas en cantones extensos."
        )
        form.addRow("Resolución:", self.spin_exp_scale)

        self.exp_crs_widget = QgsProjectionSelectionWidget()
        proj_crs = QgsProject.instance().crs()
        if not proj_crs.isValid():
            proj_crs = QgsCoordinateReferenceSystem("EPSG:4326")
        self.exp_crs_widget.setCrs(proj_crs)
        form.addRow("CRS de salida:", self.exp_crs_widget)

        self.cmb_exp_extent = QComboBox()
        self.cmb_exp_extent.addItem("Usar AOI activo del panel", "aoi")
        self.cmb_exp_extent.addItem("Usar extensión propia de la capa", "layer")
        form.addRow("Recorte:", self.cmb_exp_extent)
        layout.addLayout(form)

        self.chk_exp_crop_valid = QCheckBox(
            "Exportar solo el área segmentada / válida (más rápido, sin Clase 0)"
        )
        self.chk_exp_crop_valid.setChecked(True)
        self.chk_exp_crop_valid.setToolTip(
            "En capas binarias (Segmentación / Cambios), ajusta automáticamente la extensión "
            "a los píxeles detectados, omite teselas vacías y guarda el fondo como NoData (sin Clase 0)."
        )
        layout.addWidget(self.chk_exp_crop_valid)

        self.exp_stack = QStackedWidget()

        # Página 0: GeoTIFF local
        p_loc = QWidget()
        floc = QFormLayout(p_loc)
        floc.setContentsMargins(0, 2, 0, 2)
        out_row = QHBoxLayout()
        self.edit_exp_out = QLineEdit()
        self.edit_exp_out.setPlaceholderText("Guardar archivo .tif en...")
        self.btn_browse_exp_out = QPushButton("...")
        self.btn_browse_exp_out.setMaximumWidth(32)
        out_row.addWidget(self.edit_exp_out, 1)
        out_row.addWidget(self.btn_browse_exp_out)
        floc.addRow("Archivo .tif:", out_row)
        self.chk_exp_load = QCheckBox("Cargar GeoTIFF exportado en QGIS")
        self.chk_exp_load.setChecked(True)
        floc.addRow(self.chk_exp_load)
        self.exp_stack.addWidget(p_loc)

        # Página 1: Google Drive
        p_drv = QWidget()
        fdrv = QFormLayout(p_drv)
        fdrv.setContentsMargins(0, 2, 0, 2)
        self.edit_exp_drive_folder = QLineEdit("RS_World_Exports")
        self.edit_exp_drive_prefix = QLineEdit()
        self.edit_exp_drive_prefix.setPlaceholderText("Nombre automático según la capa...")
        fdrv.addRow("Carpeta Drive:", self.edit_exp_drive_folder)
        fdrv.addRow("Prefijo archivo:", self.edit_exp_drive_prefix)
        self.exp_stack.addWidget(p_drv)

        layout.addWidget(self.exp_stack)

        self.btn_run_export = QPushButton("Exportar capa ráster")
        self.btn_run_export.setStyleSheet(
            "QPushButton { background-color: #0369a1; color: white; font-weight: bold; padding: 6px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #075985; }"
        )
        layout.addWidget(self.btn_run_export)
        layout.addStretch(1)
        return w

    def _build_log_group(self) -> QGroupBox:
        box = QGroupBox("Estado, Métricas y Resultados")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        tools_row = QHBoxLayout()
        tools_row.addStretch(1)
        self.btn_export_html = QPushButton("Exportar reporte HTML")
        self.btn_export_html.setStyleSheet("font-size: 8pt; padding: 2px 8px;")
        self.btn_clear_log = QPushButton("Limpiar")
        self.btn_clear_log.setStyleSheet("font-size: 8pt; padding: 2px 8px;")
        tools_row.addWidget(self.btn_export_html)
        tools_row.addWidget(self.btn_clear_log)
        layout.addLayout(tools_row)

        self.txt_log = QTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMinimumHeight(105)
        self.txt_log.setMaximumHeight(180)
        self.txt_log.setStyleSheet(
            "background-color: #f8fafc; font-family: Consolas, monospace; font-size: 8.3pt;"
        )
        layout.addWidget(self.txt_log)
        return box

    @staticmethod
    def _make_coord_spin(default_val: float) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setDecimals(5)
        sp.setRange(-20000000.0, 20000000.0)
        sp.setValue(default_val)
        return sp

    @staticmethod
    def _make_year_spin(default_year: int) -> QSpinBox:
        sp = QSpinBox()
        sp.setRange(2017, 2026)
        sp.setValue(default_year)
        return sp

    def _action_buttons(self):
        return (
            self.btn_load_rgb,
            self.btn_load_pca,
            self.btn_run_sim,
            self.btn_rethreshold_sim,
            self.btn_run_clf,
            self.btn_run_clu,
            self.btn_run_chg,
            self.btn_rethreshold_chg,
            self.btn_run_reg,
            self.btn_run_export,
            self.btn_connect,
            self.btn_reauth,
        )

    # ------------------------------------------------------------------
    # Señales e inicialización
    # ------------------------------------------------------------------
    def _wire_signals(self) -> None:
        self.btn_connect.clicked.connect(lambda: self._on_connect_gee(False))
        self.btn_reauth.clicked.connect(lambda: self._on_connect_gee(True))
        self.btn_cancel_job.clicked.connect(self._on_cancel_job)

        self.aoi_mode_group.buttonClicked[int].connect(self.aoi_stack.setCurrentIndex)
        self.btn_draw_rect.clicked.connect(self._on_start_draw_rect)
        self.btn_use_canvas_coords.clicked.connect(self._on_copy_canvas_to_coords)
        self.btn_browse_aoi.clicked.connect(self._on_browse_aoi_file)
        self.btn_preview_aoi.clicked.connect(self._on_preview_aoi)

        # Tab 1
        self.cmb_rgb_preset.currentTextChanged.connect(self._on_rgb_preset_changed)
        self.btn_load_rgb.clicked.connect(self._on_load_rgb)
        self.btn_load_pca.clicked.connect(self._on_load_pca)
        self.btn_export_html.clicked.connect(self._on_export_html)
        self.btn_clear_log.clicked.connect(self.txt_log.clear)

        # Tab 2
        self.cmb_class_preset.currentTextChanged.connect(self._on_class_preset_changed)
        self.slider_sim_thr.valueChanged.connect(
            lambda v: self._sync_spin(self.spin_sim_thr, v / 100.0)
        )
        self.spin_sim_thr.valueChanged.connect(
            lambda v: self._sync_slider(self.slider_sim_thr, int(round(v * 100)))
        )
        self.btn_create_sim_layer.clicked.connect(self._on_create_sim_layer)
        self.btn_run_sim.clicked.connect(lambda: self._on_run_sim(False))
        self.btn_rethreshold_sim.clicked.connect(lambda: self._on_run_sim(True))

        # Tab 3
        self.cmb_clf_layer.layerChanged.connect(self.cmb_clf_field.setLayer)
        self.cmb_clf_algo.currentIndexChanged.connect(self._on_clf_algo_changed)
        self.btn_create_clf_layer.clicked.connect(self._on_create_clf_layer)
        self.btn_run_clf.clicked.connect(self._on_run_clf)

        # Tab 4
        self.cmb_clu_algo.currentIndexChanged.connect(self._on_clu_algo_changed)
        self.btn_run_clu.clicked.connect(self._on_run_clu)

        # Tab 5
        self.cmb_chg_metric.currentIndexChanged.connect(self._on_chg_metric_changed)
        self.chk_chg_auto_p95.toggled.connect(self._on_chg_auto_toggled)
        self.slider_chg_thr.valueChanged.connect(
            lambda v: self._sync_spin(self.spin_chg_thr, v / 100.0)
        )
        self.spin_chg_thr.valueChanged.connect(
            lambda v: self._sync_slider(self.slider_chg_thr, int(round(v * 100)))
        )
        self.btn_run_chg.clicked.connect(lambda: self._on_run_change(False))
        self.btn_rethreshold_chg.clicked.connect(lambda: self._on_run_change(True))

        # Tab 6
        self.cmb_reg_layer.layerChanged.connect(self.cmb_reg_field.setLayer)
        self.btn_create_station_layer.clicked.connect(self._on_create_station_layer)
        self.btn_browse_reg_csv.clicked.connect(self._on_browse_reg_csv)
        self.btn_run_reg.clicked.connect(self._on_run_reg)

        # Tab 7
        self.exp_dest_group.buttonClicked[int].connect(self.exp_stack.setCurrentIndex)
        self.cmb_exp_layer.layerChanged.connect(self._on_exp_layer_changed)
        self.btn_browse_exp_out.clicked.connect(self._on_browse_exp_out)
        self.btn_run_export.clicked.connect(self._on_run_export)

    def _init_defaults(self) -> None:
        self._on_rgb_preset_changed(self.cmb_rgb_preset.currentText())
        self._on_clf_algo_changed()
        self._on_clu_algo_changed()
        self._on_chg_metric_changed()
        if self.cmb_clf_layer.currentLayer() is not None:
            self.cmb_clf_field.setLayer(self.cmb_clf_layer.currentLayer())
        if self.cmb_reg_layer.currentLayer() is not None:
            self.cmb_reg_field.setLayer(self.cmb_reg_layer.currentLayer())

        saved_proj = self.gee.get_saved_project()
        if saved_proj:
            self.edit_project_id.setText(saved_proj)

        ok, msg = self.gee.try_silent_init(project_id=saved_proj or None)
        self._update_gee_status_label(ok, msg)
        self.log(msg if ok else "Ingrese su Project ID y pulse Conectar GEE.")

    @staticmethod
    def _sync_spin(spin: QDoubleSpinBox, val: float) -> None:
        spin.blockSignals(True)
        spin.setValue(val)
        spin.blockSignals(False)

    @staticmethod
    def _sync_slider(slider: QSlider, val: int) -> None:
        slider.blockSignals(True)
        slider.setValue(val)
        slider.blockSignals(False)

    # ------------------------------------------------------------------
    # Feedback & Ejecución Asíncrona (QThread)
    # ------------------------------------------------------------------
    def log(self, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.txt_log.append(f"[{ts}] {message}")
        QCoreApplication.processEvents()

    def _notify(self, title: str, message: str, level: str = "info") -> None:
        self.log(message)
        if self.iface is None or self.iface.messageBar() is None:
            return
        lvl_map = {
            "info": Qgis.MessageLevel.Info,
            "success": Qgis.MessageLevel.Success,
            "warning": Qgis.MessageLevel.Warning,
            "error": Qgis.MessageLevel.Critical,
        }
        self.iface.messageBar().pushMessage(
            title, message, level=lvl_map.get(level, Qgis.MessageLevel.Info), duration=6
        )

    def _set_busy(self, busy: bool, cancellable: bool = False) -> None:
        for btn in self._action_buttons():
            btn.setEnabled(not busy)
        self.btn_cancel_job.setVisible(busy and cancellable)
        if busy:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 100)
            self.progress.setValue(0)
        QCoreApplication.processEvents()

    def _run_async(
        self,
        title: str,
        worker_fn: Callable[[Callable[[str], None]], object],
        on_success: Callable[[object], None],
    ) -> None:
        """Ejecuta `worker_fn` en segundo plano sin congelar la interfaz de QGIS."""
        if self._worker is not None and self._worker.isRunning():
            self._notify(
                title,
                "Ya hay un geoproceso en ejecución. Espere o pulse Cancelar.",
                "warning",
            )
            return

        self._set_busy(True, cancellable=True)
        worker = GEEWorkerThread(worker_fn, parent=self)
        self._worker = worker

        def _cleanup() -> None:
            if self._worker is worker:
                self._worker = None
            self._set_busy(False)
            worker.deleteLater()

        def _handle_ok(payload: object) -> None:
            try:
                on_success(payload)
            except Exception as exc:
                self._notify(f"Error {title}", str(exc), "error")
            finally:
                _cleanup()

        def _handle_err(err_msg: str) -> None:
            self._notify(f"Error {title}", err_msg, "error")
            _cleanup()

        worker.log_message.connect(self.log)
        worker.succeeded.connect(_handle_ok)
        worker.failed.connect(_handle_err)
        worker.start()

    def _on_cancel_job(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self._worker = None
        self._set_busy(False)
        self.log("Operación cancelada por el usuario (el hilo remoto finalizará en segundo plano).")

    def _update_gee_status_label(self, ok: bool, msg: str) -> None:
        color = "#15803d" if ok else "#b45309"
        self.lbl_gee_status.setText(f"● {msg}")
        self.lbl_gee_status.setStyleSheet(f"color: {color}; font-weight: bold;")

    def _ensure_gee(self) -> None:
        if not self.gee.is_initialized():
            ok, msg = self.gee.authenticate_and_init(
                project_id=self.edit_project_id.text().strip(),
                parent_widget=self,
            )
            self._update_gee_status_label(ok, msg)
            if not ok:
                raise RuntimeError(msg)

    def get_current_aoi(self) -> AOIResult:
        mode_id = self.aoi_mode_group.checkedId()
        if mode_id == 0:
            canvas = self.iface.mapCanvas() if self.iface else None
            return AOIManager.from_canvas(canvas)
        if mode_id == 1:
            return AOIManager.from_coordinates(
                xmin=self.spin_xmin.value(),
                ymin=self.spin_ymin.value(),
                xmax=self.spin_xmax.value(),
                ymax=self.spin_ymax.value(),
                crs=self.aoi_crs_widget.crs(),
            )
        file_path = self.edit_aoi_file.text().strip()
        if file_path and os.path.isfile(file_path):
            return AOIManager.from_vector_file(file_path)
        layer = self.cmb_aoi_layer.currentLayer()
        if layer is not None:
            return AOIManager.from_vector_layer(
                layer, selected_only=self.chk_aoi_selected.isChecked()
            )
        raise ValueError(
            "Seleccione una capa vectorial de polígonos o un archivo .shp / .gpkg / .geojson."
        )

    # ------------------------------------------------------------------
    # Handlers: GEE & AOI
    # ------------------------------------------------------------------
    def _on_connect_gee(self, force_reauth: bool = False) -> None:
        self._set_busy(True, cancellable=False)
        try:
            ok, msg = self.gee.authenticate_and_init(
                project_id=self.edit_project_id.text().strip(),
                parent_widget=self,
                force_reauth=force_reauth,
            )
            self._update_gee_status_label(ok, msg)
            if ok and self.gee.current_project:
                self.edit_project_id.setText(self.gee.current_project)
            self._notify("GEE", msg, "success" if ok else "warning")
        except Exception as exc:
            self._notify("GEE", f"Error: {exc}", "error")
        finally:
            self._set_busy(False)

    def _on_start_draw_rect(self) -> None:
        if self.iface is None or self.iface.mapCanvas() is None:
            return
        canvas = self.iface.mapCanvas()
        self._prev_map_tool = canvas.mapTool()
        self._rect_tool = CanvasRectMapTool(canvas)
        self._rect_tool.rectangle_drawn.connect(self._on_rect_drawn)
        canvas.setMapTool(self._rect_tool)
        self.log("Arrastre un rectángulo en el mapa para definir el AOI...")

    def _on_rect_drawn(
        self, rect: QgsRectangle, src_crs: QgsCoordinateReferenceSystem
    ) -> None:
        target_crs = self.aoi_crs_widget.crs()
        if not target_crs.isValid():
            target_crs = QgsCoordinateReferenceSystem("EPSG:4326")
            self.aoi_crs_widget.setCrs(target_crs)
        if src_crs.isValid() and src_crs != target_crs:
            xform = QgsCoordinateTransform(src_crs, target_crs, QgsProject.instance())
            rect = xform.transformBoundingBox(rect)
        self.spin_xmin.setValue(rect.xMinimum())
        self.spin_ymin.setValue(rect.yMinimum())
        self.spin_xmax.setValue(rect.xMaximum())
        self.spin_ymax.setValue(rect.yMaximum())
        if self.iface and self.iface.mapCanvas() and self._prev_map_tool is not None:
            self.iface.mapCanvas().setMapTool(self._prev_map_tool)
        self.log(f"Rectángulo AOI capturado ({target_crs.authid()}).")

    def _on_copy_canvas_to_coords(self) -> None:
        if self.iface and self.iface.mapCanvas():
            canvas = self.iface.mapCanvas()
            self._on_rect_drawn(canvas.extent(), canvas.mapSettings().destinationCrs())

    def _on_browse_aoi_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Seleccionar vector AOI", "", "Vectores (*.shp *.gpkg *.geojson *.json)"
        )
        if path:
            self.edit_aoi_file.setText(path)

    def _on_preview_aoi(self) -> None:
        try:
            aoi = self.get_current_aoi()
            canvas = self.iface.mapCanvas() if self.iface else None
            AOIManager.preview_aoi_layer(aoi, zoom_to=True, canvas=canvas)
            km2 = aoi.approx_area_km2()
            self.lbl_aoi_info.setText(f"≈ {km2:,.2f} km²")
            self.log(f"AOI previsualizado ({aoi.label}, ≈ {km2:,.2f} km²).")
        except Exception as exc:
            self._notify("AOI", str(exc), "error")

    # ------------------------------------------------------------------
    # Handlers: Tabs 1–6 (todos con ejecución en segundo plano)
    # ------------------------------------------------------------------
    def _on_rgb_preset_changed(self, preset_name: str) -> None:
        if preset_name in RGB_PRESETS and preset_name != "Personalizado":
            r, g, b = RGB_PRESETS[preset_name]
            self.cmb_band_r.setCurrentText(r)
            self.cmb_band_g.setCurrentText(g)
            self.cmb_band_b.setCurrentText(b)

    def _on_load_rgb(self) -> None:
        try:
            self._ensure_gee()
            aoi = self.get_current_aoi()
            year = self.spin_rgb_year.value()
            br = self.cmb_band_r.currentText()
            bg = self.cmb_band_g.currentText()
            bb = self.cmb_band_b.currentText()
            vmin = self.spin_rgb_min.value()
            vmax = self.spin_rgb_max.value()
        except Exception as exc:
            self._notify("Error RGB", str(exc), "error")
            return

        def _work(log_fn):
            return self.core_proc.compute_rgb_payload(
                aoi=aoi, year=year, band_r=br, band_g=bg, band_b=bb,
                vmin=vmin, vmax=vmax, log_fn=log_fn,
            )

        def _done(payload):
            self.gee.materialize_ee_layer_spec(payload["layer_spec"])
            self._notify(
                "RS World",
                f"Vista previa RGB cargada ({payload['count']} tesela(s)): {br}/{bg}/{bb} ({year}).",
                "success",
            )

        self._run_async("RGB", _work, _done)

    def _on_load_pca(self) -> None:
        try:
            self._ensure_gee()
            aoi = self.get_current_aoi()
            year = self.spin_rgb_year.value()
        except Exception as exc:
            self._notify("Error PCA", str(exc), "error")
            return

        def _work(log_fn):
            return self.core_proc.compute_pca_payload(
                aoi=aoi, year=year, n_samples=1500, log_fn=log_fn
            )

        def _done(payload):
            self.gee.materialize_ee_layer_spec(payload["layer_spec"])
            vp = payload["var_pct"]
            msg = (
                f"Composición PCA ({year}, {payload['n_samples']} muestras): "
                f"PC1={vp[0]:.1f}%, PC2={vp[1]:.1f}%, PC3={vp[2]:.1f}% "
                f"(Total={payload['total_var_pct']:.1f}%)"
            )
            self._notify("PCA 64-D", msg, "success")

        self._run_async("PCA", _work, _done)

    def _on_export_html(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar reporte HTML de sesión",
            "Reporte_RS_World.html",
            "HTML (*.html)",
        )
        if not path:
            return
        if not path.lower().endswith(".html"):
            path += ".html"
        try:
            aoi_label = ""
            try:
                aoi_label = self.get_current_aoi().label
            except Exception:
                aoi_label = "No definido"
            lines = self.txt_log.toPlainText().splitlines()
            export_session_html_report(
                out_path=path,
                log_lines=lines,
                project_id=self.edit_project_id.text().strip(),
                aoi_label=aoi_label,
                version="2.3.4",
            )
            self._notify("Reporte HTML", f"Reporte guardado en: {path}", "success")
        except Exception as exc:
            self._notify("Error Reporte", str(exc), "error")

    def _on_class_preset_changed(self, preset_name: str) -> None:
        if preset_name in CLASS_PRESETS:
            self.btn_class_color.setColor(QColor(CLASS_PRESETS[preset_name]))
            if preset_name != "Personalizado":
                self.edit_class_name.setText(preset_name)

    def _on_create_sim_layer(self) -> None:
        try:
            layer = create_single_class_sample_layer(
                class_name=self.edit_class_name.text().strip() or "Cuerpo_Interes",
                color_hex=self.btn_class_color.color().name(),
                geom_type=self.cmb_sim_geom.currentData(),
                iface=self.iface,
            )
            self.cmb_sim_layer.setLayer(layer)
            self._notify(
                "Muestras",
                f"Capa '{layer.name()}' lista en edición (sin popup). Dibuje sobre el RGB.",
                "info",
            )
        except Exception as exc:
            self._notify("Error Muestras", str(exc), "error")

    def _on_run_sim(self, use_cache: bool = False) -> None:
        try:
            self._ensure_gee()
            aoi = self.get_current_aoi()
            layer = self.cmb_sim_layer.currentLayer()
            if layer is None:
                raise ValueError("Seleccione o cree una capa de muestras.")
            selected_only = self.chk_sim_selected.isChecked()
            geojsons, kind = extract_geometries_4326(layer, selected_only=selected_only)
            layer_id = layer.id()
            year = self.spin_sim_year.value()
            class_name = self.edit_class_name.text().strip() or "Cuerpo_Interes"
            color_hex = self.btn_class_color.color().name()
            threshold = self.spin_sim_thr.value()
            metric = self.cmb_sim_metric.currentData()
            show_sim = self.chk_show_sim_map.isChecked()
            vectorize = self.chk_sim_vectorize.isChecked()
        except Exception as exc:
            self._notify("Error Similitud", str(exc), "error")
            return

        def _work(log_fn):
            return self.core_proc.compute_similarity_payload(
                aoi=aoi, geojsons=geojsons, kind=kind, layer_id=layer_id,
                year=year, class_name=class_name, color_hex=color_hex,
                threshold=threshold, metric=metric, selected_only=selected_only,
                show_similarity_layer=show_sim, vectorize_result=vectorize,
                use_cache=use_cache, log_fn=log_fn,
            )

        def _done(payload):
            res = self.core_proc.materialize_similarity_payload(payload)
            msg = (
                f"Similitud '{res.class_name}' (≥{res.threshold:.2f}, {res.sample_count} muestras): "
                f"{res.area_ha:,.2f} ha ({res.area_km2:,.2f} km²)"
            )
            self._notify("Similitud", msg, "success")

        self._run_async("Similitud", _work, _done)

    def _on_clf_algo_changed(self) -> None:
        key = self.cmb_clf_algo.currentData()
        if key == "knn":
            self.lbl_clf_param.setText("Vecinos (k):")
            self.lbl_clf_param.setVisible(True)
            self.spin_clf_param.setVisible(True)
            self.spin_clf_param.setValue(5)
        elif key == "cart":
            self.lbl_clf_param.setVisible(False)
            self.spin_clf_param.setVisible(False)
        else:
            self.lbl_clf_param.setText("N.º árboles:")
            self.lbl_clf_param.setVisible(True)
            self.spin_clf_param.setVisible(True)
            self.spin_clf_param.setValue(100)

    def _on_create_clf_layer(self) -> None:
        try:
            layer = create_multiclass_template_layer(
                geom_type=self.cmb_clf_geom.currentData(),
                iface=self.iface,
            )
            self.cmb_clf_layer.setLayer(layer)
            self.cmb_clf_field.setLayer(layer)
            self.cmb_clf_field.setField("clase")
            self._notify(
                "Clasificación",
                "Capa 'Muestras_Multiclase' creada. Escriba el nombre en 'clase' para cada polígono/punto.",
                "info",
            )
        except Exception as exc:
            self._notify("Error Clasificación", str(exc), "error")

    def _on_run_clf(self) -> None:
        try:
            self._ensure_gee()
            aoi = self.get_current_aoi()
            layer = self.cmb_clf_layer.currentLayer()
            field = self.cmb_clf_field.currentField()
            if layer is None or not field:
                raise ValueError("Seleccione la capa de entrenamiento y el campo de clase.")
            items, id_to_label = _extract_labeled_features_4326(
                layer, field, selected_only=self.chk_clf_selected.isChecked()
            )
            year = self.spin_clf_year.value()
            algo = self.cmb_clf_algo.currentData()
            hp = self.spin_clf_param.value()
            do_val = self.chk_clf_validate.isChecked()
        except Exception as exc:
            self._notify("Error Clasificación", str(exc), "error")
            return

        def _work(log_fn):
            return self.ml_proc.compute_classification_payload(
                aoi=aoi, items=items, id_to_label=id_to_label,
                year=year, classifier_type=algo, hyperparam=hp,
                validate_accuracy=do_val, log_fn=log_fn,
            )

        def _done(payload):
            self.gee.materialize_ee_layer_spec(payload["layer_spec"])
            lines = [
                f"Clasificación {payload['classifier_type'].upper()} ({payload['sample_count']} píxeles):"
            ]
            acc = payload.get("accuracy")
            if acc:
                lines.append(
                    f"  Validación [{acc['mode']}]: OA={acc['oa_pct']:.1f}% | Kappa={acc['kappa']:.3f}"
                )
                for cid, lbl, pa, ua, f1 in acc["per_class"]:
                    lines.append(
                        f"    [{cid}] {lbl}: PA={pa:.1f}% | UA={ua:.1f}% | F1={f1:.3f}"
                    )
            lines.append("  Superficies por clase:")
            for cid, lbl, hex_c, ha, km2 in payload["class_summary"]:
                lines.append(f"    [{cid}] {lbl} ({hex_c}): {ha:,.1f} ha ({km2:,.2f} km²)")
            self._notify("Clasificación", "\n".join(lines), "success")

        self._run_async("Clasificación", _work, _done)

    def _on_clu_algo_changed(self) -> None:
        key = self.cmb_clu_algo.currentData()
        self.lbl_clu_k.setText(
            "Máx. clústeres (X-Means):" if key == "xmeans" else "N.º clústeres (K):"
        )

    def _on_run_clu(self) -> None:
        try:
            self._ensure_gee()
            aoi = self.get_current_aoi()
            year = self.spin_clu_year.value()
            algo = self.cmb_clu_algo.currentData()
            k = self.spin_clu_k.value()
            nsamp = self.spin_clu_samples.value()
        except Exception as exc:
            self._notify("Error Clustering", str(exc), "error")
            return

        def _work(log_fn):
            return self.ml_proc.compute_clustering_payload(
                aoi=aoi, year=year, algorithm=algo, n_clusters=k,
                n_samples=nsamp, log_fn=log_fn,
            )

        def _done(payload):
            self.gee.materialize_ee_layer_spec(payload["layer_spec"])
            lines = [
                f"Clustering {payload['algorithm'].upper()}: {payload['n_clusters_found']} grupos"
            ]
            for cid, hex_c, ha, km2 in payload["cluster_summary"]:
                lines.append(f"  Clúster {cid} ({hex_c}): {ha:,.1f} ha ({km2:,.2f} km²)")
            self._notify("Clustering", "\n".join(lines), "success")

        self._run_async("Clustering", _work, _done)

    def _on_chg_metric_changed(self) -> None:
        metric = self.cmb_chg_metric.currentData()
        default_thr = DEFAULT_THRESHOLDS.get(metric, 0.08)
        self._sync_spin(self.spin_chg_thr, default_thr)
        self._sync_slider(self.slider_chg_thr, int(round(default_thr * 100)))

    def _on_chg_auto_toggled(self, checked: bool) -> None:
        self.slider_chg_thr.setEnabled(not checked)
        self.spin_chg_thr.setEnabled(not checked)

    def _on_run_change(self, use_cache: bool = False) -> None:
        try:
            self._ensure_gee()
            aoi = self.get_current_aoi()
            y1 = self.spin_chg_y1.value()
            y2 = self.spin_chg_y2.value()
            metric = self.cmb_chg_metric.currentData()
            thr = self.spin_chg_thr.value()
            auto_p95 = self.chk_chg_auto_p95.isChecked()
            show_mag = self.chk_chg_mag.isChecked()
            vec = self.chk_chg_vec.isChecked()
        except Exception as exc:
            self._notify("Error Cambios", str(exc), "error")
            return

        def _work(log_fn):
            return self.change_proc.compute_change_payload(
                aoi=aoi, year1=y1, year2=y2, metric=metric, threshold=thr,
                auto_threshold_p95=auto_p95, show_magnitude_layer=show_mag,
                vectorize_result=vec, use_cache=use_cache, log_fn=log_fn,
            )

        def _done(payload):
            res = self.change_proc.materialize_change_payload(payload)
            if auto_p95:
                self._sync_spin(self.spin_chg_thr, round(res.threshold, 3))
                self._sync_slider(self.slider_chg_thr, int(round(res.threshold * 100)))
            st = res.stats
            st_txt = ""
            if st.get("p50") is not None and st.get("p95") is not None:
                st_txt = (
                    f"\n  Distribución deriva: p50={st['p50']:.3f} | "
                    f"p95={st['p95']:.3f} | p98={st.get('p98', 0.0):.3f} | "
                    f"máx={st.get('max', 0.0):.3f}"
                )
            msg = (
                f"Cambio {res.year1}→{res.year2} (≥{res.threshold:.3f}): "
                f"{res.changed_ha:,.2f} ha ({res.changed_km2:,.2f} km², {res.changed_pct:.1f}% AOI)"
                + st_txt
            )
            self._notify("Detección de cambios", msg, "success")

        self._run_async("Cambios", _work, _done)

    def _on_create_station_layer(self) -> None:
        try:
            layer = create_station_template_layer(var_name="valor", iface=self.iface)
            self.cmb_reg_layer.setLayer(layer)
            self.cmb_reg_field.setLayer(layer)
            self.cmb_reg_field.setField("valor")
            self._notify(
                "Estaciones",
                "Capa 'Estaciones_valor' creada. Ingrese nombre y medición numérica en cada punto.",
                "info",
            )
        except Exception as exc:
            self._notify("Error Estaciones", str(exc), "error")

    def _on_browse_reg_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Guardar tabla CSV de estaciones", "", "CSV (*.csv)"
        )
        if path:
            if not path.lower().endswith(".csv"):
                path += ".csv"
            self.edit_reg_csv.setText(path)

    def _on_run_reg(self) -> None:
        try:
            self._ensure_gee()
            aoi = self.get_current_aoi()
            layer = self.cmb_reg_layer.currentLayer()
            field = self.cmb_reg_field.currentField()
            if layer is None or not field:
                raise ValueError("Seleccione la capa de estaciones y el campo numérico.")
            records = self.reg_proc.extract_station_records(
                layer, target_field=field, selected_only=self.chk_reg_selected.isChecked()
            )
            year = self.spin_reg_year.value()
            buffer_m = float(self.spin_reg_buffer.value())
            model_type = self.cmb_reg_model.currentData()
            smooth_m = float(self.spin_reg_smooth.value())
            csv_path = self.edit_reg_csv.text().strip() or None
        except Exception as exc:
            self._notify("Error Estaciones ML", str(exc), "error")
            return

        def _work(log_fn):
            return self.reg_proc.compute_regression_payload(
                aoi=aoi, records=records, target_field=field, year=year,
                buffer_m=buffer_m, model_type=model_type, smooth_radius_m=smooth_m,
                export_csv_path=csv_path, log_fn=log_fn,
            )

        def _done(payload):
            self.gee.materialize_ee_layer_spec(payload["layer_spec"])
            cv = payload["cv_report"]
            top_txt = ", ".join([f"{b}({r:.2f})" for b, r in cv.top_bands])
            msg = (
                f"Predicción {payload['target_field']} [{payload['model_type'].upper()}, "
                f"buffer {payload['buffer_m']:.0f} m]\n"
                f"  {cv.cv_scheme}: R²={cv.r2_cv:.3f} | RMSE={cv.rmse_cv:.3f} | "
                f"MAE={cv.mae_cv:.3f} | R² train={cv.r2_train:.3f}\n"
                f"  Top-5 bandas |r|: {top_txt}"
            )
            self._notify("Estaciones ML", msg, "success")

        self._run_async("Estaciones ML", _work, _done)

    # ------------------------------------------------------------------
    # Handlers: Tab 7 Exportar Ráster (GeoTIFF / Google Drive)
    # ------------------------------------------------------------------
    def _on_exp_layer_changed(self, layer) -> None:
        if layer is not None and is_exportable_ee_raster(layer):
            self.edit_exp_drive_prefix.setText(layer.name())

    def _on_browse_exp_out(self) -> None:
        layer = self.cmb_exp_layer.currentLayer()
        default_name = f"{layer.name()}.tif" if layer is not None else "RS_World_Export.tif"
        path, _ = QFileDialog.getSaveFileName(
            self, "Guardar capa ráster como GeoTIFF", default_name, "GeoTIFF (*.tif)"
        )
        if path:
            if not path.lower().endswith(".tif"):
                path += ".tif"
            self.edit_exp_out.setText(path)

    def _on_run_export(self) -> None:
        try:
            self._ensure_gee()
            layer = self.cmb_exp_layer.currentLayer()
            layer_info = extract_ee_layer_info(layer)
            mode = self.cmb_exp_mode.currentData()
            scale = float(self.spin_exp_scale.value())
            crs_authid = self.exp_crs_widget.crs().authid() or "EPSG:4326"
            ext_mode = self.cmb_exp_extent.currentData()

            aoi_geojson = None
            aoi_wkt = None
            if ext_mode == "aoi":
                aoi = self.get_current_aoi()
                rect_4326 = aoi.rect_4326
                if not aoi.is_bbox:
                    aoi_geojson = qgs_geom_to_2d_geojson(aoi.geometry_4326, force_polygon=True)
                    aoi_wkt = aoi.geometry_4326.asWkt()
            else:
                if layer_info.get("aoi_rect_4326"):
                    rect_4326 = QgsRectangle(*layer_info["aoi_rect_4326"])
                else:
                    aoi = self.get_current_aoi()
                    rect_4326 = aoi.rect_4326

            is_local = self.rb_exp_local.isChecked()
            crop_to_valid = self.chk_exp_crop_valid.isChecked()
            out_path = self.edit_exp_out.text().strip()
            load_after = self.chk_exp_load.isChecked()
            drive_folder = self.edit_exp_drive_folder.text().strip() or "RS_World_Exports"
            drive_prefix = self.edit_exp_drive_prefix.text().strip() or layer_info["name"]

            if is_local and not out_path:
                default_name = f"{layer_info['name']}.tif"
                path, _ = QFileDialog.getSaveFileName(
                    self, "Guardar capa ráster como GeoTIFF", default_name, "GeoTIFF (*.tif)"
                )
                if not path:
                    return
                out_path = path if path.lower().endswith(".tif") else path + ".tif"
                self.edit_exp_out.setText(out_path)
        except Exception as exc:
            self._notify("Error Exportación", str(exc), "error")
            return

        if is_local:
            def _work(log_fn):
                return self.exporter.export_to_geotiff_payload(
                    layer_info=layer_info,
                    rect_4326=rect_4326,
                    out_path=out_path,
                    scale=scale,
                    crs_authid=crs_authid,
                    mode=mode,
                    aoi_ee_geojson=aoi_geojson,
                    aoi_wkt_4326=aoi_wkt,
                    crop_to_valid=crop_to_valid,
                    log_fn=log_fn,
                )

            def _done(payload):
                if load_after:
                    lyr = QgsRasterLayer(payload["out_path"], payload["layer_name"], "gdal")
                    if lyr.isValid():
                        if payload["mode"] == "raw":
                            apply_vis_palette_to_local_raster(lyr, payload["vis_params"])
                        QgsProject.instance().addMapLayer(lyr)
                msg = (
                    f"GeoTIFF guardado: {os.path.basename(payload['out_path'])} "
                    f"({payload['size_kb']:,.1f} KB, {payload['n_tiles']} tesela(s), "
                    f"{payload['scale']:.0f} m, {payload['crs']}, modo {payload['mode'].upper()})"
                )
                self._notify("Exportación GeoTIFF", msg, "success")

            self._run_async("Exportar GeoTIFF", _work, _done)
        else:
            def _work(log_fn):
                return self.exporter.export_to_drive_payload(
                    layer_info=layer_info,
                    rect_4326=rect_4326,
                    folder=drive_folder,
                    file_prefix=drive_prefix,
                    scale=scale,
                    crs_authid=crs_authid,
                    mode=mode,
                    aoi_ee_geojson=aoi_geojson,
                    crop_to_valid=crop_to_valid,
                    log_fn=log_fn,
                )

            def _done(payload):
                msg = (
                    f"Tarea enviada a Google Drive: '{payload['folder']}/{payload['prefix']}.tif' "
                    f"(ID: {payload['task_id']}). Monitoree el avance en code.earthengine.google.com → Tasks."
                )
                self._notify("Exportación Google Drive", msg, "success")

            self._run_async("Exportar Google Drive", _work, _done)
