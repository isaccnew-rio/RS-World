# -*- coding: utf-8 -*-
"""Generador de la Guía de Usuario Completa en PDF de RS World (v2.3.4)."""

import os
import tempfile

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

WORKSPACE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ICON_PATH = os.path.join(WORKSPACE, "rs_world", "icon.png")
OUT_PDF = os.path.join(os.path.dirname(__file__), "Guia_de_Usuario_RS_World.pdf")

NAVY = colors.HexColor("#0F172A")
BLUE = colors.HexColor("#1E3A8A")
CYAN = colors.HexColor("#0284C7")
TEAL = colors.HexColor("#0D9488")
ORANGE = colors.HexColor("#EA580C")
LIGHT_BG = colors.HexColor("#F1F5F9")
INFO_BG = colors.HexColor("#EFF6FF")
WARN_BG = colors.HexColor("#FFFBEB")
WARN_TXT = colors.HexColor("#92400E")
OK_BG = colors.HexColor("#ECFDF5")
OK_TXT = colors.HexColor("#065F46")
SLATE = colors.HexColor("#334155")
MUTED = colors.HexColor("#64748B")
BORDER = colors.HexColor("#CBD5E1")


def _make_styles():
    base = getSampleStyleSheet()
    return {
        "cover_title": ParagraphStyle(
            "cover_title",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=24,
            leading=30,
            textColor=colors.white,
            alignment=TA_LEFT,
        ),
        "cover_sub": ParagraphStyle(
            "cover_sub",
            fontName="Helvetica",
            fontSize=12,
            leading=17,
            textColor=colors.HexColor("#7DD3FC"),
            alignment=TA_LEFT,
        ),
        "h1": ParagraphStyle(
            "h1",
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=19,
            textColor=BLUE,
            spaceBefore=10,
            spaceAfter=6,
        ),
        "h2": ParagraphStyle(
            "h2",
            fontName="Helvetica-Bold",
            fontSize=11.2,
            leading=15,
            textColor=NAVY,
            spaceBefore=8,
            spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "body",
            fontName="Helvetica",
            fontSize=9.2,
            leading=13.2,
            textColor=SLATE,
            alignment=TA_JUSTIFY,
            spaceAfter=5,
        ),
        "bullet": ParagraphStyle(
            "bullet",
            fontName="Helvetica",
            fontSize=9.0,
            leading=12.8,
            textColor=SLATE,
            leftIndent=14,
            bulletIndent=5,
            spaceAfter=3,
        ),
        "cell": ParagraphStyle(
            "cell",
            fontName="Helvetica",
            fontSize=8.0,
            leading=10.8,
            textColor=SLATE,
            alignment=TA_LEFT,
        ),
        "cell_bold": ParagraphStyle(
            "cell_bold",
            fontName="Helvetica-Bold",
            fontSize=8.0,
            leading=10.8,
            textColor=NAVY,
            alignment=TA_LEFT,
        ),
        "cell_head": ParagraphStyle(
            "cell_head",
            fontName="Helvetica-Bold",
            fontSize=8.2,
            leading=10.8,
            textColor=colors.white,
            alignment=TA_LEFT,
        ),
        "callout_info": ParagraphStyle(
            "callout_info",
            fontName="Helvetica",
            fontSize=8.6,
            leading=12.2,
            textColor=NAVY,
        ),
        "callout_warn": ParagraphStyle(
            "callout_warn",
            fontName="Helvetica",
            fontSize=8.6,
            leading=12.2,
            textColor=WARN_TXT,
        ),
        "callout_ok": ParagraphStyle(
            "callout_ok",
            fontName="Helvetica",
            fontSize=8.6,
            leading=12.2,
            textColor=OK_TXT,
        ),
        "caption": ParagraphStyle(
            "caption",
            fontName="Helvetica-Oblique",
            fontSize=7.8,
            leading=10.5,
            textColor=MUTED,
            alignment=TA_CENTER,
            spaceBefore=3,
            spaceAfter=8,
        ),
        "toc": ParagraphStyle(
            "toc",
            fontName="Helvetica",
            fontSize=9.5,
            leading=14,
            textColor=NAVY,
            leftIndent=8,
        ),
    }


def _callout(text: str, kind: str, styles: dict, width: float = 17.0 * cm) -> Table:
    bg = {"info": INFO_BG, "warn": WARN_BG, "ok": OK_BG}.get(kind, INFO_BG)
    bar = {"info": CYAN, "warn": ORANGE, "ok": TEAL}.get(kind, CYAN)
    st = {"info": styles["callout_info"], "warn": styles["callout_warn"], "ok": styles["callout_ok"]}.get(kind, styles["callout_info"])
    t = Table([[Paragraph(text, st)]], colWidths=[width])
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), bg),
                ("LINEBEFORE", (0, 0), (0, -1), 3.5, bar),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return t


def _styled_table(headers, rows, col_widths, styles, header_color=BLUE) -> Table:
    data = [[Paragraph(h, styles["cell_head"]) for h in headers]]
    for row in rows:
        data.append(
            [
                Paragraph(c, styles["cell_bold"] if i == 0 else styles["cell"])
                for i, c in enumerate(row)
            ]
        )
    t = Table(data, colWidths=col_widths, repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), header_color),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
                ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    return t


