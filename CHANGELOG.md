# Registro de Cambios y Seguimiento de Errores — RS World

Todos los cambios relevantes, correcciones de errores y mejoras de rendimiento del complemento **RS World (Remote Sensing World)** para QGIS se documentan en este archivo.

---

## Seguimiento de errores conocidos y resueltos

| ID | Versión afectada | Versión corregida | Síntoma reportado | Causa raíz técnica | Solución aplicada |
|---|---|---|---|---|---|
| `ERR-001` | `v2.0.0` | `v2.0.1` | *"Error RGB: GEE no está conectado. Pulse 'Conectar GEE' primero"* aun cuando la barra de estado mostraba `Conectado a GEE (pedroinca19)`. | `earthengine-api` `v1.x` (incluida en `ee_plugin/extlibs`) eliminó el atributo interno `ee.data._credentials` en favor de la función pública `ee.data.is_initialized()`. | `GEEManager.is_initialized()` ahora consulta `ee.data.is_initialized()` con compatibilidad retroactiva para `v0.1.x` y `v1.x+`. |
| `ERR-002` | `v2.0.0` | `v2.0.1` | `EEException: Invalid GeoJSON geometry` al cargar shapefiles o capas de entrenamiento con dimensiones 3D/4D (`PolygonZ`, `MultiPolygonZM`, `PointZ`). | `ee.Geometry()` exige coordenadas estrictamente 2D (`[lon, lat]`). | Se creó `qgs_geom_to_2d_geojson()` para descartar `Z`/`M`, segmentar curvas, reparar geometrías inválidas y truncar tuplas a 2D en todos los módulos. |
| `ERR-003` | `v2.0.0` – `v2.0.1` | `v2.1.0` | En la pestaña **5. Cambios** (`2023 → 2024`), la capa `Cambio_Detectado_2023_2024` dibujaba únicamente una línea roja delgada en el perímetro del polígono AOI y dejaba el interior vacío. | Doble factor: (1) `.clip(aoi)` se aplicaba *antes* de `ee.Reducer.sum()`, que por defecto pondera por máscara fraccional `m ∈ (0, 1)` en los bordes diagonales, inflando `1 − m·(u₁·u₂)` a `0.30–0.99`; (2) en años consecutivos (`2023→2024`), la deriva coseno real tiene `p50=0.032` y `p98=0.069`, por lo que el umbral `0.25` ocultaba >99.9% del interior. | Mosaicos sin recorte previo (`clip_to_aoi=False`), reducciones con **`ee.Reducer.sum().unweighted()`**, máscara binaria interior estricta (`hard_aoi_mask`), umbral por defecto ajustado (`0.08` coseno / `0.35` euclidiana), percentiles `[2, 50, 95, 98]` y opción **Auto-umbral (Percentil 95)**. |
| `ERR-004` | `v2.0.0` – `v2.0.1` | `v2.1.0` | La interfaz de QGIS se congelaba 1–2 minutos al ejecutar consultas en GEE antes de aparecer la capa resultante. | Las llamadas de red síncronas (`.getInfo()`, `getMapId()`) corrían en el hilo principal de Qt y `reduceRegion` usaba escala fija `10 m` para resúmenes de área de AOIs grandes (~1,000+ km²). | Motor asíncrono **`GEEWorkerThread (QThread)`** con streaming de logs y botón **Cancelar** + `adaptive_summary_scale()` (`10/20/30/60 m` solo para estadísticas/áreas, preservando **10 m nativos** en capas y muestreo) y `tileScale=4`. |
| `ERR-005` | `v2.0.0` – `v2.2.0` | `v2.3.0` | Al hacer clic derecho en una capa ráster de RS World y usar *Exportar → Guardar como...* en QGIS aparecía **`No se puede escribir el ráster. Código de error: proveedor destino`**. | Las capas generadas en streaming usan el proveedor `"wms"` (teselas XYZ RGB de visualización), el cual no admite el controlador GDAL de exportación ráster cruda de QGIS. | Nueva pestaña **`7. Exportar`** ([`rs_world/core/raster_exporter.py`](rs_world/core/raster_exporter.py)) que deserializa el `ee.Image` almacenado en la capa y descarga GeoTIFF reales (LZW) con **teselado paralelo (`ThreadPoolExecutor`, 4 hilos)** en modo **Float32 (`NoData=-9999`)** o **RGBA**, o lanza una tarea a **Google Drive**, manteniendo intacta la velocidad de las pestañas 1–6. |
| `ERR-006` | `v2.3.0` | `v2.3.1` | Al exportar una capa derivada a **10 m** (ej. `Clusters_LVQ` / `Clasif_RF` sobre todo el cantón Riobamba) aparecía **`400 Client Error: Bad Request (...:getPixels)`**. | Mensaje real devuelto por GEE: **`"User memory limit exceeded."`**. Las teselas se calculaban solo según bytes de *salida* (`24 MB / 4 B = ~6.3 M px ≈ 2508×2508 px`), pero cada píxel derivado evalúa **64–128 bandas float64** en servidor (`~3.2 GB`), excediendo el límite de `getPixels`. | Límite seguro de **`MAX_TILE_PIXELS = 900,000` (`~950×950 px`)** y `16 MB`, **poda de teselas exteriores** fuera del polígono AOI (`aoi_wkt_4326`, ~30–40 % más rápido), **subdivisión recursiva automática 2×2** (`_download_tile_adaptive`, hasta 3 niveles) y mensajes de error JSON legibles de GEE. |
| `ERR-007` | `v2.3.1` | `v2.3.2` | Durante exportación GeoTIFF a 10 m aparecía **`GEE HTTP 503: Earth Engine memory capacity exceeded.`** acompañado de `WARNING Petición de red .../tiles/16/... expirada`. | 4 hilos concurrentes (`DEFAULT_MAX_WORKERS = 4`) enviando teselas de `900,000 px` (64+ bandas) saturaban la cuota de memoria concurrente interactiva de GEE, disparando HTTP 503 y contención sobre las teselas XYZ del visor `z=16`; además, los errores 503 no se reintentaban ni activaban subdivisión 2×2. | Concurrencia reducida a **`DEFAULT_MAX_WORKERS = 2`**, teselas ajustadas a **`MAX_TILE_PIXELS = 640,000` (`~800×800 px`)**, **reintentos con backoff exponencial** (`2 s`, `5 s`) para HTTP `429/500/502/503/504` regenerando `getDownloadId`, y detección de `503` / `"capacity"` para subdivisión recursiva 2×2 si el pico persiste. |
| `ERR-008` | `v2.3.0` – `v2.3.2` | `v2.3.3` | Al exportar una máscara binaria (`Segmentacion_*` o `Cambio_Detectado_*`) aparecía un rectángulo rojo sólido **`Clase 0`** fuera del polígono AOI y el archivo incluía toda la extensión vacía. | Doble causa: (1) `ee.Image.unmask(-9999.0)` usaba `sameFootprint=True` por defecto, dejando **`0.0`** en los píxeles fuera de la huella recortada; (2) `gdal.BuildVRT()` no recibía `srcNodata`/`VRTNodata=-9999.0`, rellenando huecos podados con **`0.0`**, y la simbología binaria mapeaba `0` y `1` al mismo color rojo. | **`unmask(-9999, sameFootprint=False)`** + **`BuildVRTOptions(srcNodata=-9999, VRTNodata=-9999)`** (fondo real `NoData` en todo el exterior), leyenda de **1 sola clase** (`Área segmentada (1)`, sin `Clase 0`), **recorte automático al bounding box válido** (`_tighten_rect_to_valid_pixels`) y **poda de teselas vacías** (`_prune_empty_tiles_gee`). También se eliminó el argumento sobrante `aoi_wkt_4326` en la llamada a Google Drive. |
| `ERR-009` | `v2.3.3` | `v2.3.4` | Validación automatizada de `plugins.qgis.org` marcó **10 problemas Bandit `B110`** (`try/except/pass`), **1 Flake8 `F811`** (`ee` redefinido) y **55 incompatibilidades de enums Qt6** (además del carácter `/` en `author`). | Excepciones silenciadas con `pass`, doble `import ee` en `bootstrap_ee_path()`, enums cortos estilo Qt5 (`Qt.RightDockWidgetArea`, `QgsWkbTypes.PolygonGeometry`, etc.) y falta de `supportsQt6=True` en `metadata.txt`. | Reemplazados todos los `except ...: pass` por `logging.debug()` (**10 → 0**), `importlib.import_module("ee")` (**`F811` 1 → 0**), migrados todos los enums a sintaxis **Qt6 compatible con Qt5/QGIS 3.22–3.44** (**55 → 0**), `tempfile.mkdtemp()` para GeoJSON vectorizados, `supportsQt6=True`, `author=Pedro Inca - Geo-DASST` y permisos ZIP `0644`. |

