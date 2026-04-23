"""
Content fetcher utilities.

  fetch_page_text(url)         — download a page and extract its main text
  download_image(url)          — download image bytes and detect mime type
  resize_image(bytes, max_px)  — resize so the longest side ≤ max_px
"""

from __future__ import annotations

import io

import httpx
import trafilatura

_REQUEST_TIMEOUT = 12.0
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; AI-Trainer-Retrieval/1.0; "
        "+https://github.com/ai-trainer)"
    )
}
_IMAGE_MIME_TYPES = {
    "image/jpeg", "image/jpg", "image/png", "image/gif",
    "image/webp", "image/svg+xml",
}


async def fetch_page_text(url: str, timeout: float = _REQUEST_TIMEOUT) -> str | None:
    """
    Download a web page and extract its main text content with trafilatura.
    Returns None if the page can't be fetched or has no extractable content.
    """
    try:
        async with httpx.AsyncClient(headers=_HEADERS, timeout=timeout, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            html = resp.text
    except Exception:
        return None

    text = trafilatura.extract(
        html,
        include_comments=False,
        include_tables=True,
        no_fallback=False,
    )
    return text if text and len(text) > 100 else None


async def download_image(url: str, timeout: float = _REQUEST_TIMEOUT) -> tuple[bytes, str] | None:
    """
    Download an image from a URL.
    Returns (bytes, mime_type) or None on failure / non-image response.
    """
    try:
        async with httpx.AsyncClient(headers=_HEADERS, timeout=timeout, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            if content_type not in _IMAGE_MIME_TYPES:
                return None
            return resp.content, content_type
    except Exception:
        return None


def resize_image(image_bytes: bytes, max_px: int = 1024) -> tuple[bytes, str]:
    """
    Resize image so its longest side ≤ max_px, maintaining aspect ratio.
    Converts RGBA/P to RGB for JPEG compatibility.
    Returns (resized_bytes, mime_type).
    """
    from PIL import Image  # lazy import

    img = Image.open(io.BytesIO(image_bytes))
    original_format = (img.format or "").upper()

    if img.mode in ("RGBA", "P", "LA"):
        img = img.convert("RGB")
        mime_type = "image/jpeg"
    elif original_format == "PNG" and img.mode == "RGB":
        mime_type = "image/png"
    else:
        mime_type = "image/jpeg"

    w, h = img.size
    if max(w, h) > max_px:
        scale = max_px / max(w, h)
        img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)

    buf = io.BytesIO()
    if mime_type == "image/png":
        img.save(buf, format="PNG", optimize=True)
    else:
        img.save(buf, format="JPEG", quality=85)

    return buf.getvalue(), mime_type
