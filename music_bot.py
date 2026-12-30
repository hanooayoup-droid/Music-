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

    متوفر_PIL = True
except Exception:
    Image = None
    ImageDraw = None
    ImageFilter = None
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

تزامن_البحث = int(os.getenv("SEARCH_CONCURRENCY", "4"))
قفل_البحث_المتزامن = asyncio.Semaphore(max(1, تزامن_البحث))
منفذ_البحث = concurrent.futures.ThreadPoolExecutor(
    max_workers=max(4, min(12, تزامن_البحث * 2))
)
كاش_البحث: dict[str, tuple[float, list[dict]]] = {}
مدة_كاش_البحث = 300.0

كاش_الصور: dict[str, bytes] = {}
كاش_الخطوط: dict[tuple[str, int], object] = {}

مسار_حالة_الهب = os.getenv("HUB_STATE_FILE", "/tmp/sudanship_hub_state.json").strip()
مسار_لوق_الميوزك = os.getenv("MUSIC_LOG_FILE", "/tmp/sudanship_music_log.json").strip()
عدد_بوتات_الهب = int(os.getenv("HUB_BOT_COUNT", "10"))
معدل_بت_الصوت = (os.getenv("FFMPEG_AUDIO_BITRATE") or "128k").strip()

الهب_العام = None
الهبات_حسب_السيرفر: dict[int, "مدير_هب_الميوزك"] = {}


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
            العنوان = (البيانات.get("title") or "").strip()
            if العنوان:
                return re.sub(r"\s*[-|–]\s*song and lyrics by.*$", "", العنوان, flags=re.I).strip()
    except Exception:
        pass
    return None


def _استخراج_بيانات_الرابط(الرابط: str) -> dict | None:
    try:
        العملية = subprocess.run(
            ["yt-dlp", "--dump-single-json", "--no-playlist", "--no-warnings", "--skip-download", الرابط],
            capture_output=True,
            text=True,
            timeout=8,
        )
    except Exception:
        return None
    if العملية.returncode != 0 or not العملية.stdout.strip():
        return None
    try:
        البيانات = json.loads(العملية.stdout)
    except Exception:
        return None
    الصور = البيانات.get("thumbnails") or []
    الغلاف = البيانات.get("thumbnail") or (الصور[-1].get("url") if الصور else None)
    return {
        "title": (البيانات.get("title") or "مقطع بدون عنوان").strip(),
        "url": البيانات.get("webpage_url") or الرابط,
        "thumbnail": الغلاف,
        "duration": البيانات.get("duration"),
        "uploader": (البيانات.get("uploader") or البيانات.get("channel") or "غير معروف").strip(),
        "source": "url",
    }


def _هل_عنصر_صالح(العنصر: dict, السماح_بالقرآن: bool = False, السماح_بالبودكاست: bool = False) -> bool:
    الرابط = (العنصر.get("webpage_url") or العنصر.get("url") or "").lower()
    if not الرابط or any(جزء in الرابط for جزء in مسارات_روابط_محظورة):
        return False
    العنوان = (العنصر.get("title") or "").lower()
    if not السماح_بالقرآن and not السماح_بالبودكاست and any(كلمة in العنوان for كلمة in الكلمات_المحظورة):
        return False
    المدة = العنصر.get("duration")
    if isinstance(المدة, (int, float)) and المدة > 0:
        if السماح_بالقرآن:
            return True
        if المدة < الحد_الأدنى_للمدة_ثواني or المدة > الحد_الأقصى_للمدة_ثواني:
            return False
    return True


def _تشغيل_محرك_بحث(
    المحرك: str,
    الاستعلام: str,
    الحد: int = 16,
    السماح_بالقرآن: bool = False,
    السماح_بالبودكاست: bool = False,
) -> list[dict]:
    خريطة_المحركات = {
        "yt": ("ytsearch", "yt"),
        "sc": ("scsearch", "sc"),
        "bc": ("bcsearch", "bc"),
    }
    if المحرك not in خريطة_المحركات:
        return []
    البادئة, الوسم = خريطة_المحركات[المحرك]
    try:
        العملية = subprocess.run(
            [
                "yt-dlp",
                "--dump-single-json",
                "--flat-playlist",
                "--no-warnings",
                "--skip-download",
                "--playlist-end",
                str(الحد),
                f"{البادئة}{الحد}:{الاستعلام}",
            ],
            capture_output=True,
            text=True,
            timeout=9,
        )
    except Exception:
        return []
    if العملية.returncode != 0 or not العملية.stdout.strip():
        return []
    try:
        البيانات = json.loads(العملية.stdout)
    except Exception:
        return []

    النتائج = []
    الروابط_المعروفة = set()
    for العنصر in البيانات.get("entries") or []:
        if not العنصر:
            continue
        هو_بودكاست = السماح_بالبودكاست or _هل_بحث_بودكاست(العنصر.get("title") or "")
        if not _هل_عنصر_صالح(العنصر, السماح_بالقرآن=السماح_بالقرآن, السماح_بالبودكاست=هو_بودكاست):
            continue
        الرابط = العنصر.get("webpage_url") or العنصر.get("url")
        if not الرابط or الرابط in الروابط_المعروفة:
            continue
        الروابط_المعروفة.add(الرابط)
        الصور = العنصر.get("thumbnails") or []
        الغلاف = العنصر.get("thumbnail") or (الصور[-1].get("url") if الصور else None)
        النتائج.append({
            "title": (العنصر.get("title") or "مقطع بدون عنوان").strip(),
            "url": الرابط,
            "thumbnail": الغلاف,
            "duration": العنصر.get("duration"),
            "uploader": (العنصر.get("uploader") or العنصر.get("channel") or "غير معروف").strip(),
            "source": الوسم,
        })
    return النتائج


def _تنظيف_كاش_البحث():
    if len(كاش_البحث) <= 128:
        return
    الآن = time.monotonic()
    المنتهية = [م for م, (ز, _) in كاش_البحث.items() if (الآن - ز) >= مدة_كاش_البحث]
    for م in المنتهية:
        كاش_البحث.pop(م, None)
    if len(كاش_البحث) > 256:
        for م in list(كاش_البحث.keys())[:128]:
            كاش_البحث.pop(م, None)


