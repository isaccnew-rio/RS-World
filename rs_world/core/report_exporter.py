# -*- coding: utf-8 -*-
"""Exportador autónomo de reportes de sesión en HTML5 para RS World (Python puro)."""

import html
import os
from datetime import datetime
from typing import List


def export_session_html_report(
    out_path: str,
    log_lines: List[str],
    project_id: str = "",
    aoi_label: str = "",
    version: str = "2.3.3",
) -> str:
    """Genera un reporte HTML5 autocontenido con las métricas y resultados de la sesión."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    safe_proj = html.escape(project_id or "No especificado")
    safe_aoi = html.escape(aoi_label or "AOI activo")
    safe_ver = html.escape(version)

    entries_html = "\n".join(
        f"      <div class='entry'>{html.escape(line)}</div>"
        for line in log_lines
        if line.strip()
    )
    if not entries_html:
        entries_html = "      <div class='entry'>Sin registros en la sesión actual.</div>"

    doc = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Reporte de Sesión — RS World v{safe_ver}</title>
<style>
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
    background: #f1f5f9;
    color: #0f172a;
    margin: 0;
    padding: 24px;
  }}
  .container {{
    max-width: 980px;
    margin: 0 auto;
    background: #ffffff;
    border-radius: 10px;
    box-shadow: 0 8px 28px rgba(15, 23, 42, 0.08);
    overflow: hidden;
  }}
  header {{
    background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%);
    color: #f8fafc;
    padding: 26px 32px;
    border-bottom: 4px solid #0284c7;
  }}
  header h1 {{ margin: 0 0 6px 0; font-size: 22px; }}
  header p {{ margin: 0; color: #7dd3fc; font-size: 13px; }}
  .meta {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 12px;
    padding: 18px 32px;
    background: #f8fafc;
    border-bottom: 1px solid #e2e8f0;
    font-size: 13px;
  }}
  .meta strong {{ color: #1e3a8a; display: block; font-size: 11px; text-transform: uppercase; letter-spacing: 0.4px; }}
  main {{ padding: 24px 32px; }}
  h2 {{ color: #1e3a8a; font-size: 16px; margin: 0 0 12px 0; border-bottom: 2px solid #e2e8f0; padding-bottom: 6px; }}
  .log-box {{
    background: #0f172a;
    color: #e2e8f0;
    border-radius: 8px;
    padding: 16px;
    font-family: Consolas, "Courier New", monospace;
    font-size: 12.5px;
    line-height: 1.55;
    white-space: pre-wrap;
    overflow-x: auto;
  }}
  .entry {{
    padding: 3px 0;
    border-bottom: 1px solid rgba(148, 163, 184, 0.14);
  }}
  .entry:last-child {{ border-bottom: none; }}
  footer {{
    padding: 16px 32px;
    background: #f8fafc;
    border-top: 1px solid #e2e8f0;
    font-size: 11.5px;
    color: #475569;
    line-height: 1.5;
  }}
  a {{ color: #0284c7; text-decoration: none; }}
</style>
</head>
<body>
  <div class="container">
    <header>
      <h1>RS World (Remote Sensing World) — Reporte de Sesión</h1>
      <p>GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL (AlphaEarth Foundations, 10 m, 64-D) • Geo-DASST v{safe_ver}</p>
    </header>
    <section class="meta">
      <div><strong>Fecha de generación</strong>{html.escape(ts)}</div>
      <div><strong>Google Cloud Project ID</strong>{safe_proj}</div>
      <div><strong>Último AOI activo</strong>{safe_aoi}</div>
      <div><strong>Fuente de datos</strong>AlphaEarth Foundations (CC-BY 4.0)</div>
    </section>
    <main>
      <h2>Registro completo de análisis, métricas y áreas</h2>
      <div class="log-box">
{entries_html}
      </div>
    </main>
    <footer>
      <strong>Referencias científicas:</strong><br/>
      1. Brown, C. F., et al. (2025). <em>AlphaEarth Foundations: An embedding field model for accurate and efficient global mapping from sparse label data</em>. arXiv:2507.22291.<br/>
      2. Alvarez, C. I., Ulloa Vaca, C. A., &amp; Echeverria Llumipanta, N. A. (2025). <em>Machine Learning for Urban Air Quality Prediction Using Google AlphaEarth Foundations Satellite Embeddings: A Case Study of Quito, Ecuador</em>. Remote Sensing, 17(20), 3472.<br/>
      <strong>Licencia:</strong> Software bajo GNU GPL v3.0+ • Repositorio: <a href="https://github.com/isaccnew-rio/RS-World">https://github.com/isaccnew-rio/RS-World</a>
    </footer>
  </div>
</body>
</html>
"""
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(doc)
    return out_path
