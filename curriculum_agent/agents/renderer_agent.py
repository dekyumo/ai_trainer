"""
Renderer agent — phase 6.

Converts Markdown module content to styled PDFs using Playwright + paged.js.
Reuses the approach from documentation/example_pdf_rendering/pdf_renderer.py.
"""

from __future__ import annotations

import re
from pathlib import Path

import markdown as md_lib
from playwright.async_api import async_playwright

# Each module always has the same 6 h2 sections in order, so nth-of-type gives
# each section a distinct accent colour without needing div classes.
_CSS = """\
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans:wght@300;400;500;600&family=Noto+Serif:wght@700&family=Noto+Sans+JP:wght@300;400;500;600&family=Noto+Serif+JP:wght@700&family=Noto+Sans+KR:wght@300;400;500;600&family=Noto+Serif+KR:wght@700&family=Noto+Sans+SC:wght@300;400;500;600&family=Noto+Serif+SC:wght@700&family=Noto+Sans+TC:wght@300;400;500;600&family=Noto+Serif+TC:wght@700&display=swap');

@page {
  size: A4;
  margin: 22mm 20mm 22mm 20mm;
}

*, *::before, *::after {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}

body {
  font-family: 'Noto Sans', 'Noto Sans JP', 'Noto Sans KR', 'Noto Sans SC', 'Noto Sans TC', sans-serif;
  font-size: 10.5pt;
  line-height: 1.65;
  color: #1e293b;
  background: #ffffff;
}

/* ── Module title ──────────────────────────────────────────────────────── */
h1 {
  font-family: 'Noto Serif', 'Noto Serif JP', 'Noto Serif KR', 'Noto Serif SC', 'Noto Serif TC', Georgia, serif;
  font-size: 22pt;
  font-weight: 700;
  color: #0f172a;
  line-height: 1.2;
  margin-bottom: 6pt;
  padding-bottom: 10pt;
  border-bottom: 3px solid #2563eb;
  page-break-after: avoid;
}

/* ── Section headings ──────────────────────────────────────────────────── */
h2 {
  font-family: 'Noto Sans', 'Noto Sans JP', 'Noto Sans KR', 'Noto Sans SC', 'Noto Sans TC', sans-serif;
  font-size: 12pt;
  font-weight: 600;
  color: #0f172a;
  line-height: 1.3;
  margin-top: 20pt;
  margin-bottom: 8pt;
  padding: 7pt 12pt;
  background: #f8fafc;
  border-left: 4px solid #2563eb;
  border-radius: 0 4px 4px 0;
  page-break-after: avoid;
}

/* Fixed 6-section structure — one accent colour per section */
h2:nth-of-type(1) { border-left-color: #dc2626; background: #fff7f7; } /* The Problem          */
h2:nth-of-type(2) { border-left-color: #2563eb; background: #eff6ff; } /* How It Works         */
h2:nth-of-type(3) { border-left-color: #059669; background: #f0fdf4; } /* Sources              */
h2:nth-of-type(4) { border-left-color: #d97706; background: #fffbeb; } /* Check Your Understanding */
h2:nth-of-type(5) { border-left-color: #7c3aed; background: #faf5ff; } /* Guided Exercise      */
h2:nth-of-type(6) { border-left-color: #0891b2; background: #f0f9ff; } /* Try It Yourself      */

/* ── Sub-headings ──────────────────────────────────────────────────────── */
h3 {
  font-family: 'Noto Sans', 'Noto Sans JP', 'Noto Sans KR', 'Noto Sans SC', 'Noto Sans TC', sans-serif;
  font-size: 11pt;
  font-weight: 600;
  color: #334155;
  margin-top: 12pt;
  margin-bottom: 4pt;
  page-break-after: avoid;
}

h4 {
  font-size: 10.5pt;
  font-weight: 600;
  color: #475569;
  margin-top: 10pt;
  margin-bottom: 4pt;
  page-break-after: avoid;
}

/* ── Body text ─────────────────────────────────────────────────────────── */
p {
  margin-bottom: 8pt;
  orphans: 3;
  widows: 3;
}

/* ── Lists ─────────────────────────────────────────────────────────────── */
ul, ol {
  margin-bottom: 8pt;
  padding-left: 18pt;
}

li {
  margin-bottom: 3pt;
  line-height: 1.5;
}

li > ul, li > ol {
  margin-top: 3pt;
  margin-bottom: 0;
}

/* ── Code ──────────────────────────────────────────────────────────────── */
code {
  font-family: 'SF Mono', 'Cascadia Code', Consolas, monospace;
  font-size: 0.88em;
  background: #f1f5f9;
  color: #be123c;
  padding: 1pt 4pt;
  border-radius: 3px;
}

pre {
  background: #0f172a;
  color: #e2e8f0;
  border-radius: 6px;
  padding: 12pt;
  margin: 8pt 0 10pt;
  font-size: 0.88em;
  white-space: pre-wrap;
  word-break: break-all;
  page-break-inside: avoid;
}

pre code {
  background: none;
  color: inherit;
  padding: 0;
}

/* ── Blockquotes ───────────────────────────────────────────────────────── */
blockquote {
  border-left: 3px solid #94a3b8;
  margin: 10pt 0;
  padding: 8pt 14pt;
  background: #f8fafc;
  border-radius: 0 6px 6px 0;
  color: #475569;
  font-style: italic;
  page-break-inside: avoid;
}

blockquote p:last-child {
  margin-bottom: 0;
}

/* ── Tables ────────────────────────────────────────────────────────────── */
table {
  width: 100%;
  border-collapse: collapse;
  margin: 10pt 0;
  font-size: 0.93em;
  page-break-inside: avoid;
}

thead tr {
  background: #1e293b;
  color: #f8fafc;
}

th {
  padding: 7pt 10pt;
  text-align: left;
  font-weight: 600;
}

td {
  padding: 6pt 10pt;
  border-bottom: 1px solid #e2e8f0;
}

tr:nth-child(even) td {
  background: #f8fafc;
}

/* ── Links ─────────────────────────────────────────────────────────────── */
a {
  color: #2563eb;
  text-decoration: none;
  word-break: break-all;
}

/* ── Images ────────────────────────────────────────────────────────────── */
img {
  max-width: 100%;
  height: auto;
  display: block;
  margin: 10pt auto;
  page-break-inside: avoid;
}

/* ── Horizontal rules ──────────────────────────────────────────────────── */
hr {
  border: none;
  height: 1px;
  background: #e2e8f0;
  margin: 18pt 0;
}
"""


