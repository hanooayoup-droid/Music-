import asyncio
import concurrent.futures
import ctypes.util
import io
import json
import os
import random
import re
import time
import unicodedata
import urllib.parse
import urllib.request

import discord
from discord.ext import commands

try:
    from PIL import Image, ImageDraw, ImageFont
    متوفر_PIL = True
except Exception:
    Image = ImageDraw = ImageFont = None
    متوفر_PIL = False

# =====================================================================
# الإعدادات
# =====================================================================
معرف_كريت_روم_1 = int(os.getenv("CREATOR_CHANNEL_ID_1", "1587769240159785041"))
معرف_كريت_روم_2 = int(os.getenv("CREATOR_CHANNEL_ID_2", "1587769490379251722"))
مسار_لوحة_الكنترول = (os.getenv("CONTROL_PANEL_PATH") or "control_sudanship_panel.jpg").strip()

الكلمات_المحظورة = ("drm", "preview", "snippet", "teaser", "trailer", "reaction", "mixtape", "dj set", "full album")
مسارات_روابط_محظورة = ("/sets/", "/albums/", "/playlists/")
كلمات_القرآن = ("quran", "surah", "recitation", "قرآن", "قران", "سورة", "سوره", "تلاوة", "تلاوه", "مصحف")
كلمات_البودكاست = ("podcast", "episode", "interview", "بودكاست", "حلقة", "لقاء")
امتدادات_صوت_مباشرة = (".mp3", ".ogg", ".wav", ".m3u8", ".aac", ".flac", ".opus")

محركات_البحث_المسموحة = tuple(
    x.strip().lower() for x in (os.getenv("MUSIC_SEARCH_ENGINES") or "yt,sc,bc").split(",") if x.strip()
) or ("yt", "sc", "bc")

تزامن_البحث = int(os.getenv("SEARCH_CONCURRENCY", "8"))
قفل_البحث_المتزامن = asyncio.Semaphore(max(1, تزامن_البحث))
منفذ_البحث = concurrent.futures.ThreadPoolExecutor(max_workers=max(6, min(16, تزامن_البحث * 2)))

كاش_البحث: dict = {}
SEARCH_CACHE = كاش_البحث
SEARCH_CACHE_TTL = 300.0
ALLOWED_SEARCH_ENGINES = محركات_البحث_المسموحة

# ====== الكاشات الجديدة (سرعة) ======
كاش_الأفاتار: dict[str, tuple[float, bytes]] = {}   # url -> (time, bytes)
كاش_الأعضاء: dict[int, tuple[float, list]] = {}      # gid -> (time, members)
كاش_البطاقة: dict[int, tuple[float, bytes]] = {}     # room_id -> (time, png)
AVATAR_TTL = 3600.0
MEMBERS_TTL = 300.0
CARD_TTL = 4.0

مسار_حالة_الهب = os.getenv("HUB_STATE_FILE", "/tmp/sudanship_hub_state.json").strip()
مسار_لوق_الميوزك = os.getenv("MUSIC_LOG_FILE", "/tmp/sudanship_music_log.json").strip()
عدد_بوتات_الهب = int(os.getenv("HUB_BOT_COUNT", "10"))
معدل_بت_الصوت = (os.getenv("FFMPEG_AUDIO_BITRATE") or "192k").strip()
الهب_العام = None
الهبات_حسب_السيرفر: dict[int, "مدير_هب_الميوزك"] = {}

# =====================================================================
# دوال مساعدة
# =====================================================================
def تحليل_إيموجي_جزئي(النص):
    if not النص:
        return None
    مطابقة = re.match(r"^<(a?):([A-Za-z0-9_]+):(\d+)>$", النص.strip())
    if مطابقة:
        return discord.PartialEmoji(animated=bool(مطابقة.group(1)), name=مطابقة.group(2), id=int(مطابقة.group(3)))
    return None

أسماء_الإيموجيات = {
    "bot": os.getenv("EMOJI_NAME_BOT", "BOT"), "exit": "exit", "seek_fwd": "10_", "seek_rew": "11_",
    "loop": "loop", "autoplay": "smartautoplay", "vol_up": "10raf", "vol_down": "10_low", "queue": "12_",
    "prev": "4_", "next": "5_", "stop": "2_", "pause": "3_", "play": "1_", "rename": "rename",
    "limit": "limit", "lock": "lock", "unlock": "unlock", "hide": "hide", "show": "show",
    "lock_chat": "lock_chat", "unlock_chat": "unlock_chat", "trust": "trust", "untrust": "untrust",
    "ban": "ban", "unban": "unban", "invite": "invite", "mute_all": "mute_all", "unmute_all": "unmute_all",
    "clear_chat": "clear_chat",
}

def جلب_إيموجي_السيرفر(السيرفر, المفتاح, مفتاح_البيئة=None):
    if مفتاح_البيئة:
        مجزأ = تحليل_إيموجي_جزئي(os.getenv(مفتاح_البيئة))
        if مجزأ:
            return مجزأ
    الاسم = أسماء_الإيموجيات.get(المفتاح)
    if السيرفر and الاسم:
        for إ in السيرفر.emojis:
            if إ.name == الاسم:
                return إ
    return None

async def تأجيل_آمن(التفاعل, مخفي=True):
    if التفاعل.response.is_done():
        return True
    try:
        await التفاعل.response.defer(ephemeral=مخفي)
        return True
    except discord.NotFound as خ:
        if getattr(خ, "code", None) == 10062:
            return False
        raise
    except discord.HTTPException as خ:
        if getattr(خ, "code", None) in (10062, 40060):
            return False
        raise

async def إرسال_متابعة_آمن(التفاعل, **الوسائط):
    """رسائل تختفي تلقائياً — خفيفة ولا تزعج الشات"""
    الوسائط.setdefault("ephemeral", True)
    الوسائط.setdefault("delete_after", 5)
    try:
        return await التفاعل.followup.send(**الوسائط)
    except discord.HTTPException as خ:
        if getattr(خ, "code", None) in (10062, 40060):
            return None
        raise

def تحميل_توكنات_البوتات_من_البيئة(أقصى=عدد_بوتات_الهب):
    ت = []
    أول = (os.getenv("CHILD_TOKEN") or os.getenv("CHILD_TOKEN_1") or "").strip()
    if أول:
        ت.append((1, أول))
    for خ in range(2, أقصى + 1):
        v = (os.getenv(f"CHILD_TOKEN_{خ}") or "").strip()
        if v:
            ت.append((خ, v))
    return ت

def تحميل_أوبوس():
    if discord.opus.is_loaded():
        return True
    for ن in (ctypes.util.find_library("opus"), "libopus.so.0", "libopus.so"):
        if not ن:
            continue
        try:
            discord.opus.load_opus(ن)
            if discord.opus.is_loaded():
                return True
        except Exception:
            continue
    return False

def _هل_رابط(ن):
    v = (ن or "").strip().lower()
    return v.startswith("http://") or v.startswith("https://")

