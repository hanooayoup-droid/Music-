import asyncio
import concurrent.futures
import ctypes.util
import importlib.util
import io
import json
import os
import random
import re
import subprocess
import time
import unicodedata
import urllib.parse
import urllib.request
from typing import Awaitable, Callable

import discord
from discord.ext import commands

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

    PIL_AVAILABLE = True
except Exception:
    Image = None
    ImageDraw = None
    ImageFilter = None
    ImageFont = None
    ImageOps = None
    PIL_AVAILABLE = False


BLOCKED_WORDS = (
    "drm",
    "preview",
    "snippet",
    "teaser",
    "trailer",
    "reaction",
    "mixtape",
    "dj set",
    "full album",
)

BLOCKED_URL_PARTS = (
    "/sets/",
    "/albums/",
    "/playlists/",
)

QURAN_KEYWORDS = (
    "quran",
    "surah",
    "recitation",
    "قرآن",
    "قران",
    "سورة",
    "سوره",
    "تلاوة",
    "تلاوه",
    "مصحف",
    "الرقية",
    "الرقيه",
)

PODCAST_KEYWORDS = (
    "podcast",
    "episode",
    "interview",
    "بودكاست",
    "حلقة",
    "لقاء",
)

DIRECT_AUDIO_EXTS = (".mp3", ".ogg", ".wav", ".m3u8", ".aac", ".flac", ".opus")
ALLOWED_SEARCH_ENGINES = tuple(
    x.strip().lower()
    for x in (os.getenv("MUSIC_SEARCH_ENGINES") or "yt,sc,bc").split(",")
    if x.strip()
) or ("yt", "sc", "bc")

MIN_DURATION_SEC = 120
MAX_DURATION_SEC = 3600

SEARCH_CONCURRENCY = int(os.getenv("SEARCH_CONCURRENCY", "4"))
SEARCH_SEMAPHORE = asyncio.Semaphore(max(1, SEARCH_CONCURRENCY))
SEARCH_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
    max_workers=max(4, min(12, SEARCH_CONCURRENCY * 2))
)
SEARCH_CACHE: dict[str, tuple[float, list[dict]]] = {}
SEARCH_CACHE_TTL = 300.0

IMAGE_CACHE: dict[str, bytes] = {}
FONT_CACHE: dict[tuple[str, int], object] = {}

PANEL_BANNER_URL = os.getenv("PANEL_BANNER_URL", "").strip()
HUB_BANNER_PATH = os.getenv("HUB_BANNER_PATH", "assets/hub_banner.jpg").strip()
HUB_AVATARS_DIR = os.getenv("HUB_AVATARS_DIR", "assets/avatars").strip()
PLAYER_CARD_PATH = os.getenv("PLAYER_CARD_PATH", "assets/player_card.jpg").strip()
HUB_STATE_FILE = os.getenv("HUB_STATE_FILE", "/tmp/sudanship_hub_state.json").strip()
MUSIC_LOG_FILE = os.getenv("MUSIC_LOG_FILE", "/tmp/sudanship_music_log.json").strip()
HUB_BOT_COUNT = int(os.getenv("HUB_BOT_COUNT", "10"))
HUB_AVATAR_SCALE = float(os.getenv("HUB_AVATAR_SCALE", "0.068"))
FFMPEG_AUDIO_BITRATE = (os.getenv("FFMPEG_AUDIO_BITRATE") or "128k").strip()

DEFAULT_SLOT_LAYOUT = [
    (0.115, 0.505, HUB_AVATAR_SCALE),
    (0.195, 0.505, HUB_AVATAR_SCALE),
    (0.285, 0.505, HUB_AVATAR_SCALE),
    (0.365, 0.505, HUB_AVATAR_SCALE),
    (0.455, 0.505, HUB_AVATAR_SCALE),
    (0.545, 0.505, HUB_AVATAR_SCALE),
    (0.635, 0.505, HUB_AVATAR_SCALE),
    (0.715, 0.505, HUB_AVATAR_SCALE),
    (0.805, 0.505, HUB_AVATAR_SCALE),
    (0.885, 0.505, HUB_AVATAR_SCALE),
]


def _load_slot_layout(count: int) -> list[tuple[float, float, float]]:
    raw = (os.getenv("HUB_SLOT_COORDS") or "").strip()
    coords: list[tuple[float, float, float]] = []
    if raw:
        for part in raw.split(";"):
            nums = [x.strip() for x in part.split(",") if x.strip()]
            if len(nums) >= 2:
                try:
                    cx = float(nums[0])
                    cy = float(nums[1])
                    rad = float(nums[2]) if len(nums) >= 3 else HUB_AVATAR_SCALE
                    coords.append((cx, cy, rad))
                except ValueError:
                    pass
    if len(coords) >= count:
        return coords[:count]
    out = list(DEFAULT_SLOT_LAYOUT)
    while len(out) < count:
        idx = len(out)
        cx = 0.08 + (0.84 * (idx / max(1, count - 1)))
        out.append((cx, 0.505, HUB_AVATAR_SCALE))
    return out[:count]


SLOT_LAYOUT = _load_slot_layout(HUB_BOT_COUNT)

GLOBAL_HUB = None
ACTIVE_HUBS_BY_GUILD: dict[int, "MusicHubManager"] = {}


def parse_partial_emoji(raw: str | None) -> discord.PartialEmoji | None:
    if not raw:
        return None
    text = raw.strip()
    m = re.match(r"^<(a?):([A-Za-z0-9_]+):(\d+)>$", text)
    if m:
        return discord.PartialEmoji(
            animated=bool(m.group(1)),
            name=m.group(2),
            id=int(m.group(3)),
        )
    return None


EMOJI_NAMES = {
    "bot": os.getenv("EMOJI_NAME_BOT", "BOT"),
    "exit": os.getenv("EMOJI_NAME_EXIT", "exit"),
    "seek_fwd": os.getenv("EMOJI_NAME_SEEK_FWD", "10_"),
    "seek_rew": os.getenv("EMOJI_NAME_SEEK_REW", "11_"),
    "loop": os.getenv("EMOJI_NAME_LOOP_NAME", "loop"),
    "autoplay": os.getenv("EMOJI_NAME_AUTOPLAY", "smartautoplay"),
    "vol_up": os.getenv("EMOJI_NAME_VOL_UP", "10raf"),
    "vol_down": os.getenv("EMOJI_NAME_VOL_DOWN", "10_low"),
    "queue": os.getenv("EMOJI_NAME_QUEUE", "12_"),
    "prev": os.getenv("EMOJI_NAME_PREV", "4_"),
    "next": os.getenv("EMOJI_NAME_NEXT", "5_"),
    "stop": os.getenv("EMOJI_NAME_STOP", "2_"),
    "pause": os.getenv("EMOJI_NAME_PAUSE", "3_"),
    "play": os.getenv("EMOJI_NAME_PLAY", "1_"),
}


def resolve_guild_emoji(guild: discord.Guild | None, key: str, env_key: str | None = None):
    if env_key:
        parsed = parse_partial_emoji(os.getenv(env_key))
        if parsed:
            return parsed
    target_name = EMOJI_NAMES.get(key)
    if guild and target_name:
        for em in guild.emojis:
            if em.name == target_name:
                return em
    for hub in ACTIVE_HUBS_BY_GUILD.values():
        parent = getattr(hub, "parent_bot", None)
        if parent and target_name:
            for g in parent.guilds:
                for em in g.emojis:
                    if em.name == target_name:
                        return em
    return None


async def safe_defer(interaction: discord.Interaction, ephemeral: bool = True) -> bool:
    if interaction.response.is_done():
        return True
    try:
        await interaction.response.defer(ephemeral=ephemeral)
        return True
    except discord.NotFound as exc:
        if getattr(exc, "code", None) == 10062:
            return False
        raise
    except discord.HTTPException as exc:
        if getattr(exc, "code", None) in (10062, 40060):
            return False
        raise


async def safe_followup_send(interaction: discord.Interaction, **kwargs):
    try:
        return await interaction.followup.send(**kwargs)
    except discord.HTTPException as exc:
        if getattr(exc, "code", None) in (10062, 40060):
            return None
        raise


async def _replace_message_with_file(
    channel: discord.abc.Messageable,
    old_msg: discord.Message | None,
    file_bytes: bytes | None,
    filename: str,
    view: discord.ui.View,
) -> discord.Message | None:
    if old_msg is not None:
        try:
            await old_msg.delete()
        except Exception:
            pass
    fresh_file = discord.File(io.BytesIO(file_bytes), filename=filename) if file_bytes else None
    if fresh_file is not None:
        return await channel.send(file=fresh_file, view=view)
    return await channel.send(view=view)


def load_child_tokens_from_env(max_slots: int = HUB_BOT_COUNT) -> list[tuple[int, str]]:
    tokens: list[tuple[int, str]] = []
    first = (os.getenv("CHILD_TOKEN") or os.getenv("CHILD_TOKEN_1") or "").strip()
    if first:
        tokens.append((1, first))

    for slot in range(2, max_slots + 1):
        val = (os.getenv(f"CHILD_TOKEN_{slot}") or "").strip()
        if val:
            tokens.append((slot, val))
    return tokens


def load_opus():
    if discord.opus.is_loaded():
        return True
    names = [ctypes.util.find_library("opus"), "libopus.so.0", "libopus.so"]
    for name in names:
        if not name:
            continue
        try:
            discord.opus.load_opus(name)
            if discord.opus.is_loaded():
                return True
        except Exception:
            continue
    return False


def _is_url(text: str) -> bool:
    s = (text or "").strip().lower()
    return s.startswith("http://") or s.startswith("https://")


def _is_direct_audio_url(text: str) -> bool:
    s = (text or "").strip()
    if not _is_url(s):
        return False
    path = urllib.parse.urlparse(s).path.lower()
    return any(path.endswith(ext) for ext in DIRECT_AUDIO_EXTS)


def _is_quran_query(text: str) -> bool:
    low = (text or "").lower()
    return any(k in low for k in QURAN_KEYWORDS)


def _is_podcast_query(text: str) -> bool:
    low = (text or "").lower()
    return any(k in low for k in PODCAST_KEYWORDS)


