"""Pillow-based certificate rendering, font resolution, and ZIP export."""

from __future__ import annotations

import io
import re
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageColor, ImageDraw, ImageFont

# Maps (font_family, bold, italic) -> filename in static/fonts/
_FONT_MAP: dict[tuple[str, bool, bool], str] = {
    ("sans", False, False): "DejaVuSans.ttf",
    ("sans", True, False): "DejaVuSans-Bold.ttf",
    ("sans", False, True): "DejaVuSans-Oblique.ttf",
    ("sans", True, True): "DejaVuSans-BoldOblique.ttf",
    ("serif", False, False): "DejaVuSerif.ttf",
    ("serif", True, False): "DejaVuSerif-Bold.ttf",
    ("serif", False, True): "DejaVuSerif-Italic.ttf",
    ("serif", True, True): "DejaVuSerif-BoldItalic.ttf",
    ("mono", False, False): "DejaVuSansMono.ttf",
    ("mono", True, False): "DejaVuSansMono-Bold.ttf",
    ("mono", False, True): "DejaVuSansMono.ttf",
    ("mono", True, True): "DejaVuSansMono-Bold.ttf",
}

_ANCHOR_MAP = {
    "left": "lt",
    "center": "mt",
    "right": "rt",
}


def parse_color(color_value: str) -> tuple[int, int, int, int] | str:
    """Safely parse hex or rgb(...) color strings for Pillow."""
    val = (color_value or "#000000").strip()
    try:
        rgba = ImageColor.getcolor(val, "RGBA")
        return rgba
    except ValueError:
        return (0, 0, 0, 255)


@lru_cache(maxsize=64)
def load_font(fonts_dir: str, font_family: str, bold: bool, italic: bool, font_size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    key = (font_family.lower(), bool(bold), bool(italic))
    filename = _FONT_MAP.get(key, "DejaVuSans-Bold.ttf")
    font_path = Path(fonts_dir) / filename
    if font_path.exists():
        return ImageFont.truetype(str(font_path), font_size)
    # Fallback to system DejaVu if bundled font missing
    sys_path = Path("/usr/share/fonts/truetype/dejavu") / filename
    if sys_path.exists():
        return ImageFont.truetype(str(sys_path), font_size)
    return ImageFont.load_default()


def render_certificate(
    base_image: Image.Image,
    placements: list[dict[str, Any]],
    row: dict[str, str],
    fonts_dir: Path,
) -> Image.Image:
    """Render a single certificate image with all placements overlaid."""
    canvas = base_image.convert("RGBA").copy()
    draw = ImageDraw.Draw(canvas)
    width, height = canvas.size

    for p in placements:
        kind = p.get("kind", "column")
        if kind == "static":
            text = str(p.get("text") or "")
        else:
            col = p.get("col", "")
            if not col or col not in row:
                continue
            text = str(row.get(col, ""))

        if not text:
            continue

        font_size = max(6, min(400, int(p.get("font_size", 32))))
        font_family = p.get("font_family", "sans")
        bold = bool(p.get("bold", True))
        italic = bool(p.get("italic", False))
        align = p.get("align", "left")
        color = parse_color(p.get("color", "#000000"))

        font = load_font(str(fonts_dir), font_family, bold, italic, font_size)
        x = int(float(p.get("x", 0.5)) * width)
        y = int(float(p.get("y", 0.5)) * height)
        anchor = _ANCHOR_MAP.get(align, "lt")

        draw.text((x, y), text, fill=color, font=font, anchor=anchor)

    return canvas


def render_preview_png_bytes(
    image_path: Path,
    placements: list[dict[str, Any]],
    row: dict[str, str],
    fonts_dir: Path,
    max_width: int = 1200,
) -> bytes:
    """Render a single certificate row to PNG bytes for live editor preview."""
    with Image.open(image_path) as base:
        rendered = render_certificate(base, placements, row, fonts_dir)
    if rendered.width > max_width:
        ratio = max_width / rendered.width
        rendered = rendered.resize((max_width, int(rendered.height * ratio)), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    rendered.save(buf, format="PNG")
    return buf.getvalue()


def _safe_recipient_stem(name: str, index: int) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", (name or "").strip()).strip("_").lower()
    if cleaned:
        return f"{index + 1:03d}_{cleaned[:40]}"
    return f"{index + 1:03d}_certificate"


def render_batch(
    image_path: Path,
    placements: list[dict[str, Any]],
    rows: list[dict[str, str]],
    out_dir: Path,
    fonts_dir: Path,
    output_format: str = "png",
    name_column: str | None = None,
    email_column: str | None = None,
) -> list[dict[str, Any]]:
    """Render certificates for all rows and return per-row item metadata."""
    fmt = output_format.lower().strip()
    if fmt not in ("png", "pdf"):
        fmt = "png"

    out_dir.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, Any]] = []

    with Image.open(image_path) as raw_base:
        base_rgba = raw_base.convert("RGBA")
        for idx, row in enumerate(rows):
            rendered = render_certificate(base_rgba, placements, row, fonts_dir)
            recipient_name = (row.get(name_column) or "").strip() if name_column else ""
            email = (row.get(email_column) or "").strip() if email_column else ""
            stem = _safe_recipient_stem(recipient_name, idx)
            filename = f"{stem}.{fmt}"
            dest = out_dir / filename

            if fmt == "pdf":
                rendered.convert("RGB").save(dest, format="PDF", resolution=150.0)
            else:
                rendered.save(dest, format="PNG")

            items.append(
                {
                    "index": idx,
                    "filename": filename,
                    "recipient_name": recipient_name or f"Recipient {idx + 1}",
                    "email": email,
                    "status": "pending",
                    "sent_at": None,
                    "error": None,
                }
            )

    return items


def build_batch_zip(batch_dir: Path, filenames: list[str]) -> io.BytesIO:
    """Create an in-memory ZIP archive containing the generated certificate files."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in filenames:
            fpath = (batch_dir / fname).resolve()
            if fpath.is_relative_to(batch_dir.resolve()) and fpath.is_file():
                zf.write(fpath, arcname=fname)
    buf.seek(0)
    return buf
