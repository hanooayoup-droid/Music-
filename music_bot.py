import asyncio
import concurrent.futures
import ctypes.util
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
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    متوفر_PIL = True
except Exception:
    Image = None
    ImageDraw = None
    ImageFont = None
    ImageOps = None
    متوفر_PIL = False

# =====================================================================
# إعدادات الرومات المؤقتة واللوحة والملفات
# =====================================================================
معرف_كريت_روم_1 = int(os.getenv("CREATOR_CHANNEL_ID_1", "1587769240159785041"))
معرف_كريت_روم_2 = int(os.getenv("CREATOR_CHANNEL_ID_2", "1587769490379251722"))
مسار_لوحة_الكنترول = (os.getenv("CONTROL_PANEL_PATH") or "assets/control_sudanship_panel.jpg").strip()
مهلة_تغيير_البروفايل_ثواني = float(os.getenv("PROFILE_COOLDOWN_SEC", "60"))

الكلمات_المحظورة = (
    "drm", "preview", "snippet", "teaser", "trailer",
    "reaction", "mixtape", "dj set", "full album",
)
مسارات_روابط_محظورة = ("/sets/", "/albums/", "/playlists/")
كلمات_القرآن = ("quran", "surah", "recitation", "قرآن", "قران", "سورة", "سوره", "تلاوة", "تلاوه", "مصحف")
كلمات_البودكاست = ("podcast", "episode", "interview", "بودكاست", "حلقة", "لقاء")
امتدادات_صوت_مباشرة = (".mp3", ".ogg", ".wav", ".m3u8", ".aac", ".flac", ".opus")

محركات_البحث_المسموحة = tuple(
    x.strip().lower()
    for x in (os.getenv("MUSIC_SEARCH_ENGINES") or "yt,sc,bc").split(",")
    if x.strip()
) or ("yt", "sc", "bc")

الحد_الأدنى_للمدة_ثواني = 120
الحد_الأقصى_للمدة_ثواني = 3600

تزامن_البحث = int(os.getenv("SEARCH_CONCURRENCY", "8"))
قفل_البحث_المتزامن = asyncio.Semaphore(max(1, تزامن_البحث))
منفذ_البحث = concurrent.futures.ThreadPoolExecutor(
    max_workers=max(4, min(16, تزامن_البحث * 2))
)
كاش_البحث: dict[str, tuple[float, list[dict]]] = {}
SEARCH_CACHE = كاش_البحث
SEARCH_CACHE_TTL = 300.0

كاش_الصور: dict[str, bytes] = {}
IMAGE_CACHE = كاش_الصور
كاش_الخطوط: dict[tuple[str, int], object] = {}
FONT_CACHE = كاش_الخطوط

مسار_حالة_الهب = os.getenv("HUB_STATE_FILE", "/tmp/sudanship_hub_state.json").strip()
مسار_لوق_الميوزك = os.getenv("MUSIC_LOG_FILE", "/tmp/sudanship_music_log.json").strip()
عدد_بوتات_الهب = int(os.getenv("HUB_BOT_COUNT", "12"))
معدل_بت_الصوت = (os.getenv("FFMPEG_AUDIO_BITRATE") or "192k").strip()

الهب_العام = None
الهبات_حسب_السيرفر: dict[int, "مدير_هب_الميوزك"] = {}

# =====================================================================
# دوال مساعدة
# =====================================================================
def تحليل_إيموجي_جزئي(النص: str | None) -> discord.PartialEmoji | None:
    if not النص:
        return None
    قيمة = النص.strip()
    مطابقة = re.match(r"^<(a?):([A-Za-z0-9_]+):(\d+)>$", قيمة)
    if مطابقة:
        return discord.PartialEmoji(
            animated=bool(مطابقة.group(1)),
            name=مطابقة.group(2),
            id=int(مطابقة.group(3)),
        )
    return None

أسماء_الإيموجيات = {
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
    "rename": os.getenv("EMOJI_NAME_RENAME", "rename"),
    "limit": os.getenv("EMOJI_NAME_LIMIT", "limit"),
    "lock": os.getenv("EMOJI_NAME_LOCK", "lock"),
    "unlock": os.getenv("EMOJI_NAME_UNLOCK", "unlock"),
    "hide": os.getenv("EMOJI_NAME_HIDE", "hide"),
    "show": os.getenv("EMOJI_NAME_SHOW", "show"),
    "lock_chat": os.getenv("EMOJI_NAME_LOCK_CHAT", "lock_chat"),
    "unlock_chat": os.getenv("EMOJI_NAME_UNLOCK_CHAT", "unlock_chat"),
    "trust": os.getenv("EMOJI_NAME_TRUST", "trust"),
    "untrust": os.getenv("EMOJI_NAME_UNTRUST", "untrust"),
    "ban": os.getenv("EMOJI_NAME_BAN", "ban"),
    "unban": os.getenv("EMOJI_NAME_UNBAN", "unban"),
    "invite": os.getenv("EMOJI_NAME_INVITE", "invite"),
    "mute_all": os.getenv("EMOJI_NAME_MUTE_ALL", "mute_all"),
    "unmute_all": os.getenv("EMOJI_NAME_UNMUTE_ALL", "unmute_all"),
    "clear_chat": os.getenv("EMOJI_NAME_CLEAR_CHAT", "clear_chat"),
}

def جلب_إيموجي_السيرفر(السيرفر: discord.Guild | None, المفتاح: str, مفتاح_البيئة: str | None = None):
    if مفتاح_البيئة:
        مجزأ = تحليل_إيموجي_جزئي(os.getenv(مفتاح_البيئة))
        if مجزأ:
            return مجزأ
    الاسم_المطلوب = أسماء_الإيموجيات.get(المفتاح)
    if السيرفر and الاسم_المطلوب:
        for إيموجي in السيرفر.emojis:
            if إيموجي.name == الاسم_المطلوب:
                return إيموجي
    for هب in الهبات_حسب_السيرفر.values():
        البوت_الأب = getattr(هب, "parent_bot", None)
        if البوت_الأب and الاسم_المطلوب:
            for سيرفر_آخر in البوت_الأب.guilds:
                for إيموجي in سيرفر_آخر.emojis:
                    if إيموجي.name == الاسم_المطلوب:
                        return إيموجي
    return None

async def تأجيل_آمن(التفاعل: discord.Interaction, مخفي: bool = True) -> bool:
    if التفاعل.response.is_done():
        return True
    try:
        await التفاعل.response.defer(ephemeral=مخفي)
        return True
    except discord.NotFound as خطأ:
        if getattr(خطأ, "code", None) == 10062:
            return False
        raise
    except discord.HTTPException as خطأ:
        if getattr(خطأ, "code", None) in (10062, 40060):
            return False
        raise

async def إرسال_متابعة_آمن(التفاعل: discord.Interaction, **الوسائط):
    """إرسال رسالة متابعة تختفي تلقائياً بعد 6 ثوانٍ"""
    الوسائط.setdefault("ephemeral", True)
    الوسائط.setdefault("delete_after", 6)
    try:
        return await التفاعل.followup.send(**الوسائط)
    except discord.HTTPException as خطأ:
        if getattr(خطأ, "code", None) in (10062, 40060):
            return None
        raise

async def _استبدال_رسالة_بملف(
    القناة: discord.abc.Messageable,
    الرسالة_القديمة: discord.Message | None,
    بيانات_الملف: bytes | None,
    اسم_الملف: str,
    العرض: discord.ui.View,
) -> discord.Message | None:
    if الرسالة_القديمة is not None:
        try:
            await الرسالة_القديمة.delete()
        except Exception:
            pass
    الملف_الجديد = discord.File(io.BytesIO(بيانات_الملف), filename=اسم_الملف) if بيانات_الملف else None
    if الملف_الجديد is not None:
        return await القناة.send(file=الملف_الجديد, view=العرض)
    return await القناة.send(view=العرض)

def تحميل_توكنات_البوتات_من_البيئة(أقصى_خانة: int = عدد_بوتات_الهب) -> list[tuple[int, str]]:
    التوكنات: list[tuple[int, str]] = []
    الأول = (os.getenv("CHILD_TOKEN") or os.getenv("CHILD_TOKEN_1") or "").strip()
    if الأول:
        التوكنات.append((1, الأول))
    for خانة in range(2, أقصى_خانة + 1):
        القيمة = (os.getenv(f"CHILD_TOKEN_{خانة}") or "").strip()
        if القيمة:
            التوكنات.append((خانة, القيمة))
    return التوكنات