def _generate_diagrams(tmp_dir: str):
    """Genera 2 diagramas científicos de alta resolución con Matplotlib."""
    # Diagrama 1: Efecto del umbral de similitud coseno
    fig1_path = os.path.join(tmp_dir, "fig_similitud_umbral.png")
    fig, ax = plt.subplots(figsize=(7.6, 3.0), dpi=200)
    x = np.linspace(0.45, 1.00, 400)
    bg_dist = np.exp(-0.5 * ((x - 0.58) / 0.085) ** 2) * 0.9
    target_dist = np.exp(-0.5 * ((x - 0.87) / 0.055) ** 2) * 1.0
    ax.fill_between(x, bg_dist, color="#64748B", alpha=0.28, label="Otras coberturas (suelo, cultivos)")
    ax.plot(x, bg_dist, color="#475569", lw=1.4)
    ax.fill_between(x, target_dist, color="#0284C7", alpha=0.32, label="Clase objetivo (ej. Zona Urbana)")
    ax.plot(x, target_dist, color="#0369A1", lw=1.8)
    ax.axvline(0.72, color="#EA580C", ls="--", lw=1.6)
    ax.text(0.715, 0.96, "0.72\nRescata más\n(periurbano)", ha="right", va="top", fontsize=7.5, color="#C2410C", fontweight="bold")
    ax.axvline(0.82, color="#16A34A", ls="-", lw=1.9)
    ax.text(0.825, 1.03, "0.82 (equilibrado)", ha="left", va="bottom", fontsize=7.5, color="#15803D", fontweight="bold")
    ax.axvline(0.90, color="#DC2626", ls="--", lw=1.6)
    ax.text(0.905, 0.96, "0.90\nMuy estricto\n(solo núcleo)", ha="left", va="top", fontsize=7.5, color="#B91C1C", fontweight="bold")
    ax.set_xlim(0.45, 1.00)
    ax.set_ylim(0, 1.18)
    ax.set_xlabel("Similitud Coseno (u · v̂)", fontsize=8.5, color="#0F172A")
    ax.set_ylabel("Frecuencia relativa", fontsize=8.5, color="#0F172A")
    ax.set_title("Efecto del umbral de similitud coseno: cobertura rescatada vs. falsos positivos", fontsize=9.5, fontweight="bold", color="#0F172A", pad=8)
    ax.legend(loc="upper left", fontsize=7.2, frameon=True, facecolor="white", edgecolor="#CBD5E1")
    ax.grid(alpha=0.22, linestyle=":")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    plt.tight_layout()
    fig.savefig(fig1_path, dpi=200)
    plt.close(fig)

    # Diagrama 2: Distancia Coseno vs Distancia Euclidiana (dE = sqrt(2 * dcos))
    fig2_path = os.path.join(tmp_dir, "fig_cambios_metricas.png")
    fig, ax = plt.subplots(figsize=(7.6, 3.0), dpi=200)
    dc = np.linspace(0.0, 0.55, 400)
    de = np.sqrt(2.0 * dc)
    ax.plot(dc, de, color="#1E3A8A", lw=2.2, label=r"$d_E = \sqrt{2 \cdot d_{\cos}}$ (vectores unitarios 64-D)")
    ax.axvspan(0.02, 0.09, color="#38BDF8", alpha=0.22, label="1 año (ej. 2023&gt;2024: p50≈0.03, p98≈0.07)")
    ax.axvspan(0.10, 0.30, color="#F97316", alpha=0.18, label="Multianual (ej. 2018&gt;2024: cambio estructural)")
    ax.axvline(0.08, color="#0284C7", ls="--", lw=1.4)
    ax.scatter([0.08], [np.sqrt(0.16)], color="#0284C7", zorder=5, s=40)
    ax.text(0.085, 0.36, "Defecto 1 año\nCos=0.08 / Euc=0.40", fontsize=7.3, color="#0369A1", fontweight="bold")
    ax.axvline(0.25, color="#DC2626", ls="--", lw=1.4)
    ax.scatter([0.25], [np.sqrt(0.50)], color="#DC2626", zorder=5, s=40)
    ax.text(0.256, 0.65, "Umbral antiguo\nCos=0.25 / Euc=0.71\n(oculta cambios 2023&gt;2024)", fontsize=7.2, color="#B91C1C", fontweight="bold")
    ax.set_xlim(0.0, 0.52)
    ax.set_ylim(0.0, 1.08)
    ax.set_xlabel("Distancia Coseno  (1 - u₁·u2)", fontsize=8.5, color="#0F172A")
    ax.set_ylabel("Distancia Euclidiana  (||u2 - u₁||2)", fontsize=8.5, color="#0F172A")
    ax.set_title("Equivalencia entre Distancia Coseno y Euclidiana en Satellite Embeddings 64-D", fontsize=9.5, fontweight="bold", color="#0F172A", pad=8)
    ax.legend(loc="lower right", fontsize=7.0, frameon=True, facecolor="white", edgecolor="#CBD5E1")
    ax.grid(alpha=0.22, linestyle=":")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    plt.tight_layout()
    fig.savefig(fig2_path, dpi=200)
    plt.close(fig)

    return fig1_path, fig2_path


def _draw_cover(canvas, doc):
    w, h = A4
    canvas.saveState()
    # Fondo azul marino profundo superior
    canvas.setFillColor(NAVY)
    canvas.rect(0, 0, w, h, stroke=0, fill=1)
    # Banda lateral cian y geometría decorativa
    canvas.setFillColor(BLUE)
    canvas.rect(0, 0, w, h * 0.34, stroke=0, fill=1)
    canvas.setFillColor(CYAN)
    canvas.rect(0, h * 0.34 - 4, w, 4, stroke=0, fill=1)
    canvas.setFillColor(colors.HexColor("#1E293B"))
    canvas.circle(w * 0.92, h * 0.80, 140, stroke=0, fill=1)
    canvas.setStrokeColor(CYAN)
    canvas.setLineWidth(1.0)
    canvas.circle(w * 0.92, h * 0.80, 112, stroke=1, fill=0)
    canvas.setStrokeColor(colors.HexColor("#38BDF8"))
    canvas.setLineWidth(0.6)
    canvas.circle(w * 0.92, h * 0.80, 82, stroke=1, fill=0)
    canvas.restoreState()


def _draw_page_chrome(canvas, doc):
    w, h = A4
    canvas.saveState()
    # Barra superior sutil
    canvas.setFillColor(NAVY)
    canvas.rect(0, h - 1.15 * cm, w, 1.15 * cm, stroke=0, fill=1)
    canvas.setFillColor(CYAN)
    canvas.rect(0, h - 1.22 * cm, w, 0.07 * cm, stroke=0, fill=1)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 8.2)
    canvas.drawString(1.8 * cm, h - 0.78 * cm, "RS World (Remote Sensing World)  •  Guía de Usuario")
    canvas.setFillColor(colors.HexColor("#7DD3FC"))
    canvas.setFont("Helvetica", 7.8)
    canvas.drawRightString(w - 1.8 * cm, h - 0.78 * cm, "Geo-DASST  |  v2.3.4")
    # Pie de página
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.5)
    canvas.line(1.8 * cm, 1.35 * cm, w - 1.8 * cm, 1.35 * cm)
    canvas.setFillColor(MUTED)
    canvas.setFont("Helvetica", 7.5)
    canvas.drawString(1.8 * cm, 0.92 * cm, "GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL  •  Licencia GNU GPL v3.0+")
    canvas.drawRightString(w - 1.8 * cm, 0.92 * cm, f"Página {doc.page}")
    canvas.restoreState()


