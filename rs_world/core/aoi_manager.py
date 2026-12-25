# -*- coding: utf-8 -*-
"""Gestión del área de estudio (AOI): vista actual, coordenadas/rectángulo o vector."""

import json
import os
from dataclasses import dataclass
from typing import List, Optional

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
    QgsSimpleFillSymbolLayer,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.gui import QgsMapTool, QgsRubberBand
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor

MODE_CANVAS = "canvas"
MODE_COORDS = "coords"
MODE_VECTOR = "vector"
AOI_PREVIEW_NAME = "Área_de_Estudio_AOI"


def _flatten_coords_2d(coords):
    """Recorta recursivamente coordenadas [x, y, ...] a pares 2D [x, y] para GeoJSON de GEE."""
    if isinstance(coords, (list, tuple)) and coords:
        if isinstance(coords[0], (int, float)):
            return [float(coords[0]), float(coords[1])]
        return [_flatten_coords_2d(item) for item in coords]
    return coords


def qgs_geom_to_2d_geojson(geom: QgsGeometry, force_polygon: bool = False) -> dict:
    """Convierte una geometría QGIS (incluyendo Z/ZM/Curved/Collection) a GeoJSON 2D válido para ee.Geometry."""
    g = QgsGeometry(geom)
    if g.isEmpty():
        raise ValueError("La geometría está vacía.")

    if QgsWkbTypes.isCurvedType(g.wkbType()) and g.constGet() is not None:
        g = QgsGeometry(g.constGet().segmentize())

    if g.constGet() is not None:
        abs_geom = g.get()
        if abs_geom is not None:
            abs_geom.dropZValue()
            abs_geom.dropMValue()

    if not g.isGeosValid():
        g = g.makeValid()

    flat_type = QgsWkbTypes.flatType(g.wkbType())
    if force_polygon and (
        g.type() != QgsWkbTypes.GeometryType.PolygonGeometry
        or flat_type == QgsWkbTypes.Type.GeometryCollection
    ):
        g = g.convertToType(QgsWkbTypes.GeometryType.PolygonGeometry, True)

    geojson = json.loads(g.asJson())
    if "coordinates" in geojson:
        geojson["coordinates"] = _flatten_coords_2d(geojson["coordinates"])
    elif geojson.get("type") == "GeometryCollection" and "geometries" in geojson:
        for sub in geojson["geometries"]:
            if "coordinates" in sub:
                sub["coordinates"] = _flatten_coords_2d(sub["coordinates"])
    return geojson


@dataclass
class AOIResult:
    """Representación unificada del área de estudio en CRS fuente y EPSG:4326."""

    geometry_source: QgsGeometry
    source_crs: QgsCoordinateReferenceSystem
    geometry_4326: QgsGeometry
    rect_4326: QgsRectangle
    is_bbox: bool
    label: str = "AOI"

    def to_ee_geometry(self, ee_module, max_vertices: int = 1500):
        """Convierte el AOI a `ee.Geometry` (siempre en EPSG:4326)."""
        if self.is_bbox:
            return ee_module.Geometry.Rectangle(
                [
                    self.rect_4326.xMinimum(),
                    self.rect_4326.yMinimum(),
                    self.rect_4326.xMaximum(),
                    self.rect_4326.yMaximum(),
                ],
                proj="EPSG:4326",
                geodesic=False,
            )

        geom = QgsGeometry(self.geometry_4326)
        if geom.constGet() is not None:
            abs_geom = geom.get()
            if abs_geom is not None:
                abs_geom.dropZValue()
                abs_geom.dropMValue()

        if geom.isMultipart():
            n_verts = sum(len(ring) for poly in geom.asMultiPolygon() for ring in poly)
        else:
            n_verts = sum(len(ring) for ring in geom.asPolygon())

        if n_verts > max_vertices:
            geom = geom.simplify(0.0001)  # ~11 m en EPSG:4326
            n_verts2 = (
                sum(len(ring) for poly in geom.asMultiPolygon() for ring in poly)
                if geom.isMultipart()
                else sum(len(ring) for ring in geom.asPolygon())
            )
            if n_verts2 > max_vertices:
                geom = geom.simplify(0.0003)  # ~33 m en EPSG:4326

        geojson = qgs_geom_to_2d_geojson(geom, force_polygon=True)
        return ee_module.Geometry(geojson)

    def to_crs_geometry(
        self, target_crs: QgsCoordinateReferenceSystem
    ) -> QgsGeometry:
        """Transforma la geometría del AOI a cualquier CRS destino."""
        geom = QgsGeometry(self.geometry_source)
        if (
            self.source_crs.isValid()
            and target_crs.isValid()
            and self.source_crs != target_crs
        ):
            xform = QgsCoordinateTransform(
                self.source_crs, target_crs, QgsProject.instance()
            )
            geom.transform(xform)
        return geom

    def approx_area_km2(self) -> float:
        """Estimación rápida del área en km² (usando proyección Web Mercator)."""
        try:
            crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
            crs_utm_like = QgsCoordinateReferenceSystem("EPSG:3857")
            g = QgsGeometry(self.geometry_4326)
            xform = QgsCoordinateTransform(
                crs_4326, crs_utm_like, QgsProject.instance()
            )
            g.transform(xform)
            lat_rad = abs(self.rect_4326.center().y()) * 3.141592653589793 / 180.0
            import math

            scale_corr = math.cos(lat_rad) ** 2
            return (g.area() * scale_corr) / 1e6
        except Exception:
            return 0.0