def _clean_fallback_query(title: str, uploader: str = "") -> str:
    txt = f"{title} {uploader}".strip()
    txt = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", txt)
    txt = re.sub(
        r"\b(official|video|audio|lyrics|hd|4k|remix|prod\.?|ft\.?|feat\.?)\b",
        " ",
        txt,
        flags=re.I,
    )
    return " ".join(txt.split())[:80]


def _extract_spotify_query(text: str) -> str | None:
    s = (text or "").strip()
    if "open.spotify.com" not in s and not s.startswith("spotify:"):
        return None

    normalized = s
    if s.startswith("spotify:"):
        parts = s.split(":")
        if len(parts) >= 3:
            normalized = f"https://open.spotify.com/{parts[1]}/{parts[2]}"
    try:
        oembed_url = "https://open.spotify.com/oembed?url=" + urllib.parse.quote(normalized, safe="")
        req = urllib.request.Request(oembed_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            title = (data.get("title") or "").strip()
            if title:
                title = re.sub(r"\s*[-|–]\s*song and lyrics by.*$", "", title, flags=re.I)
                return title.strip()
    except Exception:
        pass

    m = re.search(
        r"open\.spotify\.com/(?:intl-[a-z-]+/)?(track|episode|album|playlist)/([A-Za-z0-9]+)",
        normalized,
    )
    if m:
        return f"{m.group(1)} {m.group(2)}"
    return None


def _extract_url_metadata(url: str) -> dict | None:
    try:
        p = subprocess.run(
            [
                "yt-dlp",
                "--dump-single-json",
                "--no-playlist",
                "--no-warnings",
                "--skip-download",
                url,
            ],
            capture_output=True,
            text=True,
            timeout=8,
        )
    except Exception:
        return None
    if p.returncode != 0 or not p.stdout.strip():
        return None
    try:
        data = json.loads(p.stdout)
    except Exception:
        return None
    thumbs = data.get("thumbnails") or []
    thumb = data.get("thumbnail") or (thumbs[-1].get("url") if thumbs else None)
    return {
        "title": (data.get("title") or "Untitled").strip(),
        "url": data.get("webpage_url") or url,
        "thumbnail": thumb,
        "duration": data.get("duration"),
        "uploader": (data.get("uploader") or data.get("channel") or "Unknown artist").strip(),
        "source": "url",
    }


def _is_valid_media_item(item: dict, allow_quran: bool = False, allow_podcast: bool = False) -> bool:
    url = (item.get("webpage_url") or item.get("url") or "").lower()
    if not url or any(p in url for p in BLOCKED_URL_PARTS):
        return False

    title = (item.get("title") or "").lower()
    if not allow_quran and not allow_podcast and any(w in title for w in BLOCKED_WORDS):
        return False

    duration = item.get("duration")
    if isinstance(duration, (int, float)) and duration > 0:
        if allow_quran:
            return True
        if duration < MIN_DURATION_SEC:
            return False
        if duration > MAX_DURATION_SEC:
            return False

    return True


def _run_search_engine(
    engine: str,
    query: str,
    limit: int = 16,
    allow_quran: bool = False,
    allow_podcast: bool = False,
) -> list[dict]:
    engine_map = {
        "yt": ("ytsearch", "yt"),
        "sc": ("scsearch", "sc"),
        "bc": ("bcsearch", "bc"),
    }
    if engine not in engine_map:
        return []
    prefix, tag = engine_map[engine]

    try:
        p = subprocess.run(
            [
                "yt-dlp",
                "--dump-single-json",
                "--flat-playlist",
                "--no-warnings",
                "--skip-download",
                "--playlist-end",
                str(limit),
                f"{prefix}{limit}:{query}",
            ],
            capture_output=True,
            text=True,
            timeout=9,
        )
    except Exception:
        return []
    if p.returncode != 0 or not p.stdout.strip():
        return []
    try:
        data = json.loads(p.stdout)
    except Exception:
        return []

    results = []
    seen_urls = set()
    for item in data.get("entries") or []:
        if not item:
            continue
        item_is_podcast = allow_podcast or _is_podcast_query(item.get("title") or "")
        if not _is_valid_media_item(item, allow_quran=allow_quran, allow_podcast=item_is_podcast):
            continue
        url = item.get("webpage_url") or item.get("url")
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        thumbs = item.get("thumbnails") or []
        thumb = item.get("thumbnail") or (thumbs[-1].get("url") if thumbs else None)
        results.append({
            "title": (item.get("title") or "Untitled").strip(),
            "url": url,
            "thumbnail": thumb,
            "duration": item.get("duration"),
            "uploader": (item.get("uploader") or item.get("channel") or "Unknown artist").strip(),
            "source": tag,
        })
    return results


def _prune_search_cache():
    if len(SEARCH_CACHE) <= 128:
        return
    now = time.monotonic()
    expired = [k for k, (ts, _) in SEARCH_CACHE.items() if (now - ts) >= SEARCH_CACHE_TTL]
    for k in expired:
        SEARCH_CACHE.pop(k, None)
    if len(SEARCH_CACHE) > 256:
        for k in list(SEARCH_CACHE.keys())[:128]:
            SEARCH_CACHE.pop(k, None)


def media_search(query: str, preferred_engine: str | None = None) -> list[dict]:
    raw = " ".join((query or "").strip().split())
    if not raw:
        return []

    if _is_direct_audio_url(raw):
        name = os.path.basename(urllib.parse.urlparse(raw).path) or "Direct Stream"
        return [{
            "title": name,
            "url": raw,
            "thumbnail": None,
            "duration": None,
            "uploader": "Direct Link",
            "source": "direct",
        }]

    spotify_q = _extract_spotify_query(raw)
    if _is_url(raw) and not spotify_q:
        meta = _extract_url_metadata(raw)
        if meta:
            return [meta]
        raw = urllib.parse.unquote(urllib.parse.urlparse(raw).path).replace("-", " ").replace("_", " ").strip()

    q = spotify_q or raw
    allow_quran = _is_quran_query(q)
    allow_podcast = _is_podcast_query(q)

    base_order = list(ALLOWED_SEARCH_ENGINES)
    if preferred_engine:
        order = [preferred_engine] + [e for e in base_order if e != preferred_engine]
    else:
        order = base_order

    cache_key = f"{','.join(order)}|{q.lower()}|q={allow_quran}|p={allow_podcast}"
    cached = SEARCH_CACHE.get(cache_key)
    if cached and (time.monotonic() - cached[0]) < SEARCH_CACHE_TTL:
        return [dict(x) for x in cached[1]]

    items: list[dict] = []
    seen_urls: set[str] = set()
    for eng in order:
        batch = _run_search_engine(
            eng, q, limit=14, allow_quran=allow_quran, allow_podcast=allow_podcast
        )
        for it in batch:
            if it["url"] not in seen_urls:
                seen_urls.add(it["url"])
                items.append(it)
        if len(items) >= 12:
            break

    final_items = items[:25]
    if final_items:
        _prune_search_cache()
        SEARCH_CACHE[cache_key] = (time.monotonic(), [dict(x) for x in final_items])
    return final_items


def resolve_stream(url: str) -> str:
    if _is_direct_audio_url(url):
        return url
    try:
        p = subprocess.run(
            [
                "yt-dlp",
                "-f",
                "bestaudio[protocol!*=m3u8]/bestaudio/best",
                "-g",
                "--no-playlist",
                "--no-warnings",
                url,
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("stream resolve timeout") from exc
    err = (p.stderr or "").strip()
    if "DRM protected" in err or p.returncode != 0 or not p.stdout.strip():
        raise RuntimeError((err or "Could not resolve audio stream")[-300:])
    return p.stdout.strip().splitlines()[0]


def fmt_time(seconds):
    if not seconds:
        return "00:00"
    seconds = max(0, int(seconds))
    hrs = seconds // 3600
    mins = (seconds % 3600) // 60
    secs = seconds % 60
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def _download_bytes(url: str) -> bytes | None:
    if not url:
        return None
    if url in IMAGE_CACHE:
        return IMAGE_CACHE[url]
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = resp.read()
            if data:
                if len(IMAGE_CACHE) > 256:
                    IMAGE_CACHE.clear()
                IMAGE_CACHE[url] = data
                return data
    except Exception:
        return None
    return None


_FULLWIDTH_MAP = str.maketrans({chr(0xFF01 + i): chr(0x21 + i) for i in range(94)})
_SYMBOL_MAP = {
    "\u2014": "-",
    "\u2013": "-",
    "\u2212": "-",
    "\u00a0": " ",
    "\u2026": "...",
}


def _normalize_fancy_text(text: str, fallback: str = "") -> str:
    if not text:
        return fallback
    s = str(text)
    for k, v in _SYMBOL_MAP.items():
        s = s.replace(k, v)
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\ufe0e\ufe0f]", "", s)
    s = s.translate(_FULLWIDTH_MAP)

    out_chars: list[str] = []
    for ch in s:
        code = ord(ch)
        if 0x1D400 <= code <= 0x1D7FF:
            decomp = unicodedata.normalize("NFKD", ch)
            base = "".join(c for c in decomp if not unicodedata.combining(c))
            if base:
                out_chars.append(base)
                continue
        out_chars.append(unicodedata.normalize("NFKC", ch))
    s = "".join(out_chars)

    cleaned: list[str] = []
    for ch in s:
        code = ord(ch)
        if ch in "\r\n\t":
            cleaned.append(" ")
            continue
        if unicodedata.category(ch).startswith("C"):
            continue
        if (
            ch.isalnum()
            or ch in " -_|/:.,!?@#&+()[]'\"،؛"
            or (0x0600 <= code <= 0x06FF)
            or (0x0750 <= code <= 0x077F)
            or (0x08A0 <= code <= 0x08FF)
            or (0xFB50 <= code <= 0xFDFF)
            or (0xFE70 <= code <= 0xFEFF)
        ):
            cleaned.append(ch)
    result = " ".join("".join(cleaned).split()).strip()
    return result or fallback


def _sanitize_for_canvas(text: str) -> str:
    """Backward-compatible alias required by external patch modules (e.g. panel_fix.py)."""
    return _normalize_fancy_text(text, fallback="member")


def _font_candidates() -> list[str]:
    return [
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]


def _load_font(size: int):
    if not PIL_AVAILABLE:
        return None
    for path in _font_candidates():
        if os.path.exists(path):
            key = (path, size)
            if key in FONT_CACHE:
                return FONT_CACHE[key]
            try:
                f = ImageFont.truetype(path, size=size)
                FONT_CACHE[key] = f
                return f
            except Exception:
                pass
    return ImageFont.load_default()


def _resolve_existing_image(path: str) -> str | None:
    if not path:
        return None
    if os.path.exists(path):
        return path
    base, _ = os.path.splitext(path)
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        cand = base + ext
        if os.path.exists(cand):
            return cand
    return None


def _resolve_hub_banner_file(banner_path: str) -> str | None:
    resolved = _resolve_existing_image(banner_path)
    if resolved:
        return resolved
    for cand in ("hub_banner.jpg", "assets/hub_banner.jpg", "hub_banner.png", "assets/hub_banner.png"):
        if os.path.exists(cand):
            return cand
    return None


def _resolve_slot_avatar_file(avatars_dir: str, slot: int) -> str | None:
    dirs = [avatars_dir, "assets", "."]
    names = (f"{slot}", f"slot_{slot}", f"bot_{slot}", f"avatar_{slot}", f"music_{slot}")
    for d in dirs:
        if not d:
            continue
        for name in names:
            p = _resolve_existing_image(os.path.join(d, f"{name}.png"))
            if p:
                return p
    return None


def build_player_card_bytes(state: dict) -> bytes | None:
    if not PIL_AVAILABLE:
        return None

    card_path = _resolve_existing_image(PLAYER_CARD_PATH)
    base_card = (
        Image.open(card_path).convert("RGBA")
        if card_path
        else Image.new("RGBA", (1280, 380), (35, 30, 28, 255))
    )
    w, h = base_card.size

    item = state.get("current") or {}
    requester_name = _normalize_fancy_text(state.get("requester_name") or "member", fallback="member")
    requester_avatar = state.get("requester_avatar_bytes")
    thumb_bytes = state.get("current_thumb_bytes")

    if thumb_bytes:
        try:
            bg_img = Image.open(io.BytesIO(thumb_bytes)).convert("RGBA")
            bg_img = ImageOps.fit(bg_img, (w, h), method=Image.Resampling.BILINEAR)
            bg_img = bg_img.filter(ImageFilter.GaussianBlur(radius=1.5))
            dark = Image.new("RGBA", (w, h), (10, 9, 9, 125))
            canvas = Image.alpha_composite(bg_img, dark)
        except Exception:
            canvas = base_card.copy()
    else:
        canvas = base_card.copy()

    if card_path:
        canvas = Image.alpha_composite(canvas, base_card)

    draw = ImageDraw.Draw(canvas)

    av_size = max(36, int(h * 0.12))
    av_x = int(w * 0.032)
    av_y = int(h * 0.085)
    if requester_avatar:
        try:
            av_img = Image.open(io.BytesIO(requester_avatar)).convert("RGBA")
            av_img = ImageOps.fit(av_img, (av_size, av_size), method=Image.Resampling.BILINEAR)
            mask = Image.new("L", (av_size, av_size), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, av_size, av_size), fill=255)
            canvas.paste(av_img, (av_x, av_y), mask)
        except Exception:
            pass

    font_title = _load_font(max(24, int(h * 0.095)))
    font_sub = _load_font(max(16, int(h * 0.062)))
    font_small = _load_font(max(15, int(h * 0.056)))

    req_x = av_x + av_size + 12
    draw.text((req_x, av_y + 6), f"Playing by @{requester_name}", fill=(255, 250, 245, 255), font=font_small)

    title_txt = _normalize_fancy_text(item.get("title") or "No track playing", fallback="No track playing")[:52]
    artist_txt = _normalize_fancy_text(item.get("uploader") or "", fallback="")[:44]
    text_right_x = int(w * 0.965)

    title_bbox = draw.textbbox((0, 0), title_txt, font=font_title)
    title_w = title_bbox[2] - title_bbox[0]
    draw.text(
        (max(int(w * 0.04), text_right_x - title_w), int(h * 0.34)),
        title_txt,
        fill=(255, 252, 248, 255),
        font=font_title,
    )

    if artist_txt:
        sub_bbox = draw.textbbox((0, 0), artist_txt, font=font_sub)
        sub_w = sub_bbox[2] - sub_bbox[0]
        draw.text(
            (max(int(w * 0.04), text_right_x - sub_w), int(h * 0.49)),
            artist_txt,
            fill=(238, 224, 210, 240),
            font=font_sub,
        )

    vol_pct = int(round(state.get("volume", 0.5) * 100))
    draw.text((int(w * 0.915), int(h * 0.655)), f"{vol_pct}%", fill=(255, 250, 245, 255), font=font_small)

    duration = int(item.get("duration") or 0)
    elapsed = 0
    if state.get("current"):
        if state.get("paused") and state.get("paused_elapsed") is not None:
            elapsed = int(state["paused_elapsed"])
        elif state.get("started_at"):
            elapsed = max(0, int(time.monotonic() - state["started_at"]))
        if duration > 0:
            elapsed = min(elapsed, duration)

    bar_x1 = int(w * 0.04)
    bar_x2 = int(w * 0.96)
    bar_y = int(h * 0.81)
    ratio = (elapsed / duration) if duration > 0 else 0.0
    ratio = max(0.0, min(1.0, ratio))
    fill_x = bar_x1 + int((bar_x2 - bar_x1) * ratio)

    draw.line((bar_x1, bar_y, bar_x2, bar_y), fill=(255, 244, 234, 120), width=6)
    draw.line((bar_x1, bar_y, fill_x, bar_y), fill=(255, 255, 255, 255), width=7)

    time_y = bar_y + 12
    dur_label = fmt_time(duration) if duration > 0 else "LIVE"
    draw.text((bar_x1, time_y), f"{fmt_time(elapsed)} / {dur_label}", fill=(255, 250, 245, 250), font=font_small)

    buf = io.BytesIO()
    canvas.save(buf, format="PNG", optimize=False, compress_level=3)
    buf.seek(0)
    return buf.getvalue()


def new_state():
    return {
        "queue": [],
        "history": [],
        "current": None,
        "current_thumb_bytes": None,
        "requester_name": None,
        "requester_avatar_bytes": None,
        "volume": 0.5,
        "loop": False,
        "autoplay": False,
        "paused": False,
        "stopped_manually": False,
        "started_at": None,
        "paused_elapsed": 0,
        "panel_message": None,
        "panel_voice_channel_id": None,
        "panel_lock": None,
        "ticker_task": None,
        "idle_task": None,
        "summon_grace_until": 0.0,
        "switching_track": False,
        "play_lock": None,
        "play_generation": 0,
        "skip_streak": 0,
        "tracks_played": 0,
        "errors_count": 0,
    }


def _save_json_file(path: str, payload: dict):
    if not path:
        return
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f)
    except Exception:
        pass