def تحميل_أوبوس() -> bool:
    if discord.opus.is_loaded():
        return True
    الأسماء = [ctypes.util.find_library("opus"), "libopus.so.0", "libopus.so"]
    for الاسم in الأسماء:
        if not الاسم:
            continue
        try:
            discord.opus.load_opus(الاسم)
            if discord.opus.is_loaded():
                return True
        except Exception:
            continue
    return False

def _هل_رابط(النص: str) -> bool:
    قيمة = (النص or "").strip().lower()
    return قيمة.startswith("http://") or قيمة.startswith("https://")

def _هل_رابط_صوتي_مباشر(النص: str) -> bool:
    قيمة = (النص or "").strip()
    if not _هل_رابط(قيمة):
        return False
    المسار = urllib.parse.urlparse(قيمة).path.lower()
    return any(المسار.endswith(امتداد) for امتداد in امتدادات_صوت_مباشرة)

def _هل_بحث_قرآن(النص: str) -> bool:
    منخفض = (النص or "").lower()
    return any(كلمة in منخفض for كلمة in كلمات_القرآن)

def _هل_بحث_بودكاست(النص: str) -> bool:
    منخفض = (النص or "").lower()
    return any(كلمة in منخفض for كلمة in كلمات_البودكاست)

def _تنظيف_استعلام_بديل(العنوان: str, الناشر: str = "") -> str:
    النص = f"{العنوان} {الناشر}".strip()
    النص = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", النص)
    النص = re.sub(r"\b(official|video|audio|lyrics|hd|4k|remix|prod\.?|ft\.?|feat\.?)\b", " ", النص, flags=re.I)
    return " ".join(النص.split())[:80]