class CanvasRectMapTool(QgsMapTool):
    """Herramienta interactiva para dibujar un rectángulo AOI sobre el mapa de QGIS."""

    rectangle_drawn = pyqtSignal(QgsRectangle, QgsCoordinateReferenceSystem)

    def __init__(self, canvas) -> None:
        super().__init__(canvas)
        self.canvas = canvas
        self.rubber_band = QgsRubberBand(canvas, QgsWkbTypes.GeometryType.PolygonGeometry)
        self.rubber_band.setColor(QColor(249, 115, 22, 220))
        self.rubber_band.setFillColor(QColor(249, 115, 22, 45))
        self.rubber_band.setWidth(2)
        self._start_point: Optional[QgsPointXY] = None
        self._end_point: Optional[QgsPointXY] = None
        self._is_drawing = False
        self.setCursor(Qt.CursorShape.CrossCursor)

    def canvasPressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._start_point = self.toMapCoordinates(event.pos())
        self._end_point = self._start_point
        self._is_drawing = True
        self._update_rubber_band()

    def canvasMoveEvent(self, event) -> None:
        if not self._is_drawing or self._start_point is None:
            return
        self._end_point = self.toMapCoordinates(event.pos())
        self._update_rubber_band()

    def canvasReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._is_drawing:
            return
        self._end_point = self.toMapCoordinates(event.pos())
        self._is_drawing = False
        rect = QgsRectangle(self._start_point, self._end_point)
        rect.normalize()
        self.rubber_band.reset(QgsWkbTypes.GeometryType.PolygonGeometry)
        if not rect.isEmpty() and rect.width() > 0 and rect.height() > 0:
            crs = self.canvas.mapSettings().destinationCrs()
            self.rectangle_drawn.emit(rect, crs)

    def deactivate(self) -> None:
        self.rubber_band.reset(QgsWkbTypes.GeometryType.PolygonGeometry)
        super().deactivate()

    def _update_rubber_band(self) -> None:
        self.rubber_band.reset(QgsWkbTypes.GeometryType.PolygonGeometry)
        if self._start_point is None or self._end_point is None:
            return
        rect = QgsRectangle(self._start_point, self._end_point)
        rect.normalize()
        pts = [
            QgsPointXY(rect.xMinimum(), rect.yMinimum()),
            QgsPointXY(rect.xMaximum(), rect.yMinimum()),
            QgsPointXY(rect.xMaximum(), rect.yMaximum()),
            QgsPointXY(rect.xMinimum(), rect.yMaximum()),
            QgsPointXY(rect.xMinimum(), rect.yMinimum()),
        ]
        self.rubber_band.setToGeometry(QgsGeometry.fromPolygonXY([pts]), None)


