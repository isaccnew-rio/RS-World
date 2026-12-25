# -*- coding: utf-8 -*-
"""Gestión de conexión a Google Earth Engine, carga de capas XYZ y descarga GeoTIFF."""

import http.server
import importlib
import json
import logging
import math
import os
import site
import tempfile
import time
import urllib.parse
import webbrowser
from typing import Callable, List, Optional, Tuple

import requests
from osgeo import gdal
from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsMapLayer,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
)
from qgis.PyQt.QtCore import QCoreApplication, QSettings, Qt
from qgis.PyQt.QtWidgets import QInputDialog, QLineEdit, QMessageBox, QProgressDialog

SETTINGS_ORG = "GeoDASST"
SETTINGS_APP = "GeeLstEmbedding"
SETTINGS_PROJECT_KEY = "project_id"
AUTH_TIMEOUT_SECONDS = 300
_LOG = logging.getLogger(__name__)

EE_LAYER_PROPERTY = "ee-layer"
EE_LAYER_TYPE_PROPERTY = "ee-layer-type"
EE_OBJECT_PROPERTY = "ee-object"
EE_OBJECT_VIS_PROPERTY = "ee-object-vis"
RS_AOI_RECT_PROPERTY = "rs-world-aoi-4326"


def candidate_ee_extlibs_paths() -> List[str]:
    """Devuelve rutas candidatas a extlibs de ee_plugin."""
    paths: List[str] = []
    try:
        settings_dir = QgsApplication.qgisSettingsDirPath()
        if settings_dir:
            paths.append(
                os.path.join(
                    settings_dir, "python", "plugins", "ee_plugin", "extlibs"
                )
            )
    except Exception as exc:
        _LOG.debug("No se pudo obtener qgisSettingsDirPath: %s", exc)

    appdata = os.environ.get("APPDATA", "")
    if appdata:
        paths.append(
            os.path.join(
                appdata,
                "QGIS",
                "QGIS3",
                "profiles",
                "default",
                "python",
                "plugins",
                "ee_plugin",
                "extlibs",
            )
        )

    sibling = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "ee_plugin", "extlibs")
    )
    paths.append(sibling)

    seen = set()
    unique: List[str] = []
    for p in paths:
        norm = os.path.normcase(os.path.abspath(p))
        if norm not in seen:
            seen.add(norm)
            unique.append(p)
    return unique


def bootstrap_ee_path() -> bool:
    """Asegura que la librería `ee` sea importable (reutilizando ee_plugin/extlibs si hace falta)."""
    try:
        importlib.import_module("ee")
        return True
    except ImportError as exc:
        _LOG.debug("ee no disponible en sys.path inicial: %s", exc)

    for extlibs in candidate_ee_extlibs_paths():
        if os.path.isdir(extlibs):
            site.addsitedir(extlibs)
            try:
                importlib.import_module("ee")
                return True
            except ImportError as exc:
                _LOG.debug("No se pudo importar ee desde %s: %s", extlibs, exc)
                continue

    return False


class AuthenticationCanceled(Exception):
    """El usuario canceló o expiró la autenticación OAuth local."""


