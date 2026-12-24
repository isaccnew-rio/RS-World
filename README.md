# RS World (Remote Sensing World)

**Suite GeoAI para QGIS enfocada 100 % en Google Satellite Embeddings (`GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL` — AlphaEarth Foundations, 10 m, 64 dimensiones).**

- **Autor:** Pedro Inca / Geo-DASST
- **Versión:** `2.0.0`
- **Compatibilidad:** QGIS `3.22+` (probado en QGIS `3.44.16`)
- **Repositorio:** https://github.com/isaccnew-rio/RS-World

---

## Descarga e instalación en QGIS

### Opción 1 — Instalar desde ZIP (recomendado)
1. Descarga **`RS World.zip`** directamente desde este repositorio:
   - Haz clic en [`RS World.zip`](https://github.com/isaccnew-rio/RS-World/raw/main/RS%20World.zip) para descargarlo.
2. En QGIS ve a **Complementos → Administrar e instalar complementos → Instalar a partir de ZIP**.
3. Selecciona el archivo **`RS World.zip`** descargado y pulsa **Instalar complemento**.
4. Activa **RS World (Remote Sensing World)** en la pestaña **Instalados** y ábrelo desde la barra de herramientas o en **Ráster → RS World**.

### Opción 2 — Clonar y ejecutar el instalador en Windows
```bash
git clone https://github.com/isaccnew-rio/RS-World.git
cd RS-World
instalar_en_qgis.bat
```

---

## Requisitos de conexión a Google Earth Engine

- Se recomienda tener instalado el plugin oficial **Google Earth Engine** (`ee_plugin`) en QGIS, ya que **RS World** reutiliza automáticamente su librería `earthengine-api`, credenciales OAuth y `Google Cloud Project ID`.
- También incluye su propia barra de conexión con botón **Conectar GEE** e **Iniciar sesión / Cambiar cuenta** mediante flujo OAuth local en el navegador.

---

## Aplicaciones integradas (6 módulos sobre Embeddings 64-D)

| # | Módulo | Descripción y fundamento |
|---|---|---|
| 1 | **Explorador Semántico RGB** | Visualiza combinaciones de las 64 bandas (`A00`–`A63`) a 10 m (2017–2024+) con presets rápidos (*Contraste General, Componentes Base, Hídrico/Criósfera, Morfología Urbana, Dosel y Biomasa*) y estiramiento configurable. |
| 2 | **Búsqueda de Similitud y Análogos** | Digitaliza muestras (polígonos/puntos sin popup de atributos) sobre la vista RGB y segmenta cuerpos de interés (*zonas urbanas, lagos, nieve, páramo, análogos ambientales*) con **Similitud Coseno**, **Multi-prototipo** o **Euclidiana normalizada**, umbral dinámico en caché, cálculo de área (`ha`/`km²`) y vectorización opcional. |
| 3 | **Clasificación Supervisada *Low-Shot*** | Entrena clasificadores multiclase en GEE (**Random Forest**, **k-NN**, **Gradient Boosting**, **CART**) con muy pocas muestras etiquetadas (*sparse labels*), entregando el mapa temático y el desglose de superficie por clase. |
| 4 | **Clustering No Supervisado** | Descubre tipologías urbanas, ecológicas o hidrológicas sin etiquetas previas usando **`wekaKMeans`**, **`wekaXMeans`** (automático) o **`wekaLVQ`**. |
| 5 | **Detección de Cambios Interanual** | Calcula la deriva vectorial anual (*Annual Vector Drift*, año $T_1$ vs $T_2$) mediante **Distancia Coseno** ($1 - \mathbf{u}_1\cdot\mathbf{u}_2$) o **Distancia Euclidiana** ($\|\mathbf{u}_2 - \mathbf{u}_1\|_2$), con umbral dinámico, porcentaje de área afectada y vectorización opcional. |
| 6 | **Estaciones en Tierra / Calidad del Aire (ML)** | Basado en *Alvarez, Ulloa Vaca & Echeverria Llumipanta (2025)*. Empareja estaciones de monitoreo puntual (ej. $\text{NO}_2$, $\text{SO}_2$, $\text{PM}_{2.5}$) con embeddings 64-D usando **buffer espacial**, realiza validación cruzada (**LOOCV / 5-Fold CV**: $R^2$, RMSE, MAE y Top-5 bandas correlacionadas), exporta CSV opcional y genera el mapa continuo a **10 m** con **SVR (RBF)**, **RidgeCV**, **Random Forest** o **Gradient Boosting**. |

---

## Delimitación del Área de Estudio (AOI)

- **Vista actual del mapa.**
- **Coordenadas:** `EPSG:4326` por defecto (o cualquier CRS proyectado como `EPSG:32717`) + herramienta interactiva **"Dibujar rectángulo en mapa"**.
- **Vector:** Capa de polígonos del proyecto (o solo entidades seleccionadas) o archivo `.shp`, `.gpkg`, `.geojson`.

---

## Referencias científicas

1. Brown, C. F., et al. (2025). *AlphaEarth Foundations: An embedding field model for accurate and efficient global mapping from sparse label data*. arXiv:2507.22291.
2. Alvarez, C. I., Ulloa Vaca, C. A., & Echeverria Llumipanta, N. A. (2025). *Machine Learning for Urban Air Quality Prediction Using Google AlphaEarth Foundations Satellite Embeddings: A Case Study of Quito, Ecuador*. **Remote Sensing**, 17(20), 3472. https://doi.org/10.3390/rs17203472
3. Google Earth Engine Data Catalog — `GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL`.

---

## Estructura del repositorio

```text
RS-World/
├── RS World/
│   ├── __init__.py
│   ├── metadata.txt
│   ├── plugin.py
│   ├── icon.svg / icon.png
│   ├── core/
│   │   ├── gee_manager.py
│   │   ├── aoi_manager.py
│   │   ├── embedding_core.py
│   │   ├── embedding_ml.py
│   │   ├── embedding_change.py
│   │   └── embedding_regression.py
│   └── ui/
│       └── main_dock.py
├── RS World.zip
├── instalar_en_qgis.bat
├── tests/
│   └── verify_plugin.py
├── LICENSE
└── README.md
```

## Verificación automatizada

```cmd
"C:\Program Files\QGIS 3.44.16\bin\python-qgis-ltr.bat" "tests\verify_plugin.py"
```

## Licencia

Distribuido bajo licencia **MIT** — Pedro Inca / Geo-DASST.
