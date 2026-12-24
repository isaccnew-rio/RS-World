# -*- coding: utf-8 -*-
"""Exportador nativo de capas ráster GEE/RS World a GeoTIFF (Float32/RGBA) y Google Drive.

Resuelve ERR-005: las capas en streaming XYZ/WMS de GEE no admiten 'Exportar -> Guardar como...'
nativo de QGIS (error 'proveedor destino'). Este módulo deserializa el ee.Image almacenado en
la capa, descarga teselas en paralelo con LZW y/o lanza tareas a Google Drive sin afectar el
rendimiento de las pestañas 1–6.
"""

import json
import math
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, List, Optional, Tuple

import requests
from osgeo import gdal
from qgis.core import (
    QgsColorRampShader,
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
MAX_TILE_BYTES = 24 * 1024 * 1024
DEFAULT_MAX_WORKERS = 4


def _sanitize_filename(name: str, fallback: str = "RS_World_Export") -> str:
    clean = re.sub(r"[^A-Za-z0-9_\-]+", "_", (name or "").strip()).strip("_")
    return clean[:80] if clean else fallback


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


def apply_vis_palette_to_local_raster(layer: QgsRasterLayer, vis_params: dict) -> None:
    """Aplica al GeoTIFF local de 1 banda una rampa pseudocolor fiel a la capa en la nube."""
    if layer is None or not layer.isValid() or layer.bandCount() != 1:
        return
    palette = (vis_params or {}).get("palette")
    if not palette or not isinstance(palette, list):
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
    is_discrete = n_colors >= 2 and (vmax_f - vmin_f) == float(n_colors - 1) and vmax_f.is_integer() and vmin_f.is_integer()
    ramp.setColorRampType(
        QgsColorRampShader.Exact if is_discrete else QgsColorRampShader.Interpolated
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
    """Exporta capas GEE serializadas a GeoTIFF local (paralelo) o Google Drive."""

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
        max_pixels = max(1, MAX_TILE_BYTES // bpp)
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

        out_img = img.toFloat().unmask(EXPORT_NODATA)
        return out_img, n_bands, 4, EXPORT_NODATA

    def _download_single_tile(
        self,
        ee_module,
        out_img,
        tile: Tuple[float, float, float, float],
        scale: float,
        crs_authid: str,
        tile_path: str,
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
        download_id = ee_module.data.getDownloadId(params)
        url = ee_module.data.makeDownloadUrl(download_id)
        with requests.get(url, stream=True, timeout=(15, 240)) as resp:
            resp.raise_for_status()
            with open(tile_path, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=512 * 1024):
                    if chunk:
                        fh.write(chunk)
        return tile_path

    def export_to_geotiff_payload(
        self,
        layer_info: dict,
        rect_4326: QgsRectangle,
        out_path: str,
        scale: float = 10.0,
        crs_authid: str = "EPSG:32717",
        mode: str = "raw",
        aoi_ee_geojson: Optional[dict] = None,
        max_workers: int = DEFAULT_MAX_WORKERS,
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> dict:
        """Descarga la capa GEE a un GeoTIFF comprimido LZW (seguro para QThread)."""
        ee = self.gee.ensure_ee_imported()
        if not self.gee.is_initialized():
            raise RuntimeError("GEE no está conectado. Pulse 'Conectar GEE' primero.")

        out_dir = os.path.dirname(os.path.abspath(out_path))
        os.makedirs(out_dir, exist_ok=True)

        ee_img = ee.deserializer.fromJSON(layer_info["ee_json"])
        aoi_ee = ee.Geometry(aoi_ee_geojson) if aoi_ee_geojson else None
        out_img, n_bands, b_per_band, nodata_val = self._prepare_export_image(
            ee, ee_img, layer_info.get("vis_params") or {}, mode=mode, aoi_ee=aoi_ee
        )

        tiles = self._tile_rect(rect_4326, scale=scale, n_bands=n_bands, bytes_per_band=b_per_band)
        _, approx_mb = self.estimate_export_tiles(
            rect_4326, scale=scale, n_bands=n_bands, bytes_per_band=b_per_band
        )
        if log_fn:
            log_fn(
                f"Exportando '{layer_info['name']}' [{mode.upper()}, {scale:.0f} m, {crs_authid}] "
                f"en {len(tiles)} tesela(s) (≈ {approx_mb:.1f} MB sin comprimir)..."
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            tile_paths: List[str] = []
            if len(tiles) == 1:
                tpath = os.path.join(tmpdir, "tile_1.tif")
                self._download_single_tile(ee, out_img, tiles[0], scale, crs_authid, tpath)
                tile_paths.append(tpath)
                if log_fn:
                    log_fn("  Tesela 1/1 descargada.")
            else:
                workers = max(1, min(int(max_workers), len(tiles)))
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    future_map = {}
                    for idx, tile in enumerate(tiles, start=1):
                        tpath = os.path.join(tmpdir, f"tile_{idx}.tif")
                        fut = ex.submit(
                            self._download_single_tile,
                            ee,
                            out_img,
                            tile,
                            scale,
                            crs_authid,
                            tpath,
                        )
                        future_map[fut] = (idx, tpath)
                    done_count = 0
                    for fut in as_completed(future_map):
                        _, tpath = future_map[fut]
                        fut.result()  # propaga cualquier excepción
                        tile_paths.append(tpath)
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
                vrt = gdal.BuildVRT(vrt_path, sorted(tile_paths))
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
            "vis_params": layer_info.get("vis_params") or {},
            "scale": float(scale),
            "crs": crs_authid,
            "n_tiles": len(tiles),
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
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> dict:
        """Lanza una tarea de exportación GeoTIFF en Google Drive (ideal para áreas muy grandes)."""
        ee = self.gee.ensure_ee_imported()
        if not self.gee.is_initialized():
            raise RuntimeError("GEE no está conectado. Pulse 'Conectar GEE' primero.")

        ee_img = ee.deserializer.fromJSON(layer_info["ee_json"])
        aoi_ee = ee.Geometry(aoi_ee_geojson) if aoi_ee_geojson else None
        out_img, _, _, _ = self._prepare_export_image(
            ee, ee_img, layer_info.get("vis_params") or {}, mode=mode, aoi_ee=aoi_ee
        )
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
