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

_CSS_PATH = Path(__file__).parents[2] / "documentation" / "example_pdf_rendering" / "modern-style.css"


def _md_to_html(markdown_text: str) -> str:
    return md_lib.markdown(
        markdown_text,
        extensions=["tables", "fenced_code", "toc", "attr_list"],
    )


def _build_full_html(body_html: str, css_content: str) -> str:
    return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <script src="https://unpkg.com/pagedjs/dist/paged.polyfill.js"></script>
    <style>
        {css_content}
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
    css_path: Path = _CSS_PATH,
    verbose: bool = True,
) -> None:
    """Render a Markdown string to a PDF file."""
    output_pdf = Path(output_pdf)
    output_pdf.parent.mkdir(parents=True, exist_ok=True)

    css_content = css_path.read_text(encoding="utf-8")
    body_html = _md_to_html(markdown_text)
    full_html = _build_full_html(body_html, css_content)

    temp_html = output_pdf.resolve().with_suffix(".tmp.html")
    temp_html.write_text(full_html, encoding="utf-8")

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            await page.goto(temp_html.as_uri())
            await page.wait_for_timeout(3000)
            await page.wait_for_selector(".pagedjs_pages", timeout=30_000)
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
    css_path: Path = _CSS_PATH,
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
        await render_module_to_pdf(markdown_text, pdf_path, css_path=css_path, verbose=verbose)
        paths.append(pdf_path)
    return paths