def _md_to_html(markdown_text: str) -> str:
    return md_lib.markdown(
        markdown_text,
        extensions=["tables", "fenced_code", "toc", "attr_list"],
    )


def _build_full_html(body_html: str, css: str) -> str:
    return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <script src="https://unpkg.com/pagedjs/dist/paged.polyfill.js"></script>
    <style>
        {css}
    </style>
</head>
<body>
    {body_html}
</body>
</html>"""


async def render_module_to_pdf(
    markdown_text: str,
    output_pdf: Path,
    *,
    css_override: str | None = None,
    verbose: bool = True,
) -> None:
    """Render a Markdown string to a PDF file."""
    output_pdf = Path(output_pdf)
    output_pdf.parent.mkdir(parents=True, exist_ok=True)

    body_html = _md_to_html(markdown_text)
    full_html = _build_full_html(body_html, css_override if css_override is not None else _CSS)

    temp_html = output_pdf.resolve().with_suffix(".tmp.html")
    temp_html.write_text(full_html, encoding="utf-8")

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            await page.goto(temp_html.as_uri(), wait_until="networkidle", timeout=180_000)
            await page.wait_for_selector(".pagedjs_pages", state="visible", timeout=180_000)
            await page.pdf(
                path=str(output_pdf),
                print_background=True,
                prefer_css_page_size=True,
            )
            await browser.close()
    finally:
        if temp_html.exists():
            temp_html.unlink()

    if verbose:
        print(f"[renderer_agent] PDF written: {output_pdf}")


async def render_all_modules(
    module_markdowns: dict[str, str],
    output_dir: Path,
    *,
    css_override: str | None = None,
    verbose: bool = True,
) -> list[Path]:
    """
    Render all modules to PDFs.
    module_markdowns: {module_id: markdown_text}
    Returns list of output PDF paths.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for module_id, markdown_text in module_markdowns.items():
        safe_id = re.sub(r"[^\w-]", "_", module_id)
        pdf_path = output_dir / f"{safe_id}.pdf"
        await render_module_to_pdf(markdown_text, pdf_path, css_override=css_override, verbose=verbose)
        paths.append(pdf_path)
    return paths