---

## Historial de versiones

### `v2.3.4` — 2026-12-24
- **Compliance (`ERR-009` — `plugins.qgis.org`):** Corrección completa de los 3 escáneres oficiales sin usar `.bandit` ni `# nosec` (para obtener estado limpio **`Validated`**):
  - **Bandit `B110` (10 → 0):** todos los `except ...: pass` reemplazados por registro con `logging.getLogger(__name__).debug(...)`; endurecido `B112` (log antes de `continue`) y `B108` (`tempfile.mkdtemp(prefix="rs_world_")`).
  - **Flake8 `F811` (1 → 0):** reemplazado doble `import ee` en `bootstrap_ee_path()` por `importlib.import_module("ee")`.
  - **Qt6 Check (55 → 0):** migrados todos los enums de PyQt5/PyQGIS a enums con ámbito Qt6 (100 % compatibles con QGIS `3.22+` / `3.44.16` Qt5 y QGIS 4 Qt6) + añadido `supportsQt6=True` en `metadata.txt`.
  - **File Analysis:** `rs_world.zip` generado explícitamente con permisos UNIX no ejecutables `0644`.

### `v2.3.3` — 2026-12-24
- **Fix / Perf (`ERR-008`):** Corregido el artefacto de fondo rojo **`Clase 0`** en exportaciones GeoTIFF multi-tesela de máscaras binarias (`Segmentacion_*`, `Cambio_Detectado_*`) y acelerada su exportación (sin afectar pestañas `1` a `6`).
  - `ee.Image.unmask(-9999.0, False)` (`sameFootprint=False`) y `gdal.BuildVRT` con `srcNodata` / `VRTNodata` a `-9999.0` (en `raw`) o `0` (en `rgba`), evitando valores `0.0` fantasma fuera del polígono recortado o en huecos podados.
  - Nueva detección `is_binary_mask_vis()` para renderizar únicamente **`Área segmentada (1)`** en QGIS (sin `Clase 0` en la leyenda).
  - Nueva opción activa por defecto **"Exportar solo el área segmentada / válida (más rápido, sin Clase 0)"**: ajusta el rectángulo al área con píxeles detectados en GEE (`pixelLonLat` + `minMax`) y omite teselas vacías (`reduceRegions` + `anyNonZero`), tanto en descarga local como en Google Drive.
  - Corrección menor en `main_dock.py`: se retiró el argumento no admitido `aoi_wkt_4326` en la llamada a `export_to_drive_payload`.

