# RS World (Remote Sensing World)

Cloud-native QGIS GeoAI plugin for **Google Satellite Embeddings** (`GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL` — AlphaEarth Foundations, 10 m, 64-D).

- **Author:** Pedro Inca / Geo-DASST
- **Version:** 2.3.1
- **License:** GNU GPL v3.0 or later (`LICENSE`)
- **Repository & full Spanish User Guide (PDF):** https://github.com/isaccnew-rio/RS-World

## Modules
1. **Semantic RGB & Automatic PCA (`PC1-PC3`) Explorer**
2. **Similarity Search & Environmental Analogs** (Cosine, Multi-prototype, Euclidean)
3. **Low-Shot Supervised Classification** (RF, k-NN, GTB, CART) with **70/30 Holdout Accuracy (OA, Kappa, PA, UA, F1)**
4. **Unsupervised Clustering** (`wekaKMeans`, `wekaXMeans`, `wekaLVQ`)
5. **Multi-Year Vector-Drift Change Detection** (border-free unweighted sums & Auto-P95)
6. **Ground-Station ML Spatial Regression** (SVR, RidgeCV, RF, GTB; LOOCV/5-Fold CV; 64-band CSV export)
7. **Native GeoTIFF (Float32 / RGBA) & Google Drive Exporter** (parallel tiled LZW export solving QGIS `'proveedor destino'` error on XYZ layers)
8. **Self-Contained HTML Session Reports**

## Requirements
- QGIS 3.22+ (tested on QGIS 3.44.16)
- Google Earth Engine account and Google Cloud Project ID (reuses official `ee_plugin` credentials and `earthengine-api` automatically if installed)
- Standard QGIS Python packages: `numpy`, `scikit-learn`, `requests`, `GDAL`