class GEEManager:
    """Gestiona autenticación híbrida (ee_plugin o propia), capas WMS/XYZ y descargas."""

    def __init__(self) -> None:
        self._ee = None
        self._project_id: str = ""
        self._last_error: str = ""
        self._initialized: bool = False

    def ensure_ee_imported(self):
        """Importa y retorna el módulo `ee`."""
        if self._ee is not None:
            return self._ee
        if not bootstrap_ee_path():
            raise ImportError(
                "No se encontró la librería 'earthengine-api' (ee). "
                "Instale el plugin oficial 'Google Earth Engine' (ee_plugin) "
                "o ejecute 'pip install earthengine-api' en el Python de QGIS."
            )
        import ee

        self._ee = ee
        return ee

    def get_credentials_path(self) -> str:
        """Retorna la ruta del archivo JSON de credenciales de Earth Engine."""
        ee = self.ensure_ee_imported()
        return ee.oauth.get_credentials_path()

    def credentials_exist(self) -> bool:
        """Indica si ya existe el archivo local de credenciales OAuth de GEE."""
        try:
            path = self.get_credentials_path()
            return bool(path and os.path.isfile(path))
        except Exception:
            return False

    def read_credentials_json(self) -> dict:
        """Lee el JSON de credenciales compartido con ee_plugin."""
        try:
            path = self.get_credentials_path()
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as fh:
                    return json.load(fh)
        except Exception as exc:
            _LOG.debug("No se pudo leer credenciales JSON de GEE: %s", exc)
        return {}

    def get_saved_project(self) -> str:
        """Lee el Google Cloud Project ID guardado en QSettings o credenciales de ee_plugin."""
        settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        proj = str(settings.value(SETTINGS_PROJECT_KEY, "") or "").strip()
        if proj:
            return proj
        creds = self.read_credentials_json()
        proj = str(creds.get("project") or "").strip()
        return proj

    def save_project(self, project_id: str) -> None:
        """Guarda el Project ID en QSettings y sincroniza el JSON de ee_plugin si existe."""
        clean_id = (project_id or "").strip()
        if not clean_id:
            return
        self._project_id = clean_id
        settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        settings.setValue(SETTINGS_PROJECT_KEY, clean_id)

        try:
            ee = self.ensure_ee_imported()
            creds_path = ee.oauth.get_credentials_path()
            if os.path.isfile(creds_path):
                with open(creds_path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if data.get("project") != clean_id:
                    data["project"] = clean_id
                    ee.oauth.write_private_json(creds_path, data)
        except Exception as exc:
            _LOG.debug("No se pudo sincronizar project_id en credenciales GEE: %s", exc)

    @property
    def current_project(self) -> str:
        return self._project_id or self.get_saved_project()

    @property
    def last_error(self) -> str:
        return self._last_error

    def is_initialized(self) -> bool:
        """Comprueba si `ee` ya está inicializado (compatible con earthengine-api v0.1.x y v1.x+)."""
        try:
            ee = self.ensure_ee_imported()
            if hasattr(ee.data, "is_initialized"):
                return bool(ee.data.is_initialized())
            if getattr(ee.data, "_credentials", None) is not None:
                return True
            if hasattr(ee.data, "_get_state"):
                state = ee.data._get_state()
                if (
                    getattr(state, "credentials", None) is not None
                    or getattr(state, "initialized", False)
                ):
                    return True
            return bool(self._initialized)
        except Exception:
            return False

    def try_silent_init(self, project_id: Optional[str] = None) -> Tuple[bool, str]:
        """Intenta conectar silenciosamente reutilizando la sesión de ee_plugin o credenciales locales."""
        try:
            ee = self.ensure_ee_imported()
        except Exception as exc:
            self._last_error = str(exc)
            return False, str(exc)

        proj = (project_id or "").strip() or self.get_saved_project()

        # Reutilizar sesión ya activa (por ejemplo inicializada por ee_plugin)
        if self.is_initialized() and not (project_id and project_id.strip()):
            self._project_id = proj or getattr(ee.data, "_project", "") or ""
            msg = f"Conectado (sesión activa{f': {self._project_id}' if self._project_id else ''})"
            return True, msg

        if not self.credentials_exist():
            msg = "Sin credenciales GEE locales. Pulse 'Conectar / Iniciar Sesión'."
            self._last_error = msg
            return False, msg

        try:
            if proj:
                ee.Initialize(project=proj)
                self._initialized = True
                self.save_project(proj)
                return True, f"Conectado a GEE ({proj})"
            else:
                ee.Initialize()
                self._initialized = True
                self._project_id = str(getattr(ee.data, "_project", "") or "")
                return True, "Conectado a GEE"
        except Exception as exc:
            err_txt = str(exc)
            self._last_error = err_txt
            if "project" in err_txt.lower():
                return (
                    False,
                    "Ingrese su Google Cloud Project ID y pulse Conectar.",
                )
            return False, f"No se pudo inicializar GEE: {err_txt}"

    def _authenticate_localhost(self, parent_widget=None) -> None:
        """Flujo OAuth PKCE local cancelable (mantiene QGIS responsivo)."""
        ee = self.ensure_ee_imported()
        creds_path = ee.oauth.get_credentials_path()

        code = None
        auth_error = None

        class CallbackHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # pylint: disable=invalid-name
                nonlocal code, auth_error
                query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                code = query.get("code", [None])[0]
                auth_error = query.get("error", [None])[0]
                self.send_response(200)
                self.send_header("Content-type", "text/html; charset=utf-8")
                self.end_headers()
                if code:
                    html = (
                        "<html><body style='font-family:Arial;padding:30px'>"
                        "<h2>Autorización de Google Earth Engine completada</h2>"
                        "<p>Ya puede cerrar esta ventana y volver a QGIS.</p>"
                        "</body></html>"
                    )
                else:
                    html = (
                        "<html><body style='font-family:Arial;padding:30px'>"
                        "<h2>La autorización no se completó</h2>"
                        "<p>Regrese a QGIS e intente nuevamente.</p>"
                        "</body></html>"
                    )
                self.wfile.write(html.encode("utf-8"))

            def log_message(self, *_) -> None:
                pass

        try:
            server = http.server.HTTPServer(
                ("localhost", ee.oauth.DEFAULT_LOCAL_PORT), CallbackHandler
            )
        except OSError:
            server = http.server.HTTPServer(("localhost", 0), CallbackHandler)

        server.timeout = 0.25
        redirect_uri = f"http://localhost:{server.server_address[1]}"
        pkce = ee.oauth._nonce_table("code_verifier")
        auth_url = ee.oauth.get_authorization_url(
            pkce["code_challenge"], ee.oauth.SCOPES, redirect_uri
        )

        progress = QProgressDialog(
            "Complete el inicio de sesión de Google Earth Engine en su navegador...",
            "Cancelar",
            0,
            0,
            parent_widget,
        )
        progress.setWindowTitle("Iniciar sesión en Google Earth Engine")
        modality = getattr(Qt, "WindowModality", Qt).ApplicationModal
        progress.setWindowModality(modality)
        progress.setMinimumDuration(0)
        progress.show()

        webbrowser.open_new(auth_url)
        deadline = time.monotonic() + AUTH_TIMEOUT_SECONDS

        try:
            while not code:
                QCoreApplication.processEvents()
                if auth_error:
                    raise AuthenticationCanceled(f"Error de autenticación: {auth_error}")
                if progress.wasCanceled():
                    raise AuthenticationCanceled("Autenticación cancelada por el usuario.")
                if time.monotonic() >= deadline:
                    raise AuthenticationCanceled("Tiempo de espera agotado para OAuth.")
                server.handle_request()

            refresh_token = ee.oauth.request_token(
                code.strip(),
                pkce["code_verifier"],
                redirect_uri=redirect_uri,
            )
            credentials = {
                "refresh_token": refresh_token,
                "scopes": ee.oauth.SCOPES,
            }
            project_num = ee.oauth._project_number_from_client_id(
                credentials.get("client_id")
            )
            if project_num:
                credentials["project"] = project_num
            ee.oauth.write_private_json(creds_path, credentials)
        finally:
            progress.close()
            server.server_close()

    def authenticate_and_init(
        self,
        project_id: str = "",
        parent_widget=None,
        force_reauth: bool = False,
    ) -> Tuple[bool, str]:
        """Autentica si hace falta e inicializa Google Earth Engine con Project ID."""
        try:
            ee = self.ensure_ee_imported()
        except Exception as exc:
            self._last_error = str(exc)
            return False, str(exc)

        proj = (project_id or "").strip() or self.get_saved_project()
        if not proj:
            text, ok = QInputDialog.getText(
                parent_widget,
                "Google Cloud Project ID",
                "Ingrese su Google Cloud Project ID registrado en Earth Engine:\n"
                "(Ejemplo: ee-miusuario o mi-proyecto-gee)",
                QLineEdit.EchoMode.Normal,
                "",
            )
            if not ok or not text.strip():
                return False, "Se requiere un Google Cloud Project ID para GEE."
            proj = text.strip()

        if force_reauth or not self.credentials_exist():
            if force_reauth:
                reply = QMessageBox.question(
                    parent_widget,
                    "Iniciar sesión en GEE",
                    "Se abrirá su navegador para autorizar su cuenta de Google Earth Engine.\n\n"
                    "¿Desea continuar?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )
                if reply != QMessageBox.StandardButton.Yes:
                    return False, "Inicio de sesión cancelado."
            try:
                self._authenticate_localhost(parent_widget=parent_widget)
            except AuthenticationCanceled as exc:
                self._last_error = str(exc)
                return False, str(exc)
            except Exception as exc:
                self._last_error = str(exc)
                return False, f"Error durante la autenticación OAuth: {exc}"

        try:
            ee.Initialize(project=proj)
            # Comprobación ligera de conectividad
            ee.Number(1).getInfo()
            self._initialized = True
            self.save_project(proj)
            self._last_error = ""
            return True, f"Conectado a GEE ({proj})"
        except Exception as exc:
            self._last_error = str(exc)
            return (
                False,
                f"No se pudo conectar con el proyecto '{proj}': {exc}",
            )

    def _safe_set_layer_extent(
        self, layer: QgsRasterLayer, aoi_rect_4326: Optional[QgsRectangle]
    ) -> None:
        if aoi_rect_4326 is None or aoi_rect_4326.isEmpty():
            return
        try:
            xmin = max(-180.0, min(180.0, aoi_rect_4326.xMinimum()))
            xmax = max(-180.0, min(180.0, aoi_rect_4326.xMaximum()))
            ymin = max(-85.0511, min(85.0511, aoi_rect_4326.yMinimum()))
            ymax = max(-85.0511, min(85.0511, aoi_rect_4326.yMaximum()))
            rect_4326 = QgsRectangle(xmin, ymin, xmax, ymax)
            crs_src = QgsCoordinateReferenceSystem("EPSG:4326")
            crs_dst = QgsCoordinateReferenceSystem("EPSG:3857")
            xform = QgsCoordinateTransform(crs_src, crs_dst, QgsProject.instance())
            rect_3857 = xform.transformBoundingBox(rect_4326)
            layer.setExtent(rect_3857)
        except Exception as exc:
            _LOG.debug("No se pudo establecer la extensión de la capa XYZ: %s", exc)

    def _find_existing_ee_layer(self, name: str) -> Optional[QgsMapLayer]:
        for layer in QgsProject.instance().mapLayersByName(name):
            if layer.customProperty(EE_LAYER_PROPERTY):
                return layer
        return None

    def _set_ee_metadata(
        self, layer: QgsRasterLayer, ee_image, vis_params: dict
    ) -> None:
        ee = self.ensure_ee_imported()
        layer.setCustomProperty(EE_LAYER_PROPERTY, True)
        layer.setCustomProperty(EE_LAYER_TYPE_PROPERTY, "raster")
        try:
            layer.setCustomProperty(EE_OBJECT_PROPERTY, ee.serializer.toJSON(ee_image))
        except Exception as exc:
            _LOG.debug("No se pudo serializar ee_image: %s", exc)
        try:
            layer.setCustomProperty(EE_OBJECT_VIS_PROPERTY, json.dumps(vis_params or {}))
        except Exception as exc:
            _LOG.debug("No se pudo serializar vis_params: %s", exc)

    def prepare_ee_layer_spec(
        self,
        ee_image,
        vis_params: dict,
        name: str,
        aoi_rect_4326: Optional[QgsRectangle] = None,
        opacity: float = 1.0,
        shown: bool = True,
        replace_existing: bool = True,
    ) -> dict:
        """Obtiene el mapa XYZ y metadatos serializados (seguro para ejecutar en QThread)."""
        ee = self.ensure_ee_imported()
        vis_img = ee_image.visualize(**(vis_params or {}))
        map_id = ee.data.getMapId({"image": vis_img})
        tile_url = map_id["tile_fetcher"].url_format
        uri = "type=xyz&url=" + tile_url
        try:
            serialized = ee.serializer.toJSON(ee_image)
        except Exception:
            serialized = ""
        return {
            "uri": uri,
            "name": name,
            "vis_params": dict(vis_params or {}),
            "serialized": serialized,
            "aoi_rect_4326": (
                (
                    float(aoi_rect_4326.xMinimum()),
                    float(aoi_rect_4326.yMinimum()),
                    float(aoi_rect_4326.xMaximum()),
                    float(aoi_rect_4326.yMaximum()),
                )
                if (aoi_rect_4326 is not None and not aoi_rect_4326.isEmpty())
                else None
            ),
            "opacity": float(opacity) if opacity is not None else 1.0,
            "shown": bool(shown),
            "replace_existing": bool(replace_existing),
        }

    def materialize_ee_layer_spec(self, spec: dict) -> QgsRasterLayer:
        """Crea o actualiza la capa QgsRasterLayer en el hilo principal de Qt."""
        name = spec["name"]
        uri = spec["uri"]
        vis_params = spec.get("vis_params") or {}
        serialized = spec.get("serialized") or ""
        rect_tuple = spec.get("aoi_rect_4326")
        opacity = spec.get("opacity", 1.0)
        shown = spec.get("shown", True)
        replace_existing = spec.get("replace_existing", True)

        layer = self._find_existing_ee_layer(name) if replace_existing else None
        if layer is not None and isinstance(layer, QgsRasterLayer):
            layer.setDataSource(uri, name, "wms")
        else:
            layer = QgsRasterLayer(uri, name, "wms")
            if not layer.isValid():
                raise RuntimeError(f"No se pudo cargar la capa XYZ desde GEE: {name}")
            QgsProject.instance().addMapLayer(layer)

        layer.setCustomProperty(EE_LAYER_PROPERTY, True)
        layer.setCustomProperty(EE_LAYER_TYPE_PROPERTY, "raster")
        if serialized:
            layer.setCustomProperty(EE_OBJECT_PROPERTY, serialized)
        try:
            layer.setCustomProperty(EE_OBJECT_VIS_PROPERTY, json.dumps(vis_params))
        except Exception as exc:
            _LOG.debug("No se pudo guardar vis_params en la capa: %s", exc)

        if rect_tuple is not None:
            try:
                layer.setCustomProperty(RS_AOI_RECT_PROPERTY, json.dumps(list(rect_tuple)))
            except Exception as exc:
                _LOG.debug("No se pudo guardar extensión AOI en la capa: %s", exc)
            self._safe_set_layer_extent(layer, QgsRectangle(*rect_tuple))

        if layer.renderer() is not None and opacity is not None:
            layer.renderer().setOpacity(max(0.0, min(1.0, float(opacity))))

        node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
        if node is not None:
            node.setItemVisibilityChecked(bool(shown))

        layer.triggerRepaint()
        return layer

    def add_ee_image_layer(
        self,
        ee_image,
        vis_params: dict,
        name: str,
        aoi_rect_4326: Optional[QgsRectangle] = None,
        opacity: float = 1.0,
        shown: bool = True,
        replace_existing: bool = True,
    ) -> QgsRasterLayer:
        """Agrega o actualiza una imagen GEE en QGIS (compatible con ee_plugin)."""
        spec = self.prepare_ee_layer_spec(
            ee_image=ee_image,
            vis_params=vis_params,
            name=name,
            aoi_rect_4326=aoi_rect_4326,
            opacity=opacity,
            shown=shown,
            replace_existing=replace_existing,
        )
        return self.materialize_ee_layer_spec(spec)

    def _tile_rect_4326(
        self,
        rect_4326: QgsRectangle,
        scale: float,
        bytes_per_pixel: int = 8,
        max_bytes: int = 24 * 1024 * 1024,
    ) -> List[Tuple[float, float, float, float]]:
        """Divide un rectángulo EPSG:4326 en teselas seguras para getDownloadId."""
        max_pixels = max(1, max_bytes // max(1, bytes_per_pixel))
        side_m = math.sqrt(max_pixels) * float(scale)
        mid_lat = (rect_4326.yMinimum() + rect_4326.yMaximum()) * 0.5
        cos_lat = max(0.15, math.cos(math.radians(mid_lat)))
        tile_h = max(1e-4, side_m / 111320.0)
        tile_w = max(1e-4, side_m / (111320.0 * cos_lat))

        xmin, ymin = rect_4326.xMinimum(), rect_4326.yMinimum()
        xmax, ymax = rect_4326.xMaximum(), rect_4326.yMaximum()
        nx = max(1, math.ceil((xmax - xmin) / tile_w))
        ny = max(1, math.ceil((ymax - ymin) / tile_h))

        tiles: List[Tuple[float, float, float, float]] = []
        for ix in range(nx):
            for iy in range(ny):
                tx0 = xmin + ix * tile_w
                tx1 = min(tx0 + tile_w, xmax)
                ty0 = ymin + iy * tile_h
                ty1 = min(ty0 + tile_h, ymax)
                tiles.append((tx0, ty0, tx1, ty1))
        return tiles

    def download_ee_geotiff(
        self,
        ee_image,
        aoi_rect_4326: QgsRectangle,
        scale: float,
        out_path: str,
        crs: str = "EPSG:4326",
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> str:
        """Descarga un ee.Image recortado al AOI en formato GeoTIFF comprimido LZW."""
        ee = self.ensure_ee_imported()
        out_dir = os.path.dirname(os.path.abspath(out_path))
        os.makedirs(out_dir, exist_ok=True)

        tiles = self._tile_rect_4326(aoi_rect_4326, scale=scale)
        if log_fn:
            log_fn(f"Descargando {len(tiles)} tesela(s) GeoTIFF desde GEE...")

        with tempfile.TemporaryDirectory() as tmpdir:
            tile_files: List[str] = []
            for idx, (x0, y0, x1, y1) in enumerate(tiles, start=1):
                if log_fn:
                    log_fn(f"  Tesela {idx}/{len(tiles)}...")
                region = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
                params = {
                    "image": ee_image.toFloat(),
                    "scale": float(scale),
                    "crs": crs,
                    "region": region,
                    "format": "GEO_TIFF",
                }
                download_id = ee.data.getDownloadId(params)
                url = ee.data.makeDownloadUrl(download_id)
                tile_path = os.path.join(tmpdir, f"tile_{idx}.tif")
                with requests.get(url, stream=True, timeout=(15, 180)) as resp:
                    resp.raise_for_status()
                    with open(tile_path, "wb") as fh:
                        for chunk in resp.iter_content(chunk_size=512 * 1024):
                            if chunk:
                                fh.write(chunk)
                tile_files.append(tile_path)

            if len(tile_files) == 1:
                ds = gdal.Translate(
                    out_path,
                    tile_files[0],
                    options=gdal.TranslateOptions(
                        format="GTiff",
                        creationOptions=["COMPRESS=LZW", "TILED=YES"],
                    ),
                )
                ds = None
            else:
                vrt_path = os.path.join(tmpdir, "merged.vrt")
                vrt = gdal.BuildVRT(vrt_path, tile_files)
                ds = gdal.Translate(
                    out_path,
                    vrt,
                    options=gdal.TranslateOptions(
                        format="GTiff",
                        creationOptions=["COMPRESS=LZW", "TILED=YES"],
                    ),
                )
                ds = None
                vrt = None

        if log_fn:
            log_fn(f"GeoTIFF guardado en: {out_path}")
        return out_path
