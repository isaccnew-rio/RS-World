# -*- coding: utf-8 -*-
"""Punto de entrada del plugin GEE LST & Satellite Embeddings para QGIS."""

from .core.gee_manager import bootstrap_ee_path


def classFactory(iface):  # pylint: disable=invalid-name
    """Instancia el plugin dentro de QGIS."""
    bootstrap_ee_path()
    from .plugin import GeeLstEmbeddingPlugin

    return GeeLstEmbeddingPlugin(iface)
