import glob
import os
import unicodedata

import music_bot as _mb

_HERE = os.path.dirname(os.path.abspath(__file__))


def _local_fonts():
    files = []
    for folder in (_HERE, os.path.join(_HERE, "fonts")):
        files += glob.glob(os.path.join(folder, "*.ttf"))
        files += glob.glob(os.path.join(folder, "*.otf"))

    def rank(p):
        n = os.path.basename(p).lower()
        if "700" in n or ("bold" in n and "semi" not in n and "extra" not in n):
            return 0
        if "400" in n or "regular" in n:
            return 1
        return 2

    return sorted(files, key=rank)


_orig_candidates = _mb._font_candidates
_mb._font_candidates = lambda: _local_fonts() + _orig_candidates()
_mb.FONT_CACHE.clear()

_SMALL = {
    "ᴀ": "a", "ʙ": "b", "ᴄ": "c", "ᴅ": "d", "ᴇ": "e", "ꜰ": "f",
    "ɢ": "g", "ʜ": "h", "ɪ": "i", "ᴊ": "j", "ᴋ": "k", "ʟ": "l",
    "ᴍ": "m", "ɴ": "n", "ᴏ": "o", "ᴘ": "p", "ꞯ": "q", "ʀ": "r",
    "ꜱ": "s", "ᴛ": "t", "ᴜ": "u", "ᴠ": "v", "ᴡ": "w", "ʏ": "y",
    "ᴢ": "z",
}
_SMALL_MAP = str.maketrans(_SMALL)

_orig_norm = _mb._normalize_fancy_text


def _norm(text, fallback=""):
    text = unicodedata.normalize("NFKC", str(text or "")).translate(_SMALL_MAP)
    return _orig_norm(text, fallback=fallback)


_mb._normalize_fancy_text = _norm
