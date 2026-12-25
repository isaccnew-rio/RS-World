# RS World (Remote Sensing World)

![QGIS](https://img.shields.io/badge/QGIS-3.22%2B-589632?logo=qgis&logoColor=white)
![License](https://img.shields.io/badge/Licencia-GPL--3.0--or--later-blue.svg)
![Dataset](https://img.shields.io/badge/AlphaEarth_Foundations-64--D_%7C_10m_(CC--BY_4.0)-0284c7)
![Version](https://img.shields.io/badge/Versión-2.3.4-0f172a)
![Author](https://img.shields.io/badge/Autor-Pedro_Inca_--_Geo--DASST-1e3a8a)

**Suite GeoAI para QGIS enfocada 100 % en Google Satellite Embeddings (`GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL` — AlphaEarth Foundations, resolución espacial de 10 m, 64 dimensiones `A00`–`A63`).**

- **Autor:** Pedro Inca - Geo-DASST (`portador001@gmail.com`)
- **Versión:** `2.3.4`
- **Compatibilidad:** QGIS `3.22+` (verificado en **QGIS `3.44.16-Solothurn`**)
- **Licencia del software:** [GNU GPL v3.0 o posterior (`GPL-3.0-or-later`)](LICENSE) — requerida por compatibilidad con QGIS / PyQGIS.
- **Licencia de los datos:** `CC-BY 4.0` (Google DeepMind / Google Earth Engine — *AlphaEarth Foundations*).
- **Documentación PDF:** [📘 Guía de Usuario Completa (`Guia_de_Usuario_RS_World.pdf`)](docs/Guia_de_Usuario_RS_World.pdf)
- **Historial y errores:** [🛠️ Registro de cambios y seguimiento de errores (`CHANGELOG.md`)](CHANGELOG.md)
- **Repositorio oficial:** https://github.com/isaccnew-rio/RS-World

---

## Descarga e instalación en QGIS

### Opción 1 — Descarga directa de `rs_world.zip` (recomendado, 1 clic)

1. Descarga el paquete compilado del complemento (compatible con `plugins.qgis.org`):
   - **[⬇️ Descargar `rs_world.zip`](https://github.com/isaccnew-rio/RS-World/raw/main/rs_world.zip)**
2. Abre **QGIS** y dirígete a:
   **Complementos → Administrar e instalar complementos → Instalar a partir de ZIP**.
3. Selecciona el archivo **`rs_world.zip`** descargado y pulsa **Instalar complemento**.
4. Activa **RS World (Remote Sensing World)** en la pestaña **Instalados**.
5. Abre el panel acoplable desde el icono **RS 64D** en la barra de herramientas o desde el menú **Ráster → RS World**.

> [!IMPORTANT]
> **No subas el ZIP completo del repositorio de GitHub (`RS-World-main.zip`) directamente a QGIS.** Si descargas el repositorio con el botón *Code → Download ZIP*, primero descomprímelo y selecciona el archivo **`rs_world.zip`** que viene en su interior (su carpeta raíz interna es `rs_world/` con `metadata.txt`, cumpliendo estrictamente con las reglas de `plugins.qgis.org`).

### Opción 2 — Clonar e instalar automáticamente en Windows

```cmd
git clone https://github.com/isaccnew-rio/RS-World.git
cd RS-World
instalar_en_qgis.bat
```

### Opción 3 — Instalación manual multiplataforma

Copia la carpeta `RS World` (no todo el repositorio) en el directorio de complementos Python de tu perfil activo de QGIS y reinicia QGIS:

- **Windows:** `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\RS World`
- **Linux:** `~/.local/share/QGIS/QGIS3/profiles/default/python/plugins/RS World`
- **macOS:** `~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins/RS World`

---

## Requisitos y configuración de Google Earth Engine

1. **Cuenta y Project ID de Google Earth Engine:**
   - Necesitas una cuenta registrada en [Google Earth Engine](https://earthengine.google.com/) y un **Google Cloud Project ID** habilitado para Earth Engine.
2. **Integración híbrida con `ee_plugin`:**
   - Se recomienda tener instalado el complemento oficial **Google Earth Engine** (`ee_plugin`) desde el repositorio de QGIS.
   - **RS World** detecta y reutiliza automáticamente su librería `earthengine-api` (`ee_plugin/extlibs`), tus credenciales OAuth y tu `Project ID` guardado.
   - También incorpora su propia barra de conexión (**Conectar GEE** e **Iniciar sesión / Cambiar cuenta**) mediante flujo OAuth PKCE local en el navegador.
3. **Dependencias Python (ya incluidas en QGIS estándar):**
   - `numpy`, `scipy`, `scikit-learn`, `osgeo.gdal`, `requests`, `PyQt5` (`qgis.PyQt`).

---

## Delimitación del Área de Estudio (AOI)

El panel **Área de Estudio (AOI)** permite definir la región de análisis mediante tres modalidades:

- **Vista actual del mapa:** Usa la extensión visible del lienzo de QGIS (reproyectada automáticamente a `EPSG:4326` para consultas en GEE).
- **Coordenadas:** Entrada por defecto en geográficas **`EPSG:4326`** (compatible globalmente sin ambigüedad de zonas UTM), con selector `QgsProjectionSelectionWidget` para cambiar a cualquier CRS proyectado (por ejemplo `EPSG:32717` — WGS 84 / UTM 17S), más herramienta interactiva **"Dibujar rectángulo en mapa"** y botón **"Copiar vista actual"**.
- **Vector:** Selecciona una capa poligonal cargada en el proyecto (opción *solo entidades seleccionadas*) o abre un archivo `.shp`, `.gpkg` o `.geojson`.

---

## Guía detallada de los 6 módulos científicos

| # | Módulo | Base matemática / algoritmo | Flujo recomendado |
|---|---|---|---|
| 1 | **Explorador Semántico RGB & PCA** | Composición visual de 3 bandas (`A00`–`A63`) o **PCA automático (`PC1, PC2, PC3`)** calculado con SVD sobre 64-D (reportando `%` de varianza explicada). | Carga el AOI con presets (*Contraste General, Componentes Base, Hídrico/Criósfera, Morfología Urbana, Dosel y Biomasa*) o pulsa **Cargar composición PCA automática** antes de digitalizar. |
| 2 | **Búsqueda de Similitud y Análogos** | Producto punto / similitud coseno (`u · v̂`), multi-prototipo (`maxᵢ u · v̂ᵢ`, ≤ 25 muestras) o similitud euclidiana normalizada (`1 − ‖u − v̂‖₂ / 2`). | Crea una capa rápida (sin formulario emergente), dibuja polígonos/puntos sobre el RGB (ej. *zonas urbanas, lagos, nieve, páramo*), segmenta y ajusta el umbral (`0.75–0.90` típico) al instante usando caché. Vectorización opcional a polígonos. |
| 3 | **Clasificación Supervisada *Low-Shot*** | Entrenamiento sobre las 64 bandas en GEE con `smileRandomForest`, `smileKNN`, `smileGradientTreeBoost` o `smileCart` + validación **Holdout 70/30** (**OA %, Kappa, PA %, UA %, F1**). | Crea la plantilla `Muestras_Multiclase`, etiqueta al menos 2 clases en el campo `clase` y obtén precisión validada + mapa temático entrenado con el 100 % de muestras + áreas en `ha`/`km²`. |
| 4 | **Clustering No Supervisado** | Particionamiento automático del espacio latente 64-D con `wekaKMeans`, `wekaXMeans` (K automático) o `wekaLVQ`. | Selecciona año, algoritmo, `K` (2–20) y n.º de píxeles muestra para descubrir tipologías urbanas, agrícolas, forestales o hidrológicas sin muestras previas. |
| 5 | **Detección de Cambios Interanual** | Deriva vectorial anual (*Annual Vector Drift*) entre T₁ y T₂: **Distancia Coseno** (`1 − u₁ · u₂ ∈ [0, 2]`) o **Distancia Euclidiana** (`‖u₂ − u₁‖₂`) con sumas no ponderadas (sin artefactos de borde). | Compara por ejemplo `2019` vs `2024` (o `2023` vs `2024` con umbral `~0.06–0.10` o **Auto-umbral P95**), revisa `p50/p95/p98/máx`, reporta área cambiada (`ha`, `km²`, `% AOI`) y vectoriza zonas de cambio. |
| 6 | **Estaciones en Tierra / Calidad del Aire (ML)** | Emparejamiento espacial estación–embedding con **buffer** (`0–2000 m`), validación cruzada en `scikit-learn` (**LOOCV** si N ≤ 25, **5-Fold CV** si N > 25) y predicción a 10 m en GEE con **SVR (RBF)**, **RidgeCV**, **Random Forest** o **Gradient Boosting**. | Basado en *Alvarez, Ulloa Vaca & Echeverria Llumipanta (2025, Quito)*. Carga tus estaciones puntuales (ej. NO₂, SO₂, PM₂.₅, CO, O₃), define el campo numérico y buffer (ej. `100 m`), revisa R², RMSE, MAE y Top-5 bandas correlacionadas, exporta CSV opcional y genera el mapa continuo a 10 m. |
| 7 | **Exportar Ráster (GeoTIFF / Google Drive)** | Deserializa el `ee.Image` almacenado en la capa y descarga GeoTIFF comprimido LZW en paralelo (`ThreadPoolExecutor`) o lanza una tarea a **Google Drive**. | Resuelve el error `proveedor destino` de QGIS (*Guardar como...* no funciona sobre capas XYZ). Elige **Float32 (`NoData=-9999`)** para análisis o **RGBA** para cartografía visual, resolución (`10–1000 m`) y CRS (ej. `EPSG:32717`). |

> [!TIP]
> **Consejo de digitalización:** En los módulos 2, 3 y 6, **RS World** lee directamente las geometrías desde el *edit buffer* de QGIS, por lo que puedes dibujar tus muestras o estaciones y ejecutar el algoritmo sin necesidad de guardar cambios previamente en disco.

---

## Seguimiento de errores y versiones

| ID | Afectada | Corregida | Resumen |
|---|---|---|---|
| `ERR-001` | `v2.0.0` | `v2.0.1` | Falso "GEE no está conectado" con `earthengine-api v1.x` (`ee.data.is_initialized()`). |
| `ERR-002` | `v2.0.0` | `v2.0.1` | Geometrías 3D/4D (`PolygonZ` / `ZM`) rechazadas por `ee.Geometry()` — corregido con conversión 2D. |
| `ERR-003` | `v2.0.0–2.0.1` | `v2.1.0` | Borde rojo en **Cambios** por `.clip()` antes de `Reducer.sum()` y umbral `0.25` alto para 1 año (`2023→2024`). |
| `ERR-004` | `v2.0.0–2.0.1` | `v2.1.0` | Congelamiento de QGIS (1–2 min) — resuelto con `QThread` + botón **Cancelar** + escala adaptativa de resúmenes. |
| `ERR-005` | `v2.0.0–2.2.0` | `v2.3.0` | Error `proveedor destino` en QGIS *Guardar como...* sobre capas XYZ — resuelto con pestaña **`7. Exportar`** (GeoTIFF paralelo Float32/RGBA + Google Drive). |
| `ERR-006` | `v2.3.0` | `v2.3.1` | HTTP `400 Bad Request (:getPixels)` (`User memory limit exceeded.`) al exportar capas de 64 bandas a 10 m — resuelto con teselas ≤ `900,000 px`, poda por polígono AOI y subdivisión adaptativa 2×2. |
| `ERR-007` | `v2.3.1` | `v2.3.2` | HTTP `503` (`Earth Engine memory capacity exceeded.`) y expiración de teselas XYZ (`z=16`) durante exportación — resuelto con `2` hilos, teselas ≤ `640,000 px`, reintentos con backoff (`2 s`, `5 s`) y subdivisión 2×2 ante `503` / `"capacity"`. |
| `ERR-008` | `v2.3.0–2.3.2` | `v2.3.3` | Fondo rojo `Clase 0` en GeoTIFF binarios (`Segmentacion_*`, `Cambio_Detectado_*`) — resuelto con `unmask(-9999, False)`, `srcNodata`/`VRTNodata=-9999` en `BuildVRT`, leyenda de 1 clase (`Área segmentada (1)`), recorte automático al área válida y poda de teselas vacías. |
| `ERR-009` | `v2.3.3` | `v2.3.4` | Escaneo `plugins.qgis.org`: Bandit `B110` (10→0), Flake8 `F811` (1→0), Qt6 enums (55→0), `supportsQt6=True`, `tempfile.mkdtemp()` y permisos ZIP `0644`. |

Detalle completo en [`CHANGELOG.md`](CHANGELOG.md).

---

## Arquitectura del repositorio

```text
RS-World/
├── rs_world/                        # Carpeta raíz ASCII compatible con plugins.qgis.org
│   ├── __init__.py                  # Punto de entrada classFactory y bootstrap de ee_plugin
│   ├── metadata.txt                 # Metadatos oficiales QGIS (v2.3.4, GPL-3.0+, supportsQt6, changelog)
│   ├── plugin.py                    # Integración con barra de herramientas y menú Ráster
│   ├── icon.svg / icon.png          # Icono GeoAI 64-D
│   ├── LICENSE                      # Licencia GNU GPL v3.0+ sin extensión
│   ├── README.md                    # Documentación compacta incluida en el paquete
│   ├── core/
│   │   ├── worker.py                # Ejecución asíncrona en segundo plano (QThread)
│   │   ├── raster_exporter.py       # Exportación paralela GeoTIFF (Float32/RGBA) y Google Drive
│   │   ├── report_exporter.py       # Exportación de reportes HTML5 autocontenidos
│   │   ├── gee_manager.py           # Autenticación híbrida GEE, capas XYZ y descarga GeoTIFF
│   │   ├── aoi_manager.py           # Gestión de AOI (vista, coordenadas + CRS + dibujo, vector 2D)
│   │   ├── embedding_core.py        # Mosaicos, Explorador RGB, PCA 64-D y Búsqueda de Similitud
│   │   ├── embedding_ml.py          # Clasificación low-shot (OA/Kappa/F1) y Clustering Weka
│   │   ├── embedding_change.py      # Detección de cambios interanual sin artefactos de borde
│   │   └── embedding_regression.py  # Predicción ML con estaciones en tierra + LOOCV/K-Fold
│   └── ui/
│       └── main_dock.py             # Panel acoplable QDockWidget de 6 pestañas en español
├── docs/
│   ├── Guia_de_Usuario_RS_World.pdf # Guía de usuario ejecutiva completa en PDF
│   └── generar_guia_pdf.py          # Generador reproducible del PDF (ReportLab + Matplotlib)
├── rs_world.zip                     # Paquete listo para instalar en QGIS y plugins.qgis.org
├── instalar_en_qgis.bat             # Instalador automático en un clic para Windows
├── tests/
│   └── verify_plugin.py             # Suite de pruebas y auditoría plugins.qgis.org
├── CHANGELOG.md                     # Historial de versiones y seguimiento de errores
├── .gitignore
├── LICENSE                          # Licencia GNU GPL v3.0+ (raíz del repositorio)
└── README.md
```

---

## Verificación automatizada

Para ejecutar la suite de verificación técnica usando el entorno Python nativo de QGIS:

```cmd
"C:\Program Files\QGIS 3.44.16\bin\python-qgis-ltr.bat" "tests\verify_plugin.py"
```

---

## Referencias científicas

1. Brown, C. F., Kazmierski, M. R., Pasquarella, V. J., Rucklidge, W. J., Samsikova, M., Zhang, C., et al. (2025). *AlphaEarth Foundations: An embedding field model for accurate and efficient global mapping from sparse label data*. arXiv:2507.22291. https://arxiv.org/abs/2507.22291
2. Alvarez, C. I., Ulloa Vaca, C. A., & Echeverria Llumipanta, N. A. (2025). *Machine Learning for Urban Air Quality Prediction Using Google AlphaEarth Foundations Satellite Embeddings: A Case Study of Quito, Ecuador*. **Remote Sensing**, 17(20), 3472. https://doi.org/10.3390/rs17203472
3. Google Earth Engine Data Catalog — *Satellite Embedding V1 Annual* (`GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL`).

---

## Cómo citar este software

### APA
> Inca, P. / Geo-DASST. (2026). *RS World (Remote Sensing World): Suite GeoAI para Google Satellite Embeddings en QGIS* (Versión 2.3.4) [Software]. GitHub. https://github.com/isaccnew-rio/RS-World

### BibTeX
```bibtex
@software{inca_2026_rsworld,
  author       = {Inca, Pedro and {Geo-DASST}},
  title        = {{RS World (Remote Sensing World): Suite GeoAI para Google Satellite Embeddings en QGIS}},
  year         = {2026},
  version      = {2.3.4},
  url          = {https://github.com/isaccnew-rio/RS-World},
  license      = {GPL-3.0-or-later}
}
```

---

## Licencia y atribución de datos

- **Software (`RS World`):** Distribuido bajo la licencia **GNU General Public License v3.0 o posterior (`GPL-3.0-or-later`)** — consulta el archivo [`LICENSE`](LICENSE). Esta licencia garantiza el cumplimiento legal y las directrices oficiales de QGIS.org para complementos construidos sobre QGIS y PyQGIS.
- **Conjunto de datos (`GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL`):** Los embeddings de *AlphaEarth Foundations* son proporcionados por Google DeepMind / Google Earth Engine bajo licencia **Creative Commons Attribution 4.0 International (`CC-BY 4.0`)**.
- **Plataforma en la nube:** El acceso y procesamiento a través de Google Earth Engine está sujeto a los [Términos de Servicio de Google Earth Engine](https://earthengine.google.com/terms/).
