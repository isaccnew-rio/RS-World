# -*- coding: utf-8 -*-
"""Exportador nativo de capas ráster GEE/RS World a GeoTIFF (Float32/RGBA) y Google Drive.

Resuelve ERR-005 ('proveedor destino' al usar Guardar como... en QGIS sobre capas XYZ),
ERR-006 (HTTP 400 'User memory limit exceeded.' en exportaciones de 10 m derivadas de 64 bandas),
ERR-007 (HTTP 503 'Earth Engine memory capacity exceeded.' por concurrencia excesiva en GEE) y
ERR-008 (fondo rojo 'Clase 0' en GeoTIFF binarios multi-tesela por relleno 0 en BuildVRT):
- Limita cada tesela a MAX_TILE_PIXELS = 640,000 (~800x800 px), 16 MB y 2 hilos concurrentes.
- Poda teselas exteriores del AOI y teselas vacías sin píxeles segmentados (más rápido).
- Ajusta automáticamente el rectángulo de exportación al área válida en máscaras binarias.
- Fija unmask(-9999, sameFootprint=False), srcNodata/VRTNodata=-9999 en BuildVRT y elimina 'Clase 0'.
- Reintenta errores HTTP transitorios (429/500/502/503/504) con backoff exponencial (2 s, 5 s).
- Si una tesela pesada devuelve 400/503 por memoria/capacidad/tamaño, la subdivide recursivamente en 2x2.
- Extrae el mensaje JSON legible de Google Earth Engine ante cualquier error HTTP.
"""

import json
import logging
import math
import os
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, List, Optional, Tuple

import requests
from osgeo import gdal
from qgis.core import (
    QgsColorRampShader,
    QgsGeometry,
    QgsProject,
    QgsRasterLayer,
    QgsRasterShader,
    QgsRectangle,
    QgsSingleBandPseudoColorRenderer,
)
from qgis.PyQt.QtGui import QColor

from .gee_manager import (
    EE_LAYER_PROPERTY,
    EE_OBJECT_PROPERTY,
    EE_OBJECT_VIS_PROPERTY,
    RS_AOI_RECT_PROPERTY,
    GEEManager,
)

EXPORT_NODATA = -9999.0
MAX_TILE_BYTES = 16 * 1024 * 1024
MAX_TILE_PIXELS = 640_000  # ~800x800 px: margen seguro ante límites de capacidad GEE (ERR-007)
DEFAULT_MAX_WORKERS = 2  # reduce contención concurrente HTTP 503 y timeouts de teselas XYZ
MAX_QUAD_SPLIT_DEPTH = 3
_TRANSIENT_HTTP_STATUSES = (429, 500, 502, 503, 504)
_RETRY_BACKOFF_SECS = (2.0, 5.0)
_LOG = logging.getLogger(__name__)


class _TileMemoryError(RuntimeError):
    """Error transitorio de memoria/tamaño de tesela en GEE recuperable por subdivisión 2x2."""


def _sanitize_filename(name: str, fallback: str = "RS_World_Export") -> str:
    clean = re.sub(r"[^A-Za-z0-9_\-]+", "_", (name or "").strip()).strip("_")
    return clean[:80] if clean else fallback


def _extract_gee_error(resp: requests.Response) -> str:
    """Extrae el mensaje legible del JSON de error de Google Earth Engine."""
    try:
        data = resp.json()
        err = data.get("error", {}) if isinstance(data, dict) else {}
        msg = err.get("message")
        if msg:
            return f"GEE HTTP {resp.status_code}: {msg}"
    except Exception as exc:
        _LOG.debug("Error GEE sin JSON estructurado: %s", exc)
    snippet = (resp.text or "").strip().replace("\n", " ")[:300]
    return f"GEE HTTP {resp.status_code}: {snippet or resp.reason}"


def _is_recoverable_tile_error(status_code: int, message: str) -> bool:
    if status_code not in (400, 413, 503, 504):
        return False
    low = (message or "").lower()
    keywords = (
        "memory",
        "capacity",
        "too large",
        "request size",
        "pixel grid",
        "timed out",
        "deadline",
        "total request",
    )
    return any(k in low for k in keywords)