def _load_json_file(path: str) -> dict:
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _save_hub_state(channel_id: int | None, message_id: int | None):
    if channel_id and message_id:
        _save_json_file(HUB_STATE_FILE, {"channel_id": channel_id, "message_id": message_id})


def _load_hub_state() -> tuple[int | None, int | None]:
    data = _load_json_file(HUB_STATE_FILE)
    return data.get("channel_id"), data.get("message_id")


def _save_music_log_channel(guild_id: int, channel_id: int):
    data = _load_json_file(MUSIC_LOG_FILE)
    data[str(guild_id)] = channel_id
    _save_json_file(MUSIC_LOG_FILE, data)


def _load_music_log_channel(guild_id: int) -> int | None:
    data = _load_json_file(MUSIC_LOG_FILE)
    val = data.get(str(guild_id))
    return int(val) if val else None


def build_queue_embed(items: list[dict], title: str = "sudanship | MusicBot") -> discord.Embed:
    first = items[0] if items else {}
    embed = discord.Embed(title=title, color=0x5C3A28)
    lines = []
    for i, it in enumerate(items[:10]):
        dur = fmt_time(it.get("duration")) if it.get("duration") else "LIVE"
        src = (it.get("source") or "").upper()
        tag = f" [{src}]" if src else ""
        lines.append(f"**{i + 1}.** {it['title']} — *{it.get('uploader', 'Unknown')}* (`{dur}`){tag}")
    embed.description = "\n".join(lines) if lines else "Queue is empty."
    thumb = first.get("thumbnail")
    if thumb:
        embed.set_thumbnail(url=thumb)
    return embed