class AOIManager:
    """Construye y valida áreas de estudio desde vista actual, coordenadas o capa vectorial."""

    @staticmethod
    def _transform_to_4326(
        geom: QgsGeometry, source_crs: QgsCoordinateReferenceSystem
    ) -> QgsGeometry:
        crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
        if not source_crs.isValid():
            raise ValueError("El sistema de coordenadas (CRS) del área no es válido.")
        g4326 = QgsGeometry(geom)
        if source_crs != crs_4326:
            xform = QgsCoordinateTransform(
                source_crs, crs_4326, QgsProject.instance()
            )
            g4326.transform(xform)
        if g4326.isEmpty():
            raise ValueError("La geometría del área de estudio está vacía tras reproyectar.")
        return g4326

    @classmethod
    def from_canvas(cls, canvas) -> AOIResult:
        """Crea un AOI usando la extensión actual del mapa de QGIS."""
        if canvas is None:
            raise ValueError("No hay un lienzo de mapa disponible.")
        rect = canvas.extent()
        if rect is None or rect.isEmpty() or rect.width() <= 0 or rect.height() <= 0:
            raise ValueError("La vista actual del mapa no tiene una extensión válida.")
        crs = canvas.mapSettings().destinationCrs()
        geom_src = QgsGeometry.fromRect(rect)
        geom_4326 = cls._transform_to_4326(geom_src, crs)
        return AOIResult(
            geometry_source=geom_src,
            source_crs=crs,
            geometry_4326=geom_4326,
            rect_4326=geom_4326.boundingBox(),
            is_bbox=True,
            label="Vista actual del mapa",
        )

    @classmethod
    def from_coordinates(
        cls,
        xmin: float,
        ymin: float,
        xmax: float,
        ymax: float,
        crs: QgsCoordinateReferenceSystem,
    ) -> AOIResult:
        """Crea un AOI rectangular desde coordenadas en CRS geográfico o proyectado."""
        if not crs.isValid():
            crs = QgsCoordinateReferenceSystem("EPSG:4326")
        if xmin >= xmax or ymin >= ymax:
            raise ValueError(
                "Coordenadas inválidas: Xmin debe ser menor que Xmax y Ymin menor que Ymax."
            )
        if crs.isGeographic():
            if not (-180.0 <= xmin <= 180.0 and -180.0 <= xmax <= 180.0):
                raise ValueError("La longitud debe estar entre -180 y 180 grados.")
            if not (-90.0 <= ymin <= 90.0 and -90.0 <= ymax <= 90.0):
                raise ValueError("La latitud debe estar entre -90 y 90 grados.")

        rect = QgsRectangle(float(xmin), float(ymin), float(xmax), float(ymax))
        geom_src = QgsGeometry.fromRect(rect)
        geom_4326 = cls._transform_to_4326(geom_src, crs)
        return AOIResult(
            geometry_source=geom_src,
            source_crs=crs,
            geometry_4326=geom_4326,
            rect_4326=geom_4326.boundingBox(),
            is_bbox=True,
            label=f"Coordenadas ({crs.authid()})",
        )

    @classmethod
    def from_vector_layer(
        cls, layer: QgsVectorLayer, selected_only: bool = False
    ) -> AOIResult:
        """Crea un AOI uniendo polígonos de una capa vectorial de QGIS."""
        if layer is None or not layer.isValid():
            raise ValueError("La capa vectorial seleccionada no es válida.")
        if layer.geometryType() != QgsWkbTypes.GeometryType.PolygonGeometry:
            raise ValueError(
                "La capa vectorial del área de estudio debe ser de tipo Polígono."
            )

        feats = layer.selectedFeatures() if selected_only else layer.getFeatures()
        geoms: List[QgsGeometry] = []
        for feat in feats:
            g = feat.geometry()
            if g is not None and not g.isEmpty():
                if not g.isGeosValid():
                    g = g.makeValid()
                geoms.append(g)

        if not geoms:
            raise ValueError(
                "No se encontraron polígonos válidos en la capa vectorial"
                + (" (selección vacía)." if selected_only else ".")
            )

        dissolved = geoms[0] if len(geoms) == 1 else QgsGeometry.unaryUnion(geoms)
        if dissolved is None or dissolved.isEmpty():
            raise ValueError("No se pudo construir la geometría unida del AOI.")

        crs = layer.crs()
        geom_4326 = cls._transform_to_4326(dissolved, crs)
        return AOIResult(
            geometry_source=dissolved,
            source_crs=crs,
            geometry_4326=geom_4326,
            rect_4326=geom_4326.boundingBox(),
            is_bbox=False,
            label=f"Vector: {layer.name()}",
        )

    @classmethod
    def from_vector_file(cls, file_path: str) -> AOIResult:
        """Crea un AOI leyendo un archivo vectorial (.shp, .gpkg, .geojson)."""
        if not file_path or not os.path.isfile(file_path):
            raise ValueError(f"No existe el archivo vectorial: {file_path}")
        name = os.path.splitext(os.path.basename(file_path))[0]
        temp_layer = QgsVectorLayer(file_path, name, "ogr")
        if not temp_layer.isValid():
            raise ValueError(f"No se pudo abrir el archivo vectorial: {file_path}")
        return cls.from_vector_layer(temp_layer, selected_only=False)

    @staticmethod
    def preview_aoi_layer(aoi: AOIResult, zoom_to: bool = True, canvas=None) -> QgsVectorLayer:
        """Muestra o actualiza una capa temporal con el contorno del AOI."""
        for existing in QgsProject.instance().mapLayersByName(AOI_PREVIEW_NAME):
            QgsProject.instance().removeMapLayer(existing.id())

        layer = QgsVectorLayer("Polygon?crs=EPSG:4326", AOI_PREVIEW_NAME, "memory")
        pr = layer.dataProvider()
        from qgis.core import QgsFeature

        feat = QgsFeature()
        feat.setGeometry(aoi.geometry_4326)
        pr.addFeatures([feat])
        layer.updateExtents()

        renderer = layer.renderer()
        if renderer and renderer.symbol():
            sym_layer = renderer.symbol().symbolLayer(0)
            if isinstance(sym_layer, QgsSimpleFillSymbolLayer):
                sym_layer.setFillColor(QColor(249, 115, 22, 25))
                sym_layer.setStrokeColor(QColor(249, 115, 22, 255))
                sym_layer.setStrokeWidth(0.9)
                sym_layer.setStrokeStyle(Qt.PenStyle.DashLine)

        QgsProject.instance().addMapLayer(layer)

        if zoom_to and canvas is not None:
            crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
            crs_dst = canvas.mapSettings().destinationCrs()
            rect = QgsRectangle(aoi.rect_4326)
            if crs_4326 != crs_dst:
                xform = QgsCoordinateTransform(
                    crs_4326, crs_dst, QgsProject.instance()
                )
                rect = xform.transformBoundingBox(rect)
            rect.scale(1.12)
            canvas.setExtent(rect)
            canvas.refresh()

        return layer