def _هل_رابط_صوتي_مباشر(ن):
    v = (ن or "").strip()
    if not _هل_رابط(v):
        return False
    return any(urllib.parse.urlparse(v).path.lower().endswith(ا) for ا in امتدادات_صوت_مباشرة)

def _هل_بحث_قرآن(ن):
    ص = (ن or "").lower()
    return any(ك in ص for ك in كلمات_القرآن)

def _هل_بحث_بودكاست(ن):
    ص = (ن or "").lower()
    return any(ك in ص for ك in كلمات_البودكاست)

# مرادفات للتوافق مع runner.py / extra.py
_is_url = _هل_رابط
_is_direct_audio_url = _هل_رابط_صوتي_مباشر
_is_quran_query = _هل_بحث_قرآن
_is_podcast_query = _هل_بحث_بودكاست

def _تنظيف_استعلام_بديل(عنوان, ناشر=""):
    ن = f"{عنوان} {ناشر}".strip()
    ن = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", ن)
    ن = re.sub(r"\b(official|video|audio|lyrics|hd|4k|remix|prod\.?|ft\.?|feat\.?)\b", " ", ن, flags=re.I)
    return " ".join(ن.split())[:80]

def _استخراج_استعلام_سبوتيفاي(ن):
    v = (ن or "").strip()
    if "open.spotify.com" not in v and not v.startswith("spotify:"):
        return None
    رابط = v
    if v.startswith("spotify:"):
        أ = v.split(":")
        if len(أ) >= 3:
            رابط = f"https://open.spotify.com/{أ[1]}/{أ[2]}"
    try:
        req = urllib.request.Request(
            "https://open.spotify.com/oembed?url=" + urllib.parse.quote(رابط, safe=""),
            headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=4) as r:
            return json.loads(r.read().decode("utf-8", "ignore")).get("title", "")
    except Exception:
        return None

def _تطبيع_النص(ن, البديل=""):
    c = "".join(ch for ch in str(ن or "") if unicodedata.category(ch) not in ("Cc", "Cf"))
    return " ".join(c.split()) or البديل

def _sanitize_for_canvas(ن):
    return _تطبيع_النص(unicodedata.normalize("NFKC", ن or ""), "")

def _normalize_fancy_text(ن, fallback=""):
    return _تطبيع_النص(ن, fallback)

def _تحميل_بايتات(url):
    """تنزيل مع كاش — أهم نقطة للسرعة"""
    if not url:
        return None
    hit = كاش_الأفاتار.get(url)
    if hit and time.monotonic() - hit[0] < AVATAR_TTL:
        return hit[1]
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as r:
            d = r.read()
        if len(كاش_الأفاتار) > 400:
            كاش_الأفاتار.clear()
        كاش_الأفاتار[url] = (time.monotonic(), d)
        return d
    except Exception:
        return None

def _font_candidates():
    here = os.path.dirname(os.path.abspath(__file__))
    import glob
    paths = sorted(glob.glob(os.path.join(here, "*.ttf")))
    paths += [
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    return [p for p in paths if os.path.exists(p)]

def _حفظ_قناة_لوق_الميوزك(gid, cid):
    try:
        with open(مسار_لوق_الميوزك) as f:
            d = json.load(f)
    except Exception:
        d = {}
    d[str(gid)] = cid
    try:
        with open(مسار_لوق_الميوزك, "w") as f:
            json.dump(d, f)
    except Exception:
        pass

def _قناة_لوق_الميوزك(gid):
    try:
        with open(مسار_لوق_الميوزك) as f:
            return json.load(f).get(str(gid))
    except Exception:
        return None

# =====================================================================
# حالة اللاعب
# =====================================================================
def حالة_لاعب_جديدة():
    return {
        "queue": [], "history": [], "current": None, "current_thumb_bytes": None,
        "volume": 1.0, "loop": False, "autoplay": True, "paused": False,
        "stopped_manually": False, "switching_track": False, "play_generation": 0,
        "play_lock": None, "panel_lock": None, "started_at": 0.0, "back": False,
        "panel_message": None, "panel_voice_channel_id": None, "ticker_task": None,
        "summon_grace_until": 0.0,
    }

# =====================================================================
# البحث
# =====================================================================
def _is_valid_media_item(item, allow_quran=False, allow_podcast=False):
    t = (item.get("title") or "").lower()
    if not t:
        return False
    if any(ك in t for ك in الكلمات_المحظورة):
        return False
    d = item.get("duration")
    if d and not allow_quran and not allow_podcast and (d < 120 or d > 3600):
        return False
    u = item.get("webpage_url") or item.get("url") or ""
    return not any(م in u for م in مسارات_روابط_محظورة)

def _تشغيل_محرك_بحث(engine, query, limit, allow_quran=False, allow_podcast=False):
    import yt_dlp
    prefix = {"yt": "ytsearch", "sc": "scsearch", "bc": "bcsearch"}.get(engine)
    if not prefix:
        return []
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": True,
                               "skip_download": True, "socket_timeout": 6}) as ydl:
            data = ydl.extract_info(f"{prefix}{limit}:{query}", download=False)
    except Exception as e:
        print("[SEARCH FAIL]", engine, str(e)[:120], flush=True)
        return []
    out, seen = [], set()
    for it in (data or {}).get("entries") or []:
        if not it:
            continue
        pod = allow_podcast or _هل_بحث_بودكاست(it.get("title") or "")
        if not _is_valid_media_item(it, allow_quran=allow_quran, allow_podcast=pod):
            continue
        url = it.get("webpage_url") or it.get("url")
        if not url or url in seen:
            continue
        seen.add(url)
        th = it.get("thumbnails") or []
        out.append({
            "title": (it.get("title") or "Untitled").strip(), "url": url,
            "thumbnail": it.get("thumbnail") or (th[-1].get("url") if th else None),
            "duration": it.get("duration"),
            "uploader": (it.get("uploader") or it.get("channel") or "غير معروف").strip(),
            "source": engine,
        })
    return out

def media_search(query, preferred_engine=None):
    raw = " ".join((query or "").strip().split())
    if not raw:
        return []
    if "open.spotify.com" in raw or raw.startswith("spotify:"):
        nm = _استخراج_استعلام_سبوتيفاي(raw)
        if nm:
            raw = nm
    if _هل_رابط(raw) or _هل_رابط_صوتي_مباشر(raw):
        return [{"title": raw, "url": raw, "thumbnail": None, "duration": None,
                 "uploader": "مباشر", "source": "direct"}]
    aq, ap = _هل_بحث_قرآن(raw), _هل_بحث_بودكاست(raw)
    order = list(ALLOWED_SEARCH_ENGINES)
    if preferred_engine and preferred_engine in order:
        order = [preferred_engine] + [e for e in order if e != preferred_engine]
    key = f"{','.join(order)}|{raw.lower()}|q={aq}|p={ap}"
    hit = SEARCH_CACHE.get(key)
    if hit and time.monotonic() - hit[0] < SEARCH_CACHE_TTL:
        return [dict(x) for x in hit[1]]
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(order)) as pool:
        futs = [pool.submit(_تشغيل_محرك_بحث, e, raw, 12, aq, ap) for e in order]
        items, seen = [], set()
        for f in futs:
            try:
                batch = f.result(timeout=10)
            except Exception:
                batch = []
            for it in batch:
                if it["url"] not in seen:
                    seen.add(it["url"])
                    items.append(it)
    final = items[:25]
    if len(SEARCH_CACHE) > 300:
        SEARCH_CACHE.clear()
    SEARCH_CACHE[key] = (time.monotonic(), final)
    return final

