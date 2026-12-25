# -*- coding: utf-8 -*-
"""Clase principal del plugin RS World (Remote Sensing World)."""

import os
from typing import Optional

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

from .ui.main_dock import RSWorldDock


class GeeLstEmbeddingPlugin:
    """Registra el botón en barra de herramientas, menú Ráster y panel acoplable."""

    def __init__(self, iface) -> None:
        self.iface = iface
        self.plugin_dir = os.path.dirname(os.path.abspath(__file__))
        self.action: Optional[QAction] = None
        self.dock: Optional[RSWorldDock] = None
        self.menu_name = "&RS World"

    def _icon_path(self) -> str:
        png = os.path.join(self.plugin_dir, "icon.png")
        if os.path.isfile(png):
            return png
        return os.path.join(self.plugin_dir, "icon.svg")

    def initGui(self) -> None:  # pylint: disable=invalid-name
        icon = QIcon(self._icon_path())
        self.action = QAction(
            icon, "RS World (Remote Sensing World)", self.iface.mainWindow()
        )
        self.action.setToolTip(
            "Suite GeoAI para Google Satellite Embeddings (AlphaEarth Foundations, 10 m, 64-D)"
        )
        self.action.setCheckable(True)
        self.action.triggered.connect(self.toggle_dock)

        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToRasterMenu(self.menu_name, self.action)

    def _ensure_dock(self) -> RSWorldDock:
        if self.dock is None:
            self.dock = RSWorldDock(self.iface, parent=self.iface.mainWindow())
            self.dock.visibilityChanged.connect(self._on_dock_visibility_changed)
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
        return self.dock

    def _on_dock_visibility_changed(self, visible: bool) -> None:
        if self.action is not None:
            self.action.setChecked(bool(visible))

    def toggle_dock(self, checked: bool = True) -> None:
        dock = self._ensure_dock()
        if checked:
            dock.show()
            dock.raise_()
        else:
            dock.hide()

    def unload(self) -> None:
        if self.action is not None:
            self.iface.removePluginRasterMenu(self.menu_name, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action = None
        if self.dock is not None:
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
