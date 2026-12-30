import glob
import io
import os
import unicodedata

from PIL import Image, ImageDraw, ImageFont

import music_bot as _mb

_HERE = os.path.dirname(os.path.abspath(__file__))


def _paths():
    found = [os.path.join(_HERE, "notosansarabic-700.ttf")]
    noto = "/usr/share/fonts/truetype/noto/"
    for name in ("NotoSans-Bold", "NotoSansMath-Regular", "NotoSansSymbols-Regular",
                 "NotoSansSymbols2-Regular"):
        found.append(noto + name + ".ttf")
    found.append("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    found.append("/usr/share/fonts/truetype/dejavu/DejaVuMathTeXGyre.ttf")
    found += sorted(glob.glob(noto + "*-Regular.ttf"))
    return [p for p in found if os.path.exists(p)]


_PATHS = _paths()
_FONTS = {}
_HAS = {}
_PICK = {}


def _font(path, size):
    key = (path, size)
    if key not in _FONTS:
        _FONTS[key] = ImageFont.truetype(path, size)
    return _FONTS[key]


def _glyph(font, ch):
    mask = font.getmask(ch)
    return mask.size, bytes(mask)


def _has(path, ch):
    key = (path, ch)
    if key not in _HAS:
        font = _font(path, 24)
        _HAS[key] = _glyph(font, ch) != _glyph(font, "\U0010FFFF")
    return _HAS[key]


def _pick(ch):
    if ch not in _PICK:
        _PICK[ch] = next((p for p in _PATHS if _has(p, ch)), None)
    return _PICK[ch]


def _runs(text):
    runs = []
    for ch in text:
        if runs and (ch == " " or unicodedata.combining(ch)):
            runs[-1][1] += ch
            continue
        # no font for this letter: fall back to its plain form, not a box
        chars = ch if _pick(ch) else unicodedata.normalize("NFKC", ch)
        for c in chars:
            path = _pick(c)
            if path is None:
                continue
            if runs and runs[-1][0] == path:
                runs[-1][1] += c
            else:
                runs.append([path, c])
    if any(unicodedata.bidirectional(c) in ("R", "AL") for c in text):
        runs.reverse()
    return runs


_orig_text = ImageDraw.ImageDraw.text


def _text(self, xy, text, fill=None, font=None, *args, **kwargs):
    if not _PATHS or not isinstance(font, ImageFont.FreeTypeFont) or args or kwargs:
        return _orig_text(self, xy, text, fill, font, *args, **kwargs)
    x, y = xy
    baseline = y + font.getmetrics()[0]
    for path, part in _runs(str(text)):
        f = _font(path, font.size)
        _orig_text(self, (x, baseline), part, fill=fill, font=f, anchor="ls")
        x += f.getlength(part)


ImageDraw.ImageDraw.text = _text


def _keep(text, البديل=""):
    clean = "".join(c for c in str(text or "") if unicodedata.category(c) not in ("Cc", "Cf"))
    return " ".join(clean.split()) or البديل


_mb._تطبيع_النص = _keep

_orig_card = _mb.بناء_لوحة_تحكم_الروم


def _card(*args, **kwargs):
    data = _orig_card(*args, **kwargs)
    room = args[0] if args else kwargs.get("الغرفة")
    humans = [m for m in room.members if not m.bot][:8]
    if not data or not humans or not _PATHS:
        return data
    img = Image.open(io.BytesIO(data)).convert("RGBA")
    width, height = img.size
    draw = ImageDraw.Draw(img)
    circle = max(72, min(128, int(width * 0.088)))
    gap = int(circle * 0.28)
    total = len(humans) * circle + (len(humans) - 1) * gap
    start = max(40, (width - total) // 2)
    top = int(height * 0.355) + circle // 2 + 10
    font = _font(_PATHS[0], max(16, int(height * 0.026)))

    def size_of(s):
        return sum(_font(p, font.size).getlength(t) for p, t in _runs(s))

    for i, member in enumerate(humans):
        name = _keep(member.display_name)
        while name and size_of(name) > circle + gap - 6:
            name = name[:-1]
        x = start + i * (circle + gap) + (circle - size_of(name)) / 2
        draw.text((x + 2, top + 2), name, fill=(0, 0, 0, 200), font=font)
        draw.text((x, top), name, fill=(255, 250, 244, 255), font=font)

    out = io.BytesIO()
    img.save(out, format="PNG", compress_level=3)
    return out.getvalue()


_mb.بناء_لوحة_تحكم_الروم = _card