البحث_عن_مقطع = media_search

def resolve_stream(url):
    if _هل_رابط_صوتي_مباشر(url):
        return url
    import yt_dlp
    try:
        with yt_dlp.YoutubeDL({
            "format": "bestaudio[acodec=opus]/bestaudio[acodec=m4a]/bestaudio/best",
            "format_sort": ["br:-1", "acodec:opus", "acodec:aac"],
            "noplaylist": True, "quiet": True, "no_warnings": True,
            "skip_download": True, "socket_timeout": 8,
        }) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        raise RuntimeError(str(e)[-200:])
    s = (info or {}).get("url")
    if not s:
        f = (info or {}).get("requested_formats") or []
        s = f[0].get("url") if f else None
    if not s:
        raise RuntimeError("لا يوجد مسار صوتي واضح")
    return s

استخراج_رابط_البث = resolve_stream

# =====================================================================
# بناء البطاقة (مع إصلاح voice_client + كاش)
# =====================================================================
def بناء_لوحة_تحكم_الروم(الغرفة: discord.VoiceChannel) -> bytes | None:
    if not متوفر_PIL:
        return None
    now = time.monotonic()
    hit = كاش_البطاقة.get(الغرفة.id)
    if hit and now - hit[0] < CARD_TTL:
        return hit[1]
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        bg = os.path.join(here, "control_sudanship_panel.jpg")
        if not os.path.exists(bg):
            bg = مسار_لوحة_الكنترول
        if not os.path.exists(bg):
            return None
        img = Image.open(bg).convert("RGBA")
        W, H = img.size
        d = ImageDraw.Draw(img)

        # ====== قراءة الحالة من الهب (وليس voice_clients) ======
        state = None
        hub = الهبات_حسب_السيرفر.get(الغرفة.guild.id) or الهب_العام
        if hub:
            data = hub.temp_rooms.get(الغرفة.id)
            if data:
                bot_ref = hub.slots.get(data["slot"], {}).get("bot_ref")
                if bot_ref:
                    state = bot_ref._state(الغرفة.guild.id)

        # ====== أفاتار البوت داخل المستطيل العلوي ======
        bot_member = next((m for m in الغرفة.members if m.bot), None)
        if bot_member:
            try:
                av_url = bot_member.display_avatar.with_format("png").with_size(128).url
                av_data = _تحميل_بايتات(av_url)
                if av_data:
                    av = Image.open(io.BytesIO(av_data)).convert("RGBA").resize((120, 120))
                    mask = Image.new("L", (120, 120), 0)
                    ImageDraw.Draw(mask).ellipse((0, 0, 119, 119), fill=255)
                    img.paste(av, (W // 2 - 60, int(H * 0.17)), mask)
            except Exception:
                pass

        # ====== أفاتارات كل الأعضاء داخل المستطيل السفلي ======
        humans = [m for m in الغرفة.members if not m.bot][:10]
        if humans:
            size = max(36, min(64, int(W * 0.045)))
            gap = int(size * 0.22)
            total = len(humans) * size + (len(humans) - 1) * gap
            sx = max(20, (W - total) // 2)
            sy = int(H * 0.585)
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
                    d.ellipse((x, sy, x + size, sy + size), fill=(120, 80, 60, 255))

        # ====== اسم الأغنية الحالية ======
        if state and state.get("current"):
            try:
                fonts = _font_candidates()
                font = ImageFont.truetype(fonts[0], 22) if fonts else None
                if font:
                    d.text((24, H - 70), f"sudanship | Music: {state['current'].get('title','')[:55]}",
                           fill=(255, 250, 244, 255), font=font)
                    d.text((24, H - 42), f"الفنان: {state['current'].get('uploader','')[:35]}",
                           fill=(200, 180, 160, 255), font=font)
            except Exception:
                pass

        buf = io.BytesIO()
        img.save(buf, format="PNG", compress_level=2)
        out = buf.getvalue()
        if len(كاش_البطاقة) > 60:
            كاش_البطاقة.clear()
        كاش_البطاقة[الغرفة.id] = (now, out)
        return out
    except Exception as e:
        print("[CARD BUILD ERROR]", e, flush=True)
        return None

build_player_card_bytes = lambda state: None  # مرادف قديم (extra.py)

# =====================================================================
# نوافذ التحكم
# =====================================================================
class نافذة_تغيير_اسم_الروم(discord.ui.Modal):
    def __init__(self, هب, rid):
        super().__init__(title="تغيير اسم الروم")
        self.هب, self.معرف_الروم = هب, rid
        self.الاسم_الجديد = discord.ui.InputText(label="الاسم الجديد", max_length=90)
        self.add_item(self.الاسم_الجديد)

    async def callback(self, التفاعل):
        if not التفاعل.guild:
            return
        الروم = التفاعل.guild.get_channel(self.معرف_الروم)
        if not isinstance(الروم, discord.VoiceChannel):
            return
        الاسم = _تطبيع_النص(self.الاسم_الجديد.value, "روم مؤقت")[:90]
        await الروم.edit(name=الاسم)
        await التفاعل.response.send_message(f"تم: **{الاسم}**", ephemeral=True, delete_after=5)

class نافذة_تحديد_الحد(discord.ui.Modal):
    def __init__(self, هب, rid):
        super().__init__(title="الحد الأقصى للأعضاء")
        self.هب, self.معرف_الروم = هب, rid
        self.الحد = discord.ui.InputText(label="العدد (0 = بلا حد، حتى 99)", max_length=2)
        self.add_item(self.الحد)

    async def callback(self, التفاعل):
        if not التفاعل.guild:
            return
        الروم = التفاعل.guild.get_channel(self.معرف_الروم)
        if not isinstance(الروم, discord.VoiceChannel):
            return
        try:
            ع = int(self.الحد.value.strip())
            if ع < 0 or ع > 99:
                raise ValueError
        except ValueError:
            await التفاعل.response.send_message("رقم بين 0 و 99.", ephemeral=True, delete_after=5)
            return
        await الروم.edit(user_limit=ع)
        await التفاعل.response.send_message(f"تم: **{ع}**", ephemeral=True, delete_after=5)

class نافذة_تشغيل_مقطع(discord.ui.Modal):
    def __init__(self, هب, rid):
        super().__init__(title="sudanship | Music")
        self.هب, self.معرف_الروم = هب, rid
        self.الاستعلام = discord.ui.InputText(
            label="اسم الأغنية أو الرابط (Spotify/YouTube/SoundCloud)", max_length=200)
        self.add_item(self.الاستعلام)

    async def callback(self, التفاعل):
        if not await تأجيل_آمن(التفاعل):
            return
        if not التفاعل.guild:
            return
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        الروم = التفاعل.guild.get_channel(self.معرف_الروم)
        if not بيانات or not isinstance(الروم, discord.VoiceChannel):
            await إرسال_متابعة_آمن(التفاعل, content="ما لقيت الروم.", ephemeral=True)
            return
        bot = self.هب.slots.get(بيانات["slot"], {}).get("bot_ref")
        if not isinstance(bot, بوت_الميوزك):
            await إرسال_متابعة_آمن(التفاعل, content="البوت غير جاهز.", ephemeral=True)
            return
        try:
            await bot.استبدال_قائمة_البحث(التفاعل.guild.id, self.الاستعلام.value, الروم, التفاعل.user)
            await إرسال_متابعة_آمن(التفاعل, content="🎵 شغّال.", ephemeral=True)
            await self.هب.تحديث_لوحة_الروم_المؤقت(self.معرف_الروم, إجبار_الإرسال=True)
        except Exception as خ:
            await إرسال_متابعة_آمن(التفاعل, content=f"فشل: `{خ}`", ephemeral=True)

async def _أعضاء_السيرفر(guild):
    """كاش الأعضاء — لا ننادي fetch كل مرة"""
    now = time.monotonic()
    hit = كاش_الأعضاء.get(guild.id)
    if hit and now - hit[0] < MEMBERS_TTL:
        return hit[1]
    try:
        ms = await guild.fetch_members(limit=None).flatten()
    except Exception:
        ms = list(guild.members)
    ms = [x for x in ms if not x.bot]
    if len(كاش_الأعضاء) > 20:
        كاش_الأعضاء.clear()
    كاش_الأعضاء[guild.id] = (now, ms)
    return ms

class قائمة_أعضاء_محددة(discord.ui.Select):
    def __init__(self, هب, rid, إجراء, أعضاء):
        self.هب, self.معرف_الروم, self.الإجراء = هب, rid, إجراء
        self.خريطة = {str(م.id): م for م in أعضاء[:25]}
        super().__init__(placeholder="اختر العضو",
                         options=[discord.SelectOption(label=م.display_name[:80], value=str(م.id))
                                  for م in أعضاء[:25]])

    async def callback(self, التفاعل):
        if not التفاعل.guild:
            return
        الروم = التفاعل.guild.get_channel(self.معرف_الروم)
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not isinstance(الروم, discord.VoiceChannel) or not بيانات:
            return
        العضو = self.خريطة.get(self.values[0])
        if not العضو:
            return
        try:
            if self.الإجراء == "mute":
                ح = not bool(العضو.voice and العضو.voice.mute)
                await العضو.edit(mute=ح)
                ر = f"{'ميوت' if ح else 'فك ميوت'} عن {العضو.mention}."
            elif self.الإجراء == "deafen":
                ح = not bool(العضو.voice and العضو.voice.deaf)
                await العضو.edit(deafen=ح)
                ر = f"{'ديفن' if ح else 'فك ديفن'} عن {العضو.mention}."
            elif self.الإجراء == "move":
                await العضو.move_to(الروم)
                ر = f"سحبت {العضو.mention}."
            elif self.الإجراء == "kick":
                await العضو.move_to(None)
                ر = f"فصلت {العضو.mention}."
            elif self.الإجراء == "ban":
                await الروم.set_permissions(العضو, view_channel=False, connect=False)
                بيانات["banned_ids"].add(العضو.id)
                if العضو.voice and العضو.voice.channel and العضو.voice.channel.id == الروم.id:
                    await العضو.move_to(None)
                ر = f"حظرت {العضو.mention}."
            elif self.الإجراء == "unban":
                await الروم.set_permissions(العضو, overwrite=None)
                بيانات["banned_ids"].discard(العضو.id)
                ر = f"رفعت الحظر عن {العضو.mention}."
            elif self.الإجراء == "trust":
                await الروم.set_permissions(العضو, view_channel=True, connect=True, mute_members=True,
                                            deafen_members=True, move_members=True, manage_messages=True)
                بيانات["trusted_ids"].add(العضو.id)
                ر = f"منحت الثقة لـ {العضو.mention}."
            else:
                await الروم.set_permissions(العضو, overwrite=None)
                بيانات["trusted_ids"].discard(العضو.id)
                ر = f"سحبت الثقة من {العضو.mention}."
            await التفاعل.response.send_message(r, ephemeral=True, delete_after=5)
        except Exception as e:
            await التفاعل.response.send_message(f"خطأ: {e}", ephemeral=True, delete_after=5)

class قائمة_تحكم_الروم(discord.ui.Select):
    def __init__(self, هب, rid, السيرفر=None):
        self.هب, self.معرف_الروم = هب, rid
        super().__init__(custom_id="temp_room:control_select", placeholder="لوحة التحكم الكاملة",
                         row=1, options=[
            discord.SelectOption(label="تغيير اسم الروم", value="rename"),
            discord.SelectOption(label="عدد الأعضاء", value="limit"),
            discord.SelectOption(label="قفل / فتح الروم", value="lock_toggle"),
            discord.SelectOption(label="إخفاء / إظهار", value="hide_toggle"),
            discord.SelectOption(label="قفل / فتح الشات", value="chat_toggle"),
            discord.SelectOption(label="ميوت عضو", value="mute"),
            discord.SelectOption(label="ديفن عضو", value="deafen"),
            discord.SelectOption(label="سحب عضو", value="move"),
            discord.SelectOption(label="طرد عضو", value="kick"),
            discord.SelectOption(label="حظر عضو", value="ban"),
            discord.SelectOption(label="رفع حظر", value="unban"),
            discord.SelectOption(label="إضافة ثقة", value="trust"),
            discord.SelectOption(label="إزالة ثقة", value="untrust"),
            discord.SelectOption(label="إعادة صورة البوت", value="reset_avatar"),
            discord.SelectOption(label="حذف الروم", value="delete_room"),
        ])

    async def callback(self, التفاعل):
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not بيانات or not التفاعل.guild:
            return
        if التفاعل.user.id != بيانات["owner_id"]:
            await التفاعل.response.send_message("لصاحب الروم فقط.", ephemeral=True, delete_after=5)
            return
        الروم = التفاعل.guild.get_channel(self.معرف_الروم)
        if not isinstance(الروم, discord.VoiceChannel):
            return
        ا = self.values[0]
        if ا == "rename":
            await التفاعل.response.send_modal(نافذة_تغيير_اسم_الروم(self.هب, self.معرف_الروم))
            return
        if ا == "limit":
            await التفاعل.response.send_modal(نافذة_تحديد_الحد(self.هب, self.معرف_الروم))
            return
        if ا == "lock_toggle":
            بيانات["locked"] = not بيانات["locked"]
            await الروم.set_permissions(التفاعل.guild.default_role, connect=not بيانات["locked"],
                                        stream=True, view_channel=not بيانات["hidden"])
            await التفاعل.response.send_message(f"تم {'قفل' if بيانات['locked'] else 'فتح'} الروم.",
                                                ephemeral=True, delete_after=5)
            return
        if ا == "hide_toggle":
            بيانات["hidden"] = not بيانات["hidden"]
            await الروم.set_permissions(التفاعل.guild.default_role, view_channel=not بيانات["hidden"], stream=True)
            await التفاعل.response.send_message(f"تم {'إخفاء' if بيانات['hidden'] else 'إظهار'} الروم.",
                                                ephemeral=True, delete_after=5)
            return
        if ا == "chat_toggle":
            بيانات["chat_locked"] = not بيانات["chat_locked"]
            await الروم.set_permissions(التفاعل.guild.default_role, send_messages=not بيانات["chat_locked"])
            await التفاعل.response.send_message(f"تم {'قفل' if بيانات['chat_locked'] else 'فتح'} الشات.",
                                                ephemeral=True, delete_after=5)
            return
        if ا == "reset_avatar":
            await self.هب.استعادة_هوية_البوت_الأصلية(بيانات["slot"])
            await التفاعل.response.send_message("تمت الاستعادة.", ephemeral=True, delete_after=5)
            return
        if ا == "delete_room":
            await التفاعل.response.send_message("حذف...", ephemeral=True, delete_after=5)
            await self.هب.حذف_روم_مؤقت(self.معرف_الروم)
            return
        # أزرار الأعضاء
        if ا in ("mute", "deafen", "kick"):
            pool = [x for x in الروم.members if not x.bot]
        else:
            pool = await _أعضاء_السيرفر(التفاعل.guild)
        if not pool:
            await التفاعل.response.send_message("لا أعضاء.", ephemeral=True, delete_after=5)
            return
        await التفاعل.response.defer(ephemeral=True)
        v = discord.ui.View(timeout=120)
        v.add_item(قائمة_أعضاء_محددة(self.هب, self.معرف_الروم, ا, pool))
        await التفاعل.followup.send("اختر العضو:", view=v, ephemeral=True)

class لوحة_تحكم_الروم_المؤقت(discord.ui.View):
    def __init__(self, هب, rid, السيرفر=None):
        super().__init__(timeout=None)
        self.هب, self.معرف_الروم = هب, rid
        z = discord.ui.Button(label="تشغيل", style=discord.ButtonStyle.success, row=0)
        z.callback = self._تشغيل
        self.add_item(z)
        z2 = discord.ui.Button(label="تخطي", style=discord.ButtonStyle.secondary, row=0)
        z2.callback = self._تخطي
        self.add_item(z2)
        z3 = discord.ui.Button(label="إيقاف", style=discord.ButtonStyle.danger, row=0)
        z3.callback = self._إيقاف
        self.add_item(z3)
        self.add_item(قائمة_تحكم_الروم(هب, rid, السيرفر=السيرفر))

    async def _تشغيل(self, التفاعل):
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not بيانات or التفاعل.user.id != بيانات["owner_id"]:
            await التفاعل.response.send_message("لصاحب الروم فقط.", ephemeral=True, delete_after=5)
            return
        await التفاعل.response.send_modal(نافذة_تشغيل_مقطع(self.هب, self.معرف_الروم))

    async def _تخطي(self, التفاعل):
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not بيانات or التفاعل.user.id != بيانات["owner_id"]:
            await التفاعل.response.send_message("لصاحب الروم فقط.", ephemeral=True, delete_after=5)
            return
        صوت = التفاعل.guild.voice_client if التفاعل.guild else None
        if صوت and (صوت.is_playing() or صوت.is_paused()):
            صوت.stop()
            await التفاعل.response.send_message("تم التخطي.", ephemeral=True, delete_after=5)
        else:
            await التفاعل.response.send_message("ما في أغنية.", ephemeral=True, delete_after=5)

    async def _إيقاف(self, التفاعل):
        بيانات = self.هب.temp_rooms.get(self.معرف_الروم)
        if not بيانات or التفاعل.user.id != بيانات["owner_id"]:
            await التفاعل.response.send_message("لصاحب الروم فقط.", ephemeral=True, delete_after=5)
            return
        bot = self.هب.slots.get(بيانات["slot"], {}).get("bot_ref")
        if isinstance(bot, بوت_الميوزك) and التفاعل.guild:
            ح = bot._state(التفاعل.guild.id)
            ح["stopped_manually"] = True
            ح["play_generation"] += 1
            صوت = التفاعل.guild.voice_client
            if صوت and (صوت.is_playing() or صوت.is_paused()):
                صوت.stop()
        await التفاعل.response.send_message("تم الإيقاف.", ephemeral=True, delete_after=5)

# =====================================================================
# بوت الميوزك
# =====================================================================
class بوت_الميوزك(commands.Bot):
    def __init__(self, *args, هب=None, الخانة=None, **kw):
        super().__init__(*args, **kw)
        self.parent_bot = None
        self.players = {}
        self.hub = هب
        self.slot = الخانة

    def _state(self, gid):
        ح = self.players.setdefault(gid, حالة_لاعب_جديدة())
        if ح.get("play_lock") is None:
            ح["play_lock"] = asyncio.Lock()
        if ح.get("panel_lock") is None:
            ح["panel_lock"] = asyncio.Lock()
        return ح

    def _قفل_صوت_الخانة(self):
        هب = self.hub or الهب_العام
        if هب and self.slot in هب.slots:
            return هب.slots[self.slot]["audio_lock"]
        return asyncio.Lock()

    async def on_ready(self):
        هب = self.hub or الهب_العام
        if هب is not None and self.slot is not None and self.user is not None:
            هب.تسجيل_عامل(self.slot, self.user.id, self, self)
            await هب.حفظ_هوية_البوت_الأصلية(self.slot, self)
        print(f"[جاهز] {self.user} | خانة={self.slot} | opus={تحميل_أوبوس()}", flush=True)

    async def on_voice_state_update(self, العضو, قبل, بعد):
        السيرفر = العضو.guild
        هب = self.hub or الهبات_حسب_السيرفر.get(السيرفر.id) or الهب_العام
        if not هب:
            return
        if not العضو.bot and بعد.channel and بعد.channel.id in (معرف_كريت_روم_1, معرف_كريت_روم_2):
            رقم = 1 if بعد.channel.id == معرف_كريت_روم_1 else 2
            asyncio.create_task(هب.إنشاء_روم_مؤقت_للعضو(العضو, self, رقم_الكريت=رقم))
            return
        غرف = set()
        if قبل.channel and قبل.channel.id in هب.temp_rooms:
            غرف.add(قبل.channel.id)
        if بعد.channel and بعد.channel.id in هب.temp_rooms:
            غرف.add(بعد.channel.id)
        for rid in غرف:
            بيانات = هب.temp_rooms.get(rid)
            if not بيانات:
                continue
            الروم = السيرفر.get_channel(rid)
            if not isinstance(الروم, discord.VoiceChannel):
                continue
            بشر = [م for م in الروم.members if not م.bot]
            if not بشر:
                # ====== حذف فوري (0 ثانية) ======
                asyncio.create_task(هب.حذف_روم_مؤقت(rid))
            else:
                if بيانات["owner_id"] not in {م.id for م in بشر}:
                    asyncio.create_task(هب.نقل_ملكية_الروم_المؤقت(rid))
                elif بيانات.get("panel_enabled", True):
                    asyncio.create_task(هب.تحديث_لوحة_الروم_المؤقت(rid))

    async def on_message(self, الرسالة):
        if الرسالة.author.bot or not الرسالة.guild:
            return
        هب = self.hub or الهبات_حسب_السيرفر.get(الرسالة.guild.id) or الهب_العام
        if not هب:
            return
        م = الرسالة.content.strip()
        if م in ("-تشغيل", "-ايقاف"):
            عضو = الرسالة.author
            قناة = عضو.voice.channel if isinstance(عضو, discord.Member) and عضو.voice else None
            if not قناة or قناة.id not in هب.temp_rooms:
                return
            بيانات = هب.temp_rooms[قناة.id]
            if بيانات["owner_id"] != عضو.id:
                return
            بيانات["panel_enabled"] = م == "-تشغيل"
            await الرسالة.reply("تم." if بيانات["panel_enabled"] else "أوقفت اللوحة.", mention_author=False)
            if بيانات["panel_enabled"]:
                await هب.تحديث_لوحة_الروم_المؤقت(قناة.id, إجبار_الإرسال=True)
            return
        await self.process_commands(الرسالة)

    async def connect_vc(self, السيرفر, القناة):
        تحميل_أوبوس()
        س = self.get_guild(السيرفر.id) or السيرفر
        ق = س.get_channel(القناة.id) or القناة
        ح = س.voice_client
        if ح and ح.is_connected():
            if ح.channel != ق:
                await ح.move_to(ق)
            return ح
        if ح:
            try:
                await ح.disconnect(force=True)
            except Exception:
                pass
        return await ق.connect(timeout=25, reconnect=True, self_deaf=True)

    async def summon(self, السيرفر, القناة, قناة_النص=None):
        ح = self._state(السيرفر.id)
        ح["switching_track"] = False
        ح["stopped_manually"] = False
        ح["play_lock"] = asyncio.Lock()
        ح["summon_grace_until"] = time.monotonic() + 8.0
        صوت = await self.connect_vc(السيرفر, القناة)
        هب = self.hub or الهبات_حسب_السيرفر.get(السيرفر.id) or الهب_العام
        if هب is not None and self.slot is not None:
            هب.تحديد_مشغول(self.slot, السيرفر.id, القناة.id)
        return صوت

    async def leave_guild(self, gid):
        ح = self._state(gid)
        ح["play_generation"] += 1
        ح["switching_track"] = True
        try:
            ح["queue"].clear()
            ح["history"].clear()
            ح["current"] = None
            ح["current_thumb_bytes"] = None
            ح["stopped_manually"] = False
            ح["paused"] = False
            س = self.get_guild(gid)
            if س and س.voice_client:
                p = س.voice_client
                if p.is_playing() or p.is_paused():
                    p.stop()
                try:
                    await p.disconnect(force=True)
                except Exception:
                    pass
            هب = self.hub or الهبات_حسب_السيرفر.get(gid) or الهب_العام
            if هب is not None and self.slot is not None:
                هب.تحرير_الخانة(self.slot)
        finally:
            ح["switching_track"] = False
            ح["play_lock"] = asyncio.Lock()

    async def _استخراج_مع_بديل(self, العنصر):
        حلقة = asyncio.get_running_loop()
        if _هل_رابط_صوتي_مباشر(العنصر.get("url", "")):
            return العنصر, العنصر["url"]
        try:
            بث = await حلقة.run_in_executor(منفذ_البحث, استخراج_رابط_البث, العنصر["url"])
            return العنصر, بث
        except Exception:
            q = _تنظيف_استعلام_بديل(العنصر.get("title", ""), العنصر.get("uploader", ""))
            if not q:
                raise
            for محرك in محركات_البحث_المسموحة:
                بدائل = await حلقة.run_in_executor(منفذ_البحث, lambda م=محرك: media_search(q, م))
                for مرشح in بدائل[:5]:
                    try:
                        بث = await حلقة.run_in_executor(منفذ_البحث, استخراج_رابط_البث, مرشح["url"])
                        م2 = dict(العنصر)
                        م2.update({"url": مرشح["url"], "source": مرشح.get("source", محرك),
                                   "thumbnail": العنصر.get("thumbnail") or مرشح.get("thumbnail")})
                        return م2, بث
                    except Exception:
                        continue
            raise

    async def تشغيل_مقطع(self, gid, العنصر, الطالب=None):
        ح = self._state(gid)
        س = self.get_guild(gid)
        if not س:
            return
        ح["play_generation"] += 1
        ج = ح["play_generation"]
        ح["stopped_manually"] = False
        async with ح["play_lock"], self._قفل_صوت_الخانة():
            if ج != ح["play_generation"]:
                return
            ح["switching_track"] = True
            try:
                صوت = س.voice_client
                if not صوت or not صوت.is_connected():
                    return
                if صوت.is_playing() or صوت.is_paused():
                    صوت.stop()
                حلقة = asyncio.get_running_loop()
                async with قفل_البحث_المتزامن:
                    معتمد, بث = await self._استخراج_مع_بديل(العنصر)
                if ج != ح["play_generation"]:
                    return
                ح["current"] = معتمد
                ح["started_at"] = time.monotonic()
                ح["paused"] = False
                # ====== loudnorm: صوت واضح، لا عالي ولا مكتوم ======
                مصدر = discord.PCMVolumeTransformer(
                    discord.FFmpegPCMAudio(
                        بث,
                        before_options="-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 2",
                        options=f"-vn -b:a {معدل_بت_الصوت} -af loudnorm=I=-16:TP=-1.5:LRA=11 -threads 1 -loglevel error",
                    ), volume=ح["volume"])

                def بعد(خ):
                    if خ:
                        print(f"[خطأ صوت] {خ}", flush=True)
                    ه = self._state(gid)
                    if ه.get("switching_track") or ه.get("stopped_manually") or ه.get("play_generation") != ج:
                        return
                    try:
                        asyncio.run_coroutine_threadsafe(self.عند_انتهاء_المقطع(gid, ج), self.loop)
                    except Exception:
                        pass

                صوت.play(مصدر, after=بعد)
                هب = self.hub or الهبات_حسب_السيرفر.get(gid) or الهب_العام
                if هب and صوت.channel:
                    asyncio.create_task(هب.إرسال_لوق_الميوزك(س, معتمد, self.slot, صوت.channel.name, الطالب))
                    if صوت.channel.id in هب.temp_rooms:
                        asyncio.create_task(هب.تحديث_لوحة_الروم_المؤقت(صوت.channel.id))
            finally:
                if ج == ح["play_generation"]:
                    ح["switching_track"] = False

    async def عند_انتهاء_المقطع(self, gid, ج=None):
        ح = self._state(gid)
        if ج is not None and ح.get("play_generation") != ج:
            return
        if ح.get("stopped_manually"):
            return
        س = self.get_guild(gid)
        if not س or not س.voice_client or not س.voice_client.is_connected():
            return
        if ح["loop"] and ح.get("current"):
            await self.تشغيل_مقطع(gid, ح["current"])
            return
        if ح["queue"]:
            await self.تشغيل_مقطع(gid, ح["queue"].pop(0))
            return
        ح["current"] = None
        ح["current_thumb_bytes"] = None

    async def استبدال_قائمة_البحث(self, gid, استعلام, قناة, الطالب):
        حلقة = asyncio.get_running_loop()
        async with قفل_البحث_المتزامن:
            نتائج = await حلقة.run_in_executor(منفذ_البحث, lambda: media_search(استعلام))
        if not نتائج:
            raise RuntimeError("ما لقيت نتائج.")
        ح = self._state(gid)
        ح["queue"] = list(نتائج)
        ح["stopped_manually"] = False
        س = self.get_guild(gid)
        if س:
            صوت = س.voice_client
            if not صوت or not صوت.is_connected():
                صوت = await self.connect_vc(س, قناة)
            if صوت and صوت.is_connected():
                await self.تشغيل_مقطع(gid, ح["queue"].pop(0), الطالب=الطالب)
        return نتائج

# =====================================================================
# مدير الهب
# =====================================================================
class مدير_هب_الميوزك:
    def __init__(self, عدد_البوتات=عدد_بوتات_الهب):
        self.slots = {i: {"busy": False, "guild_id": None, "channel_id": None, "bot_id": None,
                          "bot_ref": None, "audio_lock": asyncio.Lock(),
                          "default_avatar_bytes": None, "last_identity": 0.0}
                      for i in range(1, عدد_البوتات + 1)}
        self.temp_rooms = {}
        self.parent_bot = None
        self.panel_channel = None

    def تسجيل_عامل(self, خانة, bot_id, bot_ref, _d2=None):
        if خانة in self.slots:
            self.slots[خانة].update({"bot_id": bot_id, "bot_ref": bot_ref})

    async def حفظ_هوية_البوت_الأصلية(self, خانة, bot):
        if خانة in self.slots:
            self.slots[خانة]["default_avatar_bytes"] = _تحميل_بايتات(
                bot.user.display_avatar.with_format("png").with_size(256).url)

    # ====== البروفايل والاسم: رجعناهم، لكن في الخلفية (background) ======
    async def تطبيق_هوية_العضو_على_البوت(self, slot, member, client):
        bot = self.slots.get(slot, {}).get("bot_ref")
        if not bot:
            return "بدون بوت"
        # تغيير الاسم (nickname) — سريع وبدون حدود
        try:
            await bot.user.edit(username=member.display_name[:32])
        except Exception as e:
            print("[NAME FAILED]", repr(e), flush=True)
        # تغيير الصورة — مع حماية من Rate Limit
        try:
            url = member.display_avatar.with_format("png").with_size(256).url
            data = await asyncio.to_thread(_تحميل_بايتات, url)
            if data:
                await asyncio.wait_for(bot.user.edit(avatar=data), 10)
                return "تم البروفايل"
        except Exception as e:
            print("[AVATAR FAILED]", repr(e), flush=True)
        return "اسم فقط"

    async def استعادة_هوية_البوت_الأصلية(self, slot):
        info = self.slots.get(slot)
        bot = info.get("bot_ref") if info else None
        if not bot:
            return
        data = info.get("default_avatar_bytes")
        if data:
            try:
                await bot.user.edit(avatar=data)
            except Exception:
                pass

    def تحديد_مشغول(self, خانة, gid, cid):
        if خانة in self.slots:
            self.slots[خانة].update({"busy": True, "guild_id": gid, "channel_id": cid})

    def تحرير_الخانة(self, خانة):
        if خانة in self.slots:
            self.slots[خانة].update({"busy": False, "guild_id": None, "channel_id": None})

    async def إنشاء_روم_مؤقت_للعضو(self, member, client, رقم_الكريت=1):
        if not member.guild:
            return
        # ====== اختيار خانة عشوائية من الحرة ======
        حرة = [s for s, i in self.slots.items() if not i.get("busy") and i.get("bot_ref")]
        if not حرة:
            return
        خانة = random.choice(حرة)

        category = member.voice.channel.category if member.voice and member.voice.channel else None
        overwrites = {
            member.guild.default_role: discord.PermissionOverwrite(view_channel=True, connect=True),
            member: discord.PermissionOverwrite(manage_channels=True, manage_roles=True),
        }
        try:
            الروم = await member.guild.create_voice_channel(
                # ====== اسم الروم = اسم العضو فقط، بدون "روم" ======
                name=_تطبيع_النص(member.display_name, "مؤقت")[:20],
                category=category, overwrites=overwrites,
                reason=f"روم مؤقت لـ {member.display_name}")
        except Exception as e:
            print("[CREATE ROOM ERROR]", e, flush=True)
            return

        try:
            await member.move_to(الروم)
        except Exception:
            pass

        self.temp_rooms[الروم.id] = {
            "owner_id": member.id, "slot": خانة, "locked": False, "hidden": False,
            "chat_locked": False, "panel_enabled": True, "banned_ids": set(),
            "trusted_ids": set(), "panel_message": None, "extra_message": None,
            "born": time.monotonic(),
        }

        bot_ref = self.slots[خانة]["bot_ref"]
        try:
            await bot_ref.summon(member.guild, الروم)
        except Exception as e:
            print(f"[JOIN FAILED] slot={خانة} {e}", flush=True)
            try:
                mine = bot_ref.get_guild(member.guild.id)
                if mine and mine.voice_client:
                    await mine.voice_client.disconnect(force=True)
                await asyncio.sleep(2)
                await bot_ref.summon(member.guild, الروم)
            except Exception:
                pass

        # ====== الهوية في الخلفية حتى لا تحجب الاستجابة ======
        asyncio.create_task(self.تطبيق_هوية_العضو_على_البوت(خانة, member, client))

        await self.تحديث_لوحة_الروم_المؤقت(الروم.id, إجبار_الإرسال=True)

    async def حذف_روم_مؤقت(self, rid):
        بيانات = self.temp_rooms.pop(rid, None)
        if not بيانات:
            return
        self.تحرير_الخانة(بيانات["slot"])
        bot = self.slots.get(بيانات["slot"], {}).get("bot_ref")
        if bot:
            asyncio.create_task(self.استعادة_هوية_البوت_الأصلية(بيانات["slot"]))
        channel = self.parent_bot.get_channel(rid) if self.parent_bot else None
        if channel and isinstance(channel, discord.VoiceChannel):
            try:
                await channel.delete(reason="روم فارغ")
            except Exception:
                pass
        for k in ("panel_message", "extra_message"):
            msg = بيانات.get(k)
            if msg:
                try:
                    await msg.delete()
                except Exception:
                    pass
        كاش_البطاقة.pop(rid, None)

    async def نقل_ملكية_الروم_المؤقت(self, rid):
        بيانات = self.temp_rooms.get(rid)
        if not بيانات:
            return
        channel = self.parent_bot.get_channel(rid) if self.parent_bot else None
        if not isinstance(channel, discord.VoiceChannel):
            return
        بشر = [م for م in channel.members if not م.bot]
        if بشر:
            بيانات["owner_id"] = بشر[0].id
            asyncio.create_task(self.تطبيق_هوية_العضو_على_البوت(بيانات["slot"], بشر[0], self.parent_bot))

    async def تحديث_لوحة_الروم_المؤقت(self, rid, إجبار_الإرسال=False):
        بيانات = self.temp_rooms.get(rid)
        if not بيانات:
            return
        channel = self.parent_bot.get_channel(rid) if self.parent_bot else None
        if not isinstance(channel, discord.VoiceChannel):
            return
        card = await asyncio.to_thread(بناء_لوحة_تحكم_الروم, channel)
        view = لوحة_تحكم_الروم_المؤقت(self, rid, channel.guild)
        msg = بيانات.get("panel_message")
        if msg is not None and not إجبار_الإرسال:
            try:
                if card:
                    await msg.edit(attachments=[discord.File(io.BytesIO(card), filename="card.png")], view=view)
                else:
                    await msg.edit(view=view)
                return
            except Exception:
                pass
        if msg:
            try:
                await msg.delete()
            except Exception:
                pass
            بيانات["panel_message"] = None
        قناة = self.panel_channel
        if not قناة:
            for ch in channel.guild.text_channels:
                if "music" in ch.name.lower() or "control" in ch.name.lower():
                    قناة = ch
                    break
        if not قناة:
            return
        try:
            if card:
                m2 = await قناة.send(file=discord.File(io.BytesIO(card), filename="card.png"), view=view)
            else:
                m2 = await قناة.send(view=view)
            بيانات["panel_message"] = m2
        except Exception as e:
            print("[PANEL SEND ERROR]", e, flush=True)

    async def إرسال_لوق_الميوزك(self, guild, element, slot, vname, الطالب):
        cid = _قناة_لوق_الميوزك(guild.id)
        if not cid:
            return
        ch = self.parent_bot.get_channel(cid) if self.parent_bot else None
        if not isinstance(ch, discord.TextChannel):
            return
        emb = discord.Embed(title="سجل تشغيل الصوت", color=0x5C3A28)
        emb.add_field(name="المقطع", value=element.get("title") or "غير معروف", inline=False)
        emb.add_field(name="بواسطة", value=الطالب.mention if الطالب else "تلقائي", inline=True)
        emb.add_field(name="البوت", value=f"خانة #{slot or '-'}", inline=True)
        emb.add_field(name="الروم", value=vname or "-", inline=True)
        if element.get("thumbnail"):
            emb.set_thumbnail(url=element["thumbnail"])
        try:
            await ch.send(embed=emb)
        except Exception:
            pass

    async def تحديث_رسالة_الهب(self):
        if not self.panel_channel:
            return
        try:
            await self.panel_channel.send("✅ لوحة التحكم مفعّلة.")
        except Exception:
            pass

# =====================================================================
# التشغيل
# =====================================================================
async def _تشغيل_بوت_مع_إعادة_محاولة(البوت, التوكن, التسمية, تأخير=0.0):
    if تأخير > 0:
        await asyncio.sleep(تأخير)
    انتظار = 5.0
    while True:
        try:
            await البوت.start(التوكن)
            return
        except asyncio.CancelledError:
            return
        except discord.LoginFailure as خ:
            print(f"[فشل الدخول] {التسمية}: {خ}", flush=True)
            return
        except Exception as خ:
            print(f"[إعادة اتصال] {التسمية}: {خ}", flush=True)
            try:
                if not البوت.is_closed():
                    await البوت.close()
            except Exception:
                pass
            await asyncio.sleep(انتظار)
            انتظار = min(انتظار * 1.5, 60.0)

async def run_sudanship_hub():
    توكن_الأب = (os.getenv("PARENT_TOKEN") or "").strip()
    if not توكن_الأب:
        raise RuntimeError("PARENT_TOKEN غير مضبوط.")
    توكنات = تحميل_توكنات_البوتات_من_البيئة(عدد_بوتات_الهب)
    if not توكنات:
        raise RuntimeError("لا توجد CHILD_TOKEN.")

    هب = مدير_هب_الميوزك(عدد_البوتات=عدد_بوتات_الهب)
    globals()["الهب_العام"] = هب

    نوايا = discord.Intents.default()
    نوايا.guilds = True
    نوايا.voice_states = True
    نوايا.message_content = True
    نوايا.members = True

    بادئة = (os.getenv("HUB_PREFIX") or "!").strip() or "!"
    منسق = بوت_الميوزك(command_prefix=بادئة, intents=نوايا, هب=هب, الخانة=0)
    هب.parent_bot = منسق

    @منسق.command(name="بانل")
    @commands.has_permissions(administrator=True)
    async def أمر_البانل(ctx):
        if isinstance(ctx.channel, discord.TextChannel):
            هب.panel_channel = ctx.channel
            await هب.تحديث_رسالة_الهب()

    @منسق.command(name="لوق")
    @commands.has_permissions(administrator=True)
    async def أمر_اللوق(ctx, *, الوسيط: str = ""):
        if ctx.guild and isinstance(ctx.channel, discord.TextChannel) and الوسيط.strip() == "ميوزك":
            _حفظ_قناة_لوق_الميوزك(ctx.guild.id, ctx.channel.id)
            await ctx.reply(f"تم: {ctx.channel.mention}", mention_author=False)

    مهام = [asyncio.create_task(_تشغيل_بوت_مع_إعادة_محاولة(منسق, توكن_الأب, "المنسق"))]
    for i, (خانة, توكن) in enumerate(توكنات, start=1):
        عامل = بوت_الميوزك(command_prefix=بادئة, intents=نوايا, هب=هب, الخانة=خانة)
        عامل.parent_bot = منسق
        مهام.append(asyncio.create_task(
            _تشغيل_بوت_مع_إعادة_محاولة(عامل, توكن, f"عامل_{خانة}", تأخير=i * 1.2)))
    await asyncio.gather(*مهام, return_exceptions=True)

if __name__ == "__main__":
    asyncio.run(run_sudanship_hub())
