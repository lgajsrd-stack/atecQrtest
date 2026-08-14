"""QR code generation with optional center logo overlay."""

from __future__ import annotations

import io
import re
import zipfile
from urllib.parse import urljoin, urlparse

import qrcode
import requests
from PIL import Image
from qrcode.constants import ERROR_CORRECT_H, ERROR_CORRECT_L, ERROR_CORRECT_M, ERROR_CORRECT_Q

ERROR_LEVELS = {
    "L (~7%)": ERROR_CORRECT_L,
    "M (~15%)": ERROR_CORRECT_M,
    "Q (~25%)": ERROR_CORRECT_Q,
    "H (~30%)": ERROR_CORRECT_H,
}

_SESSION = requests.Session()
_SESSION.headers.update(
    {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,image/*,*/*;q=0.8",
    }
)

_META_IMG_RE = re.compile(
    r"""<meta[^>]+(?:property|name)\s*=\s*["'](?:og:image|twitter:image(?::src)?)["'][^>]+content\s*=\s*["']([^"']+)["']"""
    r"""|<meta[^>]+content\s*=\s*["']([^"']+)["'][^>]+(?:property|name)\s*=\s*["'](?:og:image|twitter:image(?::src)?)["']""",
    re.IGNORECASE,
)
_LINK_ICON_RE = re.compile(
    r"""<link[^>]+rel\s*=\s*["'][^"']*(?:apple-touch-icon|icon|shortcut icon)[^"']*["'][^>]+href\s*=\s*["']([^"']+)["']"""
    r"""|<link[^>]+href\s*=\s*["']([^"']+)["'][^>]+rel\s*=\s*["'][^"']*(?:apple-touch-icon|icon|shortcut icon)[^"']*["']""",
    re.IGNORECASE,
)


def parse_urls(text: str) -> list[str]:
    """Split textarea / CSV-ish input into unique non-empty URLs (order preserved)."""
    urls: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        part = line.split(",")[0].strip().strip('"').strip("'")
        if not part or part.lower() in {"url", "urls", "link"}:
            continue
        if part not in seen:
            seen.add(part)
            urls.append(part)
    return urls


def normalize_url(url: str) -> str:
    url = url.strip()
    if not url:
        return url
    if not re.match(r"^https?://", url, re.IGNORECASE):
        return "https://" + url
    return url


def safe_filename(url: str, index: int) -> str:
    """Build a filesystem-safe PNG name from URL host + index."""
    try:
        host = urlparse(url).netloc or urlparse(f"//{url}").netloc or "qr"
    except Exception:
        host = "qr"
    host = re.sub(r"[^\w.\-]+", "_", host).strip("._") or "qr"
    return f"{index:03d}_{host}.png"


def _download_image(image_url: str, timeout: float = 8.0) -> Image.Image | None:
    try:
        resp = _SESSION.get(image_url, timeout=timeout, allow_redirects=True)
        resp.raise_for_status()
        content_type = (resp.headers.get("Content-Type") or "").lower()
        if "svg" in content_type or image_url.lower().endswith(".svg"):
            return None
        img = Image.open(io.BytesIO(resp.content))
        img.load()
        return img.convert("RGBA")
    except Exception:
        return None


def _candidate_image_urls(page_url: str, html: str) -> list[str]:
    found: list[str] = []
    for m in _META_IMG_RE.finditer(html):
        src = m.group(1) or m.group(2)
        if src:
            found.append(urljoin(page_url, src.strip()))
    for m in _LINK_ICON_RE.finditer(html):
        src = m.group(1) or m.group(2)
        if src:
            found.append(urljoin(page_url, src.strip()))

    parsed = urlparse(page_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    found.append(urljoin(origin, "/apple-touch-icon.png"))
    found.append(urljoin(origin, "/favicon.ico"))
    if parsed.netloc:
        found.append(
            f"https://www.google.com/s2/favicons?domain={parsed.netloc}&sz=128"
        )

    # preserve order, drop duplicates
    seen: set[str] = set()
    unique: list[str] = []
    for u in found:
        if u not in seen:
            seen.add(u)
            unique.append(u)
    return unique


def fetch_site_image(url: str, timeout: float = 10.0) -> Image.Image | None:
    """Fetch a representative image from the page (og:image → icon → favicon)."""
    page_url = normalize_url(url)
    html = ""
    try:
        resp = _SESSION.get(page_url, timeout=timeout, allow_redirects=True)
        resp.raise_for_status()
        page_url = resp.url
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "image/" in ctype:
            img = Image.open(io.BytesIO(resp.content))
            img.load()
            return img.convert("RGBA")
        # limit HTML parse size
        html = resp.text[:500_000]
    except Exception:
        html = ""

    for candidate in _candidate_image_urls(page_url, html):
        img = _download_image(candidate, timeout=min(timeout, 8.0))
        if img is not None:
            return img
    return None


def make_qr_with_logo(
    url: str,
    logo: Image.Image | None = None,
    *,
    box_size: int = 10,
    border: int = 2,
    fill_color: str = "black",
    back_color: str = "white",
    logo_ratio: float = 0.18,
    error_correction: int = ERROR_CORRECT_H,
) -> Image.Image:
    """Generate a QR code image; optionally paste a logo at the center."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=error_correction,
        box_size=box_size,
        border=border,
    )
    qr.add_data(normalize_url(url.strip()) if url.strip() else url)
    qr.make(fit=True)

    img = qr.make_image(fill_color=fill_color, back_color=back_color).convert("RGBA")

    if logo is None:
        return img

    qr_w, qr_h = img.size
    logo_size = max(1, int(min(qr_w, qr_h) * logo_ratio))

    logo_rgba = logo.convert("RGBA")
    logo_rgba.thumbnail((logo_size, logo_size), Image.Resampling.LANCZOS)

    pad = max(2, int(logo_size * 0.12))
    bg_w = logo_rgba.size[0] + pad * 2
    bg_h = logo_rgba.size[1] + pad * 2
    bg = Image.new("RGBA", (bg_w, bg_h), (255, 255, 255, 255))
    bg.paste(logo_rgba, (pad, pad), logo_rgba)

    pos = ((qr_w - bg_w) // 2, (qr_h - bg_h) // 2)
    img.paste(bg, pos, bg)
    return img


def images_to_zip(images: list[tuple[str, Image.Image]]) -> bytes:
    """Pack (filename, image) pairs into a ZIP of PNGs."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, img in images:
            out = io.BytesIO()
            img.convert("RGB").save(out, format="PNG")
            zf.writestr(name, out.getvalue())
    return buf.getvalue()


def load_logo(uploaded) -> Image.Image | None:
    """Load a Streamlit UploadedFile (or file-like) as a Pillow image."""
    if uploaded is None:
        return None
    return Image.open(uploaded).convert("RGBA")