### `v2.3.2` — 2026-12-24
- **Fix (`ERR-007`):** Mitigación del error **`GEE HTTP 503: Earth Engine memory capacity exceeded.`** y del aviso de expiración de teselas XYZ (`z=16`) durante exportaciones GeoTIFF intensivas en el módulo `7. Exportar` (sin alterar la velocidad de las pestañas `1` a `6`).
  - Concurrencia ajustada de `4` a **`2` hilos** (`DEFAULT_MAX_WORKERS = 2`) y tamaño máximo de tesela reducido de `900,000` a **`640,000 px`** (`~800×800 px`).
  - Reintentos automáticos con **backoff exponencial (`2 s`, `5 s`)** para respuestas transitorias HTTP `429/500/502/503/504`, regenerando `getDownloadId` limpiamente en cada intento.
  - Subdivisión recursiva automática **2×2** habilitada ante errores `HTTP 503` / `"capacity"` persistentes.

### `v2.3.1` — 2026-12-24
- **Fix (`ERR-006`):** Corregido el error **`400 Bad Request (:getPixels)` / `"User memory limit exceeded."`** al exportar capas derivadas de 64–128 bandas a **10 m** en AOIs extensos como el cantón Riobamba.
  - Teselas limitadas a **`MAX_TILE_PIXELS = 900,000`** (`~950×950 px`) y `16 MB`.
  - Poda automática de teselas exteriores que no intersectan el polígono AOI (`aoi_wkt_4326`).
  - Subdivisión recursiva automática **2×2** ante errores de memoria/tamaño en GEE (`max_depth=3`).
  - Extracción legible del mensaje JSON de error devuelto por GEE en lugar de la URL cruda.