class MusicHubManager:
    def __init__(
        self,
        base_banner_path: str = HUB_BANNER_PATH,
        avatars_dir: str = HUB_AVATARS_DIR,
        bot_count: int = HUB_BOT_COUNT,
    ):
        global GLOBAL_HUB
        self.base_banner_path = base_banner_path
        self.avatars_dir = avatars_dir
        self.bot_count = bot_count
        self.parent_bot: commands.Bot | None = None
        self.slots: dict[int, dict] = {
            i: {
                "busy": False,
                "guild_id": None,
                "channel_id": None,
                "bot_user_id": None,
                "bot_ref": None,
                "avatar_url": None,
                "avatar_bytes": None,
                "summon_fn": None,
                "return_fn": None,
                "leave_fn": None,
                "audio_lock": asyncio.Lock(),
            }
            for i in range(1, bot_count + 1)
        }
        self.panel_message: discord.Message | None = None
        self.panel_channel: discord.TextChannel | None = None
        self._lock = asyncio.Lock()
        self._alloc_lock = asyncio.Lock()
        self._dirty_event = asyncio.Event()
        self._updater_task: asyncio.Task | None = None
        GLOBAL_HUB = self

    def register_worker(
        self,
        slot: int,
        bot_user_id: int,
        summon_fn: Callable[[discord.Guild, discord.VoiceChannel, discord.abc.Messageable | None], Awaitable[None]],
        return_fn: Callable[[discord.Guild, discord.VoiceChannel], Awaitable[None]],
        leave_fn: Callable[[int], Awaitable[None]],
        avatar_url: str | None = None,
        guild_id: int | None = None,
        bot_ref: commands.Bot | None = None,
    ):
        st = self.slots[slot]
        st["bot_user_id"] = bot_user_id
        st["bot_ref"] = bot_ref
        st["summon_fn"] = summon_fn
        st["return_fn"] = return_fn
        st["leave_fn"] = leave_fn
        if avatar_url:
            st["avatar_url"] = avatar_url
        if guild_id is not None:
            ACTIVE_HUBS_BY_GUILD[guild_id] = self

    async def sync_bot_avatar(self, slot: int, bot: commands.Bot):
        if bot.user is None or bot.is_closed():
            return
        st = self.slots[slot]
        local_file = _resolve_slot_avatar_file(self.avatars_dir, slot)
        if local_file:
            try:
                with open(local_file, "rb") as f:
                    st["avatar_bytes"] = f.read()
                return
            except Exception:
                pass
        avatar_url = bot.user.display_avatar.with_format("png").with_size(256).url
        if st.get("avatar_url") == avatar_url and st.get("avatar_bytes"):
            return
        loop = asyncio.get_running_loop()
        raw = await loop.run_in_executor(SEARCH_EXECUTOR, _download_bytes, avatar_url)
        if raw:
            st["avatar_url"] = avatar_url
            st["avatar_bytes"] = raw

    def mark_busy(self, slot: int, guild_id: int, channel_id: int):
        st = self.slots[slot]
        st["busy"] = True
        st["guild_id"] = guild_id
        st["channel_id"] = channel_id
        ACTIVE_HUBS_BY_GUILD[guild_id] = self

    def mark_free(self, slot: int):
        st = self.slots[slot]
        st["busy"] = False
        st["guild_id"] = None
        st["channel_id"] = None

    def user_already_has_bot_in_channel(self, guild: discord.Guild, channel_id: int) -> bool:
        for st in self.slots.values():
            if st["busy"] and st["guild_id"] == guild.id and st["channel_id"] == channel_id:
                return True
        ch = guild.get_channel(channel_id)
        if isinstance(ch, discord.VoiceChannel):
            bot_ids = {st["bot_user_id"] for st in self.slots.values() if st["bot_user_id"]}
            if any(m.id in bot_ids for m in ch.members):
                return True
        return False

    def _slot_is_truly_free(self, slot: int, guild: discord.Guild) -> bool:
        st = self.slots[slot]
        if st["summon_fn"] is None or st["busy"]:
            return False
        bot_ref: commands.Bot | None = st.get("bot_ref")
        if bot_ref is None or bot_ref.is_closed() or not bot_ref.is_ready():
            return False
        target_guild = bot_ref.get_guild(guild.id)
        if target_guild is None:
            return False
        vc = target_guild.voice_client
        if vc is not None and (vc.is_connected() or vc.channel is not None):
            return False
        bot_user_id = st.get("bot_user_id")
        if bot_user_id:
            for vch in target_guild.voice_channels:
                if any(m.id == bot_user_id for m in vch.members):
                    return False
        return True

    def find_free_slot(self, guild: discord.Guild | None = None) -> int | None:
        if guild is None:
            return None
        for i in range(1, self.bot_count + 1):
            if self._slot_is_truly_free(i, guild):
                return i
        return None

    def find_slot_by_user_id(self, user_id: int) -> int | None:
        for i, st in self.slots.items():
            if st["bot_user_id"] == user_id:
                return i
        return None

    def build_health_embed(self, guild: discord.Guild) -> discord.Embed:
        busy_count = sum(1 for st in self.slots.values() if st["busy"] and st["guild_id"] == guild.id)
        ready_count = sum(
            1
            for st in self.slots.values()
            if st.get("bot_ref") and st["bot_ref"].is_ready() and not st["bot_ref"].is_closed()
        )
        embed = discord.Embed(title="Music Hub Health", color=0x5C3A28)
        embed.add_field(name="Ready Workers", value=f"{ready_count}/{self.bot_count}", inline=True)
        embed.add_field(name="Active Slots", value=str(busy_count), inline=True)
        embed.add_field(name="Audio Bitrate", value=FFMPEG_AUDIO_BITRATE, inline=True)
        lines = []
        for slot, st in self.slots.items():
            ref = st.get("bot_ref")
            online = bool(ref and ref.is_ready() and not ref.is_closed())
            status = "BUSY" if st["busy"] else ("FREE" if online else "OFFLINE")
            ch_txt = f"<#{st['channel_id']}>" if st["busy"] and st.get("channel_id") else "-"
            lines.append(f"`Slot #{slot:02d}` — **{status}** ({ch_txt})")
        embed.description = "\n".join(lines[:20])
        return embed

    def _load_avatar(self, slot: int, size: int, busy: bool):
        if not PIL_AVAILABLE:
            return None
        img = None

        local_path = _resolve_slot_avatar_file(self.avatars_dir, slot)
        if local_path:
            try:
                img = Image.open(local_path).convert("RGBA")
            except Exception:
                img = None

        if img is None:
            avatar_bytes = self.slots[slot].get("avatar_bytes")
            if avatar_bytes:
                try:
                    img = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA")
                except Exception:
                    img = None

        if img is None:
            return None

        img = ImageOps.fit(img, (size, size), method=Image.Resampling.LANCZOS)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size, size), fill=255)

        if busy:
            gray = ImageOps.grayscale(img).convert("RGBA")
            img = Image.blend(gray, img, 0.15)
            dark = Image.new("RGBA", (size, size), (10, 9, 8, 175))
            img = Image.alpha_composite(img, dark)

        out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        out.paste(img, (0, 0), mask)
        return out

    def build_banner_bytes(self) -> bytes | None:
        if not PIL_AVAILABLE:
            return None
        banner_path = _resolve_hub_banner_file(self.base_banner_path)
        if banner_path:
            base = Image.open(banner_path).convert("RGBA")
        else:
            base = Image.new("RGBA", (1200, 360), (54, 34, 22, 255))

        w, h = base.size
        canvas = base.copy()

        layout = _load_slot_layout(self.bot_count)
        for idx in range(1, min(self.bot_count, len(layout)) + 1):
            cx_r, cy_r, rad_r = layout[idx - 1]
            cx = int(w * cx_r)
            cy = int(h * cy_r)
            rad = max(14, int(min(w, h) * rad_r))
            size = rad * 2

            busy = self.slots[idx]["busy"]
            avatar = self._load_avatar(idx, size, busy=busy)
            if avatar is not None:
                canvas.paste(avatar, (cx - rad, cy - rad), avatar)

        buf = io.BytesIO()
        canvas.save(buf, format="PNG", optimize=False, compress_level=3)
        buf.seek(0)
        return buf.getvalue()

    def schedule_edit(self):
        self._dirty_event.set()
        if self._updater_task is None or self._updater_task.done():
            self._updater_task = asyncio.create_task(self._coalesced_updater())

    async def _coalesced_updater(self):
        try:
            while True:
                await self._dirty_event.wait()
                self._dirty_event.clear()
                await asyncio.sleep(0.35)
                await self.edit_panel_only()
        except asyncio.CancelledError:
            return

    async def _resolve_saved_message(self, channel: discord.TextChannel) -> discord.Message | None:
        if self.panel_message is not None and self.panel_message.channel.id == channel.id:
            return self.panel_message
        saved_ch_id, saved_msg_id = _load_hub_state()
        if saved_ch_id == channel.id and saved_msg_id:
            try:
                msg = await channel.fetch_message(saved_msg_id)
                self.panel_message = msg
                return msg
            except Exception:
                pass
        return None

    async def edit_panel_only(self):
        async with self._lock:
            target = self.panel_channel
            if target is None and self.panel_message is not None:
                target = self.panel_message.channel
            if target is None:
                return
            msg = await self._resolve_saved_message(target)

            loop = asyncio.get_running_loop()
            banner_bytes = await loop.run_in_executor(SEARCH_EXECUTOR, self.build_banner_bytes)
            if not banner_bytes:
                return
            try:
                self.panel_message = await _replace_message_with_file(
                    target,
                    msg,
                    banner_bytes,
                    "hub_banner.png",
                    HubSummonView(self, guild=target.guild),
                )
                if self.panel_message is not None:
                    _save_hub_state(target.id, self.panel_message.id)
            except Exception as exc:
                print(f"[HUB EDIT ERROR] {exc}", flush=True)

    async def ensure_panel_from_command(self, channel: discord.TextChannel):
        async with self._lock:
            self.panel_channel = channel
            loop = asyncio.get_running_loop()
            banner_bytes = await loop.run_in_executor(SEARCH_EXECUTOR, self.build_banner_bytes)
            old_msg = await self._resolve_saved_message(channel)
            try:
                self.panel_message = await _replace_message_with_file(
                    channel,
                    old_msg,
                    banner_bytes,
                    "hub_banner.png",
                    HubSummonView(self, guild=channel.guild),
                )
                if self.panel_message is not None:
                    _save_hub_state(channel.id, self.panel_message.id)
            except Exception as exc:
                print(f"[HUB PANEL ERROR] {exc}", flush=True)

    async def emit_music_log(
        self,
        guild: discord.Guild,
        item: dict,
        slot: int | None,
        voice_channel_name: str,
        requester: discord.Member | discord.User | None = None,
    ):
        log_ch_id = _load_music_log_channel(guild.id)
        if not log_ch_id:
            return
        ch = guild.get_channel(log_ch_id)
        if not isinstance(ch, discord.TextChannel) and self.parent_bot:
            ch = self.parent_bot.get_channel(log_ch_id)
        if not isinstance(ch, discord.TextChannel):
            return

        embed = discord.Embed(title="Music Playback Log", color=0x5C3A28)
        embed.add_field(name="Track", value=item.get("title") or "Unknown", inline=False)
        embed.add_field(name="Requested By", value=requester.mention if requester else "Autoplay", inline=True)
        embed.add_field(name="Worker Slot", value=f"Slot #{slot or '-'}", inline=True)
        embed.add_field(name="Voice Channel", value=voice_channel_name or "-", inline=True)
        embed.add_field(name="Source", value=(item.get("source") or "auto").upper(), inline=True)
        dur = fmt_time(item.get("duration")) if item.get("duration") else "LIVE"
        embed.add_field(name="Duration", value=dur, inline=True)
        if item.get("thumbnail"):
            embed.set_thumbnail(url=item["thumbnail"])
        try:
            await ch.send(embed=embed)
        except Exception as exc:
            print(f"[MUSIC LOG ERROR] {exc}", flush=True)

    async def handle_summon_interaction(self, interaction: discord.Interaction):
        if not await safe_defer(interaction, ephemeral=True):
            return

        member = interaction.user
        if not interaction.guild or not isinstance(member, discord.Member):
            return
        if not member.voice or not isinstance(member.voice.channel, discord.VoiceChannel):
            await safe_followup_send(interaction, content="Join a voice channel first.", ephemeral=True)
            return

        voice_channel = member.voice.channel
        async with self._alloc_lock:
            if self.user_already_has_bot_in_channel(interaction.guild, voice_channel.id):
                await safe_followup_send(interaction, content="A worker bot is already in your channel.", ephemeral=True)
                return

            slot = self.find_free_slot(interaction.guild)
            if slot is None:
                await safe_followup_send(
                    interaction,
                    content="All worker bots are busy; active channels are never preempted.",
                    ephemeral=True,
                )
                return

            st = self.slots[slot]
            self.mark_busy(slot, interaction.guild.id, voice_channel.id)

        try:
            await st["summon_fn"](interaction.guild, voice_channel, voice_channel)
            self.schedule_edit()
            await safe_followup_send(interaction, content=f"Summoned worker bot #{slot}.", ephemeral=True)
        except Exception as exc:
            self.mark_free(slot)
            self.schedule_edit()
            await safe_followup_send(interaction, content=f"Failed to summon bot: `{exc}`", ephemeral=True)

    async def handle_bot_voice_update(self, guild: discord.Guild, bot_user_id: int, before_ch, after_ch):
        slot = self.find_slot_by_user_id(bot_user_id)
        if slot is None:
            return
        st = self.slots[slot]

        if st["busy"] and st["channel_id"] and after_ch and after_ch.id != st["channel_id"]:
            orig_ch = guild.get_channel(st["channel_id"])
            if isinstance(orig_ch, discord.VoiceChannel) and st["return_fn"]:
                try:
                    await st["return_fn"](guild, orig_ch)
                    self.schedule_edit()
                except Exception:
                    pass
            return

        active_ch = after_ch or before_ch
        if isinstance(active_ch, discord.VoiceChannel):
            humans = [m for m in active_ch.members if not m.bot]
            bot_ref: MusicBot | None = st.get("bot_ref")
            grace = 0.0
            if bot_ref is not None:
                grace = bot_ref._state(guild.id).get("summon_grace_until", 0.0)
            if not humans and st["busy"] and time.monotonic() >= grace:
                if st["leave_fn"]:
                    try:
                        await st["leave_fn"](guild.id)
                    except Exception:
                        pass
                self.mark_free(slot)
                self.schedule_edit()
        elif after_ch is None and st["busy"]:
            self.mark_free(slot)
            self.schedule_edit()