def البحث_عن_مقطع(الاستعلام: str, المحرك_المفضل: str | None = None) -> list[dict]:
    الخام = " ".join((الاستعلام or "").strip().split())
    if not الخام:
        return []
    if _هل_رابط_صوتي_مباشر(الخام):
        الاسم = os.path.basename(urllib.parse.urlparse(الخام).path) or "بث مباشر"
        return [{
            "title": الاسم,
            "url": الخام,
            "thumbnail": None,
            "duration": None,
            "uploader": "رابط مباشر",
            "source": "direct",
        }]
    استعلام_سبوتيفاي = _استخراج_استعلام_سبوتيفاي(الخام)
    if _هل_رابط(الخام) and not استعلام_سبوتيفاي:
        البيانات = _استخراج_بيانات_الرابط(الخام)
        if البيانات:
            return [البيانات]
        الخام = urllib.parse.unquote(urllib.parse.urlparse(الخام).path).replace("-", " ").replace("_", " ").strip()

    البحث = استعلام_سبوتيفاي or الخام
    السماح_بالقرآن = _هل_بحث_قرآن(البحث)
    السماح_بالبودكاست = _هل_بحث_بودكاست(البحث)

    الترتيب_الأساسي = list(محركات_البحث_المسموحة)
    الترتيب = [المحرك_المفضل] + [م for م in الترتيب_الأساسي if م != المحرك_المفضل] if المحرك_المفضل else الترتيب_الأساسي

    مفتاح_الكاش = f"{','.join(الترتيب)}|{البحث.lower()}|q={السماح_بالقرآن}|p={السماح_بالبودكاست}"
    المخزن = كاش_البحث.get(مفتاح_الكاش)
    if المخزن and (time.monotonic() - المخزن[0]) < مدة_كاش_البحث:
        return [dict(ع) for ع in المخزن[1]]

    العناصر: list[dict] = []
    الروابط_المعروفة: set[str] = set()
    for محرك in الترتيب:
        الدفعة = _تشغيل_محرك_بحث(محرك, البحث, الحد=14, السماح_بالقرآن=السماح_بالقرآن, السماح_بالبودكاست=السماح_بالبودكاست)
        for عنصر in الدفعة:
            if عنصر["url"] not in الروابط_المعروفة:
                الروابط_المعروفة.add(عنصر["url"])
                العناصر.append(عنصر)
        if len(العناصر) >= 12:
            break

    النتائج_النهائية = العناصر[:25]
    if النتائج_النهائية:
        _تنظيف_كاش_البحث()
        كاش_البحث[مفتاح_الكاش] = (time.monotonic(), [dict(ع) for ع in النتائج_النهائية])
    return النتائج_النهائية