def build_pdf():
    styles = _make_styles()
    os.makedirs(os.path.dirname(OUT_PDF), exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_dir:
        fig1_path, fig2_path = _generate_diagrams(tmp_dir)
        doc = SimpleDocTemplate(
            OUT_PDF,
            pagesize=A4,
            leftMargin=1.9 * cm,
            rightMargin=1.9 * cm,
            topMargin=1.95 * cm,
            bottomMargin=1.85 * cm,
            title="Guía de Usuario — RS World (Remote Sensing World) v2.3.4",
            author="Pedro Inca - Geo-DASST",
        )
        story = []

        # ==================== PÁGINA 1: PORTADA ====================
        story.append(Spacer(1, 2.6 * cm))
        if os.path.isfile(ICON_PATH):
            story.append(Image(ICON_PATH, width=2.4 * cm, height=2.4 * cm))
        story.append(Spacer(1, 0.8 * cm))
        story.append(Paragraph("RS World<br/>(Remote Sensing World)", styles["cover_title"]))
        story.append(Spacer(1, 0.35 * cm))
        story.append(
            Paragraph(
                "Guía Técnica y Manual de Usuario Integral<br/>"
                "Suite GeoAI para Google Satellite Embeddings en QGIS",
                styles["cover_sub"],
            )
        )
        story.append(Spacer(1, 1.0 * cm))
        story.append(
            Paragraph(
                "<font color='#CBD5E1' size='10'>Cobertura completa de las 6 aplicaciones científicas sobre "
                "<b>GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL</b> (AlphaEarth Foundations, 10 m, 64 dimensiones): "
                "Explorador RGB, Búsqueda de Similitud, Clasificación Low-Shot, Clustering No Supervisado, "
                "Detección de Cambios Interanual y Regresión Espacial con Estaciones en Tierra.</font>",
                ParagraphStyle("cover_body", parent=styles["body"], alignment=TA_LEFT, leading=14.5),
            )
        )
        story.append(Spacer(1, 6.2 * cm))
        meta_tbl = Table(
            [
                [Paragraph("<font color='#7DD3FC'><b>Versión del plugin</b></font>", styles["cell"]), Paragraph("<font color='#F8FAFC'>v2.3.4 (QGIS 3.22+ / probado en 3.44.16, Qt6 ready)</font>", styles["cell"])],
                [Paragraph("<font color='#7DD3FC'><b>Organización</b></font>", styles["cell"]), Paragraph("<font color='#F8FAFC'>Geo-DASST</font>", styles["cell"])],
                [Paragraph("<font color='#7DD3FC'><b>Autor</b></font>", styles["cell"]), Paragraph("<font color='#F8FAFC'>Pedro Inca - Geo-DASST (portador001@gmail.com)</font>", styles["cell"])],
                [Paragraph("<font color='#7DD3FC'><b>Repositorio oficial</b></font>", styles["cell"]), Paragraph("<font color='#F8FAFC'>https://github.com/isaccnew-rio/RS-World</font>", styles["cell"])],
                [Paragraph("<font color='#7DD3FC'><b>Licencia software / datos</b></font>", styles["cell"]), Paragraph("<font color='#F8FAFC'>GNU GPL v3.0+  /  AlphaEarth Foundations CC-BY 4.0</font>", styles["cell"])],
                [Paragraph("<font color='#7DD3FC'><b>Fecha de edición</b></font>", styles["cell"]), Paragraph("<font color='#F8FAFC'>Diciembre 2026</font>", styles["cell"])],
            ],
            colWidths=[4.8 * cm, 12.2 * cm],
        )
        meta_tbl.setStyle(
            TableStyle(
                [
                    ("LINEBELOW", (0, 0), (-1, -2), 0.4, colors.HexColor("#334155")),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(meta_tbl)
        story.append(PageBreak())

        # ==================== PÁGINA 2: ÍNDICE Y FUNDAMENTOS ====================
        story.append(Paragraph("Tabla de Contenidos", styles["h1"]))
        toc_items = [
            "1. Introducción y arquitectura de Satellite Embeddings (64-D)",
            "2. Instalación, conexión híbrida GEE y ejecución asíncrona (sin congelamientos)",
            "3. Panel de Área de Estudio (AOI) y sus subfunciones",
            "4. Pestaña 1 — Explorador Semántico RGB (A00–A63)",
            "5. Pestaña 2 — Búsqueda de Similitud y Análogos Ambientales",
            "6. Pestaña 3 — Clasificación Supervisada Low-Shot Multiclase",
            "7. Pestaña 4 — Clustering No Supervisado (Tipologías del Paisaje)",
            "8. Pestaña 5 — Detección de Cambios Interanual (T1 vs. T2)",
            "9. Pestaña 6 — Estaciones en Tierra y Calidad del Aire (ML)",
            "10. Pestaña 7 — Exportar Capas Resultantes (GeoTIFF y Google Drive)",
            "11. Seguimiento de errores, versiones, almacenamiento de capas y referencias",
        ]
        for item in toc_items:
            story.append(Paragraph(item, styles["toc"]))

        story.append(Spacer(1, 0.5 * cm))
        story.append(Paragraph("1. Introducción a RS World y Satellite Embeddings", styles["h1"]))
        story.append(
            Paragraph(
                "<b>RS World (Remote Sensing World)</b> es un complemento acoplable (<i>QDockWidget</i>) para QGIS "
                "especializado exclusivamente en la colección <b>GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL</b>, generada "
                "por el modelo fundacional <b>AlphaEarth Foundations</b> (Google DeepMind, Brown et al., 2025). "
                "A diferencia de las imágenes ópticas tradicionales afectadas por nubes, cada píxel de <b>10 m × 10 m</b> "
                "sintetiza todo un año de observaciones multifuente (Sentinel-2 óptico, Sentinel-1 SAR, Landsat, "
                "relieve y clima) en un vector unitario de <b>64 dimensiones</b> (bandas <b>A00</b> a <b>A63</b>) "
                "con norma euclidiana igual a 1.",
                styles["body"],
            )
        )
        story.append(
            _styled_table(
                ["Propiedad del dataset", "Valor / descripción"],
                [
                    ["ID en Google Earth Engine", "GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL"],
                    ["Resolución espacial", "10 metros (cobertura terrestre y costera global)"],
                    ["Cobertura temporal", "Anual desde 2017 hasta el año más reciente ingerido (2024+)"],
                    ["Bandas / dimensiones", "64 bandas latentes continuas: A00, A01, ..., A63"],
                    ["Normalización matemática", "Vectores de longitud unitaria (||u||2 = 1), rango típico [-1, 1]"],
                    ["Ventaja clave", "Sin nubes ni vacíos ópticos; el producto punto equivale a la similitud coseno"],
                ],
                [5.5 * cm, 11.5 * cm],
                styles,
            )
        )
        story.append(Spacer(1, 0.3 * cm))
        story.append(
            _callout(
                "<b>¿Dónde se guardan las capas generadas?</b> Las capas ráster se muestran en "
                "<b>streaming desde GEE (XYZ/WMS)</b> sin ocupar disco duro. Para guardarlas permanentemente NO uses "
                "clic derecho &gt; Guardar como... (QGIS arroja error <i>proveedor destino</i>); usa la pestaña "
                "<b>7. Exportar</b> para descargar un GeoTIFF real (Float32 o RGBA) o enviarlo a Google Drive. "
                "Las capas de muestras (icono de chip) residen en <b>memoria temporal</b> hasta que las exportes a .gpkg o .shp.",
                "info",
                styles,
            )
        )
        story.append(PageBreak())

        # ==================== PÁGINA 3: CONEXIÓN GEE, QTHREAD Y AOI ====================
        story.append(Paragraph("2. Instalación, Conexión GEE y Ejecución Asíncrona", styles["h1"]))
        story.append(
            Paragraph(
                "Descarga <b>rs_world.zip</b> desde <i>https://github.com/isaccnew-rio/RS-World</i> e instálalo en QGIS "
                "mediante <b>Complementos &gt; Administrar e instalar complementos &gt; Instalar a partir de ZIP</b>. "
                "En Windows también puedes ejecutar <i>instalar_en_qgis.bat</i>.",
                styles["body"],
            )
        )
        story.append(Paragraph("Subfunciones de la barra Conexión a Google Earth Engine", styles["h2"]))
        story.append(
            _styled_table(
                ["Control", "Función y comportamiento"],
                [
                    ["Indicador de estado", "Muestra Conectado a GEE (proyecto) en verde o Sin conectar en ámbar."],
                    ["Project ID", "Google Cloud Project ID habilitado para Earth Engine. Se sincroniza con QSettings y con el archivo JSON de ee_plugin."],
                    ["Conectar GEE", "Reutiliza la sesión activa de ee_plugin o inicializa ee.Initialize(project=...). Compatible con earthengine-api v0.1.x y v1.x+."],
                    ["Iniciar sesión / Cambiar cuenta", "Abre un flujo OAuth PKCE local cancelable en el navegador para autorizar o cambiar de cuenta de Google."],
                    ["Barra de progreso + Cancelar", "Desde v2.1.0 todos los geoprocesos corren en un hilo secundario QThread. Puedes moverte por el mapa, hacer zoom o cancelar sin que QGIS se congele."],
                ],
                [5.0 * cm, 12.0 * cm],
                styles,
            )
        )

        story.append(Spacer(1, 0.3 * cm))
        story.append(Paragraph("3. Panel de Área de Estudio (AOI)", styles["h1"]))
        story.append(
            Paragraph(
                "Define el límite espacial que compartirán las 6 pestañas. Internamente el plugin transforma "
                "cualquier geometría a <b>EPSG:4326</b> 2D limpia (eliminando coordenadas Z/M de shapefiles).",
                styles["body"],
            )
        )
        story.append(
            _styled_table(
                ["Modalidad / Subfunción", "Descripción", "Cuándo usarla"],
                [
                    ["Vista actual", "Captura la extensión visible actual del lienzo del mapa en QGIS.", "Exploraciones rápidas sobre el área en pantalla."],
                    ["Coordenadas + CRS", "Permite ingresar Xmin, Xmax, Ymin, Ymax en EPSG:4326 (defecto) o en cualquier CRS proyectado (ej. EPSG:32717).", "Áreas reproducibles o coordenadas de informes técnicos."],
                    ["Dibujar rectángulo en mapa", "Activa una herramienta de cursor en cruz para trazar una caja directamente en el lienzo.", "Delimitar rápidamente un sector sin buscar coordenadas."],
                    ["Copiar vista actual", "Rellena automáticamente los campos numéricos con el zoom actual.", "Fijar la vista actual como caja editable."],
                    ["Vector (capa o archivo)", "Usa polígonos del proyecto (opción solo seleccionados) o abre .shp/.gpkg/.geojson. Disuelve multipolígonos y limpia Z/ZM.", "Límites oficiales (cantones, cuencas, áreas protegidas)."],
                    ["Previsualizar AOI", "Dibuja la capa temporal Área_de_Estudio_AOI con contorno naranja discontinuo, hace zoom y estima el área en km².", "Verificar que el recorte coincide con tu zona real."],
                ],
                [4.2 * cm, 8.0 * cm, 4.8 * cm],
                styles,
            )
        )
        story.append(Spacer(1, 0.25 * cm))
        story.append(
            _callout(
                "<b>Optimización de velocidad (v2.1.0):</b> Para AOIs extensos (&gt;500 km²), RS World usa una escala "
                "adaptativa (20/30/60 m) <i>únicamente</i> para los resúmenes numéricos de área y percentiles, "
                "mientras que todas las capas visuales, muestreos de entrenamiento y extracciones por estación "
                "conservan la resolución nativa de <b>10 m</b>.",
                "ok",
                styles,
            )
        )
        story.append(PageBreak())

        # ==================== PÁGINA 4: TAB 1 RGB & TAB 2 SIMILITUD ====================
        story.append(Paragraph("4. Pestaña 1 — Explorador Semántico RGB", styles["h1"]))
        story.append(
            Paragraph(
                "Las 64 bandas del embedding no representan reflectancias físicas aisladas (como rojo o NIR), "
                "sino ejes de un espacio latente semántico. Al asignar tres bandas a los canales R, G y B "
                "emergen contrastes nítidos entre zonas urbanas, cuerpos de agua, nieve, agricultura y bosque.",
                styles["body"],
            )
        )
        story.append(
            _styled_table(
                ["Subfunción / Preset", "Bandas / Rango", "Qué resalta e interpretación"],
                [
                    ["Año", "2017 – 2024+", "Selecciona el mosaico anual de AlphaEarth Foundations."],
                    ["Contraste General", "A01, A16, A09", "Mejor separación visual global para empezar a digitalizar."],
                    ["Componentes Base", "A00, A01, A02", "Primeras tres dimensiones del espacio latente."],
                    ["Hídrico / Criósfera", "A03, A12, A25", "Destaca lagos, ríos, humedales, glaciares y nieve."],
                    ["Morfología Urbana", "A05, A18, A32", "Contrasta tejido urbano denso, vías e industria frente a suelo rural."],
                    ["Dosel y Biomasa", "A08, A21, A44", "Diferencia bosques, cultivos, pastizales y páramo."],
                    ["Estiramiento Min / Max", "-0.30 a +0.30 (defecto)", "Ajusta el contraste visual sin modificar los datos subyacentes."],
                    ["PCA automático (PC1-PC3)", "SVD sobre 1,500 muestras", "Nuevo en v2.2.0: proyecta los 3 componentes principales y reporta % de varianza explicada para maximizar el contraste sin elegir bandas manualmente."],
                ],
                [4.2 * cm, 3.6 * cm, 9.2 * cm],
                styles,
            )
        )

        story.append(Spacer(1, 0.35 * cm))
        story.append(Paragraph("5. Pestaña 2 — Búsqueda de Similitud y Análogos", styles["h1"]))
        story.append(
            Paragraph(
                "Permite aislar un solo cuerpo de interés o encontrar análogos ambientales a partir de 1 o pocas "
                "muestras digitalizadas directamente sobre la vista previa RGB (<i>one-shot / few-shot detection</i>).",
                styles["body"],
            )
        )
        story.append(
            _styled_table(
                ["Subfunción", "Descripción detallada"],
                [
                    ["Cuerpo de interés / Color", "Presets con colores sugeridos (Zonas Urbanas, Lagos, Nieve/Glaciares, Vegetación/Páramo, Suelo Desnudo) o nombre personalizado."],
                    ["Nueva capa y digitalizar muestras", "Crea una capa en memoria (Polígonos o Puntos) con formulario de atributos SUPRIMIDO y activa Añadir objeto espacial para dibujar rápido sobre el RGB."],
                    ["Capa de muestras + Solo seleccionadas", "Permite usar una capa existente o filtrar únicamente las entidades seleccionadas. Lee el edit buffer sin necesidad de guardar cambios."],
                    ["Similitud Coseno (promedio)", "Promedia los vectores 64-D de tus muestras, normaliza a longitud unitaria y calcula el producto punto (u · v_ref). Ideal para clases homogéneas (lagos, nieve)."],
                    ["Máx. Similitud por muestra (&lt;=25)", "Evalúa cada polígono/punto como un prototipo independiente y toma el máximo. Ideal para zonas urbanas mixtas (centro histórico + industrial + periurbano)."],
                    ["Similitud Euclidiana normalizada", "Calcula 1 - ||u - v_ref||_2 / 2 en escala [0, 1]. Comportamiento más estricto en los extremos."],
                    ["Umbral + Actualizar umbral", "Reutiliza la similitud en caché para ajustar el corte instantáneamente sin volver a muestrear GEE."],
                    ["Mapa continuo / Vectorizar", "Opcionalmente agrega la capa de similitud continua y/o vectoriza los píxeles detectados a polígonos GeoJSON."],
                ],
                [5.0 * cm, 12.0 * cm],
                styles,
            )
        )
        story.append(Spacer(1, 0.12 * cm))
        story.append(Image(fig1_path, width=14.6 * cm, height=5.1 * cm))
        story.append(
            Paragraph(
                "Figura 1. Interpretación del umbral en similitud coseno: disminuir el umbral rescata más superficie "
                "(ej. áreas periurbanas); aumentarlo filtra falsos positivos y conserva solo el núcleo.",
                styles["caption"],
            )
        )
        story.append(PageBreak())

        # ==================== PÁGINA 5: TAB 3 CLASIFICAR & TAB 4 CLUSTERING ====================
        story.append(Paragraph("6. Pestaña 3 — Clasificación Supervisada Low-Shot", styles["h1"]))
        story.append(
            Paragraph(
                "Implementa el flujo demostrado en <i>Brown et al. (2025)</i>: aprovechar las 64 dimensiones "
                "ya preentrenadas para generar mapas temáticos multiclase precisos con <b>muy pocas muestras "
                "etiquetadas</b> por clase (mínimo 2 clases distintas).",
                styles["body"],
            )
        )
        story.append(
            _styled_table(
                ["Subfunción / Algoritmo", "Hiperparámetro", "Fortalezas e interpretación"],
                [
                    ["Crear capa multiclase y digitalizar", "Polígonos o Puntos", "Crea Muestras_Multiclase con el formulario ACTIVO para que escribas la etiqueta en el campo 'clase' en cada muestra (ej. Urbano, Agua, Bosque, Cultivo)."],
                    ["Campo de clase", "Selector dinámico", "Mapea automáticamente etiquetas de texto a IDs enteros 0, 1, 2..."],
                    ["Random Forest (smileRandomForest)", "N.º árboles (def. 100)", "Opción más equilibrada y robusta frente a muestras ruidosas."],
                    ["k-NN (smileKNN — Low-Shot)", "Vecinos k (def. 5)", "Excelente con muy pocas muestras (3–10 por clase) gracias a la geometría unitaria de AlphaEarth."],
                    ["Gradient Boosting (smileGTB)", "N.º árboles (def. 100)", "Capta fronteras complejas entre coberturas similares (ej. cultivos vs. pastos)."],
                    ["Árbol de Decisión (smileCart)", "Automático", "Modelo muy rápido e interpretable; útil para pruebas iniciales."],
                    ["Validar precisión (70/30)", "Activo por defecto", "Nuevo en v2.2.0: divide muestras 70% train / 30% val y reporta OA (%), Kappa, PA (%), UA (%) y F1-Score por clase antes de entrenar el mapa final con el 100%."],
                ],
                [5.0 * cm, 3.2 * cm, 8.8 * cm],
                styles,
            )
        )
        story.append(Spacer(1, 0.15 * cm))
        story.append(
            Paragraph(
                "<b>Cómo interpretar los resultados:</b> El panel muestra el mapa categórico "
                "(<i>Clasif_ALGO_AÑO_Nclases</i>) y lista en la consola el <b>código numérico [ID]</b>, "
                "<b>nombre de clase</b>, <b>color hexadecimal asignado</b> y superficie exacta en <b>hectáreas (ha)</b> "
                "y <b>kilómetros cuadrados (km²)</b>.",
                styles["body"],
            )
        )

        story.append(Spacer(1, 0.4 * cm))
        story.append(Paragraph("7. Pestaña 4 — Clustering No Supervisado", styles["h1"]))
        story.append(
            Paragraph(
                "Agrupa píxeles con comportamiento semántico y fenológico similar <b>sin ninguna muestra previa</b>. "
                "Es la herramienta ideal para explorar regiones desconocidas, descubrir tipologías urbanas o "
                "zonificar ecosistemas y regímenes hídricos.",
                styles["body"],
            )
        )
        story.append(
            _styled_table(
                ["Algoritmo / Parámetro", "Descripción y recomendación de uso"],
                [
                    ["K-Means (wekaKMeans)", "Particiona el AOI exactamente en K grupos (2 a 20). Rápido y fácil de comparar; recomendado K=5–8 para paisajes mixtos."],
                    ["X-Means (wekaXMeans)", "Estima automáticamente el número óptimo de clústeres entre 2 y el máximo indicado (ej. 10) mediante criterio BIC."],
                    ["LVQ (wekaLVQ)", "Cuantización vectorial por aprendizaje; genera prototipos compactos para grandes extensiones."],
                    ["Píxeles muestra", "Cantidad de píxeles aleatorios (200–10,000; defecto 2,500) usados para entrenar el agrupador. Más muestras mejoran la representatividad en AOIs grandes."],
                    ["Interpretación de resultados", "Los IDs de clúster (0, 1, 2...) NO tienen nombre temático automático. Contrasta cada color con la imagen RGB o Google Satellite para bautizar cada tipología y revisa sus ha/km² en el registro."],
                ],
                [5.0 * cm, 12.0 * cm],
                styles,
            )
        )
        story.append(PageBreak())

        # ==================== PÁGINA 6: TAB 5 DETECCIÓN DE CAMBIOS ====================
        story.append(Paragraph("8. Pestaña 5 — Detección de Cambios Interanual (T1 vs. T2)", styles["h1"]))
        story.append(
            Paragraph(
                "Como el espacio de 64 dimensiones es consistente a través de los años, la deriva angular o "
                "euclidiana de un píxel entre <b>T1</b> y <b>T2</b> refleja transformaciones físicas reales: "
                "expansión urbana, deforestación, cicatrices de incendio, rotación agrícola o variación hídrica.",
                styles["body"],
            )
        )
        story.append(
            _styled_table(
                ["Subfunción", "Detalle técnico / uso recomendado"],
                [
                    ["Años a comparar (T1 / T2)", "Deben ser distintos (ej. 2019 a 2024 para cambios estructurales; 2023 a 2024 para eventos recientes)."],
                    ["Distancia Coseno (1 - u1·u2)", "Rango [0, 2]. Mide el giro angular entre ambos años. En 1 año consecutivo la mayoría de píxeles estables queda por debajo de 0.06."],
                    ["Distancia Euclidiana (||u2 - u1||_2)", "Rango [0, 2]. Equivale exactamente a raiz(2 · d_coseno). El umbral cambia automáticamente entre 0.08 (coseno) y 0.35 (euclidiana)."],
                    ["Auto-umbral (Percentil 95)", "Calibra automáticamente el corte al 5 % de mayor cambio dentro del AOI. Muy útil para detectar focos de cambio en intervalos cortos como 2023 a 2024."],
                    ["Actualizar umbral", "Reaplica el nuevo corte usando la imagen de deriva en caché sin recomputar los mosaicos anuales."],
                    ["Mapa continuo / Vectorizar", "Carga Magnitud_Cambio_T1_T2 (azul oscuro = estable &gt; naranja/amarillo = cambio fuerte) y/o exporta los polígonos de cambio a GeoJSON."],
                ],
                [5.0 * cm, 12.0 * cm],
                styles,
            )
        )
        story.append(Spacer(1, 0.12 * cm))
        story.append(Image(fig2_path, width=15.0 * cm, height=5.4 * cm))
        story.append(
            Paragraph(
                "Figura 2. Relación exacta entre Distancia Coseno y Euclidiana en AlphaEarth 64-D, mostrando por qué "
                "un umbral alto de 0.25 en años consecutivos (2023&gt;2024) oculta el cambio real del interior.",
                styles["caption"],
            )
        )
        story.append(
            _callout(
                "<b>Corrección crítica incluida en v2.1.0 (ERR-003):</b> En versiones anteriores, aplicar .clip(AOI) "
                "antes de ee.Reducer.sum() creaba una falsa línea roja en el perímetro del polígono. Ahora RS World "
                "calcula las sumas con <b>unweighted()</b> sobre mosaicos sin recortar y aplica una máscara interior "
                "estricta, mostrando además <b>p50, p95, p98 y máx</b> en el registro.",
                "warn",
                styles,
            )
        )
        story.append(PageBreak())

        # ==================== PÁGINA 7: TAB 6 ESTACIONES ML ====================
        story.append(Paragraph("9. Pestaña 6 — Estaciones en Tierra y Calidad del Aire (ML)", styles["h1"]))
        story.append(
            Paragraph(
                "Basada en la metodología científica de <b>Alvarez, Ulloa Vaca &amp; Echeverria Llumipanta (2025)</b> "
                "<i>(Remote Sensing, 17(20), 3472 — Quito, Ecuador)</i>. Conecta mediciones puntuales en tierra "
                "(NO2, SO2, PM2.5, CO, O3, ruido, variables meteorológicas o edáficas) con los embeddings 64-D "
                "para interpolar mapas continuos de alta resolución (<b>10 m</b>) informados por la morfología urbana "
                "y ambiental.",
                styles["body"],
            )
        )
        story.append(
            _styled_table(
                ["Subfunción", "Función y parámetro recomendado"],
                [
                    ["Crear capa plantilla de estaciones", "Crea puntos Estaciones_valor (campos 'estacion' y 'valor' numérico) con formulario activo. También puedes usar cualquier .shp/.gpkg existente."],
                    ["Variable (campo)", "Selector filtrado únicamente a columnas numéricas de la capa de estaciones."],
                    ["Buffer estación (0–2000 m)", "Radio alrededor de cada estación para promediar las 64 bandas (defecto 100 m; en calidad del aire urbano suele probarse 100–500 m)."],
                    ["SVR Radial RBF (LibSVM)", "Modelo no lineal óptimo reportado en Quito 2025 para NO2 y SO2 (R² hasta 0.71 con series multianuales)."],
                    ["RidgeCV Lineal", "Linear probing con regularización L2; muy estable cuando existen pocas estaciones."],
                    ["Random Forest / Gradient Boosting", "Ensambles de árboles para relaciones no lineales complejas cuando dispones de &gt;=10–15 estaciones."],
                    ["Suavizado espacial (0–300 m)", "Aplica media focal opcional para suavizar transiciones visuales pixeladas."],
                    ["Tabla CSV (opcional)", "Exporta estación, coordenadas, valor observado, predicción CV, residual y las 64 bandas A00–A63 para análisis externos en Python o R."],
                ],
                [5.2 * cm, 11.8 * cm],
                styles,
            )
        )

        story.append(Spacer(1, 0.25 * cm))
        story.append(Paragraph("Cómo interpretar las métricas de validación cruzada", styles["h2"]))
        story.append(
            _styled_table(
                ["Métrica", "Significado e interpretación práctica"],
                [
                    ["LOOCV / 5-Fold CV", "Leave-One-Out si N &lt;= 25 estaciones; 5-Fold si N &gt; 25. Evalúa el error prediciendo cada estación sin usarla para entrenar."],
                    ["R² (CV)", "1.0 = predicción perfecta; 0.0 = igual que predecir el promedio constante; negativo (&lt; 0) = sobreajuste por muy pocas estaciones (ej. solo 4 puntos para 64 variables)."],
                    ["RMSE y MAE", "Error promedio en las mismas unidades de tu variable (ej. ug/m³). Cuanto más cercanos a 0, mejor ajuste."],
                    ["R² train vs. R² CV", "Si R² train es alto (ej. 0.45–0.99) y R² CV es negativo, el modelo memorizó las estaciones. Solución: añade más estaciones, apila años o prueba RidgeCV con buffer mayor."],
                    ["Top-5 bandas |r|", "Las 5 dimensiones del embedding con mayor correlación lineal absoluta de Pearson con tu variable medida (útiles para explicar la sensibilidad espacial)."],
                ],
                [4.2 * cm, 12.8 * cm],
                styles,
            )
        )
        story.append(Spacer(1, 0.2 * cm))
        story.append(
            _callout(
                "<b>Nota práctica con pocas estaciones (N = 4 a 6):</b> En el estudio de Quito se combinaron "
                "registros de varios años (2017–2024) para ampliar la muestra efectiva. Con solo 4 estaciones "
                "un año puntual, el modelo se ejecutará correctamente y te mostrará la variabilidad espacial, "
                "pero un <b>R² CV negativo</b> advierte que no debe interpretarse como un mapa predictivo definitivo.",
                "warn",
                styles,
            )
        )
        story.append(PageBreak())

        # ==================== PÁGINA 8: TAB 7 EXPORTAR, ERRORES, VERSIONES Y REFERENCIAS ====================
        story.append(Paragraph("10. Pestaña 7 — Exportar Capas Resultantes (GeoTIFF / Drive)", styles["h1"]))
        story.append(
            Paragraph(
                "Al hacer clic derecho sobre una capa en streaming de GEE y elegir <i>Exportar &gt; Guardar como...</i>, "
                "QGIS muestra el error <b>'No se puede escribir el ráster. Código de error: proveedor destino'</b> "
                "(ERR-005). La pestaña <b>7. Exportar</b> soluciona esto deserializando el objeto <i>ee.Image</i> "
                "interno y descargando el GeoTIFF real comprimido en paralelo (LZW) o mediante Google Drive, "
                "sin ralentizar las pestañas 1 a 6.",
                styles["body"],
            )
        )
        story.append(
            _styled_table(
                ["Subfunción / Opción", "Cuándo utilizarla e interpretación"],
                [
                    ["Datos científicos (Float32, NoData=-9999)", "Conserva valores numéricos reales (IDs de clase/clúster, similitud, cambio o predicción ML) para cálculos en QGIS. Aplica automáticamente la misma paleta de colores al cargar."],
                    ["Imagen visualizada RGBA (Byte 8-bit)", "Exporta los colores exactos que ves en pantalla con fondo transparente; ideal para mapas temáticos e impresión."],
                    ["GeoTIFF local (.tif) vs. Google Drive", "Local descarga teselas en paralelo (2 hilos en QThread, máx. 640k px por tesela con poda AOI, reintentos automáticos ante HTTP 503 y subdivisión 2x2) para evitar límites de memoria/capacidad en GEE. Google Drive es ideal para provincias o países enteros."],
                    ["Resolución (10 - 1000 m) y CRS", "10 m = detalle nativo de AlphaEarth Foundations. 20-30 m = descarga muy rápida. El CRS se ajusta por defecto al del proyecto QGIS (ej. EPSG:32717)."],
                    ["Recorte (AOI activo / Extensión capa)", "Usa el polígono del panel AOI o recupera la extensión propia guardada en cada capa (rs-world-aoi-4326). Con la casilla 'Exportar solo el área segmentada / válida' activa (por defecto), las máscaras binarias se recortan automáticamente a los píxeles detectados, omiten teselas vacías y guardan el fondo como NoData (sin Clase 0)."],
                ],
                [5.5 * cm, 11.5 * cm],
                styles,
            )
        )
        story.append(Spacer(1, 0.35 * cm))
        story.append(Paragraph("11. Seguimiento de Errores e Historial de Versiones", styles["h1"]))
        story.append(
            _styled_table(
                ["ID", "Afectada", "Corregida", "Error detectado y solución implementada"],
                [
                    ["ERR-001", "v2.0.0", "v2.0.1", "Falso mensaje 'GEE no está conectado' tras inicializar con éxito. Causa: earthengine-api v1.x eliminó ee.data._credentials. Solución: uso de ee.data.is_initialized() con compatibilidad dual."],
                    ["ERR-002", "v2.0.0", "v2.0.1", "Error Invalid GeoJSON geometry en shapefiles 3D/4D (PolygonZ/ZM, PointZ). Solución: saneamiento automático 2D mediante qgs_geom_to_2d_geojson()."],
                    ["ERR-003", "v2.0.0–2.0.1", "v2.1.0", "Capa Cambio_Detectado_2023_2024 dibujaba solo el borde rojo del polígono AOI. Causa: .clip() previo a Reducer.sum() ponderado + umbral 0.25 alto para 1 año. Solución: mosaicos sin recorte previo, sum().unweighted(), máscara binaria interior, umbral 0.08/0.35 y Auto-umbral P95."],
                    ["ERR-004", "v2.0.0–2.0.1", "v2.1.0", "Congelamiento de QGIS (1–2 min) durante consultas a GEE. Solución: ejecución asíncrona en segundo plano (QThread) con botón Cancelar + escala adaptativa de resúmenes y tileScale=4."],
                    ["ENH-001", "v2.2.0", "v2.2.0", "Mejoras científicas y cumplimiento plugins.qgis.org: carpeta raíz rs_world (ASCII), PCA automático PC1-PC3, validación Holdout 70/30 (OA/Kappa/F1) y exportación de reporte HTML5 autocontenido."],
                    ["ERR-005", "v2.0.0–2.2.0", "v2.3.0", "Error QGIS 'proveedor destino' al intentar guardar capas XYZ con Guardar como... Solución: nueva pestaña 7. Exportar con descarga paralela GeoTIFF (Float32/RGBA) y envío a Google Drive."],
                    ["ERR-006", "v2.3.0", "v2.3.1", "HTTP 400 Bad Request (:getPixels) - 'User memory limit exceeded.' al exportar capas derivadas de 64 bandas a 10 m. Solución: límite MAX_TILE_PIXELS=900,000 (~950x950 px), poda por polígono AOI, subdivisión recursiva 2x2 y mensajes JSON legibles."],
                    ["ERR-007", "v2.3.1", "v2.3.2", "GEE HTTP 503 ('Earth Engine memory capacity exceeded.') y expiración de teselas XYZ (z=16) al exportar capas pesadas. Solución: 2 hilos concurrentes, teselas de máx. 640,000 px (~800x800 px), reintentos con backoff (2 s, 5 s) y subdivisión 2x2 ante 503/capacity."],
                    ["ERR-008", "v2.3.0-2.3.2", "v2.3.3", "Rectángulo rojo 'Clase 0' al exportar máscaras binarias (Segmentacion/Cambios). Solución: unmask(-9999, False) en GEE, srcNodata/VRTNodata=-9999 en BuildVRT, leyenda de 1 sola clase ('Área segmentada (1)'), recorte automático al área segmentada y poda de teselas vacías."],
                    ["ERR-009", "v2.3.3", "v2.3.4", "Validación oficial plugins.qgis.org: 10 Bandit B110 (try/except/pass), 1 Flake8 F811 y 55 enums Qt6. Solución: logging.debug(), importlib.import_module('ee'), enums con ámbito Qt6 compatibles con Qt5, tempfile.mkdtemp(), supportsQt6=True y permisos ZIP 0644."],
                ],
                [1.8 * cm, 2.2 * cm, 2.0 * cm, 11.0 * cm],
                styles,
            )
        )

        story.append(Spacer(1, 0.4 * cm))
        story.append(Paragraph("Referencias científicas", styles["h1"]))
        refs = [
            "1. Brown, C. F., Kazmierski, M. R., Pasquarella, V. J., et al. (2025). <i>AlphaEarth Foundations: An embedding field model for accurate and efficient global mapping from sparse label data</i>. arXiv:2507.22291.",
            "2. Alvarez, C. I., Ulloa Vaca, C. A., &amp; Echeverria Llumipanta, N. A. (2025). <i>Machine Learning for Urban Air Quality Prediction Using Google AlphaEarth Foundations Satellite Embeddings: A Case Study of Quito, Ecuador</i>. Remote Sensing, 17(20), 3472. https://doi.org/10.3390/rs17203472",
            "3. Google Earth Engine Data Catalog — <i>Satellite Embedding V1 Annual</i> (GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL).",
        ]
        for r in refs:
            story.append(Paragraph(r, styles["body"]))

        story.append(Spacer(1, 0.4 * cm))
        story.append(Paragraph("Citación sugerida y licencia", styles["h1"]))
        story.append(
            _callout(
                "<b>APA:</b> Inca, P. / Geo-DASST. (2026). <i>RS World (Remote Sensing World): Suite GeoAI para Google "
                "Satellite Embeddings en QGIS</i> (Versión 2.3.4) [Software]. GitHub. "
                "https://github.com/isaccnew-rio/RS-World<br/><br/>"
                "<b>Licencia del software:</b> GNU General Public License v3.0 o posterior (GPL-3.0-or-later).<br/>"
                "<b>Licencia de los datos:</b> AlphaEarth Foundations (Google DeepMind / GEE) bajo CC-BY 4.0.",
                "info",
                styles,
            )
        )

        doc.build(story, onFirstPage=_draw_cover, onLaterPages=_draw_page_chrome)

    size_kb = os.path.getsize(OUT_PDF) / 1024.0
    print(f"[OK] PDF generado: {OUT_PDF} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    build_pdf()
