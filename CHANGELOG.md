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

---

## Historial de versiones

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