def is_exportable_ee_raster(layer) -> bool:
    """Indica si una capa QGIS contiene un ee.Image serializado exportable."""
    if layer is None or not isinstance(layer, QgsRasterLayer):
        return False
    return bool(
        layer.customProperty(EE_LAYER_PROPERTY)
        and layer.customProperty(EE_OBJECT_PROPERTY)
    )


def extract_ee_layer_info(layer: QgsRasterLayer) -> dict:
    """Extrae metadatos planos de la capa GEE en el hilo principal (seguros para QThread)."""
    if not is_exportable_ee_raster(layer):
        raise ValueError(
            "La capa seleccionada no es una capa ráster generada por RS World / GEE "
            "(ej. Google Satellite o un archivo local no se exportan desde aquí)."
        )

    raw_vis = layer.customProperty(EE_OBJECT_VIS_PROPERTY)
    try:
        vis_params = json.loads(raw_vis) if raw_vis else {}
    except Exception:
        vis_params = {}

    raw_rect = layer.customProperty(RS_AOI_RECT_PROPERTY)
    aoi_rect = None
    if raw_rect:
        try:
            vals = json.loads(raw_rect)
            if isinstance(vals, list) and len(vals) == 4:
                aoi_rect = [float(v) for v in vals]
        except Exception:
            aoi_rect = None

    return {
        "name": layer.name(),
        "ee_json": str(layer.customProperty(EE_OBJECT_PROPERTY)),
        "vis_params": vis_params if isinstance(vis_params, dict) else {},
        "aoi_rect_4326": aoi_rect,
    }


def is_binary_mask_vis(vis_params: dict) -> bool:
    """Detecta si una capa representa una máscara binaria de 1 clase (ej. Segmentación/Cambios)."""
    if not isinstance(vis_params, dict):
        return False
    palette = vis_params.get("palette")
    if not isinstance(palette, list) or not palette:
        return False
    if len(palette) == 1:
        return True
    if len(palette) == 2:
        same_color = str(palette[0]).strip().lower() == str(palette[1]).strip().lower()
        if not same_color:
            return False
        vmin = vis_params.get("min")
        vmax = vis_params.get("max")
        if isinstance(vmin, list):
            vmin = vmin[0] if vmin else None
        if isinstance(vmax, list):
            vmax = vmax[0] if vmax else None
        try:
            return float(vmin) == 0.0 and float(vmax) == 1.0
        except (TypeError, ValueError):
            return False
    return False


def apply_vis_palette_to_local_raster(layer: QgsRasterLayer, vis_params: dict) -> None:
    """Aplica al GeoTIFF local de 1 banda una rampa pseudocolor fiel a la capa en la nube."""
    if layer is None or not layer.isValid() or layer.bandCount() != 1:
        return
    palette = (vis_params or {}).get("palette")
    if not palette or not isinstance(palette, list):
        return

    if is_binary_mask_vis(vis_params):
        c = QColor(str(palette[-1]))
        if not c.isValid():
            return
        shader = QgsRasterShader()
        ramp = QgsColorRampShader()
        ramp.setColorRampType(QgsColorRampShader.Type.Exact)
        ramp.setColorRampItemList(
            [QgsColorRampShader.ColorRampItem(1.0, c, "Área segmentada (1)")]
        )
        shader.setRasterShaderFunction(ramp)
        renderer = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
        renderer.setClassificationMin(1.0)
        renderer.setClassificationMax(1.0)
        layer.setRenderer(renderer)
        layer.triggerRepaint()
        return

    vmin = vis_params.get("min")
    vmax = vis_params.get("max")
    if isinstance(vmin, list):
        vmin = vmin[0] if vmin else 0.0
    if isinstance(vmax, list):
        vmax = vmax[0] if vmax else 1.0
    try:
        vmin_f = float(vmin)
        vmax_f = float(vmax)
    except (TypeError, ValueError):
        return
    if not math.isfinite(vmin_f) or not math.isfinite(vmax_f) or vmax_f <= vmin_f:
        return

    shader = QgsRasterShader()
    ramp = QgsColorRampShader()
    n_colors = len(palette)
    is_discrete = (
        n_colors >= 2
        and (vmax_f - vmin_f) == float(n_colors - 1)
        and vmax_f.is_integer()
        and vmin_f.is_integer()
    )
    ramp.setColorRampType(
        QgsColorRampShader.Type.Exact if is_discrete else QgsColorRampShader.Type.Interpolated
    )

    items: List[QgsColorRampShader.ColorRampItem] = []
    for idx, hex_color in enumerate(palette):
        c = QColor(str(hex_color))
        if not c.isValid():
            continue
        if is_discrete:
            val = float(vmin_f + idx)
            lbl = f"Clase {int(val)}"
        else:
            frac = idx / float(max(1, n_colors - 1))
            val = float(vmin_f + frac * (vmax_f - vmin_f))
            lbl = f"{val:.2f}"
        items.append(QgsColorRampShader.ColorRampItem(val, c, lbl))

    if not items:
        return

    ramp.setColorRampItemList(items)
    shader.setRasterShaderFunction(ramp)
    renderer = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
    renderer.setClassificationMin(vmin_f)
    renderer.setClassificationMax(vmax_f)
    layer.setRenderer(renderer)
    layer.triggerRepaint()


