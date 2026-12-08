"""Images for social posts: a card made from the post's own words, or a picture someone uploads, made ready for
the networks.

Instagram will not post without an image, and its feed takes JPEGs between 4:5 (tall) and 1.91:1 (wide). A card is
drawn here with Pillow and the bundled Figtree font, so it costs no model call: the headline is the post's first
sentence (or what the person types), on one of a few colour schemes picked from the workspace's name so a
workspace's posts look alike. An uploaded picture is checked to be an image, cropped into that range, scaled to
at most 1440 pixels wide and saved again as a JPEG, which also drops what the camera wrote into it (place, device).
"""
from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path

FONTS = Path(__file__).parent / "static" / "fonts"
SIZE = (1080, 1350)                    # 4:5, the tallest Instagram's feed shows whole
MAX_UPLOAD = 8 * 1024 * 1024

# background, headline, accent, small text
SCHEMES = [
    ("#14324a", "#ffffff", "#f2b134", "#b9cbd8"),     # ink blue and saffron
    ("#f4efe6", "#1d2b24", "#2f7d5b", "#5c6b63"),     # paper and leaf green
    ("#3b1f2b", "#fff6ee", "#ff8a65", "#d9bfc8"),     # plum and coral
    ("#0f3d3e", "#f1f7f4", "#7fd1b9", "#a9c6c0"),     # deep teal and mint
    ("#ffffff", "#17212b", "#3866d6", "#5d6875"),     # white and a clear blue
]


class CardError(ValueError):
    """What is wrong with an image or a card's words, said for the person."""


def _pil():
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageOps  # pylint: disable=import-outside-toplevel
    except ImportError as e:            # Pillow comes with Python 3.11 and newer (see pyproject.toml)
        raise CardError("pictures need Pillow on this hub: pip install pillow") from e
    return Image, ImageDraw, ImageFont, ImageOps


def scheme(workspace: str, pick: int | None = None) -> tuple[str, str, str, str]:
    i = pick if pick is not None else int(hashlib.sha256(workspace.encode()).hexdigest(), 16)
    return SCHEMES[i % len(SCHEMES)]


def clean(text: str) -> str:
    """What the font can draw: emoji, hashtags, links and mentions go; ₹ becomes Rs."""
    text = re.sub(r"https?://\S+|#\w+|@\w+", "", text or "").replace("₹", "Rs ")
    text = re.sub(r"[^\x20-\x7e -ɏ‐-‧]", "", text)
    return re.sub(r"\s+", " ", text).strip(" -–—:|")


def headline(text: str) -> str:
    """A post's first sentence, at most 14 words."""
    first = re.split(r"(?<=[.!?])\s|\n", (text or "").strip(), maxsplit=1)[0]
    words = clean(first).split()
    return " ".join(words[:14]) + ("…" if len(words) > 14 else "")


def _font(bold: bool, size: int):
    return _pil()[2].truetype(str(FONTS / ("Figtree-Bold.ttf" if bold else "Figtree-Regular.ttf")), size)


def _wrap(draw, text: str, font, width: int) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        trial = f"{lines[-1]} {word}" if lines else word
        if lines and draw.textlength(trial, font=font) <= width:
            lines[-1] = trial
        else:
            lines.append(word)
    return lines


def card(words: str, workspace: str, by: str = "", pick: int | None = None) -> bytes:
    """A 1080x1350 JPEG: the words large, left-aligned, the largest size that fits; the workspace's name at the
    bottom, with `by` (a handle or site) beside it."""
    Image, ImageDraw, _, _ = _pil()  # noqa: N806  # pylint: disable=invalid-name
    words = clean(words)
    if not words:
        raise CardError("give the card some words: emoji, hashtags and links are left off it")
    bg, ink, accent, small = scheme(workspace, pick)
    img = Image.new("RGB", SIZE, bg)
    d = ImageDraw.Draw(img)
    margin, width = 96, SIZE[0] - 2 * 96
    size, lines = 112, []
    while size >= 52:                                 # the largest size at which it fits in seven lines
        font = _font(True, size)
        lines = _wrap(d, words, font, width)
        if len(lines) <= 7 and all(d.textlength(ln, font=font) <= width for ln in lines):
            break
        size -= 6
    font = _font(True, size)
    lines = lines[:7]
    step = int(size * 1.12)
    block = step * len(lines)
    top = max(220, (SIZE[1] - block) // 2 - 40)
    d.rectangle([margin, top - 64, margin + 120, top - 52], fill=accent)
    for i, ln in enumerate(lines):
        d.text((margin, top + i * step), ln, font=font, fill=ink)
    foot = _font(False, 34)
    name = clean(workspace)[:40]
    d.text((margin, SIZE[1] - 120), name, font=_font(True, 34), fill=ink)
    if by := clean(by)[:48]:
        d.text((margin + d.textlength(name + "   ", font=_font(True, 34)), SIZE[1] - 120), by, font=foot, fill=small)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90, optimize=True)
    return out.getvalue()


def ready(data: bytes) -> bytes:
    """An uploaded picture as the networks take it: a JPEG between 4:5 and 1.91:1, at most 1440 wide, no metadata."""
    Image, _, _, ImageOps = _pil()  # noqa: N806  # pylint: disable=invalid-name
    if len(data) > MAX_UPLOAD:
        raise CardError("the image is larger than 8 MB")
    try:
        img = Image.open(io.BytesIO(data))
        if img.format not in ("JPEG", "PNG", "WEBP"):
            raise CardError("send a JPEG, PNG or WebP picture")
        if img.width * img.height > 40_000_000:
            raise CardError("the image is too large: at most 40 megapixels")
        img = ImageOps.exif_transpose(img)
        img.load()
    except (OSError, Image.DecompressionBombError) as e:
        raise CardError("that is not a picture that can be read") from e
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        flat = Image.new("RGB", img.size, "#ffffff")
        flat.paste(img, mask=img.getchannel("A"))
        img = flat
    img = img.convert("RGB")
    w, h = img.size
    if w / h < 0.8:                                   # too tall: keep the middle at 4:5
        nh = int(w / 0.8)
        img = img.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    elif w / h > 1.91:                                # too wide: keep the middle at 1.91:1
        nw = int(h * 1.91)
        img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    if img.width > 1440:
        img = img.resize((1440, round(img.height * 1440 / img.width)), Image.Resampling.LANCZOS)
    if img.width < 320:
        raise CardError("the image is too small: at least 320 pixels wide")
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88, optimize=True)
    return out.getvalue()