### `v2.3.0` — 2026-12-24
- **Fix / Feat (`ERR-005` — Pestaña `7. Exportar`):** Nuevo exportador nativo de capas ráster (`rs_world/core/raster_exporter.py`) para guardar cualquier capa RS World / GEE como **GeoTIFF local comprimido LZW** (descarga paralela de teselas en `QThread`) en modo **Datos científicos (`Float32`, `NoData=-9999`)** o **Imagen visualizada (`RGBA` 8-bit)**, o enviarla a **Google Drive** para áreas extensas.
- **UX:** Selección de resolución (`10–1000 m`), CRS de salida (predeterminado al CRS del proyecto QGIS, ej. `EPSG:32717`), recorte por AOI activo o extensión propia de la capa (`rs-world-aoi-4326`), y aplicación automática de paleta pseudocolor fiel al cargar el GeoTIFF local de 1 banda.
- **Perf:** Cero impacto en la velocidad de ejecución de las pestañas `1` a `6` (mantiene optimizaciones de Riobamba).

### `v2.2.0` — 2026-12-24
- **Compliance (`plugins.qgis.org`):** Carpeta raíz renombrada de `RS World` a **`rs_world`** (ASCII sin espacios) y paquete **`rs_world.zip`**; `metadata.txt` incluye campo `changelog=`, declaración explícita de conexión a Google Earth Engine y dependencias Python puras; `LICENSE` (sin extensión) y `README.md` incluidos dentro de `rs_world/`.
- **Feat (Tab 1 — PCA automático):** Nuevo botón **"Cargar composición PCA automática (PC1–PC3)"** (SVD híbrido NumPy + proyección no ponderada en GEE) reportando `%` de varianza explicada por cada componente principal.
- **Feat (Tab 3 — Validación de precisión):** Evaluación opcional **Holdout 70/30** (activa por defecto) en clasificación supervisada reportando **Overall Accuracy (OA %)**, **Kappa (κ)**, **Producer's Accuracy (PA %)**, **User's Accuracy (UA %)** y **F1-Score por clase** antes de entrenar el mapa final con el 100% de muestras.
- **Feat (Reportes HTML):** Botones **"Exportar reporte HTML"** y **"Limpiar"** en el panel de resultados para guardar un reporte HTML5 autocontenido de toda la sesión.

### `v2.1.0` — 2026-12-24
- **Fix (`ERR-003`):** Eliminado artefacto de borde en **Detección de Cambios**, **Similitud** y **Ridge** usando mosaicos sin recorte previo y sumas no ponderadas (`unweighted()`).
- **Fix (`ERR-003`):** Umbrales iniciales calibrados en Tab 5 (`0.08` coseno / `0.35` euclidiana), cambio automático al alternar métrica, percentiles `[2, 50, 95, 98]` en log y casilla **Auto-umbral (Percentil 95 del AOI)**.
- **Perf (`ERR-004`):** Ejecución en segundo plano mediante `QThread` (`RS World/core/worker.py`) con botón **Cancelar** y `prepare_ee_layer_spec()` / `materialize_ee_layer_spec()`.
- **Perf (`ERR-004`):** Escala adaptativa de resúmenes y `tileScale=4` para reducir drásticamente los tiempos de cálculo en AOIs extensos sin comprometer los mapas de 10 m.
- **UI:** Encabezado principal simplificado a `Geo-DASST  •  v2.1.0` (el nombre completo del autor permanece en `metadata.txt` y en el Administrador de Complementos de QGIS).
- **Docs:** Guía de usuario completa en PDF (`docs/Guia_de_Usuario_RS_World.pdf`) y registro formal de errores (`CHANGELOG.md`).

### `v2.0.1` — 2026-12-23
- **Fix (`ERR-001`):** Compatibilidad con `ee.data.is_initialized()` para `earthengine-api v1.x+`.
- **Fix (`ERR-002`):** Limpieza automática de coordenadas 3D/4D (`Z`/`M`) en `qgs_geom_to_2d_geojson()`.

### `v2.0.0` — 2026-12-23
- Reestructuración completa de **RS World** enfocada 100 % en **Google Satellite Embeddings (`GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL`)**.
- Integración de 6 módulos: Explorador RGB, Búsqueda de Similitud, Clasificación *Low-Shot*, Clustering Weka, Detección de Cambios y Regresión con Estaciones en Tierra (*Alvarez et al., 2025*).
- Licencia actualizada a **GNU GPL v3.0 o posterior (`GPL-3.0-or-later`)** y publicación en GitHub.