class RasterExporter:
    """Exporta capas GEE serializadas a GeoTIFF local (paralelo + adaptativo) o Google Drive."""

    def __init__(self, gee_manager: GEEManager) -> None:
        self.gee = gee_manager

    @staticmethod
    def _tile_rect(
        rect_4326: QgsRectangle,
        scale: float,
        n_bands: int,
        bytes_per_band: int,
    ) -> List[Tuple[float, float, float, float]]:
        bpp = max(1, int(n_bands) * int(bytes_per_band))
        max_pixels = min(MAX_TILE_PIXELS, max(1, MAX_TILE_BYTES // bpp))
        side_m = math.sqrt(max_pixels) * float(scale)
        mid_lat = (rect_4326.yMinimum() + rect_4326.yMaximum()) * 0.5
        cos_lat = max(0.15, math.cos(math.radians(mid_lat)))
        tile_h = max(1e-4, side_m / 111320.0)
        tile_w = max(1e-4, side_m / (111320.0 * cos_lat))

        xmin, ymin = float(rect_4326.xMinimum()), float(rect_4326.yMinimum())
        xmax, ymax = float(rect_4326.xMaximum()), float(rect_4326.yMaximum())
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

    @staticmethod
    def _filter_tiles_by_aoi(
        tiles: List[Tuple[float, float, float, float]],
        aoi_wkt_4326: Optional[str],
    ) -> List[Tuple[float, float, float, float]]:
        """Descarta teselas que no intersectan un polígono AOI irregular."""
        if not aoi_wkt_4326:
            return tiles
        try:
            aoi_geom = QgsGeometry.fromWkt(aoi_wkt_4326)
            if aoi_geom.isEmpty():
                return tiles
            kept = [
                t
                for t in tiles
                if aoi_geom.intersects(QgsGeometry.fromRect(QgsRectangle(*t)))
            ]
            return kept if kept else tiles
        except Exception:
            return tiles

    @staticmethod
    def _tighten_rect_to_valid_pixels(
        ee_module,
        ee_img,
        rect_4326: QgsRectangle,
        scale: float,
        aoi_ee=None,
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> QgsRectangle:
        """Ajusta el rectángulo de exportación únicamente a los píxeles válidos/segmentados."""
        scan_scale = max(float(scale), 30.0)
        geom = (
            aoi_ee
            if aoi_ee is not None
            else ee_module.Geometry.Rectangle(
                [
                    float(rect_4326.xMinimum()),
                    float(rect_4326.yMinimum()),
                    float(rect_4326.xMaximum()),
                    float(rect_4326.yMaximum()),
                ],
                proj="EPSG:4326",
                geodesic=False,
            )
        )
        valid_mask = ee_img.select(0).mask().gt(0)
        coords = ee_module.Image.pixelLonLat().updateMask(valid_mask)
        mm = (
            coords.reduceRegion(
                reducer=ee_module.Reducer.minMax(),
                geometry=geom,
                scale=scan_scale,
                maxPixels=1e8,
                bestEffort=True,
                tileScale=4,
            ).getInfo()
            or {}
        )
        xmin_v = mm.get("longitude_min")
        ymin_v = mm.get("latitude_min")
        xmax_v = mm.get("longitude_max")
        ymax_v = mm.get("latitude_max")
        if any(v is None for v in (xmin_v, ymin_v, xmax_v, ymax_v)):
            raise RuntimeError(
                "La capa no contiene píxeles segmentados/válidos dentro del área seleccionada."
            )

        mid_lat = (float(ymin_v) + float(ymax_v)) * 0.5
        cos_lat = max(0.15, math.cos(math.radians(mid_lat)))
        pad_lat = max(0.001, (scan_scale * 3.0) / 111320.0)
        pad_lon = pad_lat / cos_lat
        tx0 = max(float(rect_4326.xMinimum()), float(xmin_v) - pad_lon)
        ty0 = max(float(rect_4326.yMinimum()), float(ymin_v) - pad_lat)
        tx1 = min(float(rect_4326.xMaximum()), float(xmax_v) + pad_lon)
        ty1 = min(float(rect_4326.yMaximum()), float(ymax_v) + pad_lat)
        tight = QgsRectangle(tx0, ty0, tx1, ty1)

        orig_area = max(1e-12, rect_4326.width() * rect_4326.height())
        tight_area = max(0.0, tight.width() * tight.height())
        red_pct = max(0.0, (1.0 - tight_area / orig_area) * 100.0)
        if log_fn and red_pct >= 1.0:
            log_fn(
                f"  Recorte automático al área segmentada: reducción de {red_pct:.1f}% "
                "del rectángulo de descarga."
            )
        return tight

    @staticmethod
    def _prune_empty_tiles_gee(
        ee_module,
        ee_img,
        tiles: List[Tuple[float, float, float, float]],
        scale: float,
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> List[Tuple[float, float, float, float]]:
        """Descarta teselas que no contienen ningún píxel válido/segmentado en GEE."""
        if len(tiles) <= 2:
            return tiles
        try:
            feats = [
                ee_module.Feature(
                    ee_module.Geometry.Rectangle(
                        [t[0], t[1], t[2], t[3]], proj="EPSG:4326", geodesic=False
                    ),
                    {"tid": idx},
                )
                for idx, t in enumerate(tiles)
            ]
            tile_fc = ee_module.FeatureCollection(feats)
            valid_ids = (
                ee_img.select(0)
                .mask()
                .gt(0)
                .rename("v")
                .reduceRegions(
                    collection=tile_fc,
                    reducer=ee_module.Reducer.anyNonZero(),
                    scale=max(float(scale), 20.0),
                    tileScale=4,
                )
                .filter(ee_module.Filter.eq("any", 1))
                .aggregate_array("tid")
                .getInfo()
                or []
            )
            id_set = {int(i) for i in valid_ids}
            kept = [t for idx, t in enumerate(tiles) if idx in id_set]
            if kept:
                skipped = len(tiles) - len(kept)
                if log_fn and skipped > 0:
                    log_fn(
                        f"  Teselas vacías omitidas (sin píxeles segmentados): "
                        f"{skipped}/{len(tiles)}"
                    )
                return kept
            return tiles
        except Exception:
            return tiles

    @staticmethod
    def estimate_export_tiles(
        rect_4326: QgsRectangle,
        scale: float,
        n_bands: int = 1,
        bytes_per_band: int = 4,
    ) -> Tuple[int, float]:
        """Estima cantidad de teselas y tamaño aproximado sin comprimir (MB)."""
        tiles = RasterExporter._tile_rect(rect_4326, scale, n_bands, bytes_per_band)
        mid_lat = (rect_4326.yMinimum() + rect_4326.yMaximum()) * 0.5
        cos_lat = max(0.15, math.cos(math.radians(mid_lat)))
        width_m = rect_4326.width() * 111320.0 * cos_lat
        height_m = rect_4326.height() * 111320.0
        n_px = max(1.0, (width_m / max(1.0, scale)) * (height_m / max(1.0, scale)))
        approx_mb = (n_px * n_bands * bytes_per_band) / (1024.0 * 1024.0)
        return len(tiles), approx_mb

    @staticmethod
    def _prepare_export_image(
        ee_module,
        ee_img,
        vis_params: dict,
        mode: str = "raw",
        aoi_ee=None,
    ) -> Tuple[object, int, int, Optional[float]]:
        """Prepara ee.Image en modo científico `raw` (Float32 NoData=-9999) o visual `rgba`."""
        img = ee_img.clip(aoi_ee) if aoi_ee is not None else ee_img
        if mode == "rgba":
            vis = img.visualize(**(vis_params or {}))
            alpha = (
                img.select(0)
                .mask()
                .gt(0)
                .multiply(255)
                .toByte()
                .rename("alpha")
            )
            out_img = ee_module.Image.cat([vis, alpha]).toByte()
            return out_img, 4, 1, None

        # Modo científico real (Float32): seleccionar solo bandas visualizadas si existen
        bands = (vis_params or {}).get("bands")
        if isinstance(bands, list) and bands:
            img = img.select(bands)
            n_bands = len(bands)
        else:
            n_bands = 1

        # sameFootprint=False es CRÍTICO para que los píxeles fuera del polígono/recorte
        # reciban NoData (-9999) y no 0.0 (ERR-008).
        out_img = img.toFloat().unmask(EXPORT_NODATA, False)
        return out_img, n_bands, 4, EXPORT_NODATA

    def _download_single_tile(
        self,
        ee_module,
        out_img,
        tile: Tuple[float, float, float, float],
        scale: float,
        crs_authid: str,
        tile_path: str,
        log_fn: Optional[Callable[[str], None]] = None,
        tag: str = "",
    ) -> str:
        x0, y0, x1, y1 = tile
        region = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
        params = {
            "image": out_img,
            "scale": float(scale),
            "crs": crs_authid,
            "region": region,
            "format": "GEO_TIFF",
        }
        max_retries = len(_RETRY_BACKOFF_SECS)
        for attempt in range(max_retries + 1):
            download_id = ee_module.data.getDownloadId(params)
            url = ee_module.data.makeDownloadUrl(download_id)
            with requests.get(url, stream=True, timeout=(15, 240)) as resp:
                if resp.status_code != 200:
                    msg = _extract_gee_error(resp)
                    if resp.status_code in _TRANSIENT_HTTP_STATUSES and attempt < max_retries:
                        delay = _RETRY_BACKOFF_SECS[attempt]
                        if log_fn:
                            lbl = f"tesela {tag} " if tag else ""
                            log_fn(
                                f"  Respuesta transitoria ({resp.status_code}) en {lbl}"
                                f"→ reintentando en {delay:.0f} s "
                                f"({attempt + 1}/{max_retries})..."
                            )
                        time.sleep(delay)
                        continue
                    if _is_recoverable_tile_error(resp.status_code, msg):
                        raise _TileMemoryError(msg)
                    raise RuntimeError(msg)
                with open(tile_path, "wb") as fh:
                    for chunk in resp.iter_content(chunk_size=512 * 1024):
                        if chunk:
                            fh.write(chunk)
                return tile_path
        raise RuntimeError("No se pudo descargar la tesela tras reintentos.")

    def _download_tile_adaptive(
        self,
        ee_module,
        out_img,
        tile: Tuple[float, float, float, float],
        scale: float,
        crs_authid: str,
        tmpdir: str,
        tag: str,
        depth: int = 0,
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> List[str]:
        """Descarga una tesela; si GEE devuelve límite de memoria/tamaño, subdivide en 2x2."""
        tpath = os.path.join(tmpdir, f"tile_{tag}.tif")
        try:
            self._download_single_tile(
                ee_module,
                out_img,
                tile,
                scale,
                crs_authid,
                tpath,
                log_fn=log_fn,
                tag=tag,
            )
            return [tpath]
        except _TileMemoryError as exc:
            if depth >= MAX_QUAD_SPLIT_DEPTH:
                raise RuntimeError(
                    f"{exc}. Reduzca el AOI, aumente la resolución (ej. 20–30 m) "
                    "o exporte hacia Google Drive."
                ) from exc
            if os.path.exists(tpath):
                try:
                    os.remove(tpath)
                except OSError as exc:
                    _LOG.debug("No se pudo eliminar tesela temporal %s: %s", tpath, exc)
            if log_fn:
                log_fn(
                    f"  Subdividiendo tesela {tag} en 2x2 por límite de memoria GEE "
                    f"(nivel {depth + 1})..."
                )
            x0, y0, x1, y1 = tile
            mx = (x0 + x1) * 0.5
            my = (y0 + y1) * 0.5
            quads = [
                (x0, y0, mx, my),
                (mx, y0, x1, my),
                (x0, my, mx, y1),
                (mx, my, x1, y1),
            ]
            paths: List[str] = []
            for q_idx, q in enumerate(quads, start=1):
                paths.extend(
                    self._download_tile_adaptive(
                        ee_module,
                        out_img,
                        q,
                        scale,
                        crs_authid,
                        tmpdir,
                        f"{tag}_q{q_idx}",
                        depth=depth + 1,
                        log_fn=log_fn,
                    )
                )
            return paths

    def export_to_geotiff_payload(
        self,
        layer_info: dict,
        rect_4326: QgsRectangle,
        out_path: str,
        scale: float = 10.0,
        crs_authid: str = "EPSG:32717",
        mode: str = "raw",
        aoi_ee_geojson: Optional[dict] = None,
        aoi_wkt_4326: Optional[str] = None,
        crop_to_valid: bool = True,
        max_workers: int = DEFAULT_MAX_WORKERS,
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> dict:
        """Descarga la capa GEE a un GeoTIFF comprimido LZW (seguro para QThread)."""
        ee = self.gee.ensure_ee_imported()
        if not self.gee.is_initialized():
            raise RuntimeError("GEE no está conectado. Pulse 'Conectar GEE' primero.")

        out_dir = os.path.dirname(os.path.abspath(out_path))
        os.makedirs(out_dir, exist_ok=True)

        vis_params = layer_info.get("vis_params") or {}
        is_binary = is_binary_mask_vis(vis_params)
        ee_img = ee.deserializer.fromJSON(layer_info["ee_json"])
        aoi_ee = ee.Geometry(aoi_ee_geojson) if aoi_ee_geojson else None
        out_img, n_bands, b_per_band, nodata_val = self._prepare_export_image(
            ee, ee_img, vis_params, mode=mode, aoi_ee=aoi_ee
        )

        work_rect = rect_4326
        if crop_to_valid and is_binary:
            work_rect = self._tighten_rect_to_valid_pixels(
                ee, ee_img, rect_4326, scale=scale, aoi_ee=aoi_ee, log_fn=log_fn
            )

        raw_tiles = self._tile_rect(
            work_rect, scale=scale, n_bands=n_bands, bytes_per_band=b_per_band
        )
        tiles = self._filter_tiles_by_aoi(raw_tiles, aoi_wkt_4326)
        if crop_to_valid and is_binary and len(tiles) > 2:
            tiles = self._prune_empty_tiles_gee(
                ee, ee_img, tiles, scale=scale, log_fn=log_fn
            )
        pruned = len(raw_tiles) - len(tiles)
        _, approx_mb = self.estimate_export_tiles(
            work_rect, scale=scale, n_bands=n_bands, bytes_per_band=b_per_band
        )
        if log_fn:
            extra = f" ({pruned} exteriores omitidas)" if pruned > 0 else ""
            log_fn(
                f"Exportando '{layer_info['name']}' [{mode.upper()}, {scale:.0f} m, {crs_authid}] "
                f"en {len(tiles)} tesela(s){extra} (≈ {approx_mb:.1f} MB sin comprimir)..."
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            tile_paths: List[str] = []
            if len(tiles) == 1:
                tile_paths.extend(
                    self._download_tile_adaptive(
                        ee, out_img, tiles[0], scale, crs_authid, tmpdir, "1", log_fn=log_fn
                    )
                )
                if log_fn:
                    log_fn("  Tesela 1/1 descargada.")
            else:
                workers = max(1, min(int(max_workers), len(tiles)))
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    future_map = {
                        ex.submit(
                            self._download_tile_adaptive,
                            ee,
                            out_img,
                            tile,
                            scale,
                            crs_authid,
                            tmpdir,
                            str(idx),
                            0,
                            log_fn,
                        ): idx
                        for idx, tile in enumerate(tiles, start=1)
                    }
                    done_count = 0
                    for fut in as_completed(future_map):
                        sub_paths = fut.result()  # propaga cualquier excepción
                        tile_paths.extend(sub_paths)
                        done_count += 1
                        if log_fn:
                            log_fn(f"  Tesela {done_count}/{len(tiles)} descargada.")

            if log_fn:
                log_fn("Ensamblando y comprimiendo GeoTIFF final (LZW)...")

            translate_kwargs = {
                "format": "GTiff",
                "creationOptions": ["COMPRESS=LZW", "TILED=YES", "BIGTIFF=IF_SAFER"],
            }
            if nodata_val is not None:
                translate_kwargs["noData"] = nodata_val

            if len(tile_paths) == 1:
                ds = gdal.Translate(
                    out_path,
                    tile_paths[0],
                    options=gdal.TranslateOptions(**translate_kwargs),
                )
                ds = None
            else:
                vrt_path = os.path.join(tmpdir, "merged.vrt")
                vrt_opts = (
                    gdal.BuildVRTOptions(srcNodata=nodata_val, VRTNodata=nodata_val)
                    if nodata_val is not None
                    else gdal.BuildVRTOptions(VRTNodata=0)
                )
                vrt = gdal.BuildVRT(vrt_path, sorted(tile_paths), options=vrt_opts)
                ds = gdal.Translate(
                    out_path,
                    vrt,
                    options=gdal.TranslateOptions(**translate_kwargs),
                )
                ds = None
                vrt = None

        size_kb = os.path.getsize(out_path) / 1024.0
        return {
            "dest": "local",
            "out_path": out_path,
            "layer_name": os.path.splitext(os.path.basename(out_path))[0],
            "mode": mode,
            "vis_params": vis_params,
            "scale": float(scale),
            "crs": crs_authid,
            "n_tiles": len(tiles),
            "n_subtiles": len(tile_paths),
            "pruned_tiles": pruned,
            "cropped_to_valid": bool(crop_to_valid and is_binary),
            "size_kb": size_kb,
        }

    def export_to_drive_payload(
        self,
        layer_info: dict,
        rect_4326: QgsRectangle,
        folder: str = "RS_World_Exports",
        file_prefix: str = "",
        scale: float = 10.0,
        crs_authid: str = "EPSG:32717",
        mode: str = "raw",
        aoi_ee_geojson: Optional[dict] = None,
        crop_to_valid: bool = True,
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> dict:
        """Lanza una tarea de exportación GeoTIFF en Google Drive (ideal para áreas muy grandes)."""
        ee = self.gee.ensure_ee_imported()
        if not self.gee.is_initialized():
            raise RuntimeError("GEE no está conectado. Pulse 'Conectar GEE' primero.")

        vis_params = layer_info.get("vis_params") or {}
        ee_img = ee.deserializer.fromJSON(layer_info["ee_json"])
        aoi_ee = ee.Geometry(aoi_ee_geojson) if aoi_ee_geojson else None
        out_img, _, _, _ = self._prepare_export_image(
            ee, ee_img, vis_params, mode=mode, aoi_ee=aoi_ee
        )
        if crop_to_valid and is_binary_mask_vis(vis_params):
            work_rect = self._tighten_rect_to_valid_pixels(
                ee, ee_img, rect_4326, scale=scale, aoi_ee=aoi_ee, log_fn=log_fn
            )
            tight_geom = ee.Geometry.Rectangle(
                [
                    float(work_rect.xMinimum()),
                    float(work_rect.yMinimum()),
                    float(work_rect.xMaximum()),
                    float(work_rect.yMaximum()),
                ],
                proj="EPSG:4326",
                geodesic=False,
            )
            region = aoi_ee.intersection(tight_geom, 1) if aoi_ee is not None else tight_geom
        else:
            region = (
                aoi_ee
                if aoi_ee is not None
                else ee.Geometry.Rectangle(
                    [
                        float(rect_4326.xMinimum()),
                        float(rect_4326.yMinimum()),
                        float(rect_4326.xMaximum()),
                        float(rect_4326.yMaximum()),
                    ],
                    proj="EPSG:4326",
                    geodesic=False,
                )
            )

        safe_prefix = _sanitize_filename(file_prefix or layer_info["name"])
        safe_desc = safe_prefix[:60]
        clean_folder = (folder or "RS_World_Exports").strip()

        if log_fn:
            log_fn(
                f"Iniciando tarea en Google Drive: '{clean_folder}/{safe_prefix}.tif' "
                f"[{scale:.0f} m, {crs_authid}]..."
            )
        task = ee.batch.Export.image.toDrive(
            image=out_img,
            description=safe_desc,
            folder=clean_folder,
            fileNamePrefix=safe_prefix,
            region=region,
            scale=float(scale),
            crs=crs_authid,
            maxPixels=1e13,
            fileFormat="GeoTIFF",
        )
        task.start()
        return {
            "dest": "drive",
            "task_id": getattr(task, "id", "") or "",
            "description": safe_desc,
            "folder": clean_folder,
            "prefix": safe_prefix,
            "scale": float(scale),
            "crs": crs_authid,
            "mode": mode,
        }
