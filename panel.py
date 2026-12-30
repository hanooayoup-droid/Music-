"""Draws the control panel image."""
import glob
import io
import math
import os
import unicodedata

from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
BACKGROUND = os.getenv("CONTROL_PANEL_PATH", "control_sudanship_panel.jpg").strip()
BOX = (46, 229, 1034, 303)  # members rectangle, measured on a 1080x607 image


def _font_paths():
    noto = "/usr/share/fonts/truetype/noto/"
    paths = [os.path.join(HERE, "notosansarabic-700.ttf")]
    paths += [noto + n + ".ttf" for n in ("NotoSans-Bold", "NotoSansMath-Regular",
                                          "NotoSansSymbols-Regular", "NotoSansSymbols2-Regular")]
    paths.append("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    paths += sorted(glob.glob(noto + "*-Regular.ttf"))
    return [p for p in paths if os.path.exists(p)]


PATHS = _font_paths()
_fonts, _pick_cache, _background = {}, {}, {}


def _font(path, size):
    if (path, size) not in _fonts:
        _fonts[path, size] = ImageFont.truetype(path, size)
    return _fonts[path, size]


def _glyph(font, char):
    mask = font.getmask(char)
    return mask.size, bytes(mask)


def _pick(char):
    """First font that really has this letter (decorated names need several)."""
    if char not in _pick_cache:
        _pick_cache[char] = next(
            (p for p in PATHS if _glyph(_font(p, 24), char) != _glyph(_font(p, 24), "\U0010FFFF")),
            None)
    return _pick_cache[char]


def _runs(text):
    text = "".join(c for c in str(text) if unicodedata.category(c) not in ("Cc", "Cf"))
    runs = []
    for char in text:
        if runs and (char == " " or unicodedata.combining(char)):
            runs[-1][1] += char
            continue
        for c in (char if _pick(char) else unicodedata.normalize("NFKC", char)):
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


def _width(text, size):
    return sum(_font(p, size).getlength(t) for p, t in _runs(text))


def _fit(text, size, limit):
    text = str(text)
    while text and _width(text, size) > limit:
        text = text[:-1]
    return text


def _text(draw, x, y, text, size, fill):
    baseline = y + size
    for path, part in _runs(text):
        font = _font(path, size)
        draw.text((x, baseline), part, fill=fill, font=font, anchor="ls")
        x += font.getlength(part)


def _base():
    if not _background:
        path = BACKGROUND if os.path.exists(BACKGROUND) else os.path.join(HERE, os.path.basename(BACKGROUND))
        image = (Image.open(path).convert("RGB") if os.path.exists(path)
                 else Image.new("RGB", (1080, 607), (36, 21, 16)))
        _background["image"] = image.resize((1080, 607), Image.Resampling.LANCZOS)
    return _background["image"].copy()


def layout(count):
    """Best grid so that every member fits inside the rectangle."""
    width, height = BOX[2] - BOX[0], BOX[3] - BOX[1]
    best = None
    for rows in range(1, 6):
        cols = math.ceil(count / rows)
        cell_w, cell_h = min(width / cols, 110), height / rows
        names = rows == 1 and cell_w >= 50
        size = int(min(cell_w - 3, cell_h - (19 if names else 3)))
        if best is None or size > best[0]:
            best = (size, rows, cols, cell_w, cell_h, names)
    return best


def _members(image, members):
    if not members:
        return
    size, rows, cols, cell_w, cell_h, names = layout(len(members))
    size = max(size, 8)
    draw = ImageDraw.Draw(image)
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    mask = mask.resize((size, size), Image.Resampling.LANCZOS)
    for index, (name, avatar, owner) in enumerate(members):
        row, col = divmod(index, cols)
        in_row = min(cols, len(members) - row * cols)
        left = (BOX[0] + BOX[2]) / 2 - in_row * cell_w / 2
        x = int(left + col * cell_w + (cell_w - size) / 2)
        y = int(BOX[1] + row * cell_h + (1 if names else (cell_h - size) / 2))
        try:
            picture = ImageOps.fit(Image.open(io.BytesIO(avatar)).convert("RGB"), (size, size))
        except Exception:
            picture = Image.new("RGB", (size, size), (92, 58, 40))
        image.paste(picture, (x, y), mask)
        draw.ellipse((x, y, x + size, y + size),
                     outline=(245, 198, 66) if owner else (180, 145, 115),
                     width=3 if owner else 1)
        if owner and size >= 24:  # small crown on the owner
            w, cx = size * 0.46, x + size / 2
            top, low = max(BOX[1] - 4, y - w * 0.3), y + w * 0.3
            draw.polygon([(cx - w / 2, low), (cx - w / 2, top), (cx - w / 4, (top + low) / 2),
                          (cx, top - 2), (cx + w / 4, (top + low) / 2), (cx + w / 2, top),
                          (cx + w / 2, low)], fill=(245, 198, 66), outline=(120, 72, 12))
        if names:
            label = _fit(name, 12, cell_w - 4)
            tx = x + size / 2 - _width(label, 12) / 2
            _text(draw, tx, y + size + 2, label, 12, (255, 250, 244))


def _clock(seconds):
    seconds = int(seconds or 0)
    return f"{seconds // 60}:{seconds % 60:02d}"


def _cover_area(image, box, sample_x):
    """Paint over placeholder text using the bar colour next to it."""
    draw = ImageDraw.Draw(image)
    for y in range(box[1], box[3]):
        draw.line((box[0], y, box[2], y), fill=image.getpixel((sample_x, y)))


def _now_playing(image, track, position, cover):
    _cover_area(image, (182, 521, 700, 556), 705)
    _cover_area(image, (110, 570, 145, 583), 150)
    _cover_area(image, (712, 570, 746, 583), 700)
    draw = ImageDraw.Draw(image)
    if cover:
        try:
            art = ImageOps.fit(Image.open(io.BytesIO(cover)).convert("RGB"), (54, 54))
            image.paste(art, (49, 524))
        except Exception:
            pass
    _text(draw, 188, 522, _fit(track["title"], 15, 500), 15, (255, 250, 244))
    _text(draw, 188, 540, _fit(track["uploader"], 12, 500), 12, (225, 198, 172))
    total = track.get("duration") or 0
    _text(draw, 115, 569, _clock(position), 11, (235, 215, 195))
    _text(draw, 716, 569, _clock(total) if total else "LIVE", 11, (235, 215, 195))
    if total:
        x = 119 + int(min(1, position / total) * 620)
        draw.line((119, 565, x, 565), fill=(245, 198, 66), width=4)


def render(members, track=None, position=0, cover=None):
    """members: list of (name, avatar_bytes, is_owner). Returns JPEG bytes."""
    image = _base()
    _members(image, members)
    if track:
        _now_playing(image, track, position, cover)
    output = io.BytesIO()
    image.save(output, "JPEG", quality=92)
    return output.getvalue()