def استخراج_رابط_البث(الرابط: str) -> str:
    if _هل_رابط_صوتي_مباشر(الرابط):
        return الرابط
    try:
        العملية = subprocess.run(
            ["yt-dlp", "-f", "bestaudio[protocol!*=m3u8]/bestaudio/best", "-g", "--no-playlist", "--no-warnings", الرابط],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except subprocess.TimeoutExpired as خطأ:
        raise RuntimeError("انتهت مهلة استخراج البث الصوتي.") from خطأ
    الخطأ = (العملية.stderr or "").strip()
    if "DRM protected" in الخطأ or العملية.returncode != 0 or not العملية.stdout.strip():
        raise RuntimeError((الخطأ or "تعذر استخراج البث الصوتي.")[-300:])
    return العملية.stdout.strip().splitlines()[0]


def تنسيق_الوقت(الثواني) -> str:
    if not الثواني:
        return "00:00"
    مجموع = max(0, int(الثواني))
    الساعات = مجموع // 3600
    الدقائق = (مجموع % 3600) // 60
    الثواني_المتبقية = مجموع % 60
    if الساعات > 0:
        return f"{الساعات}:{الدقائق:02d}:{الثواني_المتبقية:02d}"
    return f"{الدقائق:02d}:{الثواني_المتبقية:02d}"


def _تحميل_بايتات(الرابط: str) -> bytes | None:
    if not الرابط:
        return None
    if الرابط in كاش_الصور:
        return كاش_الصور[الرابط]
    try:
        الطلب = urllib.request.Request(الرابط, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(الطلب, timeout=5) as الاستجابة:
            البيانات = الاستجابة.read()
            if البيانات:
                if len(كاش_الصور) > 256:
                    كاش_الصور.clear()
                كاش_الصور[الرابط] = البيانات
                return البيانات
    except Exception:
        return None
    return None


_خريطة_العرض_الكامل = str.maketrans({chr(0xFF01 + i): chr(0x21 + i) for i in range(94)})
_خريطة_الرموز = {"\u2014": "-", "\u2013": "-", "\u2212": "-", "\u00a0": " ", "\u2026": "..."}


def _تطبيع_النص(النص: str, البديل: str = "") -> str:
    if not النص:
        return البديل
    قيمة = str(النص)
    for ك, و in _خريطة_الرموز.items():
        قيمة = قيمة.replace(ك, و)
    قيمة = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\ufe0e\ufe0f]", "", قيمة)
    قيمة = قيمة.translate(_خريطة_العرض_الكامل)
    الأحرف: list[str] = []
    for حرف in قيمة:
        الرمز = ord(حرف)
        if 0x1D400 <= الرمز <= 0x1D7FF:
            المفكك = unicodedata.normalize("NFKD", حرف)
            الأساس = "".join(ج for ج in المفكك if not unicodedata.combining(ج))
            if الأساس:
                الأحرف.append(الأساس)
                continue
        الأحرف.append(unicodedata.normalize("NFKC", حرف))
    قيمة = "".join(الأحرف)
    النظيف: list[str] = []
    for حرف in قيمة:
        الرمز = ord(حرف)
        if حرف in "\r\n\t":
            النظيف.append(" ")
            continue
        if unicodedata.category(حرف).startswith("C"):
            continue
        if (
            حرف.isalnum()
            or حرف in " -_|/:.,!?@#&+()[]'\"،؛"
            or (0x0600 <= الرمز <= 0x06FF)
            or (0x0750 <= الرمز <= 0x077F)
            or (0x08A0 <= الرمز <= 0x08FF)
            or (0xFB50 <= الرمز <= 0xFDFF)
            or (0xFE70 <= الرمز <= 0xFEFF)
        ):
            النظيف.append(حرف)
    النتيجة = " ".join("".join(النظيف).split()).strip()
    return النتيجة or البديل


def _sanitize_for_canvas(text: str) -> str:
    """دالة توافق مطلوبة من panel_fix.py لتجنب AttributeError."""
    return _تطبيع_النص(text, البديل="عضو")


def _مسارات_الخطوط() -> list[str]:
    return [
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]


def _تحميل_خط(الحجم: int):
    if not متوفر_PIL:
        return None
    for مسار in _مسارات_الخطوط():
        if os.path.exists(مسار):
            المفتاح = (مسار, الحجم)
            if المفتاح in كاش_الخطوط:
                return كاش_الخطوط[المفتاح]
            try:
                الخط = ImageFont.truetype(مسار, size=الحجم)
                كاش_الخطوط[المفتاح] = الخط
                return الخط
            except Exception:
                pass
    return ImageFont.load_default()


def _تحديد_مسار_صورة_موجودة(المسار: str) -> str | None:
    if not المسار:
        return None
    if os.path.exists(المسار):
        return المسار
    الأساس, _ = os.path.splitext(المسار)
    for امتداد in (".jpg", ".jpeg", ".png", ".webp"):
        البديل = الأساس + امتداد
        if os.path.exists(البديل):
            return البديل
    return None


def _رسم_تاج_ثلاثي_الأبعاد(اللوحة, المركز_س: int, الأعلى_ص: int, العرض: int):
    الارتفاع = max(18, int(العرض * 0.65))
    نقاط = [
        (المركز_س - العرض // 2, الأعلى_ص + الارتفاع),
        (المركز_س - العرض // 2, الأعلى_ص + الارتفاع // 3),
        (المركز_س - العرض // 4, الأعلى_ص + الارتفاع // 2),
        (المركز_س, الأعلى_ص),
        (المركز_س + العرض // 4, الأعلى_ص + الارتفاع // 2),
        (المركز_س + العرض // 2, الأعلى_ص + الارتفاع // 3),
        (المركز_س + العرض // 2, الأعلى_ص + الارتفاع),
    ]
    اللوحة.polygon(نقاط, fill=(245, 198, 66, 255), outline=(120, 72, 12, 255))
    اللوحة.rectangle(
        (المركز_س - العرض // 2, الأعلى_ص + الارتفاع - 6, المركز_س + العرض // 2, الأعلى_ص + الارتفاع + 2),
        fill=(212, 155, 32, 255),
    )


def بناء_لوحة_تحكم_الروم(
    الغرفة: discord.VoiceChannel,
    معرف_المالك: int | None,
    بيانات_الغلاف: bytes | None = None,
    عنوان_المقطع: str | None = None,
    اسم_الناشر: str | None = None,
    أفاتارات_الأعضاء: dict[int, bytes] | None = None,
) -> bytes | None:
    if not متوفر_PIL:
        return None

    مسار_الخلفية = _تحديد_مسار_صورة_موجودة(مسار_لوحة_الكنترول)
    if مسار_الخلفية:
        اللوحة = Image.open(مسار_الخلفية).convert("RGBA")
    else:
        اللوحة = Image.new("RGBA", (1280, 720), (36, 21, 16, 255))

    العرض, الارتفاع = اللوحة.size
    الرسام = ImageDraw.Draw(اللوحة)

    # 1) رسم أفاتارات الأعضاء بشكل دائري كبير في المستطيل الأوسط الفاضي
    البشر = [عضو for عضو in الغرفة.members if not عضو.bot]
    أفاتارات_الأعضاء = أفاتارات_الأعضاء or {}
    if البشر:
        العدد = min(len(البشر), 8)
        حجم_الدائرة = max(72, min(128, int(العرض * 0.088)))
        المسافة = int(حجم_الدائرة * 0.28)
        إجمالي_العرض = العدد * حجم_الدائرة + (العدد - 1) * المسافة
        البداية_س = max(40, (العرض - إجمالي_العرض) // 2)
        المنتصف_ص = int(الارتفاع * 0.355)

        for فهرس, عضو in enumerate(البشر[:العدد]):
            س = البداية_س + فهرس * (حجم_الدائرة + المسافة)
            ص = المنتصف_ص - حجم_الدائرة // 2
            بيانات_الصورة = أفاتارات_الأعضاء.get(عضو.id)
            if بيانات_الصورة:
                try:
                    صورة = Image.open(io.BytesIO(بيانات_الصورة)).convert("RGBA")
                    صورة = ImageOps.fit(صورة, (حجم_الدائرة, حجم_الدائرة), method=Image.Resampling.LANCZOS)
                    القناع = Image.new("L", (حجم_الدائرة, حجم_الدائرة), 0)
                    ImageDraw.Draw(القناع).ellipse((0, 0, حجم_الدائرة, حجم_الدائرة), fill=255)
                    اللوحة.paste(صورة, (س, ص), القناع)
                except Exception:
                    الرسام.ellipse((س, ص, س + حجم_الدائرة, ص + حجم_الدائرة), fill=(92, 58, 40, 255))
            else:
                الرسام.ellipse((س, ص, س + حجم_الدائرة, ص + حجم_الدائرة), fill=(92, 58, 40, 255))

            الرسام.ellipse(
                (س, ص, س + حجم_الدائرة, ص + حجم_الدائرة),
                outline=(235, 195, 120, 255) if عضو.id == معرف_المالك else (180, 145, 115, 210),
                width=4 if عضو.id == معرف_المالك else 2,
            )

            # تاج 3D فوق صاحب الروم
            if عضو.id == معرف_المالك:
                _رسم_تاج_ثلاثي_الأبعاد(الرسام, س + حجم_الدائرة // 2, ص - 36, int(حجم_الدائرة * 0.52))

    # 2) دمج غلاف الأغنية الحالية في الشريط السفلي
    if بيانات_الغلاف:
        try:
            حجم_الغلاف = max(64, int(الارتفاع * 0.11))
            غلاف = Image.open(io.BytesIO(بيانات_الغلاف)).convert("RGBA")
            غلاف = ImageOps.fit(غلاف, (حجم_الغلاف, حجم_الغلاف), method=Image.Resampling.LANCZOS)
            غلاف_س = int(العرض * 0.048)
            غلاف_ص = int(الارتفاع * 0.845)
            اللوحة.paste(غلاف, (غلاف_س, غلاف_ص))
            الخط = _تحميل_خط(max(18, int(الارتفاع * 0.032)))
            العنوان_النظيف = _تطبيع_النص(عنوان_المقطع or "", البديل="")[:48]
            الناشر_النظيف = _تطبيع_النص(اسم_الناشر or "", البديل="")[:36]
            if العنوان_النظيف:
                الرسام.text((غلاف_س + حجم_الغلاف + 18, غلاف_ص + 8), العنوان_النظيف, fill=(255, 250, 244, 255), font=الخط)
            if الناشر_النظيف:
                الرسام.text((غلاف_س + حجم_الغلاف + 18, غلاف_ص + 44), الناشر_النظيف, fill=(225, 198, 172, 235), font=الخط)
        except Exception:
            pass

    المخزن = io.BytesIO()
    اللوحة.save(المخزن, format="PNG", optimize=False, compress_level=3)
    المخزن.seek(0)
    return المخزن.getvalue()


def حالة_لاعب_جديدة():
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


def _حفظ_ملف_json(المسار: str, البيانات: dict):
    if not المسار:
        return
    try:
        المجلد = os.path.dirname(المسار)
        if المجلد:
            os.makedirs(المجلد, exist_ok=True)
        with open(المسار, "w", encoding="utf-8") as ملف:
            json.dump(البيانات, ملف)
    except Exception:
        pass


def _قراءة_ملف_json(المسار: str) -> dict:
    if not المسار or not os.path.exists(المسار):
        return {}
    try:
        with open(المسار, "r", encoding="utf-8") as ملف:
            return json.load(ملف) or {}
    except Exception:
        return {}


def _حفظ_حالة_الهب(معرف_القناة: int | None, معرف_الرسالة: int | None):
    if معرف_القناة and معرف_الرسالة:
        _حفظ_ملف_json(مسار_حالة_الهب, {"channel_id": معرف_القناة, "message_id": معرف_الرسالة})


def _قراءة_حالة_الهب() -> tuple[int | None, int | None]:
    البيانات = _قراءة_ملف_json(مسار_حالة_الهب)
    return البيانات.get("channel_id"), البيانات.get("message_id")


def _حفظ_قناة_لوق_الميوزك(معرف_السيرفر: int, معرف_القناة: int):
    البيانات = _قراءة_ملف_json(مسار_لوق_الميوزك)
    البيانات[str(معرف_السيرفر)] = معرف_القناة
    _حفظ_ملف_json(مسار_لوق_الميوزك, البيانات)


def _قراءة_قناة_لوق_الميوزك(معرف_السيرفر: int) -> int | None:
    البيانات = _قراءة_ملف_json(مسار_لوق_الميوزك)
    القيمة = البيانات.get(str(معرف_السيرفر))
    return int(القيمة) if القيمة else None


def بناء_إيمبد_القائمة(العناصر: list[dict], العنوان: str = "sudanship | لوحة الصوت") -> discord.Embed:
    الأول = العناصر[0] if العناصر else {}
    الإيمبد = discord.Embed(title=العنوان, color=0x5C3A28)
    الأسطر = []
    for فهرس, عنصر in enumerate(العناصر[:10]):
        المدة = تنسيق_الوقت(عنصر.get("duration")) if عنصر.get("duration") else "مباشر"
        المصدر = (عنصر.get("source") or "").upper()
        الوسم = f" [{المصدر}]" if المصدر else ""
        الأسطر.append(f"**{فهرس + 1}.** {عنصر['title']} — *{عنصر.get('uploader', 'غير معروف')}* (`{المدة}`){الوسم}")
    الإيمبد.description = "\n".join(الأسطر) if الأسطر else "قائمة التشغيل فارغة."
    الغلاف = الأول.get("thumbnail")
    if الغلاف:
        الإيمبد.set_thumbnail(url=الغلاف)
    return الإيمبد


def _بناء_صلاحيات_الروم_المؤقت(
    السيرفر: discord.Guild,
    المالك: discord.Member,
    البوت_المرتبط: discord.Member | None,
    مقفول: bool = False,
    مخفي: bool = False,
    الشات_مقفول: bool = False,
) -> dict[discord.abc.Snowflake, discord.PermissionOverwrite]:
    صلاحيات_العامة = discord.PermissionOverwrite(
        view_channel=not مخفي,
        connect=not مقفول,
        speak=True,
        stream=True,
        use_voice_activation=True,
        send_messages=not الشات_مقفول,
        embed_links=True,
        attach_files=True,
        read_message_history=True,
    )
    if hasattr(صلاحيات_العامة, "use_external_apps"):
        setattr(صلاحيات_العامة, "use_external_apps", True)

    صلاحيات_المالك = discord.PermissionOverwrite(
        view_channel=True,
        connect=True,
        speak=True,
        stream=True,
        mute_members=True,
        deafen_members=True,
        move_members=True,
        manage_channels=True,
        manage_messages=True,
        send_messages=True,
        embed_links=True,
        attach_files=True,
    )
    if hasattr(صلاحيات_المالك, "use_external_apps"):
        setattr(صلاحيات_المالك, "use_external_apps", True)

    النتيجة: dict[discord.abc.Snowflake, discord.PermissionOverwrite] = {
        السيرفر.default_role: صلاحيات_العامة,
        المالك: صلاحيات_المالك,
    }
    if البوت_المرتبط is not None:
        النتيجة[البوت_المرتبط] = discord.PermissionOverwrite(
            view_channel=True,
            connect=True,
            speak=True,
            stream=True,
            mute_members=True,
            deafen_members=True,
            move_members=True,
            manage_channels=True,
            manage_messages=True,
            send_messages=True,
        )
    return النتيجة


class مدير_هب_الميوزك:
    def __init__(self, عدد_البوتات: int = عدد_بوتات_الهب):
        global الهب_العام
        self.عدد_البوتات = عدد_البوتات
        self.parent_bot: commands.Bot | None = None
        self.slots: dict[int, dict] = {
            خانة: {
                "busy": False,
                "guild_id": None,
                "channel_id": None,
                "bot_user_id": None,
                "bot_ref": None,
                "default_avatar_bytes": None,
                "default_username": None,
                "summon_fn": None,
                "return_fn": None,
                "leave_fn": None,
                "audio_lock": asyncio.Lock(),
            }
            for خانة in range(1, عدد_البوتات + 1)
        }
        # رومات مؤقتة: channel_id -> بيانات الروم
        self.temp_rooms: dict[int, dict] = {}
        # مهلة تغيير البروفايل لكل مالك
        self.profile_cooldowns: dict[int, float] = {}
        self.panel_message: discord.Message | None = None
        self.panel_channel: discord.TextChannel | None = None
        self._lock = asyncio.Lock()
        self._alloc_lock = asyncio.Lock()
        self._room_lock = asyncio.Lock()
        self._dirty_event = asyncio.Event()
        self._updater_task: asyncio.Task | None = None
        الهب_العام = self

    def تسجيل_عامل(
        self,
        الخانة: int,
        معرف_البوت: int,
        دالة_الاستدعاء: Callable[[discord.Guild, discord.VoiceChannel, discord.abc.Messageable | None], Awaitable[None]],
        دالة_العودة: Callable[[discord.Guild, discord.VoiceChannel], Awaitable[None]],
        دالة_المغادرة: Callable[[int], Awaitable[None]],
        معرف_السيرفر: int | None = None,
        مرجع_البوت=None,
    ):
        خانة_بيانات = self.slots[الخانة]
        خانة_بيانات["bot_user_id"] = معرف_البوت
        خانة_بيانات["bot_ref"] = مرجع_البوت
        خانة_بيانات["summon_fn"] = دالة_الاستدعاء
        خانة_بيانات["return_fn"] = دالة_العودة
        خانة_بيانات["leave_fn"] = دالة_المغادرة
        if معرف_السيرفر is not None:
            الهبات_حسب_السيرفر[معرف_السيرفر] = self

    async def حفظ_هوية_البوت_الأصلية(self, الخانة: int, البوت: commands.Bot):
        if البوت.user is None or البوت.is_closed():
            return
        خانة_بيانات = self.slots[الخانة]
        خانة_بيانات["default_username"] = البوت.user.name
        if خانه_بيانات.get("default_avatar_bytes") is None:
            رابط = البوت.user.display_avatar.with_format("png").with_size(256).url
            البيانات = await asyncio.get_running_loop().run_in_executor(منفذ_البحث, _تحميل_بايتات, رابط)
            if البيانات:
                خانة_بيانات["default_avatar_bytes"] = البيانات

    def تحديد_مشغول(self, الخانة: int, معرف_السيرفر: int, معرف_القناة: int):
        خانة_بيانات = self.slots[الخانة]
        خانة_بيانات["busy"] = True
        خانة_بيانات["guild_id"] = معرف_السيرفر
        خانة_بيانات["channel_id"] = معرف_القناة
        الهبات_حسب_السيرفر[معرف_السيرفر] = self

    def تحرير_الخانة(self, الخانة: int):
        خانة_بيانات = self.slots[الخانة]
        خانة_بيانات["busy"] = False
        خانة_بيانات["guild_id"] = None
        خانة_بيانات["channel_id"] = None

    def _الخانة_متاحة_فعلياً(self, الخانة: int, السيرفر: discord.Guild) -> bool:
        خانة_بيانات = self.slots[الانة]
        if خانة_بيانات["summon_fn"] is None or خانة_بيانات["busy"]:
            return False
        مرجع = خانة_بيانات.get("bot_ref")
        if مرجع is None or مرجع.is_closed() or not مرجع.is_ready():
            return False
        سيرفر_البوت = مرجع.get_guild(السيرفر.id)
        if سيرفر_البوت is None:
            return False
        صوت = سيرفر_البوت.voice_client
        if صوت is not None and (صوت.is_connected() or صوت.channel is not None):
            return False
        return True

    def اختيار_خانة_حرة(self, السيرفر: discord.Guild | None = None) -> int | None:
        if السيرفر is None:
            return None
        for خانة in range(1, self.عدد_البوتات + 1):
            if self._الخانة_متاحة_فعلياً(خانة, السيرفر):
                return خانة
        return None

    def إيجاد_خانة_بالمعرف(self, معرف_المستخدم: int) -> int | None:
        for خانة, بيانات in self.slots.items():
            if بيانات["bot_user_id"] == معرف_المستخدم:
                return خانة
        return None

    def إيجاد_روم_مؤقت_بالقناة(self, معرف_القناة: int) -> dict | None:
        return self.temp_rooms.get(معرف_القناة)

    def إيجاد_روم_مؤقت_بالبوت(self, معرف_البوت: int) -> dict | None:
        for بيانات in self.temp_rooms.values():
            if بيانات.get("bot_user_id") == معرف_البوت:
                return بيانات
        return None

    def _تحديد_الكاتيجوري_المؤقت(self, السيرفر: discord.Guild) -> discord.CategoryChannel | None:
        المرجع = السيرفر.get_channel(معرف_كريت_روم_2)
        if isinstance(المرجع, discord.CategoryChannel):
            return المرجع
        if isinstance(المرجع, discord.VoiceChannel) and المرجع.category:
            return المرجع.category
        الإنشاء_1 = السيرفر.get_channel(معرف_كريت_روم_1)
        if isinstance(الإنشاء_1, discord.VoiceChannel) and الإنشاء_1.category:
            return الإنشاء_1.category
        return None

    async def تطبيق_هوية_العضو_على_البوت(
        self,
        الخانة: int,
        العضو: discord.Member,
        العميل_المراقب: commands.Bot,
    ) -> str:
        """يطبق اسم العضو وصورته على البوت المرتبط تلقائياً مع فحص البنر ومراعاة Rate Limit."""
        خانة_بيانات = self.slots.get(الخانة)
        مرجع_البوت: commands.Bot | None = خانة_بيانات.get("bot_ref") if خانة_بيانات else None
        if مرجع_البوت is None or مرجع_البوت.user is None:
            return "البوت المرتبط غير جاهز."

        الآن = time.monotonic()
        المتبقي = self.profile_cooldowns.get(العضو.id, 0.0) - الآن
        if المتبقي > 0:
            return f"انتظر {int(المتبقي) + 1} ثانية قبل إعادة تغيير البروفايل/الاسم."

        رابط_البنر = None
        try:
            المستخدم_الكامل = await العميل_المراقب.fetch_user(العضو.id)
            if المستخدم_الكامل.banner:
                رابط_البنر = المستخدم_الكامل.banner.url
        except Exception:
            رابط_البنر = None

        رابط_الأفاتار = العضو.display_avatar.with_format("png").with_size(256).url
        بيانات_الأفاتار = await asyncio.get_running_loop().run_in_executor(منفذ_البحث, _تحميل_بايتات, رابط_الأفاتار)

        ملاحظات = []
        try:
            if بيانات_الأفاتار:
                await مرجع_البوت.user.edit(username=_تطبيع_النص(العضو.display_name, البديل="عضو")[:32], avatar=بيانات_الأفاتار)
                ملاحظات.append("تم تحديث الاسم والصورة")
            else:
                await مرجع_البوت.user.edit(username=_تطبيع_النص(العضو.display_name, البديل="عضو")[:32])
                ملاحظات.append("تم تحديث الاسم")
        except discord.HTTPException as خطأ:
            if خطأ.status == 429:
                self.profile_cooldowns[العضو.id] = الآن + مهلة_تغيير_البروفايل_ثواني
                return "انتظر، ديسكورد يطبّق حد تغيير البروفايل مؤقتاً."
            ملاحظات.append(f"تعذر تعديل الحساب ({خطأ.status})")

        self.profile_cooldowns[العضو.id] = الآن + مهلة_تغيير_البروفايل_ثواني
        if رابط_البنر:
            ملاحظات.append(f"البنر: {رابط_البنر}")
        else:
            ملاحظات.append("لا يوجد بنر في الحساب")
        return " | ".join(ملاحظات)

    async def استعادة_هوية_البوت_الأصلية(self, الخانة: int):
        خانة_بيانات = self.slots.get(الخانة)
        مرجع_البوت: commands.Bot | None = خانة_بيانات.get("bot_ref") if خانة_بيانات else None
        if مرجع_البوت is None or مرجع_البوت.user is None:
            return
        الاسم_الأصلي = خانة_بيانات.get("default_username")
        الصورة_الأصلية = خانة_بيانات.get("default_avatar_bytes")
        try:
            if الاسم_الأصلي and الصورة_الأصلية:
                await مرجع_البوت.user.edit(username=الاسم_الأصلي[:32], avatar=الصورة_الأصلية)
            elif الاسم_الأصلي:
                await مرجع_البوت.user.edit(username=الاسم_الأصلي[:32])
        except Exception:
            pass

    async def إنشاء_روم_مؤقت_للعضو(
        self,
        العضو: discord.Member,
        العميل_المراقب: commands.Bot,
        رقم_الكريت: int = 1,
    ):
        السيرفر = العضو.guild
        async with self._room_lock:
            # منع إنشاء أكثر من روم لنفس العضو إذا كان يملك روماً نشطاً
            for بيانات in self.temp_rooms.values():
                if بيانات.get("owner_id") == العضو.id:
                    الروم_الحالي = السيرفر.get_channel(بيانات["channel_id"])
                    if isinstance(الروم_الحالي, discord.VoiceChannel):
                        try:
                            await العضو.move_to(الروم_الحالي)
                        except Exception:
                            pass
                    return

            async with self._alloc_lock:
                الخانة = self.اختيار_خانة_حرة(السيرفر)
                if الخانة is None:
                    return
                خانة_بيانات = self.slots[الخانة]
                مرجع_البوت = خانة_بيانات.get("bot_ref")
                عضو_البوت = السيرفر.get_member(خانة_بيانات["bot_user_id"]) if خانة_بيانات.get("bot_user_id") else None
                الكاتيجوري = self._تحديد_الكاتيجوري_المؤقت(السيرفر)
                اسم_الروم = _تطبيع_النص(العضو.display_name, البديل="روم مؤقت")[:90]

                الصلاحيات = _بناء_صلاحيات_الروم_المؤقت(
                    السيرفر=السيرفر,
                    المالك=العضو,
                    البوت_المرتبط=عضو_البوت,
                    مقفول=False,
                    مخفي=False,
                    الشات_مقفول=False,
                )
                الروم_الجديد = await السيرفر.create_voice_channel(
                    name=اسم_الروم,
                    category=الكاتيجوري,
                    overwrites=الصلاحيات,
                    reason=f"كريت روم #{رقم_الكريت} بواسطة {العضو}",
                )
                self.تحديد_مشغول(الخانة, السيرفر.id, الروم_الجديد.id)

            self.temp_rooms[الروم_الجديد.id] = {
                "guild_id": السيرفر.id,
                "channel_id": الروم_الجديد.id,
                "owner_id": العضو.id,
                "slot": الخانة,
                "bot_user_id": خانة_بيانات["bot_user_id"],
                "locked": False,
                "hidden": False,
                "chat_locked": False,
                "panel_enabled": True,
                "panel_message": None,
                "trusted_ids": set(),
                "banned_ids": set(),
                "creator_num": رقم_الكريت,
            }

            try:
                await العضو.move_to(الروم_الجديد)
            except Exception:
                pass

            if خانة_بيانات.get("summon_fn"):
                try:
                    await خانة_بيانات["summon_fn"](السيرفر, الروم_الجديد, الروم_الجديد)
                except Exception as خطأ:
                    print(f"[SUMMON TEMP ERROR] {خطأ}", flush=True)

            # تطبيق بروفايل العضو واسمه تلقائياً على البوت المرتبط
            حالة_الهوية = await self.تطبيق_هوية_العضو_على_البوت(الخانة, العضو, العميل_المراقب)
            print(f"[TEMP ROOM] {الروم_الجديد.id} | owner={العضو.id} | slot={الخانة} | {حالة_الهوية}", flush=True)

            await self.تحديث_لوحة_الروم_المؤقت(الروم_الجديد.id, إجبار_الإرسال=True)
            self.جدولة_تحديث_الهب()

    async def نقل_ملكية_الروم_المؤقت(self, معرف_الروم: int):
        بيانات = self.temp_rooms.get(معرف_الروم)
        if not بيانات:
            return
        السيرفر = self.parent_bot.get_guild(بيانات["guild_id"]) if self.parent_bot else None
        if not السيرفر:
            return
        الروم = السيرفر.get_channel(معرف_الروم)
        if not isinstance(الروم, discord.VoiceChannel):
            return
        البشر = [عضو for عضو in الروم.members if not عضو.bot]
        if not البشر:
            await self.حذف_روم_مؤقت(معرف_الروم)
            return

        المالك_الجديد = البشر[0]
        if بيانات["owner_id"] != المالك_الجديد.id:
            بيانات["owner_id"] = المالك_الجديد.id
            # تثبيت البروفايل والاسم كما هما لتفادي القلتشات، ومنح الصلاحيات للمالك الجديد فقط
            عضو_البوت = السيرفر.get_member(بيانات["bot_user_id"]) if بيانات.get("bot_user_id") else None
            الصلاحيات = _بناء_صلاحيات_الروم_المؤقت(
                السيرفر=السيرفر,
                المالك=المالك_الجديد,
                البوت_المرتبط=عضو_البوت,
                مقفول=بيانات["locked"],
                مخفي=بيانات["hidden"],
                الشات_مقفول=بيانات["chat_locked"],
            )
            try:
                await الروم.edit(overwrites=الصلاحيات)
            except Exception:
                pass
            await self.تحديث_لوحة_الروم_المؤقت(معرف_الروم, إجبار_الإرسال=False)

    async def حذف_روم_مؤقت(self, معرف_الروم: int):
        بيانات = self.temp_rooms.pop(معرف_الروم, None)
        if not بيانات:
            return
        الخانة = بيانات.get("slot")
        خانة_بيانات = self.slots.get(الخانة) if الخانة else None
        if خانة_بيانات and خانة_بيانات.get("leave_fn"):
            try:
                await خانة_بيانات["leave_fn"](بيانات["guild_id"])
            except Exception:
                pass
        if الخانة:
            self.تحرير_الخانة(الخانة)
            await self.استعادة_هوية_البوت_الأصلية(الخانة)

        البوت = self.parent_bot
        السيرفر = البوت.get_guild(بيانات["guild_id"]) if البوت else None
        الروم = السيرفر.get_channel(معرف_الروم) if السيرفر else None
        if isinstance(الروم, discord.VoiceChannel):
            try:
                await الروم.delete(reason="إفراغ الروم المؤقت")
            except Exception:
                pass
        self.جدولة_تحديث_الهب()

    async def تحديث_لوحة_الروم_المؤقت(self, معرف_الروم: int, إجبار_الإرسال: bool = False):
        بيانات = self.temp_rooms.get(معرف_الروم)
        if not بيانات:
            return
        if not بيانات.get("panel_enabled", True) and not إجبار_الإرسال:
            return

        مرجع_البوت: commands.Bot | None = self.slots.get(بيانات["slot"], {}).get("bot_ref") or self.parent_bot
        if not مرجع_البوت:
            return
        السيرفر = مرجع_البوت.get_guild(بيانات["guild_id"])
        if not السيرفر:
            return
        الروم = السيرفر.get_channel(معرف_الروم)
        if not isinstance(الروم, discord.VoiceChannel):
            return

        البشر = [عضو for عضو in الروم.members if not عضو.bot]
        أفاتارات: dict[int, bytes] = {}
        حلقة = asyncio.get_running_loop()
        for عضو in البشر[:8]:
            رابط = عضو.display_avatar.with_format("png").with_size(256).url
            البيانات = await حلقة.run_in_executor(منفذ_البحث, _تحميل_بايتات, رابط)
            if البيانات:
                أفاتارات[عضو.id] = البيانات

        بيانات_الغلاف = None
        عنوان_المقطع = None
        اسم_الناشر = None
        if isinstance(مرجع_البوت, بوت_الميوزك):
            حالة_اللاعب = مرجع_البوت._state(السيرفر.id)
            بيانات_الغلاف = حالة_اللاعب.get("current_thumb_bytes")
            الحالي = حالة_اللاعب.get("current") or {}
            عنوان_المقطع = الحالي.get("title")
            اسم_الناشر = الحالي.get("uploader")

        صورة_اللوحة = await حلقة.run_in_executor(
            منفذ_البحث,
            lambda: بناء_لوحة_تحكم_الروم(
                الغرفة=الروم,
                معرف_المالك=بيانات.get("owner_id"),
                بيانات_الغلاف=بيانات_الغلاف,
                عنوان_المقطع=عنوان_المقطع,
                اسم_الناشر=اسم_الناشر,
                أفاتارات_الأعضاء=أفاتارات,
            ),
        )

        العرض = لوحة_تحكم_الروم_المؤقت(self, معرف_الروم, السيرفر=السيرفر)
        الرسالة_القديمة = بيانات.get("panel_message")
        try:
            الرسالة_الجديدة = await _استبدال_رسالة_بملف(
                الروم,
                الرسالة_القديمة,
                صورة_اللوحة,
                "control_panel.png",
                العرض,
            )
            بيانات["panel_message"] = الرسالة_الجديدة
        except Exception as خطأ:
            print(f"[TEMP PANEL ERROR] {خطأ}", flush=True)

    def جدولة_تحديث_الهب(self):
        self._dirty_event.set()
        if self._updater_task is None or self._updater_task.done():
            self._updater_task = asyncio.create_task(self._محدث_الهب_المجمع())

    async def _محدث_الهب_المجمع(self):
        try:
            while True:
                await self._dirty_event.wait()
                self._dirty_event.clear()
                await asyncio.sleep(0.35)
                await self.تحديث_رسالة_الهب()
        except asyncio.CancelledError:
            return

    async def تحديث_رسالة_الهب(self):
        async with self._lock:
            القناة = self.panel_channel
            if القناة is None and self.panel_message is not None:
                القناة = self.panel_message.channel
            if القناة is None:
                return
            المشغولة = sum(1 for بيانات in self.slots.values() if بيانات["busy"])
            الغرف_النشطة = len(self.temp_rooms)
            الإيمبد = discord.Embed(
                title="sudanship | نظام الكريت روم والصوت",
                description=(
                    f"• كريت روم 1: <#{معرف_كريت_روم_1}>\n"
                    f"• كريت روم 2: <#{معرف_كريت_روم_2}>\n"
                    f"• البوتات المشغولة: **{المشغولة}/{self.عدد_البوتات}**\n"
                    f"• الرومات المؤقتة النشطة: **{الغرف_النشطة}**"
                ),
                color=0x5C3A28,
            )
            try:
                if self.panel_message is not None:
                    await self.panel_message.edit(embed=الإيمبد)
                else:
                    self.panel_message = await القناة.send(embed=الإيمبد)
                _حفظ_حالة_الهب(القناة.id, self.panel_message.id)
            except Exception:
                pass

    async def إرسال_لوق_الميوزك(
        self,
        السيرفر: discord.Guild,
        العنصر: dict,
        الخانة: int | None,
        اسم_الروم_الصوتي: str,
        الطالب: discord.Member | discord.User | None = None,
    ):
        معرف_القناة = _قراءة_قناة_لوق_الميوزك(السيرفر.id)
        if not معرف_القناة:
            return
        القناة = السيرفر.get_channel(معرف_القناة)
        if not isinstance(القناة, discord.TextChannel) and self.parent_bot:
            القناة = self.parent_bot.get_channel(معرف_القناة)
        if not isinstance(القناة, discord.TextChannel):
            return
        الإيمبد = discord.Embed(title="سجل تشغيل الصوت", color=0x5C3A28)
        الإيمبد.add_field(name="المقطع", value=العنصر.get("title") or "غير معروف", inline=False)
        الإيمبد.add_field(name="بواسطة", value=الطالب.mention if الطالب else "تشغيل تلقائي", inline=True)
        الإيمبد.add_field(name="البوت", value=f"خانة #{الخانة or '-'}", inline=True)
        الإيمبد.add_field(name="الروم الصوتي", value=اسم_الروم_الصوتي or "-", inline=True)
        if العنصر.get("thumbnail"):
            الإيمبد.set_thumbnail(url=العنصر["thumbnail"])
        try:
            await القناة.send(embed=الإيمبد)
        except Exception:
            pass


# =====================================================================
# نوافذ وقوائم وأزرار التحكم داخل الروم المؤقت
# =====================================================================
class نافذة_تغيير_اسم_الروم(discord.ui.Modal):
    def __init__(self, هب: مدير_هب_الميوزك, معرف_الروم: int):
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
        await التفاعل.response.send_message(f"تم تغيير اسم الروم إلى: **{الاسم}**", ephemeral=True)


class نافذة_تحديد_الحد(discord.ui.Modal):
    def __init__(self, هب: مدير_هب_الميوزك, معرف_الروم: int):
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
            await التفاعل.response.send_message("أدخل رقماً صحيحاً بين 0 و 99.", ephemeral=True)
            return
        # تحديث حد الأعضاء فقط دون إخفاء الروم
        await الروم.edit(user_limit=العدد, reason="تحديد حد الأعضاء")
        await التفاعل.response.send_message(f"تم ضبط حد الأعضاء على: **{العدد}**", ephemeral=True)


class نافذة_تشغيل_مقطع(discord.ui.Modal):
    def __init__(self, هب: مدير_هب_الميوزك, معرف_الروم: int):
        super().__init__(title="تشغيل مقطع أو رابط صوتي")
        self.هب = هب
        self.معرف_الروم = معرف_الروم
        self.الاستعلام = discord.ui.InputText(label="اسم المقطع أو الرابط", max_length=200)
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
            await إرسال_متابعة_آمن(التفاعل, embed=بناء_إيمبد_القائمة(النتائج[:8]), ephemeral=True)
            await self.هب.تحديث_لوحة_الروم_المؤقت(self.معرف_الروم, إجبار_الإرسال=True)
        except Exception as خطأ:
            await إرسال_متابعة_آمن(التفاعل, content=f"فشل التشغيل: `{خطأ}`", ephemeral=True)


class قائمة_أعضاء_محددة(discord.ui.Select):
    def __init__(self, هب: مدير_هب_الميوزك, معرف_الروم: int, الإجراء: str, الأعضاء: list[discord.Member]):
        self.هب = هب
        self.معرف_الروم = معرف_الروم
        self.الإجراء = الإجراء
        self.خريطة_الأعضاء = {str(م.id): م for م in الأعضاء[:25]}
        الخيارات = [
            discord.SelectOption(label=م.display_name[:100], value=str(م.id))
            for م in الأعضاء[:25]
        ]
        super().__init__(placeholder="اختر العضو المستهدف", options=الخيارات)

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
                view_channel=True,
                connect=True,
                mute_members=True,
                deafen_members=True,
                move_members=True,
                manage_messages=True,
            )
            بيانات["trusted_ids"].add(العضو.id)
            الرسالة = f"تم منح الثقة لـ {العضو.mention}."
        else:
            await الروم.set_permissions(العضو, overwrite=None)
            بيانات["trusted_ids"].discard(العضو.id)
            الرسالة = f"تمت إزالة الثقة عن {العضو.mention}."

        await التفاعل.response.send_message(الرسالة, ephemeral=True)


class قائمة_تحكم_الروم(discord.ui.Select):
    def __init__(self, هب: مدير_هب_الميوزك, معرف_الروم: int, السيرفر: discord.Guild | None = None):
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
            await التفاعل.response.send_message("هذا التحكم مخصص لصاحب الروم فقط.", ephemeral=True)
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
            # قفل الروم فقط دون إخفائه مع الإبقاء على الكاميرا واللايف
            await الروم.set_permissions(
                التفاعل.guild.default_role,
                connect=not بيانات["locked"],
                stream=True,
                view_channel=not بيانات["hidden"],
            )
            await التفاعل.response.send_message(
                f"تم {'قفل' if بيانات['locked'] else 'فتح'} الروم (يبقى ظاهراً).", ephemeral=True
            )
            return
        if الاختيار == "hide_toggle":
            بيانات["hidden"] = not بيانات["hidden"]
            # إخفاء/إظهار الروم فقط مع الإبقاء على صلاحيات مشاركة الشاشة والصوت
            await الروم.set_permissions(
                التفاعل.guild.default_role,
                view_channel=not بيانات["hidden"],
                stream=True,
                use_voice_activation=True,
            )
            await التفاعل.response.send_message(
                f"تم {'إخفاء' if بيانات['hidden'] else 'إظهار'} الروم.", ephemeral=True
            )
            return
        if الاختيار == "chat_toggle":
            بيانات["chat_locked"] = not بيانات["chat_locked"]
            await الروم.set_permissions(التفاعل.guild.default_role, send_messages=not بيانات["chat_locked"])
            await التفاعل.response.send_message(
                f"تم {'قفل' if بيانات['chat_locked'] else 'فتح'} شات الروم.", ephemeral=True
            )
            return
        if الاختيار == "reset_avatar":
            await self.هب.استعادة_هوية_البوت_الأصلية(بيانات["slot"])
            await التفاعل.response.send_message("تمت استعادة الصورة الأصلية للبوت.", ephemeral=True)
            return
        if الاختيار == "delete_room":
            await التفاعل.response.send_message("جاري حذف الروم المؤقت...", ephemeral=True)
            await self.هب.حذف_روم_مؤقت(self.معرف_الروم)
            return

        المرشحون = [م for م in الروم.members if not م.bot] if الاختيار in ("mute", "deafen", "kick") else [م for م in التفاعل.guild.members if not م.bot]
        if not المرشحون:
            await التفاعل.response.send_message("لا يوجد أعضاء متاحون لهذا الإجراء.", ephemeral=True)
            return
        العرض = discord.ui.View(timeout=120)
        العرض.add_item(قائمة_أعضاء_محددة(self.هب, self.معرف_الروم, الاختيار, المرشحون))
        await التفاعل.response.send_message("اختر العضو:", view=العرض, ephemeral=True)


class لوحة_تحكم_الروم_المؤقت(discord.ui.View):
    def __init__(self, هب: مدير_هب_الميوزك, معرف_الروم: int, السيرفر: discord.Guild | None = None):
        super().__init__(timeout=None)
        self.هب = هب
        self.معرف_الروم = معرف_الروم

        زر_تشغيل = discord.ui.Button(label="تشغيل", style=discord.ButtonStyle.secondary, row=0)
        زر_تشغيل.callback = self._تشغيل
        زر_تخطي = discord.ui.Button(label="تخطي", style=discord.ButtonStyle.secondary, row=0)
        زر_تخطي.callback = self._تخطي
        زر_إيقاف = discord.ui.Button(label="إيقاف", style=discord.ButtonStyle.danger, row=0)
        زر_إيقاف.callback = self._إيقاف

        self.add_item(زر_تشغيل)
        self.add_item(زر_تخطي)
        self.add_item(زر_إيقاف)
        self.add_item(قائمة_تحكم_الروم(هب, معرف_الروم, السيرفر=السيرفر))

    async def _تشغيل(self, التفاعل: discord.Interaction):
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not بيانات or التفاعل.user.id != بيانات["owner_id"]:
            await التفاعل.response.send_message("هذا الزر مخصص لصاحب الروم فقط.", ephemeral=True)
            return
        await التفاعل.response.send_modal(نافذة_تشغيل_مقطع(self.هب, self.معرف_الروم))

    async def _تخطي(self, التفاعل: discord.Interaction):
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not بيانات or التفاعل.user.id != بيانات["owner_id"]:
            await التفاعل.response.send_message("هذا الزر مخصص لصاحب الروم فقط.", ephemeral=True)
            return
        صوت = التفاعل.guild.voice_client if التفاعل.guild else None
        if صوت and (صوت.is_playing() or صوت.is_paused()):
            صوت.stop()
            await التفاعل.response.send_message("تم تخطي المقطع.", ephemeral=True)
        else:
            await التفاعل.response.send_message("لا يوجد مقطع قيد التشغيل.", ephemeral=True)

    async def _إيقاف(self, التفاعل: discord.Interaction):
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not بيانات or التفاعل.user.id != بيانات["owner_id"]:
            await التفاعل.response.send_message("هذا الزر مخصص لصاحب الروم فقط.", ephemeral=True)
            return
        مرجع_البوت = self.هب.slots.get(بيانات["slot"], {}).get("bot_ref")
        if isinstance(مرجع_البوت, بوت_الميوزك) and التفاعل.guild:
            حالة = مرجع_البوت._state(التفاعل.guild.id)
            حالة["stopped_manually"] = True
            حالة["play_generation"] += 1
            صوت = التفاعل.guild.voice_client
            if صوت and (صوت.is_playing() or صوت.is_paused()):
                صوت.stop()
        await التفاعل.response.send_message("تم إيقاف التشغيل الصوتي.", ephemeral=True)


# =====================================================================
# بوت الميوزك والعمال (Pool)
# =====================================================================
class بوت_الميوزك(commands.Bot):
    def __init__(self, *args, هب: مدير_هب_الميوزك | None = None, الخانة: int | None = None, **kwargs):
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
        السيرفر = العضو.guild
        هب = self.hub or الهبات_حسب_السيرفر.get(السيرفر.id) or الهب_العام
        if not هب:
            return

        # 1) مراقبة الكريت روم 1 و 2 لإنشاء الرومات المؤقتة فوراً
        if not العضو.bot and بعد.channel and بعد.channel.id in (معرف_كريت_روم_1, معرف_كريت_روم_2):
            رقم_الكريت = 1 if بعد.channel.id == معرف_كريت_روم_1 else 2
            asyncio.create_task(هب.إنشاء_روم_مؤقت_للعضو(العضو, self, رقم_الكريت=رقم_الكريت))
            return

        # 2) مراقبة خروج/دخول الأعضاء في الرومات المؤقتة لنقل الملكية أو الحذف وتحديث اللوحة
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
                asyncio.create_task(هب.حذف_روم_مؤقت(معرف_الروم))
            else:
                if بيانات["owner_id"] not in {م.id for م in البشر}:
                    asyncio.create_task(هب.نقل_ملكية_الروم_المؤقت(معرف_الروم))
                elif بيانات.get("panel_enabled", True):
                    asyncio.create_task(هب.تحديث_لوحة_الروم_المؤقت(معرف_الروم, إجبار_الإرسال=False))

    async def on_message(self, الرسالة: discord.Message):
        if الرسالة.author.bot or not الرسالة.guild:
            return
        هب = self.hub or الهبات_حسب_السيرفر.get( الرسالة.guild.id) or الهب_العام
        if not هب:
            return

        المحتوى = الرسالة.content.strip()
        if المحتوى in ("-تشغيل", "-ايقاف"):
            # يعمل فقط داخل روم صوتي مؤقت لصاحب الروم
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

                المصدر = discord.PCMVolumeTransformer(
                    discord.FFmpegPCMAudio(
                        البث,
                        before_options="-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 2",
                        options=f"-vn -b:a {معدل_بت_الصوت} -threads 1 -loglevel error",
                    ),
                    volume=حالة["volume"],
                )

                def بعد_الانتهاء(الخطأ):
                    if الخطأ:
                        print(f"[خطأ صوت] {الخطأ}", flush=True)
                    ح = self._state(معرف_السيرفر)
                    if h.get("switching_track") or h.get("stopped_manually") or h.get("play_generation") != الجيل:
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
# تشغيل الهب والعمال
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

    @بوت_المنسق.command(name="لوق")
    @commands.has_permissions(administrator=True)
    async def أمر_اللوق(ctx: commands.Context, *, الوسيط: str = ""):
        if not ctx.guild or not isinstance(ctx.channel, discord.TextChannel):
            return
        if الوسيط.strip() == "ميوزك":
            _حفظ_قناة_لوق_الميوزك(ctx.guild.id, ctx.channel.id)
            await ctx.reply(f"تم تحديد قناة سجل الصوت: {ctx.channel.mention}")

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