def _استخراج_استعلام_سبوتيفاي(النص: str) -> str | None:
    """استخراج اسم الأغنية من رابط سبوتيفاي عبر oembed"""
    قيمة = (النص or "").strip()
    if "open.spotify.com" not in قيمة and not قيمة.startswith("spotify:"):
        return None
    الرابط = قيمة
    if قيمة.startswith("spotify:"):
        الأجزاء = قيمة.split(":")
        if len(الأجزاء) >= 3:
            الرابط = f"https://open.spotify.com/{الأجزاء[1]}/{الأجزاء[2]}"
    try:
        oembed = "https://open.spotify.com/oembed?url=" + urllib.parse.quote(الرابط, safe="")
        الطلب = urllib.request.Request(oembed, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(الطلب, timeout=4) as الاستجابة:
            البيانات = json.loads(الاستجابة.read().decode("utf-8", errors="ignore"))
        return البيانات.get("title", "")
    except Exception:
        return None

def _تطبيع_النص(النص: str, البديل: str = "") -> str:
    clean = "".join(c for c in str(النص or "") if unicodedata.category(c) not in ("Cc", "Cf"))
    return " ".join(clean.split()) or البديل

def _تحميل_بايتات(url: str) -> bytes | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.read()
    except Exception:
        return None

def _prune_search_cache():
    now = time.monotonic()
    for key in list(كاش_البحث.keys()):
        if now - كاش_البحث[key][0] > SEARCH_CACHE_TTL:
            del كاش_البحث[key]
    if len(كاش_البحث) > 500:
        كاش_البحث.clear()

def _is_quran_query(text: str) -> bool:
    return _هل_بحث_قرآن(text)

def _is_podcast_query(text: str) -> bool:
    return _هل_بحث_بودكاست(text)

def _is_url(text: str) -> bool:
    return _هل_رابط(text)

def _is_direct_audio_url(text: str) -> bool:
    return _هل_رابط_صوتي_مباشر(text)

def _sanitize_for_canvas(text: str) -> str:
    return _تطبيع_النص(text or "", "")

def _normalize_fancy_text(text: str, fallback: str = "") -> str:
    return _تطبيع_النص(text, fallback)

def _font_candidates() -> list[str]:
    paths = []
    here = os.path.dirname(os.path.abspath(__file__))
    for folder in (here, os.path.join(here, "fonts")):
        import glob
        paths += glob.glob(os.path.join(folder, "*.ttf"))
        paths += glob.glob(os.path.join(folder, "*.otf"))
    paths += [
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    return [p for p in paths if os.path.exists(p)]

FONT_CACHE.clear()

# =====================================================================
# حالة اللاعب
# =====================================================================
def حالة_لاعب_جديدة() -> dict:
    return {
        "queue": [],
        "history": [],
        "current": None,
        "current_thumb_bytes": None,
        "volume": 1.0,
        "loop": False,
        "autoplay": True,
        "paused": False,
        "stopped_manually": False,
        "switching_track": False,
        "play_generation": 0,
        "play_lock": None,
        "panel_lock": None,
        "started_at": 0.0,
        "back": False,
        "panel_message": None,
        "panel_voice_channel_id": None,
        "ticker_task": None,
        "summon_grace_until": 0.0,
    }

# =====================================================================
# البحث عن المقاطع
# =====================================================================
ALLOWED_SEARCH_ENGINES = محركات_البحث_المسموحة
SEARCH_CACHE_TTL = 300.0

def _is_valid_media_item(item: dict, allow_quran: bool = False, allow_podcast: bool = False) -> bool:
    title = (item.get("title") or "").lower()
    if not title:
        return False
    for كلمة in الكلمات_المحظورة:
        if كلمة in title:
            return False
    duration = item.get("duration")
    if duration and (duration < الحد_الأدنى_للمدة_ثواني or duration > الحد_الأقصى_للمدة_ثواني):
        if not allow_quran and not allow_podcast:
            return False
    url = item.get("webpage_url") or item.get("url") or ""
    for مسار in مسارات_روابط_محظورة:
        if مسار in url:
            return False
    return True

def _تشغيل_محرك_بحث(engine: str, query: str, limit: int, allow_quran: bool = False, allow_podcast: bool = False) -> list[dict]:
    import yt_dlp
    prefix_map = {"yt": "ytsearch", "sc": "scsearch", "bc": "bcsearch"}
    prefix = prefix_map.get(engine)
    if not prefix:
        return []
    opts = {
        "quiet": True, "no_warnings": True, "extract_flat": True,
        "skip_download": True, "socket_timeout": 8,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            data = ydl.extract_info(f"{prefix}{limit}:{query}", download=False)
    except Exception:
        return []
    results = []
    seen = set()
    for item in (data or {}).get("entries") or []:
        if not item:
            continue
        is_pod = allow_podcast or _is_podcast_query(item.get("title") or "")
        if not _is_valid_media_item(item, allow_quran=allow_quran, allow_podcast=is_pod):
            continue
        url = item.get("webpage_url") or item.get("url")
        if not url or url in seen:
            continue
        seen.add(url)
        thumbs = item.get("thumbnails") or []
        thumb = item.get("thumbnail") or (thumbs[-1].get("url") if thumbs else None)
        results.append({
            "title": (item.get("title") or "Untitled").strip(),
            "url": url,
            "thumbnail": thumb,
            "duration": item.get("duration"),
            "uploader": (item.get("uploader") or item.get("channel") or "Unknown artist").strip(),
            "source": engine,
        })
    return results

def البحث_عن_مقطع(query: str, preferred_engine: str | None = None) -> list[dict]:
    """البحث في كل المحركات مع دعم سبوتيفاي عبر oembed"""
    raw = " ".join((query or "").strip().split())
    if not raw:
        return []
    
    # لو رابط سبوتيفاي: نستخرج الاسم ثم نبحث
    if "open.spotify.com" in raw or raw.startswith("spotify:"):
        sp_name = _استخراج_استعلام_سبوتيفاي(raw)
        if sp_name:
            raw = sp_name
    
    if _is_url(raw) or _is_direct_audio_url(raw):
        return [{
            "title": raw,
            "url": raw,
            "thumbnail": None,
            "duration": None,
            "uploader": "مباشر",
            "source": "direct",
        }]
    
    allow_quran = _is_quran_query(raw)
    allow_podcast = _is_podcast_query(raw)
    order = list(ALLOWED_SEARCH_ENGINES)
    if preferred_engine and preferred_engine in order:
        order = [preferred_engine] + [e for e in order if e != preferred_engine]
    
    key = f"{','.join(order)}|{raw.lower()}|q={allow_quran}|p={allow_podcast}"
    cached = SEARCH_CACHE.get(key)
    if cached and (time.monotonic() - cached[0]) < SEARCH_CACHE_TTL:
        return [dict(x) for x in cached[1]]
    
    _pool = concurrent.futures.ThreadPoolExecutor(max_workers=8)
    futures = [_pool.submit(_تشغيل_محرك_بحث, e, raw, 14, allow_quran, allow_podcast) for e in order]
    items = []
    seen = set()
    for f in futures:
        try:
            batch = f.result(timeout=12)
        except Exception:
            batch = []
        for it in batch:
            if it["url"] not in seen:
                seen.add(it["url"])
                items.append(it)
    
    final = items[:25]
    if final:
        _prune_search_cache()
        SEARCH_CACHE[key] = (time.monotonic(), [dict(x) for x in final])
    return final

def استخراج_رابط_البث(url: str) -> str:
    """استخراج رابط البث بأفضل جودة صوتية واضحة"""
    if _is_direct_audio_url(url):
        return url
    import yt_dlp
    opts = {
        "format": "bestaudio[acodec=opus]/bestaudio[acodec=m4a]/bestaudio/best",
        "format_sort": ["br:-1", "acodec:opus", "acodec:aac"],
        "noplaylist": True, "quiet": True, "no_warnings": True,
        "skip_download": True, "socket_timeout": 10,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise RuntimeError(str(exc)[-300:]) from exc
    stream = (info or {}).get("url")
    if not stream:
        fmts = (info or {}).get("requested_formats") or []
        stream = fmts[0].get("url") if fmts else None
    if not stream:
        raise RuntimeError("لا يوجد مسار صوتي واضح")
    return stream

# =====================================================================
# بناء لوحة التحكم (البطاقة)
# =====================================================================
def _حفظ_قناة_لوق_الميوزك(guild_id: int, channel_id: int):
    try:
        with open(مسار_لوق_الميوزك, "r") as f:
            data = json.load(f)
    except Exception:
        data = {}
    data[str(guild_id)] = channel_id
    with open(مسار_لوق_الميوزك, "w") as f:
        json.dump(data, f)

def _قناة_لوق_الميوزك(guild_id: int) -> int | None:
    try:
        with open(مسار_لوق_الميوزك, "r") as f:
            data = json.load(f)
        return data.get(str(guild_id))
    except Exception:
        return None

def بناء_لوحة_تحكم_الروم(الغرفة: discord.VoiceChannel) -> bytes | None:
    """بناء بطاقة CONTROL مع أفاتار البوت داخل المستطيل"""
    if not متوفر_PIL:
        return None
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        bg_path = os.path.join(here, "control_sudanship_panel.jpg")
        if not os.path.exists(bg_path):
            bg_path = مسار_لوحة_الكنترول
        if not os.path.exists(bg_path):
            return None
        
        img = Image.open(bg_path).convert("RGBA")
        W, H = img.size
        draw = ImageDraw.Draw(img)
        
        # رسم أفاتار البوت في وسط المستطيل العلوي
        bot_member = None
        for m in الغرفة.members:
            if m.bot:
                bot_member = m
                break
        
        if bot_member:
            try:
                av_url = bot_member.display_avatar.with_format("png").with_size(128).url
                av_data = _تحميل_بايتات(av_url)
                if av_data:
                    av = Image.open(io.BytesIO(av_data)).convert("RGBA").resize((128, 128))
                    # قناع دائري
                    mask = Image.new("L", (128, 128), 0)
                    ImageDraw.Draw(mask).ellipse((0, 0, 127, 127), fill=255)
                    # وضع الأفاتار في وسط المستطيل العلوي
                    cx, cy = W // 2 - 64, int(H * 0.18)
                    img.paste(av, (cx, cy), mask)
            except Exception:
                pass
        
        # رسم أفاتار كل الأعضاء في المستطيل السفلي
        humans = [m for m in الغرفة.members if not m.bot][:8]
        if humans:
            size = max(40, min(72, int(W * 0.05)))
            gap = int(size * 0.25)
            total = len(humans) * size + (len(humans) - 1) * gap
            sx = max(20, (W - total) // 2)
            sy = int(H * 0.62)
            
            for i, mem in enumerate(humans):
                x = sx + i * (size + gap)
                try:
                    av_url = mem.display_avatar.with_format("png").with_size(size * 2).url
                    av_data = _تحميل_بايتات(av_url)
                    if av_data:
                        av = Image.open(io.BytesIO(av_data)).convert("RGBA").resize((size, size))
                        mask = Image.new("L", (size, size), 0)
                        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
                        img.paste(av, (x, sy), mask)
                except Exception:
                    draw.ellipse((x, sy, x + size, sy + size), fill=(120, 80, 60, 255))
        
        # رسم اسم الأغنية الحالية في الأسفل
        state = None
        for bot in الغرفة.guild.voice_clients:
            if hasattr(bot, '_state'):
                state = bot._state(الغرفة.guild.id)
                break
        
        if state and state.get("current"):
            title = state["current"].get("title", "غير معروف")[:60]
            uploader = state["current"].get("uploader", "غير معروف")[:30]
            font_path = os.path.join(here, "notosansarabic-700.ttf")
            if os.path.exists(font_path):
                try:
                    font = ImageFont.truetype(font_path, 20)
                    draw.text((20, H - 60), f"sudanship | Music: {title}", fill=(255, 250, 244, 255), font=font)
                    draw.text((20, H - 35), f"الفنان: {uploader}", fill=(200, 180, 160, 255), font=font)
                except Exception:
                    pass
        
        buf = io.BytesIO()
        img.save(buf, format="PNG", compress_level=3)
        return buf.getvalue()
    except Exception as e:
        print("[CARD BUILD ERROR]", e, flush=True)
        return None

# =====================================================================
# نوافذ وقوائم وأزرار التحكم
# =====================================================================
class نافذة_تغيير_اسم_الروم(discord.ui.Modal):
    def __init__(self, هب, معرف_الروم: int):
        super().__init__(title="تغيير اسم الروم المؤقت")
        self.هب = هب
        self.معرف_الروم = معرف_الروم
        self.الاسم_الجديد = discord.ui.InputText(label="الاسم الجديد للروم", max_length=90)
        self.add_item(self.الاسم_الجديد)

    async def callback(self, التفاعل: discord.Interaction):
        if not التفاعل.guild:
            return
        الروم = التفاعل.guild.get_channel(self.معرف_الروم)
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not isinstance(الروم, discord.VoiceChannel) or not بيانات:
            return
        الاسم = _تطبيع_النص(self.الاسم_الجديد.value, البديل="روم مؤقت")[:90]
        await الروم.edit(name=الاسم, reason="تغيير اسم الروم بواسطة المالك")
        await التفاعل.response.send_message(f"تم تغيير اسم الروم إلى: **{الاسم}**", ephemeral=True, delete_after=6)

class نافذة_تحديد_الحد(discord.ui.Modal):
    def __init__(self, هب, معرف_الروم: int):
        super().__init__(title="تحديد الحد الأقصى للأعضاء")
        self.هب = هب
        self.معرف_الروم = معرف_الروم
        self.الحد = discord.ui.InputText(label="العدد (0 لإلغاء الحد، حتى 99)", max_length=2)
        self.add_item(self.الحد)

    async def callback(self, التفاعل: discord.Interaction):
        if not التفاعل.guild:
            return
        الروم = التفاعل.guild.get_channel(self.معرف_الروم)
        if not isinstance(الروم, discord.VoiceChannel):
            return
        try:
            العدد = int(self.الحد.value.strip())
            if العدد < 0 or العدد > 99:
                raise ValueError
        except ValueError:
            await التفاعل.response.send_message("أدخل رقماً صحيحاً بين 0 و 99.", ephemeral=True, delete_after=6)
            return
        await الروم.edit(user_limit=العدد, reason="تحديد حد الأعضاء")
        await التفاعل.response.send_message(f"تم ضبط حد الأعضاء على: **{العدد}**", ephemeral=True, delete_after=6)

class نافذة_تشغيل_مقطع(discord.ui.Modal):
    def __init__(self, هب, معرف_الروم: int):
        super().__init__(title="sudanship | Music")
        self.هب = هب
        self.معرف_الروم = معرف_الروم
        self.الاستعلام = discord.ui.InputText(
            label="اسم الأغنية أو الرابط (Spotify/YouTube/SoundCloud)",
            max_length=200
        )
        self.add_item(self.الاستعلام)

    async def callback(self, التفاعل: discord.Interaction):
        if not await تأجيل_آمن(التفاعل, مخفي=True):
            return
        if not التفاعل.guild:
            return
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        الروم = التفاعل.guild.get_channel(self.معرف_الروم)
        if not بيانات or not isinstance(الروم, discord.VoiceChannel):
            await إرسال_متابعة_آمن(التفاعل, content="تعذر العثور على الروم المؤقت.", ephemeral=True)
            return
        مرجع_البوت = self.هب.slots.get(بيانات["slot"], {}).get("bot_ref")
        if not isinstance(مرجع_البوت, بوت_الميوزك):
            await إرسال_متابعة_آمن(التفاعل, content="البوت الصوتي المرتبط غير جاهز.", ephemeral=True)
            return
        try:
            النتائج = await مرجع_البوت.استبدال_قائمة_البحث(التفاعل.guild.id, self.الاستعلام.value, الروم, التفاعل.user)
            await إرسال_متابعة_آمن(التفاعل, content=f"تم تحميل {len(النتائج)} أغنية. جاري التشغيل...", ephemeral=True)
            await self.هب.تحديث_لوحة_الروم_المؤقت(self.معرف_الروم, إجبار_الإرسال=True)
        except Exception as خطأ:
            await إرسال_متابعة_آمن(التفاعل, content=f"فشل التشغيل: `{خطأ}`", ephemeral=True)

class قائمة_أعضاء_محددة(discord.ui.Select):
    def __init__(self, هب, معرف_الروم: int, الإجراء: str, الأعضاء: list[discord.Member]):
        self.هب = هب
        self.معرف_الروم = معرف_الروم
        self.الإجراء = الإجراء
        self.خريطة_الأعضاء = {str(م.id): م for م in الأعضاء[:25]}
        الخيارات = [
            discord.SelectOption(label=f"{i+1}. {م.display_name[:80]}", value=str(م.id))
            for i, م in enumerate(الأعضاء[:25])
        ]
        super().__init__(placeholder="اختر العضو", options=الخيارات)

    async def callback(self, التفاعل: discord.Interaction):
        if not التفاعل.guild:
            return
        الروم = التفاعل.guild.get_channel(self.معرف_الروم)
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not isinstance(الروم, discord.VoiceChannel) or not بيانات:
            return
        العضو = self.خريطة_الأعضاء.get(self.values[0])
        if not العضو:
            return

        try:
            if self.الإجراء == "mute":
                حالة_جديدة = not bool(العضو.voice and العضو.voice.mute)
                await العضو.edit(mute=حالة_جديدة)
                الرسالة = f"تم {'تطبيق الميوت' if حالة_جديدة else 'إزالة الميوت'} عن {العضو.mention}."
            elif self.الإجراء == "deafen":
                حالة_جديدة = not bool(العضو.voice and العضو.voice.deaf)
                await العضو.edit(deafen=حالة_جديدة)
                الرسالة = f"تم {'تطبيق الديفن' if حالة_جديدة else 'إزالة الديفن'} عن {العضو.mention}."
            elif self.الإجراء == "move":
                await العضو.move_to(الروم)
                الرسالة = f"تم سحب {العضو.mention} إلى الروم."
            elif self.الإجراء == "kick":
                await العضو.move_to(None)
                الرسالة = f"تم فصل {العضو.mention} من الروم."
            elif self.الإجراء == "ban":
                await الروم.set_permissions(العضو, view_channel=False, connect=False)
                بيانات["banned_ids"].add(العضو.id)
                if العضو.voice and العضو.voice.channel and العضو.voice.channel.id == الروم.id:
                    await العضو.move_to(None)
                الرسالة = f"تم حظر {العضو.mention} من الروم."
            elif self.الإجراء == "unban":
                await الروم.set_permissions(العضو, overwrite=None)
                بيانات["banned_ids"].discard(العضو.id)
                الرسالة = f"تم رفع الحظر عن {العضو.mention}."
            elif self.الإجراء == "trust":
                await الروم.set_permissions(
                    العضو,
                    view_channel=True, connect=True,
                    mute_members=True, deafen_members=True,
                    move_members=True, manage_messages=True,
                )
                بيانات["trusted_ids"].add(العضو.id)
                الرسالة = f"تم منح الثقة لـ {العضو.mention}."
            else:
                await الروم.set_permissions(العضو, overwrite=None)
                بيانات["trusted_ids"].discard(العضو.id)
                الرسالة = f"تمت إزالة الثقة عن {العضو.mention}."

            await التفاعل.response.send_message(الرسالة, ephemeral=True, delete_after=6)
        except Exception as e:
            await التفاعل.response.send_message(f"خطأ: {e}", ephemeral=True, delete_after=6)

class قائمة_تحكم_الروم(discord.ui.Select):
    def __init__(self, هب, معرف_الروم: int, السيرفر: discord.Guild | None = None):
        self.هب = هب
        self.معرف_الروم = معرف_الروم
        الخيارات = [
            discord.SelectOption(label="تغيير اسم الروم", value="rename", emoji=جلب_إيموجي_السيرفر(السيرفر, "rename", "EMOJI_RENAME")),
            discord.SelectOption(label="تحديد عدد الأعضاء", value="limit", emoji=جلب_إيموجي_السيرفر(السيرفر, "limit", "EMOJI_LIMIT")),
            discord.SelectOption(label="قفل / فتح الروم", value="lock_toggle", emoji=جلب_إيموجي_السيرفر(السيرفر, "lock", "EMOJI_LOCK")),
            discord.SelectOption(label="إخفاء / إظهار الروم", value="hide_toggle", emoji=جلب_إيموجي_السيرفر(السيرفر, "hide", "EMOJI_HIDE")),
            discord.SelectOption(label="قفل / فتح الشات", value="chat_toggle", emoji=جلب_إيموجي_السيرفر(السيرفر, "lock_chat", "EMOJI_LOCK_CHAT")),
            discord.SelectOption(label="ميوت عضو", value="mute", emoji=جلب_إيموجي_السيرفر(السيرفر, "mute_all", "EMOJI_MUTE_ALL")),
            discord.SelectOption(label="ديفن عضو", value="deafen", emoji=جلب_إيموجي_السيرفر(السيرفر, "unmute_all", "EMOJI_UNMUTE_ALL")),
            discord.SelectOption(label="سحب عضو", value="move", emoji=جلب_إيموجي_السيرفر(السيرفر, "invite", "EMOJI_INVITE")),
            discord.SelectOption(label="طرد عضو", value="kick", emoji=جلب_إيموجي_السيرفر(السيرفر, "clear_chat", "EMOJI_CLEAR_CHAT")),
            discord.SelectOption(label="حظر عضو", value="ban", emoji=جلب_إيموجي_السيرفر(السيرفر, "ban", "EMOJI_BAN")),
            discord.SelectOption(label="رفع حظر عضو", value="unban", emoji=جلب_إيموجي_السيرفر(السيرفر, "unban", "EMOJI_UNBAN")),
            discord.SelectOption(label="إضافة ثقة", value="trust", emoji=جلب_إيموجي_السيرفر(السيرفر, "trust", "EMOJI_TRUST")),
            discord.SelectOption(label="إزالة ثقة", value="untrust", emoji=جلب_إيموجي_السيرفر(السيرفر, "untrust", "EMOJI_UNTRUST")),
            discord.SelectOption(label="إعادة الصورة الأصلية", value="reset_avatar", emoji=جلب_إيموجي_السيرفر(السيرفر, "bot", "EMOJI_BOT")),
            discord.SelectOption(label="حذف الروم", value="delete_room", emoji=جلب_إيموجي_السيرفر(السيرفر, "exit", "EMOJI_EXIT")),
        ]
        super().__init__(
            custom_id="temp_room:control_select",
            placeholder="لوحة التحكم الكاملة في الروم المؤقت",
            options=الخيارات,
            row=1,
        )

    async def callback(self, التفاعل: discord.Interaction):
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not بيانات or not التفاعل.guild:
            return
        if التفاعل.user.id != بيانات["owner_id"]:
            await التفاعل.response.send_message("هذا التحكم مخصص لصاحب الروم فقط.", ephemeral=True, delete_after=6)
            return

        الروم = التفاعل.guild.get_channel(self.معرف_الروم)
        if not isinstance(الروم, discord.VoiceChannel):
            return

        الاختيار = self.values[0]
        if الاختيار == "rename":
            await التفاعل.response.send_modal(نافذة_تغيير_اسم_الروم(self.هب, self.معرف_الروم))
            return
        if الاختيار == "limit":
            await التفاعل.response.send_modal(نافذة_تحديد_الحد(self.هب, self.معرف_الروم))
            return
        if الاختيار == "lock_toggle":
            بيانات["locked"] = not بيانات["locked"]
            await الروم.set_permissions(
                التفاعل.guild.default_role,
                connect=not بيانات["locked"],
                stream=True,
                view_channel=not بيانات["hidden"],
            )
            await التفاعل.response.send_message(
                f"تم {'قفل' if بيانات['locked'] else 'فتح'} الروم (يبقى ظاهراً).", ephemeral=True, delete_after=6
            )
            return
        if الاختيار == "hide_toggle":
            بيانات["hidden"] = not بيانات["hidden"]
            await الروم.set_permissions(
                التفاعل.guild.default_role,
                view_channel=not بيانات["hidden"],
                stream=True,
                use_voice_activation=True,
            )
            await التفاعل.response.send_message(
                f"تم {'إخفاء' if بيانات['hidden'] else 'إظهار'} الروم.", ephemeral=True, delete_after=6
            )
            return
        if الاختيار == "chat_toggle":
            بيانات["chat_locked"] = not بيانات["chat_locked"]
            await الروم.set_permissions(التفاعل.guild.default_role, send_messages=not بيانات["chat_locked"])
            await التفاعل.response.send_message(
                f"تم {'قفل' if بيانات['chat_locked'] else 'فتح'} شات الروم.", ephemeral=True, delete_after=6
            )
            return
        if الاختيار == "reset_avatar":
            await self.هب.استعادة_هوية_البوت_الأصلية(بيانات["slot"])
            await التفاعل.response.send_message("تمت استعادة الصورة الأصلية للبوت.", ephemeral=True, delete_after=6)
            return
        if الاختيار == "delete_room":
            await التفاعل.response.send_message("جاري حذف الروم المؤقت...", ephemeral=True, delete_after=6)
            await self.هب.حذف_روم_مؤقت(self.معرف_الروم)
            return

        # أزرار تحتاج اختيار عضو
        if الاختيار in ("mute", "deafen", "kick"):
            المرشحون = [م for م in الروم.members if not م.bot] if isinstance(الروم, discord.VoiceChannel) else []
        else:
            # جلب كل أعضاء السيرفر
            try:
                المرشحون = await التفاعل.guild.fetch_members().flatten()
                المرشحون = [م for م in المرشحون if not م.bot]
            except Exception:
                المرشحون = [م for م in التفاعل.guild.members if not م.bot]

        if not المرشحون:
            await التفاعل.response.send_message("لا يوجد أعضاء متاحون لهذا الإجراء.", ephemeral=True, delete_after=6)
            return
        
        await التفاعل.response.defer(ephemeral=True)
        العرض = discord.ui.View(timeout=120)
        العرض.add_item(قائمة_أعضاء_محددة(self.هب, self.معرف_الروم, الاختيار, المرشحون))
        await التفاعل.followup.send("اختر العضو:", view=العرض, ephemeral=True)

class لوحة_تحكم_الروم_المؤقت(discord.ui.View):
    """لوحة التحكم المرتبة: أزرار الأغاني أولاً ثم أزرار الروم"""
    def __init__(self, هب, معرف_الروم: int, السيرفر: discord.Guild | None = None):
        super().__init__(timeout=None)
        self.هب = هب
        self.معرف_الروم = معرف_الروم

        # === الصف الأول: أزرار الأغاني الأساسية ===
        زر_تشغيل = discord.ui.Button(label="تشغيل", style=discord.ButtonStyle.success, row=0)
        زر_تشغيل.callback = self._تشغيل
        زر_تخطي = discord.ui.Button(label="تخطي", style=discord.ButtonStyle.secondary, row=0)
        زر_تخطي.callback = self._تخطي
        زر_إيقاف = discord.ui.Button(label="إيقاف", style=discord.ButtonStyle.danger, row=0)
        زر_إيقاف.callback = self._إيقاف

        self.add_item(زر_تشغيل)
        self.add_item(زر_تخطي)
        self.add_item(زر_إيقاف)

        # === الصف الثاني: قائمة التحكم في الروم ===
        self.add_item(قائمة_تحكم_الروم(هب, معرف_الروم, السيرفر=السيرفر))

    async def _تشغيل(self, التفاعل: discord.Interaction):
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not بيانات or التفاعل.user.id != بيانات["owner_id"]:
            await التفاعل.response.send_message("هذا الزر مخصص لصاحب الروم فقط.", ephemeral=True, delete_after=6)
            return
        await التفاعل.response.send_modal(نافذة_تشغيل_مقطع(self.هب, self.معرف_الروم))

    async def _تخطي(self, التفاعل: discord.Interaction):
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not بيانات or التفاعل.user.id != بيانات["owner_id"]:
            await التفاعل.response.send_message("هذا الزر مخصص لصاحب الروم فقط.", ephemeral=True, delete_after=6)
            return
        صوت = التفاعل.guild.voice_client if التفاعل.guild else None
        if صوت and (صوت.is_playing() or صوت.is_paused()):
            صوت.stop()
            await التفاعل.response.send_message("تم تخطي المقطع.", ephemeral=True, delete_after=6)
        else:
            await التفاعل.response.send_message("لا يوجد مقطع قيد التشغيل.", ephemeral=True, delete_after=6)

    async def _إيقاف(self, التفاعل: discord.Interaction):
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not بيانات or التفاعل.user.id != بيانات["owner_id"]:
            await التفاعل.response.send_message("هذا الزر مخصص لصاحب الروم فقط.", ephemeral=True, delete_after=6)
            return
        مرجع_البوت = self.هب.slots.get(بيانات["slot"], {}).get("bot_ref")
        if isinstance(مرجع_البوت, بوت_الميوزك) and التفاعل.guild:
            حالة = مرجع_البوت._state(التفاعل.guild.id)
            حالة["stopped_manually"] = True
            حالة["play_generation"] += 1
            صوت = التفاعل.guild.voice_client
            if صوت and (صوت.is_playing() or صوت.is_paused()):
                صوت.stop()
        await التفاعل.response.send_message("تم إيقاف التشغيل الصوتي.", ephemeral=True, delete_after=6)

# =====================================================================
# بوت الميوزك
# =====================================================================
class بوت_الميوزك(commands.Bot):
    def __init__(self, *args, هب=None, الخانة=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.parent_bot = None
        self.players = {}
        self.hub = هب
        self.slot = الخانة

    def _state(self, معرف_السيرفر: int):
        حالة = self.players.setdefault(معرف_السيرفر, حالة_لاعب_جديدة())
        if حالة.get("play_lock") is None:
            حالة["play_lock"] = asyncio.Lock()
        if حالة.get("panel_lock") is None:
            حالة["panel_lock"] = asyncio.Lock()
        return حالة

    def _قفل_صوت_الخانة(self) -> asyncio.Lock:
        هب = self.hub or الهب_العام
        if هب and self.slot and self.slot in هب.slots:
            return هب.slots[self.slot]["audio_lock"]
        return asyncio.Lock()

    async def on_ready(self):
        هب = self.hub or الهب_العام
        if هب is not None and self.slot is not None and self.user is not None:
            معرفات_السيرفرات = [س.id for س in self.guilds]
            هب.تسجيل_عامل(
                الخانة=self.slot,
                معرف_البوت=self.user.id,
                دالة_الاستدعاء=self.summon,
                دالة_العودة=self.connect_vc,
                دالة_المغادرة=self.leave_guild,
                معرف_السيرفر=معرفات_السيرفرات[0] if معرفات_السيرفرات else None,
                مرجع_البوت=self,
            )
            await هب.حفظ_هوية_البوت_الأصلية(self.slot, self)
        print(f"[جاهز] {self.user} | خانة={self.slot} | opus={تحميل_أوبوس()}", flush=True)

    async def on_voice_state_update(self, العضو: discord.Member, قبل: discord.VoiceState, بعد: discord.VoiceState):
        """مراقبة حالة الصوت + حذف سريع للروم الفارغ"""
        السيرفر = العضو.guild
        هب = self.hub or الهبات_حسب_السيرفر.get(السيرفر.id) or الهب_العام
        if not هب:
            return

        # دخول قناة كريت روم
        if not العضو.bot and بعد.channel and بعد.channel.id in (معرف_كريت_روم_1, معرف_كريت_روم_2):
            رقم_الكريت = 1 if بعد.channel.id == معرف_كريت_روم_1 else 2
            asyncio.create_task(هب.إنشاء_روم_مؤقت_للعضو(العضو, self, رقم_الكريت=رقم_الكريت))
            return

        # مراقبة الرومات المؤقتة
        غرف_مؤثرة = set()
        if قبل.channel and قبل.channel.id in هب.temp_rooms:
            غرف_مؤثرة.add(قبل.channel.id)
        if بعد.channel and بعد.channel.id in هب.temp_rooms:
            غرف_مؤثرة.add(بعد.channel.id)

        for معرف_الروم in غرف_مؤثرة:
            بيانات = هب.temp_rooms.get(معرف_الروم)
            if not بيانات:
                continue
            الروم = السيرفر.get_channel(معرف_الروم)
            if not isinstance(الروم, discord.VoiceChannel):
                continue
            البشر = [م for م in الروم.members if not م.bot]
            if not البشر:
                # حذف سريع بعد 5 ثوانٍ
                async def _حذف_سريع(rid=معرف_الروم):
                    await asyncio.sleep(5)
                    room = self.get_channel(rid)
                    if room and isinstance(room, discord.VoiceChannel):
                        if not [م for م in room.members if not م.bot]:
                            await هب.حذف_روم_مؤقت(rid)
                asyncio.create_task(_حذف_سريع())
            else:
                if بيانات["owner_id"] not in {م.id for م in البشر}:
                    asyncio.create_task(هب.نقل_ملكية_الروم_المؤقت(معرف_الروم))
                elif بيانات.get("panel_enabled", True):
                    asyncio.create_task(هب.تحديث_لوحة_الروم_المؤقت(معرف_الروم, إجبار_الإرسال=False))

    async def on_message(self, الرسالة: discord.Message):
        if الرسالة.author.bot or not الرسالة.guild:
            return
        هب = self.hub or الهبات_حسب_السيرفر.get(الرسالة.guild.id) or الهب_العام
        if not هب:
            return

        المحتوى = الرسالة.content.strip()
        if المحتوى in ("-تشغيل", "-ايقاف"):
            عضو = الرسالة.author if isinstance(الرسالة.author, discord.Member) else None
            قناة_الصوت = عضو.voice.channel if عضو and عضو.voice else None
            if not قناة_الصوت or قناة_الصوت.id not in هب.temp_rooms:
                return
            بيانات = هب.temp_rooms[قناة_الصوت.id]
            if بيانات["owner_id"] != عضو.id:
                return
            if المحتوى == "-ايقاف":
                بيانات["panel_enabled"] = False
                await الرسالة.reply("تم إيقاف إرسال/تحديث اللوحة في هذا الروم.", mention_author=False)
            else:
                بيانات["panel_enabled"] = True
                await الرسالة.reply("تم تفعيل إرسال/تحديث اللوحة في هذا الروم.", mention_author=False)
                await هب.تحديث_لوحة_الروم_المؤقت(قناة_الصوت.id, إجبار_الإرسال=True)
            return

        await self.process_commands(الرسالة)

    async def connect_vc(self, السيرفر: discord.Guild, القناة: discord.VoiceChannel):
        تحميل_أوبوس()
        السيرفر_الحالي = self.get_guild(السيرفر.id) or السيرفر
        القناة_الحالية = السيرفر_الحالي.get_channel(القناة.id) or القناة
        الحالي = السيرفر_الحالي.voice_client
        if الحالي and الحالي.is_connected():
            if الحالي.channel != القناة_الحالية:
                await الحالي.move_to(القناة_الحالية)
            return الحالي
        if الحالي:
            try:
                await الحالي.disconnect(force=True)
            except Exception:
                pass
        return await القناة_الحالية.connect(timeout=25, reconnect=True, self_deaf=True)

    async def summon(self, السيرفر: discord.Guild, القناة: discord.VoiceChannel, قناة_النص=None):
        حالة = self._state(السيرفر.id)
        حالة["switching_track"] = False
        حالة["stopped_manually"] = False
        حالة["play_lock"] = asyncio.Lock()
        حالة["summon_grace_until"] = time.monotonic() + 8.0
        صوت = await self.connect_vc(السيرفر, القناة)
        هب = self.hub or الهبات_حسب_السيرفر.get(السيرفر.id) or الهب_العام
        if هب is not None and self.slot is not None:
            هب.تحديد_مشغول(self.slot, السيرفر.id, القناة.id)
        return صوت

    async def leave_guild(self, معرف_السيرفر: int):
        حالة = self._state(معرف_السيرفر)
        حالة["play_generation"] += 1
        حالة["switching_track"] = True
        try:
            حالة["queue"].clear()
            حالة["history"].clear()
            حالة["current"] = None
            حالة["current_thumb_bytes"] = None
            حالة["stopped_manually"] = False
            حالة["paused"] = False
            السيرفر = self.get_guild(معرف_السيرفر)
            if السيرفر and السيرفر.voice_client:
                صوت = السيرفر.voice_client
                if صوت.is_playing() or صوت.is_paused():
                    صوت.stop()
                try:
                    await صوت.disconnect(force=True)
                except Exception:
                    pass
            هب = self.hub or الهبات_حسب_السيرفر.get(معرف_السيرفر) or الهب_العام
            if هب is not None and self.slot is not None:
                هب.تحرير_الخانة(self.slot)
        finally:
            حالة["switching_track"] = False
            حالة["play_lock"] = asyncio.Lock()

    async def _استخراج_مع_بديل(self, العنصر: dict) -> tuple[dict, str]:
        حلقة = asyncio.get_running_loop()
        if _هل_رابط_صوتي_مباشر(العنصر.get("url", "")):
            return العنصر, العنصر["url"]
        try:
            البث = await حلقة.run_in_executor(منفذ_البحث, استخراج_رابط_البث, العنصر["url"])
            return العنصر, البث
        except Exception:
            الاستعلام_البديل = _تنظيف_استعلام_بديل(العنصر.get("title", ""), العنصر.get("uploader", ""))
            if not الاستعلام_البديل:
                raise
            for محرك in محركات_البحث_المسموحة:
                البدائل = await حلقة.run_in_executor(منفذ_البحث, lambda م=محرك: البحث_عن_مقطع(الاستعلام_البديل, م))
                for مرشح in البدائل[:5]:
                    try:
                        البث = await حلقة.run_in_executor(منفذ_البحث, استخراج_رابط_البث, مرشح["url"])
                        المدمج = dict(العنصر)
                        المدمج["url"] = مرشح["url"]
                        المدمج["source"] = مرشح.get("source", محرك)
                        المدمج["thumbnail"] = العنصر.get("thumbnail") or مرشح.get("thumbnail")
                        return المدمج, البث
                    except Exception:
                        continue
            raise

    async def تشغيل_مقطع(self, معرف_السيرفر: int, العنصر: dict, الطالب=None):
        """تشغيل مقطع مع تطبيع الصوت (loudnorm) لجودة عالية"""
        حالة = self._state(معرف_السيرفر)
        السيرفر = self.get_guild(معرف_السيرفر)
        if not السيرفر:
            return
        حالة["play_generation"] += 1
        الجيل = حالة["play_generation"]
        حالة["stopped_manually"] = False

        async with حالة["play_lock"], self._قفل_صوت_الخانة():
            if الجيل != حالة["play_generation"]:
                return
            حالة["switching_track"] = True
            try:
                صوت = السيرفر.voice_client
                if not صوت or not صوت.is_connected():
                    return
                if صوت.is_playing() or صوت.is_paused():
                    صوت.stop()

                حلقة = asyncio.get_running_loop()
                async with قفل_البحث_المتزامن:
                    العنصر_المعتمد, البث = await self._استخراج_مع_بديل(العنصر)
                if الجيل != حالة["play_generation"]:
                    return

                حالة["current"] = العنصر_المعتمد
                حالة["current_thumb_bytes"] = await حلقة.run_in_executor(منفذ_البحث, _تحميل_بايتات, العنصر_المعتمد.get("thumbnail"))
                حالة["started_at"] = time.monotonic()
                حالة["paused"] = False

                # تطبيع الصوت: loudnorm يمنع العالي جداً والمكتوم
                المصدر = discord.PCMVolumeTransformer(
                    discord.FFmpegPCMAudio(
                        البث,
                        before_options="-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 2",
                        options=f"-vn -b:a {معدل_بت_الصوت} -af loudnorm=I=-16:TP=-1.5:LRA=11 -threads 1 -loglevel error",
                    ),
                    volume=حالة["volume"],
                )

                def بعد_الانتهاء(الخطأ):
                    if الخطأ:
                        print(f"[خطأ صوت] {الخطأ}", flush=True)
                    ح = self._state(معرف_السيرفر)
                    if ح.get("switching_track") or ح.get("stopped_manually") or ح.get("play_generation") != الجيل:
                        return
                    try:
                        asyncio.run_coroutine_threadsafe(self.عند_انتهاء_المقطع(معرف_السيرفر, الجيل), self.loop)
                    except Exception:
                        pass

                صوت.play(المصدر, after=بعد_الانتهاء)
                هب = self.hub or الهبات_حسب_السيرفر.get(السيرفر.id) or الهب_العام
                if هب and صوت.channel:
                    asyncio.create_task(هب.إرسال_لوق_الميوزك(السيرفر, العنصر_المعتمد, self.slot, صوت.channel.name, الطالب))
                    if صوت.channel.id in هب.temp_rooms:
                        asyncio.create_task(هب.تحديث_لوحة_الروم_المؤقت(صوت.channel.id, إجبار_الإرسال=False))
            finally:
                if الجيل == حالة["play_generation"]:
                    حالة["switching_track"] = False

    async def عند_انتهاء_المقطع(self, معرف_السيرفر: int, الجيل_المتوقع: int | None = None):
        حالة = self._state(معرف_السيرفر)
        if الجيل_المتوقع is not None and حالة.get("play_generation") != الجيل_المتوقع:
            return
        if حالة.get("stopped_manually"):
            return
        السيرفر = self.get_guild(معرف_السيرفر)
        if not السيرفر or not السيرفر.voice_client or not السيرفر.voice_client.is_connected():
            return
        if حالة["loop"] and حالة.get("current"):
            await self.تشغيل_مقطع(معرف_السيرفر, حالة["current"])
            return
        if حالة["queue"]:
            التالي = حالة["queue"].pop(0)
            await self.تشغيل_مقطع(معرف_السيرفر, التالي)
            return
        حالة["current"] = None
        حالة["current_thumb_bytes"] = None

    async def استبدال_قائمة_البحث(self, معرف_السيرفر: int, الاستعلام: str, قناة_الصوت: discord.VoiceChannel, الطالب):
        """البحث مع دعم سبوتيفاي"""
        حلقة = asyncio.get_running_loop()
        async with قفل_البحث_المتزامن:
            النتائج = await حلقة.run_in_executor(منفذ_البحث, lambda: البحث_عن_مقطع(الاستعلام))
        if not النتائج:
            raise RuntimeError("لم يتم العثور على نتائج مطابقة.")
        حالة = self._state(معرف_السيرفر)
        حالة["queue"] = list(النتائج)
        حالة["stopped_manually"] = False
        السيرفر = self.get_guild(معرف_السيرفر)
        if السيرفر:
            صوت = السيرفر.voice_client
            if not صوت or not صوت.is_connected():
                صوت = await self.connect_vc(السيرفر, قناة_الصوت)
            if صوت and صوت.is_connected():
                الأول = حالة["queue"].pop(0)
                await self.تشغيل_مقطع(معرف_السيرفر, الأول, الطالب=الطالب)
        return النتائج

# =====================================================================
# مدير الهب
# =====================================================================
class مدير_هب_الميوزك:
    def __init__(self, عدد_البوتات: int = عدد_بوتات_الهب):
        self.slots: dict[int, dict] = {}
        for i in range(1, عدد_البوتات + 1):
            self.slots[i] = {
                "busy": False,
                "guild_id": None,
                "channel_id": None,
                "bot_id": None,
                "bot_ref": None,
                "audio_lock": asyncio.Lock(),
            }
        self.temp_rooms: dict[int, dict] = {}
        self.parent_bot = None
        self.panel_channel = None
        self._state_lock = asyncio.Lock()

    def تسجيل_عامل(self, الخانة, معرف_البوت, دالة_الاستدعاء, دالة_العودة, دالة_المغادرة, معرف_السيرفر=None, مرجع_البوت=None):
        if الخانة in self.slots:
            self.slots[الخانة].update({
                "bot_id": معرف_البوت,
                "bot_ref": مرجع_البوت,
            })

    async def حفظ_هوية_البوت_الأصلية(self, الخانة, البوت):
        if الخانة in self.slots:
            self.slots[الخانة]["default_avatar_bytes"] = None

    async def تطبيق_هوية_العضو_على_البوت(self, slot, member, client):
        """معطل: لا يغير البروفايل أو الاسم"""
        return "ok"

    async def استعادة_هوية_البوت_الأصلية(self, slot):
        """معطل: لا يغير البروفايل"""
        return None

    def تحديد_مشغول(self, الخانة, guild_id, channel_id):
        if الخانة in self.slots:
            self.slots[الخانة]["busy"] = True
            self.slots[الخانة]["guild_id"] = guild_id
            self.slots[الخانة]["channel_id"] = channel_id

    def تحرير_الخانة(self, الخانة):
        if الخانة in self.slots:
            self.slots[الخانة]["busy"] = False
            self.slots[الخانة]["guild_id"] = None
            self.slots[الخانة]["channel_id"] = None

    async def إنشاء_روم_مؤقت_للعضو(self, member, client, رقم_الكريت=1):
        """إنشاء روم مع اختيار بوت عشوائي حر"""
        if not member.guild:
            return
        
        # اختيار خانة عشوائية من البوتات الحرة
        free_slots = [s for s, info in self.slots.items() if not info.get("busy")]
        if not free_slots:
            return
        
        # اختيار عشوائي لتوزيع الضغط
        الخانة = random.choice(free_slots)
        
        # إنشاء قناة صوتية جديدة
        category = member.voice.channel.category if member.voice and member.voice.channel else None
        overwrites = {
            member.guild.default_role: discord.PermissionOverwrite(view_channel=True, connect=True),
            member: discord.PermissionOverwrite(manage_channels=True, manage_roles=True),
        }
        
        try:
            voice_channel = await member.guild.create_voice_channel(
                name=f"روم {member.display_name[:20]}",
                category=category,
                overwrites=overwrites,
                reason=f"روم مؤقت لـ {member.display_name}",
            )
        except Exception as e:
            print(f"[CREATE ROOM ERROR] {e}", flush=True)
            return
        
        # نقل العضو إلى الروم الجديد
        try:
            await member.move_to(voice_channel)
        except Exception:
            pass
        
        # تسجيل الروم
        self.temp_rooms[voice_channel.id] = {
            "owner_id": member.id,
            "slot": الخانة,
            "locked": False,
            "hidden": False,
            "chat_locked": False,
            "panel_enabled": True,
            "banned_ids": set(),
            "trusted_ids": set(),
            "panel_message": None,
            "extra_message": None,
            "born": time.monotonic(),
        }
        
        # استدعاء البوت
        bot_ref = self.slots[الخانة].get("bot_ref")
        if bot_ref and hasattr(bot_ref, 'summon'):
            try:
                await bot_ref.summon(member.guild, voice_channel)
            except Exception as e:
                print(f"[SUMMON ERROR] {e}", flush=True)
        
        # تحديث اللوحة
        await self.تحديث_لوحة_الروم_المؤقت(voice_channel.id, إجبار_الإرسال=True)

    async def حذف_روم_مؤقت(self, معرف_الروم: int):
        بيانات = self.temp_rooms.pop(معرف_الروم, None)
        if not بيانات:
            return
        
        # تحرير الخانة
        self.تحرير_الخانة(بيانات["slot"])
        
        # حذف القناة
        channel = self.parent_bot.get_channel(معرف_الروم) if self.parent_bot else None
        if channel and isinstance(channel, discord.VoiceChannel):
            try:
                await channel.delete(reason="حذف روم فارغ")
            except Exception:
                pass
        
        # حذف رسائل اللوحة
        if بيانات.get("panel_message"):
            try:
                await بيانات["panel_message"].delete()
            except Exception:
                pass
        if بيانات.get("extra_message"):
            try:
                await بيانات["extra_message"].delete()
            except Exception:
                pass

    async def نقل_ملكية_الروم_المؤقت(self, معرف_الروم: int):
        بيانات = self.temp_rooms.get(معرف_الروم)
        if not بيانات:
            return
        channel = self.parent_bot.get_channel(معرف_الروم) if self.parent_bot else None
        if not isinstance(channel, discord.VoiceChannel):
            return
        البشر = [م for م in channel.members if not م.bot]
        if البشر:
            بيانات["owner_id"] = البشر[0].id

    async def تحديث_لوحة_الروم_المؤقت(self, room_id, إجبار_الإرسال=False):
        بيانات = self.temp_rooms.get(room_id)
        if not بيانات:
            return
        
        channel = self.parent_bot.get_channel(room_id) if self.parent_bot else None
        if not isinstance(channel, discord.VoiceChannel):
            return
        
        # بناء البطاقة
        card_data = بناء_لوحة_تحكم_الروم(channel)
        
        # إنشاء العرض
        view = لوحة_تحكم_الروم_المؤقت(self, room_id, channel.guild)
        
        # إرسال أو تحديث الرسالة
        old_msg = بيانات.get("panel_message")
        if old_msg and not إجبار_الإرسال:
            try:
                if card_data:
                    await old_msg.edit(attachments=[discord.File(io.BytesIO(card_data), filename="card.png")], view=view)
                else:
                    await old_msg.edit(view=view)
                return
            except Exception:
                pass
        
        # حذف القديمة وإرسال جديدة
        if old_msg:
            try:
                await old_msg.delete()
            except Exception:
                pass
        
        # إرسال في قناة النص المرتبطة
        text_channel = None
        if self.panel_channel:
            text_channel = self.panel_channel
        else:
            # البحث عن قناة نصية مرتبطة
            for ch in channel.guild.text_channels:
                if "music" in ch.name.lower() or "control" in ch.name.lower():
                    text_channel = ch
                    break
        
        if text_channel:
            try:
                if card_data:
                    msg = await text_channel.send(file=discord.File(io.BytesIO(card_data), filename="card.png"), view=view)
                else:
                    msg = await text_channel.send(view=view)
                بيانات["panel_message"] = msg
            except Exception as e:
                print(f"[PANEL SEND ERROR] {e}", flush=True)

    async def إرسال_لوق_الميوزك(self, guild, element, slot, voice_channel_name, الطالب):
        channel_id = _قناة_لوق_الميوزك(guild.id)
        if not channel_id:
            return
        channel = self.parent_bot.get_channel(channel_id) if self.parent_bot else None
        if not isinstance(channel, discord.TextChannel):
            return
        
        embed = discord.Embed(title="سجل تشغيل الصوت", color=0x5C3A28)
        embed.add_field(name="المقطع", value=element.get("title") or "غير معروف", inline=False)
        embed.add_field(name="بواسطة", value=الطالب.mention if الطالب else "تشغيل تلقائي", inline=True)
        embed.add_field(name="البوت", value=f"خانة #{slot or '-'}", inline=True)
        embed.add_field(name="الروم الصوتي", value=voice_channel_name or "-", inline=True)
        if element.get("thumbnail"):
            embed.set_thumbnail(url=element["thumbnail"])
        
        try:
            await channel.send(embed=embed)
        except Exception:
            pass

    async def تحديث_رسالة_الهب(self):
        if not self.panel_channel:
            return
        # إرسال رسالة ترحيبية
        try:
            await self.panel_channel.send("✅ تم تفعيل لوحة التحكم. استخدم أمر `!بانل` في أي قناة نصية.")
        except Exception:
            pass

# =====================================================================
# تشغيل الهب
# =====================================================================
async def _تشغيل_بوت_مع_إعادة_محاولة(البوت: commands.Bot, التوكن: str, التسمية: str, تأخير: float = 0.0):
    if تأخير > 0:
        await asyncio.sleep(تأخير)
    الانتظار = 5.0
    while True:
        try:
            await البوت.start(التوكن)
            return
        except asyncio.CancelledError:
            return
        except discord.LoginFailure as خطأ:
            print(f"[فشل الدخول] {التسمية}: {خطأ}", flush=True)
            return
        except Exception as خطأ:
            print(f"[إعادة اتصال] {التسمية}: {خطأ}", flush=True)
            try:
                if not البوت.is_closed():
                    await البوت.close()
            except Exception:
                pass
            await asyncio.sleep(الانتظار)
            الانتظار = min(الانتظار * 1.5, 60.0)

async def run_sudanship_hub():
    توكن_الأب = (os.getenv("PARENT_TOKEN") or "").strip()
    if not توكن_الأب:
        raise RuntimeError("متغير PARENT_TOKEN غير مضبوط.")
    توكنات_العمال = تحميل_توكنات_البوتات_من_البيئة(عدد_بوتات_الهب)
    if not توكنات_العمال:
        raise RuntimeError("لا توجد توكنات CHILD_TOKEN في البيئة.")

    هب = مدير_هب_الميوزك(عدد_البوتات=عدد_بوتات_الهب)

    النوايا = discord.Intents.default()
    النوايا.guilds = True
    النوايا.voice_states = True
    النوايا.message_content = True
    النوايا.members = True

    البادئة = (os.getenv("HUB_PREFIX") or "!").strip() or "!"
    بوت_المنسق = بوت_الميوزك(command_prefix=البادئة, intents=النوايا, هب=هب, الخانة=0)
    هب.parent_bot = بوت_المنسق

    @بوت_المنسق.command(name="بانل")
    @commands.has_permissions(administrator=True)
    async def أمر_البانل(ctx: commands.Context):
        if isinstance(ctx.channel, discord.TextChannel):
            هب.panel_channel = ctx.channel
            await هب.تحديث_رسالة_الهب()
            await ctx.reply("✅ تم تفعيل لوحة التحكم في هذه القناة.", mention_author=False)

    @بوت_المنسق.command(name="لوق")
    @commands.has_permissions(administrator=True)
    async def أمر_اللوق(ctx: commands.Context, *, الوسيط: str = ""):
        if not ctx.guild or not isinstance(ctx.channel, discord.TextChannel):
            return
        if الوسيط.strip() == "ميوزك":
            _حفظ_قناة_لوق_الميوزك(ctx.guild.id, ctx.channel.id)
            await ctx.reply(f"تم تحديد قناة سجل الصوت: {ctx.channel.mention}", mention_author=False)

    المهام: list[asyncio.Task] = [
        asyncio.create_task(_تشغيل_بوت_مع_إعادة_محاولة(بوت_المنسق, توكن_الأب, "المنسق", تأخير=0.0))
    ]
    for الفهرس, (الخانة, التوكن) in enumerate(توكنات_العمال, start=1):
        العامل = بوت_الميوزك(command_prefix=البادئة, intents=النوايا, هب=هب, الخانة=الخانة)
        العامل.parent_bot = بوت_المنسق
        المهام.append(
            asyncio.create_task(_تشغيل_بوت_مع_إعادة_محاولة(العامل, التوكن, f"عامل_{الخانة}", تأخير=الفهرس * 1.2))
        )

    await asyncio.gather(*المهام, return_exceptions=True)

if __name__ == "__main__":
    asyncio.run(run_sudanship_hub())