class HubSummonView(discord.ui.View):
    def __init__(self, hub: MusicHubManager | None = None, guild: discord.Guild | None = None):
        super().__init__(timeout=None)
        self.hub = hub

        self.btn_summon = discord.ui.Button(
            emoji=resolve_guild_emoji(guild, "bot", "EMOJI_BOT"),
            style=discord.ButtonStyle.secondary,
            custom_id="sudanship:hub_summon",
        )
        self.btn_summon.callback = self._on_summon
        self.add_item(self.btn_summon)

    async def _on_summon(self, interaction: discord.Interaction):
        guild_id = interaction.guild.id if interaction.guild else None
        hub = (
            self.hub
            or (ACTIVE_HUBS_BY_GUILD.get(guild_id) if guild_id else None)
            or getattr(interaction.client, "hub", None)
            or GLOBAL_HUB
        )
        if hub is None:
            if not interaction.response.is_done():
                await interaction.response.send_message("Hub is still initializing.", ephemeral=True)
            return
        await hub.handle_summon_interaction(interaction)


class SummonView(HubSummonView):
    def __init__(self, child=None):
        hub = getattr(child, "hub", None) if child is not None else None
        super().__init__(hub=hub)
        self.child = child


class MusicBot(commands.Bot):
    def __init__(self, *args, hub: MusicHubManager | None = None, slot: int | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.parent_bot = None
        self.players = {}
        self._views_registered = False
        self.hub = hub
        self.slot = slot

    def _state(self, guild_id: int):
        st = self.players.setdefault(guild_id, new_state())
        if st.get("play_lock") is None:
            st["play_lock"] = asyncio.Lock()
        if st.get("panel_lock") is None:
            st["panel_lock"] = asyncio.Lock()
        return st

    def _slot_audio_lock(self) -> asyncio.Lock:
        hub = self.hub or GLOBAL_HUB
        if hub and self.slot and self.slot in hub.slots:
            return hub.slots[self.slot]["audio_lock"]
        return asyncio.Lock()

    async def on_ready(self):
        if not self._views_registered:
            try:
                self.add_view(PlayerView(self, guild_id=0))
            except Exception as exc:
                print(f"[VIEW REG WARN] PlayerView: {exc}", flush=True)
            try:
                self.add_view(HubSummonView(self.hub or GLOBAL_HUB))
            except Exception as exc:
                print(f"[VIEW REG WARN] HubSummonView: {exc}", flush=True)
            self._views_registered = True

        if self.hub is not None and self.slot is not None and self.user is not None:
            avatar_url = self.user.display_avatar.with_format("png").with_size(256).url
            guild_ids = [g.id for g in self.guilds]
            self.hub.register_worker(
                slot=self.slot,
                bot_user_id=self.user.id,
                summon_fn=self.summon,
                return_fn=self.connect_vc,
                leave_fn=self.leave_guild,
                avatar_url=avatar_url,
                guild_id=guild_ids[0] if guild_ids else None,
                bot_ref=self,
            )
            asyncio.create_task(self.hub.sync_bot_avatar(self.slot, self))

        print(
            f"[MUSIC READY] {self.user} | slot={self.slot} | py-cord={discord.__version__} "
            f"opus={load_opus()} davey={importlib.util.find_spec('davey') is not None}",
            flush=True,
        )

    async def on_voice_state_update(self, member, before, after):
        guild = member.guild
        vc = guild.voice_client
        hub = self.hub or ACTIVE_HUBS_BY_GUILD.get(guild.id) or GLOBAL_HUB

        if self.user and member.id == self.user.id:
            if hub is not None:
                await hub.handle_bot_voice_update(guild, member.id, before.channel, after.channel)
            if before.channel != after.channel and after.channel is not None:
                state = self._state(guild.id)
                if hub and self.slot and state.get("current"):
                    slot_ch_id = hub.slots[self.slot]["channel_id"]
                    if slot_ch_id and after.channel.id != slot_ch_id:
                        return
                await self._handle_bot_moved(guild.id, after.channel)
            elif after.channel is None:
                await self.leave_guild(guild.id)
            return

        if member.bot or not vc or not vc.is_connected() or not vc.channel:
            return
        channel = vc.channel
        if before.channel != channel and after.channel != channel:
            return
        state = self._state(guild.id)
        humans = [m for m in channel.members if not m.bot]
        if humans:
            if state.get("idle_task") and not state["idle_task"].done():
                state["idle_task"].cancel()
            return
        if time.monotonic() < state.get("summon_grace_until", 0.0):
            return
        if state.get("idle_task") and not state["idle_task"].done():
            state["idle_task"].cancel()
        state["idle_task"] = asyncio.create_task(self._check_empty_after_delay(guild.id, channel.id))

    async def _handle_bot_moved(self, guild_id: int, new_channel):
        state = self._state(guild_id)
        guild = self.get_guild(guild_id)
        if not guild:
            return
        state["play_generation"] += 1
        state["switching_track"] = True
        try:
            vc = guild.voice_client
            if vc and (vc.is_playing() or vc.is_paused()):
                vc.stop()
            state["current"] = None
            state["started_at"] = None
            state["paused_elapsed"] = 0
            state["paused"] = False
            state["panel_voice_channel_id"] = new_channel.id
            await self.render_panel(guild_id, voice_channel=new_channel, replace_old=True)
            if not [m for m in new_channel.members if not m.bot]:
                state["idle_task"] = asyncio.create_task(self._check_empty_after_delay(guild_id, new_channel.id))
        finally:
            state["switching_track"] = False

    async def _check_empty_after_delay(self, guild_id: int, channel_id: int):
        try:
            state = self._state(guild_id)
            grace = state.get("summon_grace_until", 0.0)
            if time.monotonic() < grace:
                await asyncio.sleep(max(0.1, grace - time.monotonic()))
            await asyncio.sleep(2.0)
            guild = self.get_guild(guild_id)
            if not guild or not guild.voice_client:
                return
            vc = guild.voice_client
            if not vc.is_connected() or not vc.channel or vc.channel.id != channel_id:
                return
            if not [m for m in vc.channel.members if not m.bot]:
                await self.leave_guild(guild_id)
        except asyncio.CancelledError:
            return

    async def leave_guild(self, guild_id: int):
        state = self._state(guild_id)
        state["play_generation"] += 1
        state["switching_track"] = True
        try:
            for key in ("idle_task", "ticker_task"):
                task = state.get(key)
                if task and not task.done():
                    task.cancel()
                state[key] = None
            state["queue"].clear()
            state["history"].clear()
            state["current"] = None
            state["current_thumb_bytes"] = None
            state["stopped_manually"] = False
            state["started_at"] = None
            state["paused_elapsed"] = 0
            state["paused"] = False
            state["skip_streak"] = 0

            msg = state.get("panel_message")
            state["panel_message"] = None
            if msg:
                try:
                    await msg.delete()
                except Exception:
                    pass

            guild = self.get_guild(guild_id)
            if guild and guild.voice_client:
                vc = guild.voice_client
                if vc.is_playing() or vc.is_paused():
                    vc.stop()
                try:
                    await vc.disconnect(force=True)
                except Exception:
                    pass
            hub = self.hub or ACTIVE_HUBS_BY_GUILD.get(guild_id) or GLOBAL_HUB
            if hub is not None and self.slot is not None:
                hub.mark_free(self.slot)
                hub.schedule_edit()
        finally:
            state["switching_track"] = False
            state["play_lock"] = asyncio.Lock()

    async def connect_vc(self, guild, channel):
        load_opus()
        guild = self.get_guild(guild.id)
        channel = guild.get_channel(channel.id)
        existing = guild.voice_client
        if existing and existing.is_connected():
            if existing.channel != channel:
                await existing.move_to(channel)
            return existing
        if existing:
            try:
                await existing.disconnect(force=True)
            except Exception:
                pass
        if self.slot:
            await asyncio.sleep(min(1.5, (self.slot % 4) * 0.25))
        return await channel.connect(timeout=25, reconnect=True)

    def _get_voice_chat_channel(self, guild, state):
        if guild.voice_client and guild.voice_client.channel:
            return guild.voice_client.channel
        vc_id = state.get("panel_voice_channel_id")
        if vc_id:
            return guild.get_channel(vc_id)
        return None

    def _start_panel_ticker(self, guild_id: int):
        state = self._state(guild_id)
        old = state.get("ticker_task")
        if old and not old.done():
            old.cancel()

        async def _ticker():
            try:
                while True:
                    await asyncio.sleep(60)
                    guild = self.get_guild(guild_id)
                    vc = guild.voice_client if guild else None
                    if not guild or not vc or not vc.is_connected():
                        break
                    st = self._state(guild_id)
                    if not st.get("current"):
                        continue
                    await self.render_panel(guild_id, voice_channel=vc.channel, replace_old=True)
            except asyncio.CancelledError:
                return

        state["ticker_task"] = asyncio.create_task(_ticker())

    async def render_panel(self, guild_id: int, voice_channel=None, replace_old: bool = True):
        state = self._state(guild_id)
        guild = self.get_guild(guild_id)
        if not guild:
            return
        if voice_channel is not None:
            state["panel_voice_channel_id"] = voice_channel.id

        target_ch = voice_channel or self._get_voice_chat_channel(guild, state)
        if target_ch is None:
            return

        async with state["panel_lock"]:
            loop = asyncio.get_running_loop()
            card_bytes = await loop.run_in_executor(SEARCH_EXECUTOR, build_player_card_bytes, state)
            old_msg = state.get("panel_message") if replace_old else None
            try:
                msg = await _replace_message_with_file(
                    target_ch,
                    old_msg,
                    card_bytes,
                    "player_card.png",
                    PlayerView(self, guild_id, guild=guild),
                )
                state["panel_message"] = msg
                return msg
            except Exception as exc:
                print(f"[PANEL SEND ERROR] ch={target_ch.id} err={exc}", flush=True)
                return None

    async def summon(self, guild, channel, text_channel=None):
        state = self._state(guild.id)
        state["switching_track"] = False
        state["stopped_manually"] = False
        state["play_lock"] = asyncio.Lock()
        state["summon_grace_until"] = time.monotonic() + 8.0
        vc = await self.connect_vc(guild, channel)
        hub = self.hub or ACTIVE_HUBS_BY_GUILD.get(guild.id) or GLOBAL_HUB
        if hub is not None and self.slot is not None:
            hub.mark_busy(self.slot, guild.id, channel.id)
        await self.render_panel(guild.id, voice_channel=channel, replace_old=True)
        self._start_panel_ticker(guild.id)
        state["idle_task"] = asyncio.create_task(self._check_empty_after_delay(guild.id, channel.id))
        return vc

    async def _resolve_with_fallback(self, item: dict) -> tuple[dict, str]:
        loop = asyncio.get_running_loop()
        if _is_direct_audio_url(item.get("url", "")):
            return item, item["url"]

        try:
            stream = await loop.run_in_executor(SEARCH_EXECUTOR, resolve_stream, item["url"])
            return item, stream
        except Exception as exc:
            err_msg = str(exc)
            if "DRM protected" in err_msg:
                print(f"[SKIP DRM] {item['title']} | {item['url']}", flush=True)
            else:
                print(f"[RESOLVE RETRY] {item['title']} | {err_msg}", flush=True)

            alt_query = _clean_fallback_query(item.get("title", ""), item.get("uploader", ""))
            if not alt_query:
                raise

            cur_src = item.get("source")
            alt_order = [e for e in ALLOWED_SEARCH_ENGINES if e != cur_src]
            if not alt_order:
                alt_order = [e for e in ("yt", "sc", "bc") if e != cur_src]

            for eng in alt_order:
                alt_items = await loop.run_in_executor(
                    SEARCH_EXECUTOR,
                    lambda e=eng: media_search(alt_query, preferred_engine=e),
                )
                for cand in alt_items[:5]:
                    if cand.get("url") == item.get("url"):
                        continue
                    try:
                        stream = await loop.run_in_executor(
                            SEARCH_EXECUTOR, resolve_stream, cand["url"]
                        )
                        merged = dict(item)
                        merged["url"] = cand["url"]
                        merged["source"] = cand.get("source", eng)
                        merged["thumbnail"] = item.get("thumbnail") or cand.get("thumbnail")
                        merged["duration"] = item.get("duration") or cand.get("duration")
                        return merged, stream
                    except Exception:
                        continue
            raise

    async def play_item(
        self,
        guild_id: int,
        item: dict,
        from_queue_select: bool = False,
        from_history: bool = False,
        requester: discord.Member | discord.User | None = None,
        seek_sec: int = 0,
    ):
        state = self._state(guild_id)
        guild = self.get_guild(guild_id)
        if not guild:
            return

        state["play_generation"] += 1
        gen = state["play_generation"]
        state["stopped_manually"] = False

        async with state["play_lock"], self._slot_audio_lock():
            if gen != state["play_generation"]:
                return
            state["switching_track"] = True
            try:
                vc = guild.voice_client
                if not vc or not vc.is_connected():
                    ch_id = state.get("panel_voice_channel_id")
                    ch = guild.get_channel(ch_id) if ch_id else None
                    if ch:
                        vc = await self.connect_vc(guild, ch)
                    else:
                        return

                if vc and (vc.is_playing() or vc.is_paused()):
                    vc.stop()

                prev_item = state.get("current")
                if prev_item and not from_history and seek_sec == 0 and prev_item.get("url") != item.get("url"):
                    state["history"].append(prev_item)
                    if len(state["history"]) > 30:
                        state["history"].pop(0)

                loop = asyncio.get_running_loop()
                if requester is not None:
                    state["requester_name"] = requester.display_name
                    av_url = requester.display_avatar.with_format("png").with_size(128).url
                    state["requester_avatar_bytes"] = await loop.run_in_executor(
                        SEARCH_EXECUTOR, _download_bytes, av_url
                    )

                async with SEARCH_SEMAPHORE:
                    resolved_item, stream = await self._resolve_with_fallback(item)
                if gen != state["play_generation"]:
                    return

                state["current"] = resolved_item
                state["current_thumb_bytes"] = await loop.run_in_executor(
                    SEARCH_EXECUTOR, _download_bytes, resolved_item.get("thumbnail")
                )
                state["started_at"] = time.monotonic() - float(max(0, seek_sec))
                state["paused_elapsed"] = max(0, int(seek_sec))
                state["paused"] = False

                before_opts = "-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 2"
                if seek_sec > 0:
                    before_opts = f"-ss {int(seek_sec)} {before_opts}"

                source = discord.PCMVolumeTransformer(
                    discord.FFmpegPCMAudio(
                        stream,
                        before_options=before_opts,
                        options=f"-vn -b:a {FFMPEG_AUDIO_BITRATE} -threads 1 -loglevel error",
                    ),
                    volume=state["volume"],
                )

                def after(error):
                    if error:
                        print(f"[VOICE ERROR] {error}", flush=True)
                    st = self._state(guild_id)
                    if st.get("switching_track") or st.get("stopped_manually") or st.get("play_generation") != gen:
                        return
                    try:
                        asyncio.run_coroutine_threadsafe(self.on_track_finished(guild_id, gen), self.loop)
                    except Exception:
                        pass

                vc = guild.voice_client
                if not vc or not vc.is_connected():
                    return
                vc.play(source, after=after)
                state["skip_streak"] = 0
                state["tracks_played"] = state.get("tracks_played", 0) + 1
                self._start_panel_ticker(guild_id)
                print(f"[PLAYING] {resolved_item['title']} [{resolved_item.get('source', '')}]", flush=True)

                hub = self.hub or ACTIVE_HUBS_BY_GUILD.get(guild.id) or GLOBAL_HUB
                if hub is not None and seek_sec == 0:
                    asyncio.create_task(
                        hub.emit_music_log(
                            guild=guild,
                            item=resolved_item,
                            slot=self.slot,
                            voice_channel_name=vc.channel.name if vc.channel else "-",
                            requester=requester,
                        )
                    )

                asyncio.create_task(self.render_panel(guild_id, voice_channel=vc.channel, replace_old=True))
            except Exception as exc:
                print(f"[PLAY ERROR] {exc}", flush=True)
                state["errors_count"] = state.get("errors_count", 0) + 1
                state["current"] = None
                state["skip_streak"] = state.get("skip_streak", 0) + 1
                if (
                    not from_queue_select
                    and not state.get("stopped_manually")
                    and gen == state["play_generation"]
                    and state["skip_streak"] <= 5
                ):
                    asyncio.create_task(self.on_track_finished(guild_id, gen))
            finally:
                if gen == state["play_generation"]:
                    state["switching_track"] = False

    async def on_track_finished(self, guild_id: int, expected_gen: int | None = None):
        state = self._state(guild_id)
        if expected_gen is not None and state.get("play_generation") != expected_gen:
            return
        if state.get("stopped_manually"):
            return
        guild = self.get_guild(guild_id)
        if not guild or not guild.voice_client or not guild.voice_client.is_connected():
            return
        if state["loop"] and state.get("current"):
            await self.play_item(guild_id, state["current"])
            return
        if state["queue"]:
            if state.get("autoplay") and len(state["queue"]) > 1:
                idx = random.randrange(len(state["queue"]))
                next_item = state["queue"].pop(idx)
            else:
                next_item = state["queue"].pop(0)
            await self.play_item(guild_id, next_item)
            return
        if state.get("autoplay") and state.get("current"):
            q = f"{state['current'].get('uploader', '')} {state['current'].get('title', '')}".strip()
            if q:
                try:
                    loop = asyncio.get_running_loop()
                    async with SEARCH_SEMAPHORE:
                        extra = await loop.run_in_executor(
                            SEARCH_EXECUTOR, lambda: media_search(q)
                        )
                    if extra:
                        await self.play_item(guild_id, random.choice(extra[:8]))
                        return
                except Exception:
                    pass
        state["current"] = None
        state["current_thumb_bytes"] = None
        state["started_at"] = None
        state["paused_elapsed"] = 0
        state["paused"] = False
        state["skip_streak"] = 0
        await self.render_panel(guild_id, voice_channel=guild.voice_client.channel, replace_old=True)

    async def replace_search_queue(self, guild_id, query, voice_channel=None, requester=None):
        loop = asyncio.get_running_loop()
        async with SEARCH_SEMAPHORE:
            results = await loop.run_in_executor(
                SEARCH_EXECUTOR, lambda: media_search(query)
            )
        if not results:
            raise RuntimeError("No matching results found for this query or URL.")
        state = self._state(guild_id)
        state["queue"] = list(results)
        state["skip_streak"] = 0
        state["stopped_manually"] = False
        if voice_channel is not None:
            state["panel_voice_channel_id"] = voice_channel.id

        guild = self.get_guild(guild_id)
        if guild:
            vc = guild.voice_client
            if (not vc or not vc.is_connected()) and voice_channel:
                vc = await self.connect_vc(guild, voice_channel)
            if vc and vc.is_connected():
                first_item = state["queue"].pop(0)
                await self.play_item(guild_id, first_item, requester=requester)
                return results
        return results


class SearchModal(discord.ui.Modal):
    def __init__(self, bot, guild_id):
        super().__init__(title="sudanship | MusicBot")
        self.bot = bot
        self.guild_id = guild_id
        self.query = discord.ui.InputText(
            label="Track name, artist, or URL",
            placeholder="",
        )
        self.add_item(self.query)

    async def callback(self, interaction):
        if not await safe_defer(interaction, ephemeral=True):
            return
        try:
            guild_id = interaction.guild.id if interaction.guild else self.guild_id
            voice_ch = interaction.user.voice.channel if interaction.user.voice else None
            results = await self.bot.replace_search_queue(
                guild_id,
                self.query.value,
                voice_channel=voice_ch,
                requester=interaction.user,
            )
            embed = build_queue_embed(results[:8], title="sudanship | MusicBot")
            await safe_followup_send(
                interaction,
                embed=embed,
                view=QueueSelectView(self.bot, guild_id, results),
                ephemeral=True,
            )
        except Exception as exc:
            await safe_followup_send(interaction, content=f"Search failed: `{exc}`", ephemeral=True)


class QueueSelect(discord.ui.Select):
    def __init__(self, bot, guild_id, items):
        self.bot = bot
        self.guild_id = guild_id
        self.items = items[:25]
        options = []
        for idx, item in enumerate(self.items):
            label = f"{idx + 1}. {item['title']}"[:100]
            desc = (item.get("uploader") or "Unknown")[:100]
            options.append(discord.SelectOption(label=label, description=desc, value=str(idx)))
        super().__init__(
            placeholder="Select a track to play immediately",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction):
        guild_id = interaction.guild.id if interaction.guild else self.guild_id
        idx = int(self.values[0])
        state = self.bot._state(guild_id)
        if idx < 0 or idx >= len(state["queue"]):
            if not interaction.response.is_done():
                await interaction.response.send_message("Queue changed, please reopen it.", ephemeral=True)
            return
        chosen = state["queue"].pop(idx)
        if not await safe_defer(interaction, ephemeral=True):
            return
        await self.bot.play_item(guild_id, chosen, from_queue_select=True, requester=interaction.user)
        embed = build_queue_embed([chosen] + state["queue"][:7], title="sudanship | MusicBot")
        await safe_followup_send(interaction, embed=embed, ephemeral=True)


class QueueSelectView(discord.ui.View):
    def __init__(self, bot, guild_id, items):
        super().__init__(timeout=180)
        self.add_item(QueueSelect(bot, guild_id, items))


class AdvancedOptionsSelect(discord.ui.Select):
    def __init__(self, bot, guild_id, guild: discord.Guild | None = None):
        self.bot = bot
        self.guild_id = guild_id
        state = bot._state(guild_id) if guild_id else {}
        vol_pct = int(round(state.get("volume", 0.5) * 100))
        loop_lbl = "ON" if state.get("loop") else "OFF"
        auto_lbl = "ON" if state.get("autoplay") else "OFF"

        options = [
            discord.SelectOption(
                label="Disconnect",
                description="Leave voice channel and reset session",
                value="exit",
                emoji=resolve_guild_emoji(guild, "exit", "EMOJI_EXIT"),
            ),
            discord.SelectOption(
                label="Queue",
                description="Show current queue",
                value="queue",
                emoji=resolve_guild_emoji(guild, "queue", "EMOJI_QUEUE"),
            ),
            discord.SelectOption(
                label="Seek +10s",
                description="Jump forward 10 seconds",
                value="seek_fwd",
                emoji=resolve_guild_emoji(guild, "seek_fwd", "EMOJI_SEEK_FWD"),
            ),
            discord.SelectOption(
                label="Seek -10s",
                description="Jump backward 10 seconds",
                value="seek_rew",
                emoji=resolve_guild_emoji(guild, "seek_rew", "EMOJI_SEEK_REW"),
            ),
            discord.SelectOption(
                label=f"Loop ({loop_lbl})",
                description="Toggle current track repeat",
                value="loop",
                emoji=resolve_guild_emoji(guild, "loop", "EMOJI_LOOP"),
            ),
            discord.SelectOption(
                label=f"Volume +10% ({vol_pct}%)",
                description="Increase playback volume",
                value="vol_up",
                emoji=resolve_guild_emoji(guild, "vol_up", "EMOJI_VOL_UP"),
            ),
            discord.SelectOption(
                label=f"Volume -10% ({vol_pct}%)",
                description="Decrease playback volume",
                value="vol_down",
                emoji=resolve_guild_emoji(guild, "vol_down", "EMOJI_VOL_DOWN"),
            ),
            discord.SelectOption(
                label=f"Autoplay ({auto_lbl})",
                description="Auto-queue similar tracks when finished",
                value="autoplay",
                emoji=resolve_guild_emoji(guild, "autoplay", "EMOJI_AUTOPLAY"),
            ),
        ]
        super().__init__(
            custom_id="player:advanced_options",
            placeholder="Advanced controls",
            min_values=1,
            max_values=1,
            options=options,
            row=1,
        )

    async def callback(self, interaction: discord.Interaction):
        gid = interaction.guild.id if interaction.guild else self.guild_id
        s = self.bot._state(gid)
        choice = self.values[0]
        vc = interaction.guild.voice_client if interaction.guild else None

        if choice == "exit":
            if not await safe_defer(interaction, ephemeral=True):
                return
            asyncio.create_task(self.bot.leave_guild(gid))
            await safe_followup_send(interaction, content="Disconnected from voice channel.", ephemeral=True)
            return
        if choice == "queue":
            items = s.get("queue") or []
            embed = build_queue_embed(items, title="sudanship | MusicBot")
            view = QueueSelectView(self.bot, gid, items) if items else None
            try:
                await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
            except discord.HTTPException:
                pass
            return
        if choice == "loop":
            s["loop"] = not s.get("loop", False)
            try:
                await interaction.response.send_message(
                    f"Loop {'enabled' if s['loop'] else 'disabled'}.", ephemeral=True
                )
            except discord.HTTPException:
                pass
            return
        if choice == "autoplay":
            s["autoplay"] = not s.get("autoplay", False)
            try:
                await interaction.response.send_message(
                    f"Autoplay {'enabled' if s['autoplay'] else 'disabled'}.", ephemeral=True
                )
            except discord.HTTPException:
                pass
            return
        if choice == "vol_up":
            s["volume"] = min(1.0, round(s.get("volume", 0.5) + 0.1, 2))
            if vc and vc.source and hasattr(vc.source, "volume"):
                vc.source.volume = s["volume"]
            try:
                await interaction.response.send_message(f"Volume: {int(s['volume'] * 100)}%", ephemeral=True)
            except discord.HTTPException:
                pass
            return
        if choice == "vol_down":
            s["volume"] = max(0.0, round(s.get("volume", 0.5) - 0.1, 2))
            if vc and vc.source and hasattr(vc.source, "volume"):
                vc.source.volume = s["volume"]
            try:
                await interaction.response.send_message(f"Volume: {int(s['volume'] * 100)}%", ephemeral=True)
            except discord.HTTPException:
                pass
            return
        if choice in ("seek_fwd", "seek_rew"):
            if not await safe_defer(interaction, ephemeral=True):
                return
            cur = s.get("current")
            if not cur or not vc or not vc.is_connected():
                await safe_followup_send(interaction, content="Nothing is currently playing.", ephemeral=True)
                return
            delta = 10 if choice == "seek_fwd" else -10
            elapsed = (
                int(s.get("paused_elapsed") or 0)
                if s.get("paused")
                else (max(0, int(time.monotonic() - s["started_at"])) if s.get("started_at") else 0)
            )
            target_sec = max(0, elapsed + delta)
            await self.bot.play_item(gid, cur, seek_sec=target_sec)
            await safe_followup_send(interaction, content=f"Seeked to {fmt_time(target_sec)}.", ephemeral=True)


class PlayerView(discord.ui.View):
    def __init__(self, bot, guild_id, guild: discord.Guild | None = None):
        super().__init__(timeout=None)
        self.bot = bot
        self.guild_id = guild_id

        self.btn_search = discord.ui.Button(
            emoji=resolve_guild_emoji(guild, "play", "EMOJI_PLAY"),
            style=discord.ButtonStyle.secondary,
            row=0,
            custom_id="player:search",
        )
        self.btn_search.callback = self._on_search

        self.btn_pause = discord.ui.Button(
            emoji=resolve_guild_emoji(guild, "pause", "EMOJI_PAUSE"),
            style=discord.ButtonStyle.secondary,
            row=0,
            custom_id="player:pause",
        )
        self.btn_pause.callback = self._on_pause

        self.btn_next = discord.ui.Button(
            emoji=resolve_guild_emoji(guild, "next", "EMOJI_NEXT"),
            style=discord.ButtonStyle.secondary,
            row=0,
            custom_id="player:next",
        )
        self.btn_next.callback = self._on_next

        self.btn_stop = discord.ui.Button(
            emoji=resolve_guild_emoji(guild, "stop", "EMOJI_STOP"),
            style=discord.ButtonStyle.danger,
            row=0,
            custom_id="player:stop",
        )
        self.btn_stop.callback = self._on_stop

        self.btn_prev = discord.ui.Button(
            emoji=resolve_guild_emoji(guild, "prev", "EMOJI_PREV"),
            style=discord.ButtonStyle.secondary,
            row=0,
            custom_id="player:prev",
        )
        self.btn_prev.callback = self._on_prev

        for b in (self.btn_search, self.btn_pause, self.btn_next, self.btn_stop, self.btn_prev):
            self.add_item(b)

        self.add_item(AdvancedOptionsSelect(bot, guild_id, guild=guild))

    def _gid(self, interaction: discord.Interaction) -> int:
        return interaction.guild.id if interaction.guild else self.guild_id

    async def _on_search(self, interaction: discord.Interaction):
        gid = self._gid(interaction)
        try:
            await interaction.response.send_modal(SearchModal(self.bot, gid))
        except discord.HTTPException:
            pass

    async def _on_pause(self, interaction: discord.Interaction):
        if not await safe_defer(interaction, ephemeral=True):
            return
        gid = self._gid(interaction)
        s = self.bot._state(gid)
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and vc.is_playing():
            vc.pause()
            s["paused"] = True
            if s.get("started_at"):
                s["paused_elapsed"] = int(time.monotonic() - s["started_at"])
            await safe_followup_send(interaction, content="Playback paused.", ephemeral=True)
        elif vc and vc.is_paused():
            vc.resume()
            s["paused"] = False
            s["started_at"] = time.monotonic() - float(s.get("paused_elapsed") or 0)
            await safe_followup_send(interaction, content="Playback resumed.", ephemeral=True)
        else:
            await safe_followup_send(interaction, content="Nothing is currently playing.", ephemeral=True)

    async def _on_next(self, interaction: discord.Interaction):
        if not await safe_defer(interaction, ephemeral=True):
            return
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
            await safe_followup_send(interaction, content="Skipped to next track.", ephemeral=True)
        else:
            await safe_followup_send(interaction, content="Nothing is currently playing.", ephemeral=True)

    async def _on_stop(self, interaction: discord.Interaction):
        if not await safe_defer(interaction, ephemeral=True):
            return
        gid = self._gid(interaction)
        s = self.bot._state(gid)
        s["stopped_manually"] = True
        s["play_generation"] += 1
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and (vc.is_playing() or vc.is_paused()):
            s["switching_track"] = True
            vc.stop()
            s["switching_track"] = False
        s["current"] = None
        s["current_thumb_bytes"] = None
        s["started_at"] = None
        s["paused_elapsed"] = 0
        s["paused"] = False
        asyncio.create_task(self.bot.render_panel(gid, voice_channel=vc.channel if vc else None, replace_old=True))
        await safe_followup_send(interaction, content="Playback stopped.", ephemeral=True)

    async def _on_prev(self, interaction: discord.Interaction):
        if not await safe_defer(interaction, ephemeral=True):
            return
        gid = self._gid(interaction)
        s = self.bot._state(gid)
        history = s.get("history") or []
        if not history:
            await safe_followup_send(interaction, content="No previous track in history.", ephemeral=True)
            return
        prev_item = history.pop()
        if s.get("current"):
            s["queue"].insert(0, s["current"])
        await self.bot.play_item(gid, prev_item, from_history=True, requester=interaction.user)
        await safe_followup_send(interaction, content=f"Replaying: {prev_item['title']}", ephemeral=True)


async def _start_bot_with_retry(bot: commands.Bot, token: str, label: str, delay: float = 0.0):
    if delay > 0:
        await asyncio.sleep(delay)
    backoff = 5.0
    while True:
        try:
            await bot.start(token)
            return
        except asyncio.CancelledError:
            return
        except discord.LoginFailure as exc:
            print(f"[LOGIN FAILED] {label}: {exc}", flush=True)
            return
        except Exception as exc:
            print(f"[BOT RECONNECT] {label}: {exc} | retry in {backoff}s", flush=True)
            try:
                if not bot.is_closed():
                    await bot.close()
            except Exception:
                pass
            await asyncio.sleep(backoff)
            backoff = min(backoff * 1.5, 60.0)


async def run_sudanship_hub():
    parent_token = (os.getenv("PARENT_TOKEN") or "").strip()
    if not parent_token:
        raise RuntimeError("PARENT_TOKEN is not set in environment.")

    child_entries = load_child_tokens_from_env(HUB_BOT_COUNT)
    if not child_entries:
        raise RuntimeError("No CHILD_TOKEN entries found in environment.")

    hub = MusicHubManager(
        base_banner_path=HUB_BANNER_PATH,
        avatars_dir=HUB_AVATARS_DIR,
        bot_count=HUB_BOT_COUNT,
    )

    intents = discord.Intents.default()
    intents.guilds = True
    intents.voice_states = True
    intents.message_content = True

    prefix = (os.getenv("HUB_PREFIX") or "!").strip() or "!"
    parent_bot = commands.Bot(command_prefix=prefix, intents=intents)
    parent_bot.hub = hub
    hub.parent_bot = parent_bot

    @parent_bot.command(name="بانل")
    @commands.has_permissions(administrator=True)
    async def panel_ar(ctx: commands.Context):
        if isinstance(ctx.channel, discord.TextChannel):
            await hub.ensure_panel_from_command(ctx.channel)

    @parent_bot.command(name="لوق")
    @commands.has_permissions(administrator=True)
    async def log_ar(ctx: commands.Context, *, arg: str = ""):
        if not ctx.guild or not isinstance(ctx.channel, discord.TextChannel):
            return
        if arg.strip() == "ميوزك":
            _save_music_log_channel(ctx.guild.id, ctx.channel.id)
            await ctx.reply(f"Music log channel set to {ctx.channel.mention}.")
        else:
            cur_id = _load_music_log_channel(ctx.guild.id)
            cur_txt = f"<#{cur_id}>" if cur_id else "Not configured"
            await ctx.reply(f"Use `!لوق ميوزك` to set this channel. Current: {cur_txt}")

    @parent_bot.command(name="حالة")
    @commands.has_permissions(administrator=True)
    async def status_ar(ctx: commands.Context, *, arg: str = ""):
        if not ctx.guild or arg.strip() not in ("", "ميوزك"):
            return
        await ctx.reply(embed=hub.build_health_embed(ctx.guild))

    @parent_bot.event
    async def on_ready():
        try:
            parent_bot.add_view(HubSummonView(hub))
        except Exception as exc:
            print(f"[VIEW REG WARN] HubSummonView: {exc}", flush=True)
        for g in parent_bot.guilds:
            ACTIVE_HUBS_BY_GUILD[g.id] = hub
        saved_ch_id, saved_msg_id = _load_hub_state()
        if saved_ch_id and saved_msg_id:
            ch = parent_bot.get_channel(saved_ch_id)
            if isinstance(ch, discord.TextChannel):
                hub.panel_channel = ch
                try:
                    hub.panel_message = await ch.fetch_message(saved_msg_id)
                    hub.schedule_edit()
                except Exception:
                    pass
        print(f"[HUB READY] {parent_bot.user} | slots={len(child_entries)}", flush=True)

    children: list[tuple[int, MusicBot]] = []
    tasks: list[asyncio.Task] = []

    tasks.append(asyncio.create_task(_start_bot_with_retry(parent_bot, parent_token, "PARENT", delay=0.0)))

    for idx, (slot, token) in enumerate(child_entries, start=1):
        child = MusicBot(intents=intents, hub=hub, slot=slot)
        child.parent_bot = parent_bot
        children.append((slot, child))
        tasks.append(
            asyncio.create_task(
                _start_bot_with_retry(child, token, f"CHILD_{slot}", delay=idx * 1.2)
            )
        )

    async def _voice_watchdog():
        await asyncio.sleep(12)
        while True:
            changed = False
            now = time.monotonic()
            for slot, st in hub.slots.items():
                if not st["busy"]:
                    continue
                guild_id = st.get("guild_id")
                channel_id = st.get("channel_id")
                bot_ref: MusicBot | None = st.get("bot_ref")
                if not guild_id or not channel_id or bot_ref is None or bot_ref.is_closed():
                    hub.mark_free(slot)
                    changed = True
                    continue
                state = bot_ref._state(guild_id)
                if now < state.get("summon_grace_until", 0.0):
                    continue
                guild = bot_ref.get_guild(guild_id)
                ch = guild.get_channel(channel_id) if guild else None
                if not isinstance(ch, discord.VoiceChannel):
                    hub.mark_free(slot)
                    changed = True
                    continue
                humans = [m for m in ch.members if not m.bot]
                if not humans:
                    try:
                        await bot_ref.leave_guild(guild_id)
                    except Exception:
                        hub.mark_free(slot)
                    changed = True
            if changed:
                hub.schedule_edit()
            await asyncio.sleep(20)

    async def _periodic_hub_sync():
        await asyncio.sleep(10)
        while True:
            _prune_search_cache()
            for slot, child in children:
                if child.is_ready() and not child.is_closed():
                    await hub.sync_bot_avatar(slot, child)
            if hub.panel_channel is not None and parent_bot.is_ready() and not parent_bot.is_closed():
                hub.schedule_edit()
            await asyncio.sleep(300)

    tasks.append(asyncio.create_task(_voice_watchdog()))
    tasks.append(asyncio.create_task(_periodic_hub_sync()))

    await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(run_sudanship_hub())
