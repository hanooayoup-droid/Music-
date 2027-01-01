import asyncio
from concurrent.futures import ThreadPoolExecutor
import ctypes.util
import hashlib
import io
import json
import os
import random
import re
import tempfile
import time
import urllib.parse
import urllib.request

import discord
from discord.ext import commands

import debuglog
import panel
import recorder
import search
from debuglog import report

CREATOR_1 = int(os.getenv("CREATOR_CHANNEL_ID_1", "1588110744342241390"))
CREATOR_2 = int(os.getenv("CREATOR_CHANNEL_ID_2", "1588109783070679250"))
CATEGORY_1 = int(os.getenv("CATEGORY_ID_1", "0") or "0")
CATEGORY_2 = int(os.getenv("CATEGORY_ID_2", "0") or "0")
LADY_ROLE_NAMES = ("lady", "lady verified")
STREAM_URL = os.getenv("BOT_STREAM_URL", "https://twitch.tv/sudanship").strip() or "https://twitch.tv/sudanship"
BOT_AVATAR_FILE = (os.getenv("BOT_AVATAR_FILE") or "assets/bot_avatar.png").strip()
AVATAR_MIN_INTERVAL = float(os.getenv("AVATAR_MIN_INTERVAL", "90"))
PREFIX = (os.getenv("HUB_PREFIX") or "!").strip() or "!"
SETTINGS_FILE = os.getenv("MUSIC_LOG_FILE", "/tmp/sudanship_music_log.json").strip()
NAME = "sudanship | Music"
COLOR = 0x5C3A28
MAX_KBPS = int(os.getenv("AUDIO_KBPS", "510"))
PANEL_RESEND_SECONDS = 120
BUTTON_PAD = {3: int(os.getenv("PAD_3", "5")), 4: int(os.getenv("PAD_4", "2")),
              5: int(os.getenv("PAD_5", "0"))}

DEFAULT_YT_COOKIES = (
    "# Netscape HTTP Cookie File\n"
    ".google.com\tTRUE\t/verify\tTRUE\t1814211914\tSNID\t"
    "AMVnvojbj8hShUisLnNoHvPonVXwNOOm7-Oio_c6hTs8Insc0Zlk1aKdYYVoAESbuwQB1hepKgBKY4uEr1hmt8bxgcm_yEwV3Lg\n"
    ".youtube.com\tTRUE\t/\tTRUE\t1806350326\t__Secure-BUCKET\tCJsE\n"
)
DEFAULT_SEARCH_ENGINES = "yt,sc,sp"
DEFAULT_SLOT_COORDS = (
    "0.0949,0.498,0.094;0.1648,0.498,0.094;"
    "0.2801,0.498,0.094;0.3496,0.498,0.094;"
    "0.4652,0.498,0.094;0.5348,0.498,0.094;"
    "0.6496,0.498,0.094;0.7191,0.498,0.094;"
    "0.8348,0.498,0.094;0.9043,0.498,0.094"
)

BUNDLED_TOKEN_PARTS = [
    # 0: الأب (Control)
    ["MTU4Njg5OTY2MzYzMjU5NzAxNA", ".G42LvJ.", "ZI_Tnf0Rzw424rVEgdqWBgUDhZIuJ9Q6VTBB6g"],
    # 1
    ["MTU4NjkwMTUwMDE0NjM2MDQzMw", ".GAkhiE.", "2eWpU5ODeQ0BWgawPBqMbOsjG2kWMkexA8pDQo"],
    # 2
    ["MTU4NzM1NjkzMjc2MTQ1MjYyNw", ".GC1jqi.", "PJyD0Bf8c9ZWc03aC9nxIKlPDo0NdX8ZGkIctI"],
    # 3
    ["MTU4NzM1ODIwNTg1MDQyMzQzMA", ".GTue2O.", "ZON-OZyg4dtdvHxBufg2fqUDmrDBrNjG_Bk9ns"],
    # 4
    ["MTU4NzM1OTMwODgwMTM3NjI4MA", ".Gx1uxf.", "0XyfxMGtv9HJV7z6arfdXzOEOSZ7ulCgbkKvtM"],
    # 5
    ["MTU4NzM2MDU0Mzc2MzYwMzUyOQ", ".Gkp8N7.", "61xlCNZDb1ZxPyO3JQiAitbXM65wn1SNxuGAt4"],
    # 6
    ["MTU4NzM2MTMwNTM3Mzk3MDU1Ng", ".GK7eCU.", "vWxbcFyIo0zWlKFKyRrkIhGONBtX_X2luSXgwQ"],
    # 7
    ["MTU4NzM2MjQyMjM0NjIyNzgxNw", ".GYJTrg.", "tqhbGYIUrref2Vv78tb5LlNAPbmdADL59KI1Qk"],
    # 8
    ["MTU4NzM2MzUxMTkyMTgwMzQ0OA", ".GyhfZj.", "5ryRJXoOr5dA0dlsnPqujxlImftu79U0hqhg5w"],
    # 9
    ["MTU4NzM2NDY0MTkwODk4NTg1OA", ".G8fE0t.", "A55cPElelY03nHfJguQfmW4EsBWVsBzoDLeROw"],
    # 10
    ["MTU4NzM2NTU4MTYyNjI4MjAxNg", ".GJ9KUe.", "fuo-zq59tzyGHwFrCt3s6O1EA1RyB1zG5tvv_U"],
    # 11
    ["MTU4ODMwMTI4MjYyNjUxMTAwMQ", ".GkXQWY.", "YFSldd9PAQ7BjF_Wj5J29dfuN4fFAR3sCFpE6k"],
    # 12
    ["MTU4ODMwMTg5OTYyNTUyOTUyNw", ".G59x9Q.", "tw0wOuYmjEGexl3b7Irye-PlinvX7PDnNe8yik"],
    # 13
    ["MTU4ODMwMjUyNjMyMTUyNDg2MA", ".GKYPHv.", "qV9dF6ESp9zjBV_NQWvt4qvEMT1up-uE1zkGlo"],
    # 14
    ["MTU4ODMwMzE0NjU3OTQwMjg1NQ", ".GL2ik3.", "3Cv4vUOCj1z3JHfSSYDL5vLrbfLkgdje-ij3f0"],
    # 15
    ["MTU4ODMwMzgwNzMxNjc1ODU5MA", ".Ga0tJT.", "l7eYh_Z67Fphw9hhJs4s2vlo_xNbfKpipYndWI"],
    # 16
    ["MTU4ODMwNDQ4NTQ4NTI1Njc3Nw", ".GHX9PH.", "0mnlUq-2LdqgXkLwN1t4sPFtBEx4EGTTFdPPx0"],
    # 17
    ["MTU4ODMwNTI5MjM0Nzg0MjcxMg", ".G5XvEI.", "DTs9-2Fe0LlNjD2FUC_N26ovu7-ZFZSAKb34oE"],
    # 18
    ["MTU4ODMwNTk0MjY4Njk5ODY4OA", ".Gbs_vL.", "-FpHl6GQ_39AACLHO97ZEoNcSTHRCFpFacfYpo"],
    # 19
    ["MTU4ODMwNjY3MDQ5NTIwMzQwMA", ".GLl8pt.", "7fxXGA_1QLd7aZn1rdqSXpYxvNFJUu9-gM4DPw"],
    # 20
    ["MTU4ODMwNzg1MzIxMzQ0MjEzMA", ".GheSzz.", "3R3SPIJZR-uc-aFv51WhO35EIgCYN_Fi4s1ErI"],
]

_COOKIE_FILE_PATH = None


def hydrate_env_config():
    global _COOKIE_FILE_PATH
    if not os.getenv("YT_COOKIES"):
        os.environ["YT_COOKIES"] = DEFAULT_YT_COOKIES
    if not os.getenv("MUSIC_SEARCH_ENGINES"):
        os.environ["MUSIC_SEARCH_ENGINES"] = DEFAULT_SEARCH_ENGINES
    if not os.getenv("HUB_SLOT_COORDS"):
        os.environ["HUB_SLOT_COORDS"] = DEFAULT_SLOT_COORDS

    cookie_file = (os.getenv("YT_COOKIES_FILE") or "").strip()
    cookie_raw = (os.getenv("YT_COOKIES") or "").strip()
    if cookie_file and os.path.isfile(cookie_file):
        _COOKIE_FILE_PATH = cookie_file
    elif cookie_raw:
        if os.path.isfile(cookie_raw):
            _COOKIE_FILE_PATH = cookie_raw
        else:
            fd, path = tempfile.mkstemp(prefix="yt_cookies_", suffix=".txt")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(cookie_raw)
            _COOKIE_FILE_PATH = path
            os.environ["YT_COOKIES_FILE"] = path


hydrate_env_config()

_images = {}
_tasks = set()
_SEARCH_CACHE = {}
_SEARCH_TTL = 180.0

SPOTIFY_URL_RE = re.compile(
    r"https?://open\.spotify\.com/(?:intl-[a-z]{2}/)?(track|album|playlist)/([A-Za-z0-9]+)"
)


def is_spotify_url(text: str) -> bool:
    return bool(SPOTIFY_URL_RE.search((text or "").strip()))


def _fetch_json(url: str, timeout: float = 3.0):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def _spotify_meta_sync(query_or_url: str) -> list[dict]:
    out = []
    match = SPOTIFY_URL_RE.search(query_or_url.strip())
    if match:
        kind, item_id = match.group(1), match.group(2)
        clean_url = f"https://open.spotify.com/{kind}/{item_id}"
        try:
            data = _fetch_json(
                f"https://open.spotify.com/oembed?url={urllib.parse.quote(clean_url)}",
                timeout=2.5,
            )
            title = (data.get("title") or f"Spotify {kind}").strip()
            out.append({
                "title": title,
                "uploader": "Spotify",
                "duration": 0,
                "source": "sp",
                "url": clean_url,
                "thumbnail": data.get("thumbnail_url"),
                "query": title,
            })
        except Exception:
            out.append({
                "title": f"Spotify {kind} ({item_id})",
                "uploader": "Spotify",
                "duration": 0,
                "source": "sp",
                "url": clean_url,
                "thumbnail": None,
                "query": f"Spotify {kind} {item_id}",
            })
        return out

    try:
        q = urllib.parse.quote(query_or_url.strip())
        data = _fetch_json(f"https://itunes.apple.com/search?term={q}&media=music&limit=5", timeout=2.5)
        for item in data.get("results", [])[:5]:
            track = item.get("trackName") or ""
            artist = item.get("artistName") or "Spotify"
            if not track:
                continue
            full_title = f"{track} - {artist}"
            out.append({
                "title": full_title,
                "uploader": artist,
                "duration": int((item.get("trackTimeMillis") or 0) / 1000),
                "source": "sp",
                "url": item.get("trackViewUrl") or "https://open.spotify.com",
                "thumbnail": item.get("artworkUrl100"),
                "query": full_title,
            })
    except Exception:
        pass
    return out


def _normalize_track(item: dict, default_source: str) -> dict:
    title = (item.get("title") or "بدون عنوان").strip()
    return {
        "title": title,
        "uploader": (item.get("uploader") or item.get("channel") or default_source.upper()).strip(),
        "duration": int(item.get("duration") or 0),
        "source": item.get("source") or default_source,
        "url": item.get("url") or item.get("webpage_url") or "",
        "thumbnail": item.get("thumbnail"),
        "query": item.get("query") or title,
    }


def fast_multi_search(query: str) -> list[dict]:
    q = (query or "").strip()
    if not q:
        return []

    now = time.monotonic()
    cached = _SEARCH_CACHE.get(q.lower())
    if cached and (now - cached[0]) < _SEARCH_TTL:
        return list(cached[1])

    tracks: list[dict] = []

    if is_spotify_url(q):
        sp_items = _spotify_meta_sync(q)
        tracks.extend(sp_items)
        lookup_q = sp_items[0]["title"] if sp_items else q
        try:
            yt_sc = search.search(lookup_q) or []
            for t in yt_sc[:8]:
                tracks.append(_normalize_track(t, t.get("source") or "yt"))
        except Exception:
            pass
    else:
        with ThreadPoolExecutor(max_workers=2) as ex:
            f_main = ex.submit(search.search, q)
            f_sp = ex.submit(_spotify_meta_sync, q)
            try:
                main_res = f_main.result(timeout=4.5) or []
                for t in main_res[:14]:
                    tracks.append(_normalize_track(t, t.get("source") or "yt"))
            except Exception:
                pass
            try:
                sp_res = f_sp.result(timeout=3.0) or []
                tracks.extend(sp_res[:4])
            except Exception:
                pass

    deduped: list[dict] = []
    seen = set()
    for t in tracks:
        key = re.sub(r"\W+", "", (t.get("title") or "").lower())
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(t)

    deduped = deduped[:20]
    if len(_SEARCH_CACHE) > 250:
        _SEARCH_CACHE.clear()
    _SEARCH_CACHE[q.lower()] = (now, deduped)
    return list(deduped)


def _source_tag(src: str) -> str:
    return {"yt": "YT", "sc": "SC", "sp": "SP"}.get((src or "").lower(), "WEB")


def spawn(coroutine):
    task = asyncio.create_task(coroutine)
    _tasks.add(task)

    def done(t):
        _tasks.discard(t)
        if not t.cancelled() and t.exception():
            report("مهمة في الخلفية", t.exception())

    task.add_done_callback(done)
    return task


async def thread(function, *args):
    return await asyncio.get_running_loop().run_in_executor(search.POOL, function, *args)


def download(url):
    if not url:
        return None
    if url not in _images:
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=4) as response:
                data = response.read()
        except Exception:
            return None
        if len(_images) > 400:
            _images.clear()
        _images[url] = data
    return _images[url]


def load_bot_avatar_file():
    candidates = [BOT_AVATAR_FILE, "assets/bot_avatar.png", "bot_avatar.png"]
    for path in candidates:
        if path and os.path.isfile(path):
            try:
                with open(path, "rb") as handle:
                    data = handle.read()
                if data:
                    return data
            except OSError as exc:
                report("قراءة صورة البوت", exc)
    return None


def bytes_hash(data):
    return hashlib.sha1(data).hexdigest() if data else None


def settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return {}


def save_setting(key, value):
    data = settings()
    data[key] = value
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
    except OSError as exc:
        report("حفظ الإعدادات", exc)


def humans(channel):
    return [m for m in channel.members if not m.bot]


def clock(seconds):
    seconds = int(seconds or 0)
    return f"{seconds // 60}:{seconds % 60:02d}"


def bot_label(slot):
    return "Control" if slot == 0 else "BOT"


def worker_nick(_slot=None):
    return "BOT"


def stream_activity(slot):
    return discord.Streaming(name=bot_label(slot), url=STREAM_URL)


def member_display_info(guild, member, size=256):
    guild_member = guild.get_member(member.id) if guild else None
    target = guild_member or member
    asset = target.guild_avatar or target.display_avatar
    url = asset.with_format("png").with_size(size).url
    return target.display_name[:32], url


async def say(interaction, text=None, seconds=1, embed=None):
    try:
        if interaction.response.is_done():
            await interaction.followup.send(text, embed=embed, ephemeral=True,
                                            delete_after=seconds, wait=True)
        else:
            await interaction.response.send_message(text, embed=embed, ephemeral=True,
                                                     delete_after=seconds)
    except discord.HTTPException as exc:
        report("الرد على العضو", exc)


async def think(interaction):
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True)


class Source(discord.PCMVolumeTransformer):
    def __init__(self, stream, agent, position, volume):
        before = (
            "-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_on_network_error 1 "
            "-reconnect_delay_max 3 -multiple_requests 1 -rw_timeout 12000000 "
            "-probesize 1M -analyzeduration 1500000 -thread_queue_size 4096"
        )
        if agent:
            before += f' -user_agent "{agent}"'
        if position:
            before += f" -ss {position:.0f}"
        # مسار عالي واضح ونظيف بدون شخشة (إزالة الضجيج المنخفض + رفع الوضوح والهاي باعتدال)
        audio_filter = (
            "aresample=async=1:first_pts=0,"
            "highpass=f=32,"
            "equalizer=f=3200:t=q:w=1.2:g=2.0,"
            "treble=g=3.2:f=8500,"
            "alimiter=limit=0.92:attack=5:release=50"
        )
        super().__init__(
            discord.FFmpegPCMAudio(
                stream,
                before_options=before,
                options=f'-vn -loglevel error -ar 48000 -ac 2 -af "{audio_filter}"',
            ),
            volume=volume,
        )
        self.offset, self.frames = position, 0

    def read(self):
        self.frames += 1
        return super().read()

    @property
    def position(self):
        return self.offset + self.frames * 0.02


class Player:
    def __init__(self):
        self.queue, self.history = [], []
        self.current = self.stream = self.agent = self.cover = None
        self.volume, self.loop = 0.5, False
        self.generation = 0


class MusicBot(commands.Bot):
    def __init__(self, hub, slot):
        intents = discord.Intents.default()
        intents.voice_states = True
        parent = slot == 0
        intents.members = parent
        intents.message_content = parent
        super().__init__(
            command_prefix=PREFIX,
            intents=intents,
            chunk_guilds_at_startup=parent,
            activity=stream_activity(slot),
        )
        self.hub, self.slot = hub, slot
        self.player = Player()
        self.busy = False
        self.locked_channel_id = CREATOR_1 if slot == 0 else None
        self.guarded = True
        self.base_avatar = None
        self.last_avatar_hash = None
        self.avatar_cooldown_until = 0.0
        self.voice_lock, self.identity_lock = asyncio.Lock(), asyncio.Lock()

    async def on_ready(self):
        if not discord.opus.is_loaded():
            discord.opus.load_opus(ctypes.util.find_library("opus") or "libopus.so.0")
        print(f"[READY] {self.user} | label={bot_label(self.slot)} | slot={self.slot}", flush=True)
        await self.change_presence(activity=stream_activity(self.slot), status=discord.Status.online)
        if self.slot == 0:
            spawn(self.hub.initialize_parent_identity(self))
            creator = self.get_channel(CREATOR_1)
            if isinstance(creator, discord.VoiceChannel):
                spawn(self.enforce_voice_lock(creator))
        else:
            spawn(self.hub.initialize_worker_identity(self))
        if self.slot == 0:
            self.add_view(RecordPanel(self.hub))
            self.hub.start_sweeper()
            names = {e.name.lower() for g in self.guilds for e in g.emojis}
            missing = [f"{act} ({'/'.join(n)})" for act, n, _ in ROOM_BUTTONS + MUSIC_BUTTONS
                       if not names & set(n)]
            if missing:
                print("[EMOJI MISSING] using plain symbols for:", ", ".join(missing), flush=True)

    async def on_message(self, message):
        if self.slot == 0 and message.guild and not message.author.bot:
            if not await self.hub.text_command(message):
                await self.process_commands(message)

    async def on_voice_state_update(self, member, before, after):
        if self.slot == 0 and before.channel != after.channel:
            await self.hub.voice_changed(member, before.channel, after.channel)
        if self.user and member.id == self.user.id:
            lock_id = CREATOR_1 if self.slot == 0 else self.locked_channel_id
            if self.guarded and lock_id and (after.channel is None or after.channel.id != lock_id):
                target = self.get_channel(lock_id)
                if isinstance(target, discord.VoiceChannel):
                    spawn(self.enforce_voice_lock(target))

    async def enforce_voice_lock(self, target):
        async with self.voice_lock:
            lock_id = CREATOR_1 if self.slot == 0 else self.locked_channel_id
            if not self.guarded or lock_id != target.id:
                return
            guild = self.get_guild(target.guild.id)
            channel = guild.get_channel(target.id) if guild else None
            if not isinstance(channel, discord.VoiceChannel):
                return
            for attempt in range(4):
                vc = guild.voice_client
                try:
                    if vc and vc.is_connected():
                        if vc.channel and vc.channel.id != channel.id:
                            await vc.move_to(channel)
                        return
                    if vc:
                        await vc.disconnect(force=True)
                    await channel.connect(timeout=8, reconnect=True)
                    return
                except Exception:
                    await asyncio.sleep(0.12 * (attempt + 1))

    async def join(self, channel):
        async with self.voice_lock:
            guild = self.get_guild(channel.guild.id)
            target = guild.get_channel(channel.id) if guild else None
            if not target:
                return None
            if self.slot > 0:
                self.locked_channel_id = target.id
            self.guarded = True
            for _ in (1, 2):
                voice = guild.voice_client
                try:
                    if voice and voice.is_connected():
                        if voice.channel and voice.channel.id != target.id:
                            await voice.move_to(target)
                        return voice
                    if voice:
                        await voice.disconnect(force=True)
                    return await target.connect(timeout=15, reconnect=True)
                except Exception as exc:
                    report(f"دخول الفويس ({bot_label(self.slot)} #{self.slot})", exc, channel.guild.id)
                    if guild.voice_client:
                        await guild.voice_client.disconnect(force=True)
                    await asyncio.sleep(0.8)
            return None

    async def leave(self, guild_id):
        # البوت الأب (Control) لا يغادر الروم أبداً
        if self.slot == 0:
            creator = self.get_channel(CREATOR_1)
            if isinstance(creator, discord.VoiceChannel):
                spawn(self.enforce_voice_lock(creator))
            return
        self.guarded = False
        self.locked_channel_id = None
        self.player = Player()
        guild = self.get_guild(guild_id)
        if guild and guild.voice_client:
            try:
                await guild.voice_client.disconnect(force=True)
            except Exception as exc:
                report("الخروج من الفويس", exc, guild_id)

    async def rejoin(self, channel):
        guild = self.get_guild(channel.guild.id)
        voice = guild.voice_client if guild else None
        if voice and not voice.is_playing() and not voice.is_paused():
            await voice.disconnect(force=True)
            await asyncio.sleep(0.4)
            await self.join(channel)

    async def play(self, room, track, requester=None, remember=True, failures=0):
        player = self.player
        player.generation += 1
        generation = player.generation
        channel = self.get_channel(room.id)
        voice = await self.join(channel) if channel else None
        if not voice:
            return False
        try:
            found, stream, agent = await thread(search.resolve, track)
            cover = await thread(download, found.get("thumbnail"))
        except Exception as exc:
            report(f"تشغيل أغنية ({bot_label(self.slot)} #{self.slot})", exc, room.guild_id)
            if generation == player.generation and player.queue and failures < 2:
                return await self.play(room, player.queue.pop(0), requester, remember, failures + 1)
            return False
        if generation != player.generation or player is not self.player or not voice.is_connected():
            return False
        if remember and player.current and player.current["url"] != found["url"]:
            player.history = (player.history + [player.current])[-20:]
        if voice.is_playing() or voice.is_paused():
            voice.stop()
        player.current, player.stream, player.agent, player.cover = found, stream, agent, cover

        def after(error):
            if error:
                report(f"الصوت ({bot_label(self.slot)} #{self.slot})", error, room.guild_id)
            if generation == player.generation and player is self.player:
                try:
                    asyncio.run_coroutine_threadsafe(self.finished(room, generation), self.loop)
                except Exception as exc:
                    report("بعد نهاية الأغنية", exc, room.guild_id)

        kbps = max(96, min(MAX_KBPS, (channel.bitrate or 96000) // 1000))
        voice.play(Source(stream, agent, 0, player.volume), after=after, bitrate=kbps,
                   signal_type="music", fec=True, expected_packet_loss=0.02)
        self.hub.refresh(room)
        spawn(self.hub.log_track(channel, found, self.slot, requester))
        return True

    async def finished(self, room, generation):
        player = self.player
        if generation != player.generation or room.id not in self.hub.rooms:
            return
        if player.loop and player.current:
            await self.play(room, player.current, remember=False)
        elif player.queue:
            await self.play(room, player.queue.pop(0))
        else:
            player.current = None
            self.hub.refresh(room)

    def stop(self):
        self.player.generation += 1
        self.player.current = None
        self.player.queue.clear()

    def seek(self, guild_id, delta):
        guild = self.get_guild(guild_id)
        voice = guild.voice_client if guild else None
        player = self.player
        if not voice or not player.current or not isinstance(voice.source, Source):
            return None
        old = voice.source
        position = max(0, old.position + delta)
        voice.source = Source(player.stream, player.agent, position, player.volume)
        old.cleanup()
        return position


class Room:
    def __init__(self, channel, owner_id, bot, ladies_only=False):
        self.id, self.guild_id = channel.id, channel.guild.id
        self.owner_id, self.bot = owner_id, bot
        self.ladies_only = ladies_only
        self.locked = self.hidden = self.chat_locked = False
        self.trusted = set()
        self.control = self.music = None
        self.panel_on = True
        self.born = self.last_full = time.monotonic()
        self.render_lock = asyncio.Lock()
        self.pending = None
        self.session = None
        self.sleep_name = None


def overwrite_for_owner():
    return discord.PermissionOverwrite(
        view_channel=True, connect=True, speak=True, stream=True, mute_members=True,
        deafen_members=True, move_members=True, manage_channels=True, manage_messages=True,
        send_messages=True, embed_links=True, attach_files=True)


def overwrite_for_lady():
    return discord.PermissionOverwrite(
        view_channel=True, connect=True, speak=True, stream=True,
        use_voice_activation=True, send_messages=True, embed_links=True,
        attach_files=True, read_message_history=True)


def overwrite_for_everyone(ladies_only=False):
    if ladies_only:
        return discord.PermissionOverwrite(
            view_channel=False, connect=False, speak=False, stream=False,
            use_voice_activation=False, send_messages=False, embed_links=False,
            attach_files=False, read_message_history=False)
    return discord.PermissionOverwrite(
        view_channel=True, connect=True, speak=True, stream=True,
        use_voice_activation=True, send_messages=True, embed_links=True,
        attach_files=True, read_message_history=True)


def lady_roles(guild):
    wanted = set(LADY_ROLE_NAMES)
    return [r for r in guild.roles if r.name.strip().lower() in wanted]


def category_for_creator(guild, creator):
    explicit_id = CATEGORY_2 if creator.id == CREATOR_2 else CATEGORY_1
    if explicit_id:
        explicit = guild.get_channel(explicit_id)
        if isinstance(explicit, discord.CategoryChannel):
            return explicit
    return creator.category


async def change_permissions(channel, target, **values):
    overwrite = channel.overwrites_for(target)
    overwrite.update(**values)
    await channel.set_permissions(target, overwrite=overwrite)


class Hub:
    def __init__(self):
        self.parent = None
        self.workers = []
        self.rooms = {}
        self.creating = set()
        self.muted = set()
        self.sweeper = None
        self.panel_message = None

    def free_worker(self, guild):
        available = [
            bot for bot in self.workers
            if not bot.busy and bot.is_ready() and bot.get_guild(guild.id)
        ]
        return random.choice(available) if available else None

    async def initialize_parent_identity(self, bot):
        preset = await thread(load_bot_avatar_file)
        if preset:
            bot.base_avatar = preset
        async with bot.identity_lock:
            for guild in list(bot.guilds):
                await self.edit_me(bot, guild.id, nick=bot_label(0))

    async def initialize_worker_identity(self, bot):
        preset = await thread(load_bot_avatar_file)
        if preset:
            bot.base_avatar = preset
        nick = worker_nick(bot.slot)
        async with bot.identity_lock:
            for guild in list(bot.guilds):
                await self.edit_me(bot, guild.id, nick=nick)

    async def create_room(self, member, creator):
        if member.id in self.creating:
            return
        self.creating.add(member.id)
        bot = room = None
        try:
            guild = member.guild
            bot = self.free_worker(guild)
            if not bot:
                await creator.send(f"{member.mention} كل البوتات مشغولة، جرب بعد شوية.", delete_after=8)
                return
            bot.busy = True
            ladies_only = creator.id == CREATOR_2
            overwrites = {
                guild.default_role: overwrite_for_everyone(ladies_only=ladies_only),
                member: overwrite_for_owner(),
            }
            if ladies_only:
                for role in lady_roles(guild):
                    overwrites[role] = overwrite_for_lady()
            bot_member = guild.get_member(bot.user.id)
            if bot_member:
                overwrites[bot_member] = overwrite_for_owner()
            category = category_for_creator(guild, creator)
            channel = await guild.create_voice_channel(
                name=member.display_name[:100], category=category, overwrites=overwrites,
                bitrate=int(guild.bitrate_limit), reason=f"room for {member}")
            room = self.rooms[channel.id] = Room(channel, member.id, bot, ladies_only=ladies_only)
            bot.locked_channel_id = channel.id
            bot.guarded = True
            try:
                await member.move_to(channel)
            except discord.HTTPException:
                await self.delete_room(room)
                return
            self.activate_recording(room, member)
            spawn(self.setup_bot(room, channel, member))
        except Exception:
            if bot and not room:
                bot.busy = False
                bot.guarded = False
                bot.locked_channel_id = None
            raise
        finally:
            self.creating.discard(member.id)

    async def setup_bot(self, room, channel, member):
        bot = room.bot
        await self.set_identity(room, member)
        self.refresh(room, delay=0)
        if self.rooms.get(room.id) is not room:
            await bot.leave(room.guild_id)
            await self.reset_identity(bot, room.guild_id)
            return
        voice = await bot.join(channel)
        if self.rooms.get(room.id) is not room:
            await bot.leave(room.guild_id)
            await self.reset_identity(bot, room.guild_id)
            return
        if room.session and voice:
            recorder.ensure(room.session, voice)

    async def set_identity(self, room, member):
        bot = room.bot
        guild = bot.get_guild(room.guild_id)
        owner_name, url = member_display_info(guild, member, size=256)
        data = await thread(download, url)
        async with bot.identity_lock:
            if self.rooms.get(room.id) is not room:
                return
            if bot.base_avatar is None:
                bot.base_avatar = await thread(load_bot_avatar_file)
            await self.edit_me(bot, room.guild_id, nick=owner_name)
            if data:
                await self.edit_me(bot, room.guild_id, avatar=data, force_avatar=False)

    async def edit_me(self, bot, guild_id, avatar=None, force_avatar=False, **values):
        guild = bot.get_guild(guild_id)
        if not (guild and guild.me):
            return
        payload = dict(values)
        now = time.monotonic()
        if avatar is not None:
            digest = bytes_hash(avatar)
            same_avatar = digest == bot.last_avatar_hash
            cooling_down = now < bot.avatar_cooldown_until
            if not same_avatar and (force_avatar or not cooling_down):
                payload["avatar"] = avatar
        if not payload:
            return
        try:
            await asyncio.wait_for(guild.me.edit(**payload), 8)
            if "avatar" in payload:
                bot.last_avatar_hash = bytes_hash(payload["avatar"])
                bot.avatar_cooldown_until = now + AVATAR_MIN_INTERVAL
        except discord.HTTPException as exc:
            if exc.code == 50035 and "avatar" in payload:
                bot.avatar_cooldown_until = now + max(AVATAR_MIN_INTERVAL, 300.0)
                payload.pop("avatar", None)
                if payload:
                    try:
                        await asyncio.wait_for(guild.me.edit(**payload), 8)
                    except Exception as inner_exc:
                        report("تغيير اسم البوت", inner_exc, guild_id)
                return
            report("تغيير اسم/صورة البوت", exc, guild_id)
        except Exception as exc:
            report("تغيير اسم/صورة البوت", exc, guild_id)

    async def reset_identity(self, bot, guild_id):
        async with bot.identity_lock:
            if not bot.busy:
                if bot.base_avatar is None:
                    bot.base_avatar = await thread(load_bot_avatar_file)
                await self.edit_me(
                    bot, guild_id, avatar=bot.base_avatar, force_avatar=False,
                    nick=worker_nick(bot.slot))

    def is_admin(self, guild_id, user_id):
        guild = self.parent.get_guild(guild_id)
        member = guild.get_member(user_id) if guild else None
        return bool(member and member.guild_permissions.administrator)

    def log_channel(self, kind, guild_id):
        data = settings()
        if kind == "music":
            channel_id = data.get(str(guild_id)) or data.get("music_global") or 0
        else:
            channel_id = data.get(f"{kind}{guild_id}") or data.get(f"{kind}_global") or 0
        if channel_id:
            ch = self.parent.get_channel(int(channel_id))
            if ch:
                return ch
        prefix = "music_guild_" if kind == "music" else kind
        for k, v in data.items():
            if not v:
                continue
            if kind == "music" and (k.startswith("music_guild_") or k.isdigit()):
                ch = self.parent.get_channel(int(v))
                if ch:
                    return ch
            elif k.startswith(prefix) and not k.endswith("_global"):
                ch = self.parent.get_channel(int(v))
                if ch:
                    return ch
        return None

    def activate_recording(self, room, member=None):
        if not room.session:
            found = self.parent.get_channel(room.id)
            room.session = recorder.Session(room.guild_id, found.name if found else str(room.id))
        if member:
            room.session.allowed.add(member.id)
        guild = room.bot.get_guild(room.guild_id)
        recorder.ensure(room.session, guild.voice_client if guild else None)

    def save_segment(self, room):
        session = room.session
        if not session:
            return
        folder, paths = session.rotate()
        target = (self.log_channel("record", room.guild_id)
                  or self.log_channel("consent", room.guild_id))
        spawn(recorder.upload(session, folder, paths, target))

    async def record_loop(self):
        while not self.parent.is_closed():
            await asyncio.sleep(5)
            for room in list(self.rooms.values()):
                try:
                    channel = self.parent.get_channel(room.id)
                    if channel:
                        for member in humans(channel):
                            self.activate_recording(room, member)
                    if not room.session:
                        continue
                    guild = room.bot.get_guild(room.guild_id)
                    recorder.ensure(room.session, guild.voice_client if guild else None)
                    if time.monotonic() - room.session.start >= recorder.SEGMENT:
                        self.save_segment(room)
                except Exception as exc:
                    report("التسجيل", exc, room.guild_id)

    async def delete_room(self, room):
        if self.rooms.pop(room.id, None) is None:
            return
        room.bot.guarded = False
        room.bot.locked_channel_id = None
        if room.session:
            guild = room.bot.get_guild(room.guild_id)
            recorder.halt(room.session, guild.voice_client if guild else None)
            self.save_segment(room)
            room.session.allowed.clear()
        channel = self.parent.get_channel(room.id)
        if channel:
            try:
                await channel.delete(reason="empty room")
            except discord.HTTPException as exc:
                report("حذف الروم", exc, room.guild_id)
        await room.bot.leave(room.guild_id)
        room.bot.busy = False
        await self.reset_identity(room.bot, room.guild_id)
        await room.bot.change_presence(activity=stream_activity(room.bot.slot), status=discord.Status.online)

    async def voice_changed(self, member, before, after):
        key = (member.guild.id, member.id)
        if key in self.muted and after and after.id not in self.rooms:
            self.muted.discard(key)
            spawn(member.edit(mute=False))
        if member.bot:
            return
        room = self.rooms.get(before.id) if before else None
        if room:
            people = humans(before)
            if not people:
                spawn(self.delete_room(room))
            else:
                if member.id == room.owner_id:
                    spawn(self.transfer(room, before, people[0]))
                self.refresh(room)
        if after:
            if after.id in (CREATOR_1, CREATOR_2):
                spawn(self.create_room(member, after))
            elif after.id in self.rooms:
                active_room = self.rooms[after.id]
                active_room.bot.locked_channel_id = active_room.id
                active_room.bot.guarded = True
                self.activate_recording(active_room, member)
                self.refresh(active_room)

    async def transfer(self, room, channel, new_owner):
        old = channel.guild.get_member(room.owner_id)
        room.owner_id = new_owner.id
        if old:
            await channel.set_permissions(old, overwrite=None)
        await channel.set_permissions(new_owner, overwrite=overwrite_for_owner())
        spawn(self.set_identity(room, new_owner))

    def start_sweeper(self):
        if not self.sweeper:
            self.sweeper = spawn(self.sweep())
            spawn(self.record_loop())
            spawn(self.voice_guard_loop())

    async def voice_guard_loop(self):
        while not self.parent.is_closed():
            await asyncio.sleep(0.35)
            creator = self.parent.get_channel(CREATOR_1)
            if isinstance(creator, discord.VoiceChannel):
                vc_parent = creator.guild.voice_client
                if not vc_parent or not vc_parent.is_connected() or (vc_parent.channel and vc_parent.channel.id != creator.id):
                    spawn(self.parent.enforce_voice_lock(creator))
            for room in list(self.rooms.values()):
                bot = room.bot
                if not bot.guarded or not bot.locked_channel_id:
                    continue
                guild = bot.get_guild(room.guild_id)
                target = guild.get_channel(bot.locked_channel_id) if guild else None
                if not isinstance(target, discord.VoiceChannel):
                    continue
                vc = guild.voice_client
                if not vc or not vc.is_connected() or (vc.channel and vc.channel.id != target.id):
                    spawn(bot.enforce_voice_lock(target))

    async def sweep(self):
        await asyncio.sleep(15)
        while not self.parent.is_closed():
            try:
                await self.sweep_once()
            except Exception as exc:
                report("الفحص الدوري", exc)
            await asyncio.sleep(15)

    async def sweep_once(self):
        for room in list(self.rooms.values()):
            channel = self.parent.get_channel(room.id)
            if not channel or (time.monotonic() - room.born > 10 and not humans(channel)):
                await self.delete_room(room)
                continue
            if room.panel_on and time.monotonic() - room.last_full >= PANEL_RESEND_SECONDS:
                spawn(self.render(room, resend=True))
        ours = {bot.user.id for bot in self.workers if bot.user}
        for guild in self.parent.guilds:
            for channel in list(guild.voice_channels):
                if channel.id in self.rooms or channel.id in (CREATOR_1, CREATOR_2) or humans(channel):
                    continue
                if any(target.id in ours and value.manage_channels
                       for target, value in channel.overwrites.items()):
                    await channel.delete(reason="room left after restart")
        creator = self.parent.get_channel(CREATOR_1)
        if isinstance(creator, discord.VoiceChannel):
            vc = creator.guild.voice_client
            if not vc or not vc.is_connected() or (vc.channel and vc.channel.id != creator.id):
                spawn(self.parent.enforce_voice_lock(creator))

    def refresh(self, room, delay=1.0):
        if room.pending and not room.pending.done():
            return

        async def run():
            await asyncio.sleep(delay)
            room.pending = None
            await self.render(room)

        room.pending = spawn(run())

    async def render(self, room, resend=False):
        async with room.render_lock:
            if self.rooms.get(room.id) is not room or not (room.panel_on or resend):
                return
            members_channel = self.parent.get_channel(room.id)
            channel = room.bot.get_channel(room.id)
            if not members_channel or not channel:
                return
            people = humans(members_channel)
            avatars = await asyncio.gather(*[
                thread(download, member_display_info(members_channel.guild, m, size=64)[1])
                for m in people])
            player = room.bot.player
            voice = channel.guild.voice_client
            source = voice.source if voice else None
            picture = await thread(
                panel.render,
                [(m.display_name, a, m.id == room.owner_id) for m, a in zip(people, avatars)],
                player.current, source.position if isinstance(source, Source) else 0, player.cover)

            def file():
                return discord.File(io.BytesIO(picture), filename="control_panel.jpg")

            if room.control and not resend:
                try:
                    await room.control.edit(file=file(), attachments=[])
                    return
                except discord.NotFound:
                    pass
            for message in (room.control, room.music):
                if message:
                    try:
                        await message.delete()
                    except discord.HTTPException:
                        pass
            room.control = await channel.send(file=file(), view=ButtonsView(self, room, ROOM_ROWS, channel.guild))
            room.music = await channel.send(view=ButtonsView(self, room, MUSIC_ROWS, channel.guild))
            room.last_full = time.monotonic()

    async def text_command(self, message):
        content = message.content.strip()
        if content not in ("-تشغيل", "-ايقاف"):
            return False
        voice = message.author.voice
        room = self.rooms.get(voice.channel.id) if voice and voice.channel else None
        if not room or room.owner_id != message.author.id:
            return True
        room.panel_on = content == "-تشغيل"
        try:
            await message.delete()
        except discord.HTTPException:
            pass
        await message.channel.send("اللوحة شغالة." if room.panel_on else "تم إيقاف تحديث اللوحة.",
                                   delete_after=1)
        if room.panel_on:
            spawn(self.render(room, resend=True))
        return True

    async def log_track(self, channel, track, slot, requester):
        target = self.log_channel("music", channel.guild.id)
        if not target:
            return
        embed = discord.Embed(title="سجل تشغيل الصوت", color=COLOR)
        embed.add_field(name="المقطع", value=track["title"][:1000], inline=False)
        embed.add_field(name="بواسطة", value=requester.mention if requester else "تلقائي")
        embed.add_field(name="البوت", value=f"{bot_label(slot)} #{slot}")
        embed.add_field(name="الروم", value=channel.name)
        embed.add_field(name="المصدر", value={
            "yt": "يوتيوب", "sc": "ساوند كلاود", "sp": "سبوتيفاي (شغالة من يوتيوب/ساوند كلاود)",
            "link": "رابط مباشر",
        }.get(track.get("source"), track.get("source") or "-"))
        if track.get("thumbnail"):
            embed.set_thumbnail(url=track["thumbnail"])
        await target.send(embed=embed)


ROOM_ROWS = [
    [("rename", ["rename"], "✏"), ("limit", ["limit"], "👥"),
     ("lock", ["lock"], "🔒"), ("unlock", ["unlock"], "🔓")],
    [("show", ["show"], "👁"), ("hide", ["hide"], "🙈"),
     ("chat_open", ["unlock_chat"], "🗨"), ("chat_lock", ["lock_chat"], "💬")],
    [("sleep", ["sleep"], "🌙"), ("trust", ["trust"], "🤝"),
     ("untrust", ["untrust"], "➖"), ("ban", ["ban"], "⛔")],
    [("unban", ["unban"], "✅"), ("invite", ["invite"], "📥"), ("clear", ["clear_chat"], "🗑"),
     ("mute_all", ["mute_all"], "🔇"), ("unmute_all", ["unmute_all"], "🎙")],
    [("notice", ["label", "notice", "warning"], "⚠"), ("info", ["none", "info", "information"], "ℹ"),
     ("kick", ["ban", "kick"], "👢"), ("reset_avatar", ["bot"], "🤖"), ("delete", ["exit"], "🚪")],
]
MUSIC_ROWS = [
    [("search", ["1_"], "▶"), ("pause", ["3_"], "⏸"), ("stop", ["2_"], "⏹")],
    [("prev", ["11_"], "⏮"), ("next", ["10_"], "⏭"), ("loop", ["loop"], "🔁")],
    [("shuffle", ["smartautoplay"], "🔀"), ("back", ["4_"], "⏪"), ("forward", ["5_"], "⏩")],
    [("queue", ["12_"], "📜"), ("vol_down", ["10_low"], "🔉"), ("vol_up", ["10raf"], "🔊")],
]
ROOM_BUTTONS = [b for row in ROOM_ROWS for b in row]
MUSIC_BUTTONS = [b for row in MUSIC_ROWS for b in row]
MUSIC_ACTIONS = {b[0] for b in MUSIC_BUTTONS}
PICKERS = {"trust": "اختر الأعضاء للثقة", "untrust": "إزالة الثقة", "ban": "حظر من الروم",
           "unban": "رفع الحظر", "invite": "دعوة أعضاء", "kick": "طرد من الروم"}
TOGGLES = {"lock": ("locked", True), "unlock": ("locked", False), "hide": ("hidden", True),
           "show": ("hidden", False), "chat_lock": ("chat_locked", True),
           "chat_open": ("chat_locked", False)}


def emoji_for(hub, guild, action, names, fallback):
    override = os.getenv("EMOJI_" + action.upper())
    wanted = [override.lower()] if override else names
    emojis = list(guild.emojis)
    for bot in [hub.parent, *hub.workers]:
        emojis += list(bot.emojis)
    for name in wanted:
        for emoji in emojis:
            if emoji.name.lower() == name and emoji.available:
                return emoji
    return fallback


class ButtonsView(discord.ui.View):
    def __init__(self, hub, room, rows, guild):
        super().__init__(timeout=None)
        self.hub, self.room = hub, room
        for row_index, row in enumerate(rows):
            for action, names, fallback in row:
                button = discord.ui.Button(emoji=emoji_for(hub, guild, action, names, fallback),
                                           label="\u2800" * BUTTON_PAD.get(len(row), 0) or None,
                                           style=discord.ButtonStyle.secondary, row=row_index)
                button.callback = self.handler(action)
                self.add_item(button)

    def handler(self, action):
        async def run(interaction):
            try:
                await press(self.hub, self.room, action, interaction)
            except discord.Forbidden:
                await say(interaction, "البوت ما عنده صلاحية للإجراء دا.")
            except Exception as exc:
                report(f"زر {action}", exc, self.room.guild_id)
                await say(interaction, "حصل خطأ، جرب تاني.")
        return run


def allowed(hub, room, user_id, action):
    if hub.rooms.get(room.id) is not room:
        return False
    if action == "search":
        channel = hub.parent.get_channel(room.id)
        return bool(channel) and any(m.id == user_id for m in humans(channel))
    return user_id == room.owner_id or (action in MUSIC_ACTIONS and user_id in room.trusted)


async def press(hub, room, action, interaction):
    if not allowed(hub, room, interaction.user.id, action):
        await say(interaction, "ادخل الروم أول." if action == "search" else "لصاحب الروم فقط.")
        return
    if action in ("rename", "limit", "notice", "search"):
        await interaction.response.send_modal(TextModal(hub, room, action))
    elif action in PICKERS:
        await interaction.response.send_message(
            PICKERS[action], view=MemberPicker(hub, room, action), ephemeral=True, delete_after=60)
    elif action in MUSIC_ACTIONS:
        await music_action(hub, room, action, interaction)
    else:
        await room_action(hub, room, action, interaction)


async def room_action(hub, room, action, interaction):
    await think(interaction)
    channel = interaction.channel
    everyone = interaction.guild.default_role
    if action in TOGGLES:
        key, value = TOGGLES[action]
        setattr(room, key, value)
        if key == "locked":
            await change_permissions(channel, everyone, connect=not value)
            text = "الروم مقفول." if value else "الروم مفتوح."
        elif key == "hidden":
            await change_permissions(channel, everyone, view_channel=not value)
            text = "الروم مخفي." if value else "الروم ظاهر."
        else:
            await change_permissions(channel, everyone, send_messages=not value)
            text = "الشات مقفول." if value else "الشات مفتوح."
    elif action == "sleep":
        if room.sleep_name is not None:
            room.locked = False
            await change_permissions(channel, everyone, connect=True)
            try:
                await channel.edit(name=room.sleep_name)
            except discord.HTTPException:
                pass
            room.sleep_name, text = None, "رجع الروم زي ما كان."
        else:
            room.sleep_name = channel.name
            room.locked = True
            await change_permissions(channel, everyone, connect=False)
            try:
                await channel.edit(name=f"🌙 {channel.name}"[:100])
            except discord.HTTPException:
                pass
            text = "الروم مقفول، وصاحبو في وضع السكون."
    elif action == "clear":
        keep = {m.id for m in (room.control, room.music) if m}
        deleted = await channel.purge(limit=200, check=lambda m: m.id not in keep)
        text = f"اتحذفت {len(deleted)} رسالة."
    elif action in ("mute_all", "unmute_all"):
        mute = action == "mute_all"
        targets = []
        for member in humans(hub.parent.get_channel(room.id)):
            key = (room.guild_id, member.id)
            if mute and member.id != room.owner_id and member.id not in room.trusted \
                    and not member.guild_permissions.administrator and not member.voice.mute:
                hub.muted.add(key)
                targets.append(member)
            elif not mute and key in hub.muted:
                hub.muted.discard(key)
                targets.append(member)
        results = await asyncio.gather(*[m.edit(mute=mute) for m in targets], return_exceptions=True)
        done = sum(not isinstance(r, Exception) for r in results)
        text = f"{'ميوت' if mute else 'فك ميوت'}: {done} عضو."
    elif action == "info":
        player = room.bot.player
        owner = interaction.guild.get_member(room.owner_id)
        embed = discord.Embed(title=channel.name, color=COLOR)
        if owner:
            embed.set_author(name=owner.display_name, icon_url=member_display_info(interaction.guild, owner, size=64)[1])
        embed.add_field(name="الأعضاء", value=str(len(humans(hub.parent.get_channel(room.id)))))
        embed.add_field(name="الحالة",
                        value=f"{'مقفول' if room.locked else 'مفتوح'} - "
                              f"{'مخفي' if room.hidden else 'ظاهر'} - "
                              f"الشات {'مقفول' if room.chat_locked else 'مفتوح'}")
        embed.add_field(name="الصوت", value=f"{int(player.volume * 100)}%")
        embed.add_field(name="الأغنية الحالية",
                        value=player.current["title"] if player.current else "لا توجد", inline=False)
        await say(interaction, embed=embed, seconds=6)
        return
    elif action == "reset_avatar":
        bot = room.bot
        await hub.reset_identity(bot, room.guild_id)
        await bot.rejoin(bot.get_channel(room.id))
        text = "رجع شكل البوت الأصلي."
    else:
        await say(interaction, "جاري حذف الروم...")
        await hub.delete_room(room)
        return
    await say(interaction, text)


async def music_action(hub, room, action, interaction):
    await think(interaction)
    bot = room.bot
    player = bot.player
    guild = bot.get_guild(room.guild_id)
    voice = guild.voice_client
    changed = True
    if action == "pause":
        if voice and voice.is_paused():
            voice.resume()
            text = "استمر التشغيل."
        elif voice and voice.is_playing():
            voice.pause()
            text = "إيقاف مؤقت."
        else:
            text = "ما في أغنية شغالة."
        changed = False
    elif action == "stop":
        bot.stop()
        if voice:
            voice.stop()
        text = "وقفت التشغيل."
    elif action == "next":
        if player.queue:
            ok = await bot.play(room, player.queue.pop(0), interaction.user)
        else:
            ok = False
        text = "تم التحويل." if ok else "ما في أغنية بعدها."
        changed = False
    elif action == "prev":
        if player.history:
            if player.current:
                player.queue.insert(0, player.current)
            ok = await bot.play(room, player.history.pop(), interaction.user, remember=False)
            text = "رجعت للقبلها." if ok else "ما قدرت أشغلها."
        else:
            text = "ما في أغنية قبلها."
        changed = False
    elif action == "loop":
        player.loop = not player.loop
        text = f"التكرار: {'شغال' if player.loop else 'مقفول'}"
        changed = False
    elif action in ("forward", "back"):
        position = bot.seek(room.guild_id, 10 if action == "forward" else -10)
        text = "ما في أغنية شغالة." if position is None else f"الموضع {clock(position)}"
    elif action == "shuffle":
        random.shuffle(player.queue)
        text = "خلطت القائمة." if player.queue else "القائمة فاضية."
        changed = False
    elif action in ("vol_up", "vol_down"):
        step = 0.1 if action == "vol_up" else -0.1
        player.volume = round(min(1.0, max(0.0, player.volume + step)), 1)
        if voice and voice.source:
            voice.source.volume = player.volume
        text = f"الصوت {int(player.volume * 100)}%"
        changed = False
    else:
        if not player.queue:
            await say(interaction, "القائمة فاضية.", seconds=3)
        else:
            await interaction.followup.send(
                "قائمة الانتظار:", view=QueuePicker(hub, room, interaction.guild, player.queue[:25]),
                ephemeral=True, delete_after=90, wait=True)
        return
    if changed:
        hub.refresh(room)
    await say(interaction, text)


class MemberPicker(discord.ui.View):
    def __init__(self, hub, room, action):
        super().__init__(timeout=60)
        self.hub, self.room, self.action = hub, room, action
        self.select = discord.ui.Select(discord.ComponentType.user_select, min_values=1,
                                        max_values=25, placeholder="ابحث بالاسم أو اليوزر")
        self.select.callback = self.chosen
        self.add_item(self.select)

    async def chosen(self, interaction):
        hub, room, action = self.hub, self.room, self.action
        if not allowed(hub, room, interaction.user.id, action):
            await say(interaction, "لصاحب الروم فقط.")
            return
        await interaction.response.defer()
        channel = hub.parent.get_channel(room.id)
        done = []
        for chosen in self.select.values:
            member = channel.guild.get_member(chosen.id)
            if not member or member.bot or member.id == room.owner_id:
                continue
            if action in ("ban", "kick") and member.guild_permissions.administrator:
                continue
            inside = member.voice and member.voice.channel and member.voice.channel.id == room.id
            try:
                if action == "trust":
                    await change_permissions(channel, member, view_channel=True, connect=True,
                                             mute_members=True, deafen_members=True,
                                             move_members=True, manage_messages=True)
                    room.trusted.add(member.id)
                elif action in ("untrust", "unban"):
                    if action == "untrust" and member.id not in room.trusted:
                        continue
                    await channel.set_permissions(member, overwrite=None)
                    room.trusted.discard(member.id)
                elif action == "ban":
                    await channel.set_permissions(member, view_channel=False, connect=False)
                    room.trusted.discard(member.id)
                    if inside:
                        await member.move_to(None)
                elif action == "invite":
                    await change_permissions(channel, member, view_channel=True, connect=True)
                    try:
                        await member.send(f"{interaction.user.display_name} دعاك للروم: {channel.jump_url}")
                    except discord.HTTPException:
                        pass
                else:
                    if not inside:
                        continue
                    await member.move_to(None)
                done.append(member.mention)
            except discord.HTTPException as exc:
                report(f"إجراء على عضو ({action})", exc, room.guild_id)
        text = f"{PICKERS[action]}: {' '.join(done)}" if done else "ما في عضو ينطبق عليه."
        await interaction.edit_original_response(content=text[:1900], view=None, delete_after=1)


class SongPicker(discord.ui.View):
    def __init__(self, hub, room, guild, tracks):
        super().__init__(timeout=90)
        self.hub, self.room, self.tracks = hub, room, tracks
        icon = emoji_for(hub, guild, "music", ["music"], "🎵")
        self.select = discord.ui.Select(placeholder="اختر الأغنية", options=[
            discord.SelectOption(
                label=f"{i + 1}. {t['title']}"[:100] or "بدون عنوان", value=str(i), emoji=icon,
                description=f"[{_source_tag(t.get('source'))}] {t['uploader'][:68]} • {clock(t['duration'])}"[:100])
            for i, t in enumerate(tracks[:25])])
        self.select.callback = self.chosen
        self.add_item(self.select)

    async def chosen(self, interaction):
        if not allowed(self.hub, self.room, interaction.user.id, "search"):
            await say(interaction, "ادخل الروم أول.")
            return
        await interaction.response.edit_message(content="جاري التشغيل...", view=None)
        index = int(self.select.values[0])
        chosen_track = self.tracks[index]
        if chosen_track.get("source") == "sp" and "open.spotify.com" in (chosen_track.get("url") or ""):
            fallback = next((t for t in self.tracks[index + 1:] if t.get("source") != "sp"), None)
            if fallback:
                chosen_track = fallback
        text = await start_song(self.hub, self.room, interaction.user,
                                chosen_track, self.tracks[index + 1:])
        await interaction.edit_original_response(content=text, delete_after=3)


async def start_song(hub, room, user, track, following):
    bot = room.bot
    boss = allowed(hub, room, user.id, "pause")
    if not boss and bot.player.current:
        bot.player.queue.append(track)
        return f"اتضافت للقائمة: {track['title'][:100]}"
    if boss:
        bot.player.queue = list(following)
    ok = await bot.play(room, track, user)
    return track["title"][:100] if ok else "ما قدرت أشغلها، جرب نتيجة تانية."


class QueuePicker(discord.ui.View):
    def __init__(self, hub, room, guild, tracks):
        super().__init__(timeout=90)
        self.hub, self.room, self.tracks = hub, room, list(tracks)
        icon = emoji_for(hub, guild, "music", ["music"], "🎵")
        self.select = discord.ui.Select(placeholder="اختار من قائمة الانتظار", options=[
            discord.SelectOption(label=t["title"][:100] or "بدون عنوان", value=str(i), emoji=icon,
                                 description=f"{t['uploader'][:80]} • {clock(t['duration'])}"[:100])
            for i, t in enumerate(self.tracks)])
        self.select.callback = self.chosen
        self.add_item(self.select)

    async def chosen(self, interaction):
        if not allowed(self.hub, self.room, interaction.user.id, "queue"):
            await say(interaction, "لصاحب الروم فقط.")
            return
        track = self.tracks[int(self.select.values[0])]
        queue = self.room.bot.player.queue
        position = next((i for i, t in enumerate(queue) if t is track), None)
        if position is None:
            await interaction.response.edit_message(content="الأغنية دي ما في القائمة.", view=None,
                                                    delete_after=3)
            return
        queue.pop(position)
        await interaction.response.edit_message(content="جاري التشغيل...", view=None)
        ok = await self.room.bot.play(self.room, track, interaction.user)
        await interaction.edit_original_response(
            content=track["title"][:100] if ok else "ما قدرت أشغلها.", delete_after=3)


class TextModal(discord.ui.Modal):
    LABELS = {"rename": "الاسم الجديد للروم", "limit": "عدد الأعضاء (0 بدون حد)",
              "notice": "رسالتك للإدارة", "search": "اسم الأغنية أو الرابط"}

    def __init__(self, hub, room, action):
        super().__init__(title=NAME)
        self.hub, self.room, self.action = hub, room, action
        self.field = discord.ui.InputText(label=self.LABELS[action],
                                          max_length={"limit": 2, "rename": 90}.get(action, 200))
        self.add_item(self.field)

    async def callback(self, interaction):
        hub, room, action = self.hub, self.room, self.action
        if not allowed(hub, room, interaction.user.id, action):
            await say(interaction, "لصاحب الروم فقط.")
            return
        await think(interaction)
        value = self.field.value.strip()
        channel = interaction.channel
        if action == "search":
            results = await thread(fast_multi_search, value)
            if not results:
                await say(interaction, "ما لقيت نتايج.")
            elif search.is_url(value) or is_spotify_url(value):
                playable = next((t for t in results if t.get("source") != "sp"), results[0])
                text = await start_song(hub, room, interaction.user, playable, [])
                await say(interaction, text, seconds=3)
            else:
                await interaction.followup.send(
                    "النتايج:", view=SongPicker(hub, room, interaction.guild, results),
                    ephemeral=True, delete_after=90, wait=True)
        elif action == "rename":
            try:
                await asyncio.wait_for(channel.edit(name=value or "روم"), 5)
                await say(interaction, "تم تغيير الاسم.")
            except asyncio.TimeoutError:
                await say(interaction, "ديسكورد بيسمح بتغييرين كل 10 دقايق، انتظر شوية.")
        elif action == "limit":
            if value.isdecimal():
                await channel.edit(user_limit=int(value))
                await say(interaction, "تم ضبط العدد.")
            else:
                await say(interaction, "اكتب رقم من 0 لي 99.")
        else:
            target = hub.log_channel("admin", room.guild_id)
            if not target:
                await say(interaction, f"الإدارة لسه ما حددت قناة ({PREFIX}لوق ادارة).")
                return
            embed = discord.Embed(title="إشعار إداري", description=value, color=COLOR)
            embed.add_field(name="من", value=interaction.user.mention)
            embed.add_field(name="الروم", value=f"<#{room.id}>")
            await target.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
            await say(interaction, "وصل الإشعار للإدارة.")


class RecordPanel(discord.ui.View):
    def __init__(self, hub):
        super().__init__(timeout=None)
        self.hub = hub
        button = discord.ui.Button(label="البوتات الشغالة", emoji="🎙",
                                   style=discord.ButtonStyle.primary, custom_id="record_panel")
        button.callback = self.show
        self.add_item(button)

    async def show(self, interaction):
        hub = self.hub
        if not (interaction.guild and interaction.user.guild_permissions.administrator):
            await say(interaction, "للأدمن فقط.", seconds=6)
            return
        rooms = [r for r in hub.rooms.values() if hub.is_admin(r.guild_id, interaction.user.id)][:25]
        if not rooms:
            await say(interaction, "ما في روم شغال عندك صلاحية عليه (للأدمن بس).", seconds=6)
            return
        await interaction.response.send_message(
            "اختار البوت:", view=RoomPicker(hub, rooms), ephemeral=True, delete_after=60)


class RoomPicker(discord.ui.View):
    def __init__(self, hub, rooms):
        super().__init__(timeout=60)
        self.hub = hub
        options = []
        for room in rooms:
            channel = hub.parent.get_channel(room.id)
            name = channel.name if channel else str(room.id)
            count = len(humans(channel)) if channel else 0
            options.append(discord.SelectOption(
                label=f"{bot_label(room.bot.slot)} #{room.bot.slot} | {name}"[:100], value=str(room.id),
                description=f"{count} في الروم | الكود {room.id}"[:100]))
        self.select = discord.ui.Select(placeholder="البوتات الشغالة", options=options)
        self.select.callback = self.chosen
        self.add_item(self.select)

    async def chosen(self, interaction):
        await think(interaction)
        room = self.hub.rooms.get(int(self.select.values[0]))
        if not room:
            await say(interaction, "الروم دا انتهى.", seconds=10)
            return
        channel = self.hub.parent.get_channel(room.id)
        if channel:
            for member in humans(channel):
                self.hub.activate_recording(room, member)
        await say(interaction, f"التسجيل التلقائي شغال في الروم <#{room.id}> بدون موافقة.", seconds=15)


async def keep_running(bot, token, delay):
    if delay > 0:
        await asyncio.sleep(delay)
    try:
        await bot.start(token)
    except discord.LoginFailure as exc:
        report(f"تسجيل دخول {bot_label(bot.slot)} #{bot.slot}", exc)
        print(f"[LOGIN FAILED] slot={bot.slot}: {exc}", flush=True)


def admin_only():
    async def predicate(ctx):
        return bool(ctx.guild and ctx.author.guild_permissions.administrator)
    return commands.check(predicate)


def resolve_tokens():
    parent_token = (os.getenv("PARENT_TOKEN") or "").strip()
    max_slots = int(os.getenv("HUB_BOT_COUNT", "20"))
    worker_tokens = []
    for slot in range(1, max_slots + 1):
        env_token = (
            os.getenv(f"CHILD_TOKEN_{slot}", "").strip()
            if slot > 1
            else (os.getenv("CHILD_TOKEN") or os.getenv("CHILD_TOKEN_1") or "").strip()
        )
        if env_token:
            worker_tokens.append((slot, env_token))

    if (not parent_token or not worker_tokens) and os.getenv("HUB_TOKEN_CHUNKS_JSON"):
        try:
            raw_map = json.loads(os.getenv("HUB_TOKEN_CHUNKS_JSON"))
            if not parent_token and isinstance(raw_map.get("parent_parts"), list):
                parent_token = "".join(raw_map["parent_parts"]).strip()
            if not worker_tokens and isinstance(raw_map.get("worker_parts"), list):
                for idx, parts in enumerate(raw_map["worker_parts"], start=1):
                    if isinstance(parts, list):
                        tok = "".join(parts).strip()
                        if tok:
                            worker_tokens.append((idx, tok))
        except Exception as exc:
            report("قراءة HUB_TOKEN_CHUNKS_JSON", exc)

    if (not parent_token or not worker_tokens) and BUNDLED_TOKEN_PARTS:
        assembled = ["".join(p).strip() for p in BUNDLED_TOKEN_PARTS if p]
        if not parent_token and assembled:
            parent_token = assembled[0]
        if not worker_tokens and len(assembled) > 1:
            worker_tokens = [(i, tok) for i, tok in enumerate(assembled[1:], start=1) if tok]

    return parent_token, worker_tokens


async def run():
    print(f"[START] {NAME}", flush=True)
    parent_token, worker_tokens = resolve_tokens()
    if not parent_token or not worker_tokens:
        raise RuntimeError("PARENT_TOKEN and CHILD_TOKEN (or CHILD_TOKEN_1..20) must be set")
    hub = Hub()
    hub.parent = parent = MusicBot(hub, 0)

    @parent.command(name="بانل")
    @admin_only()
    async def show_status(ctx):
        busy = sum(bot.busy for bot in hub.workers)
        await ctx.send(embed=discord.Embed(
            title=NAME, color=COLOR,
            description=(f"• كريت روم 1: <#{CREATOR_1}>\n• كريت روم 2: <#{CREATOR_2}>\n"
                         f"• البوتات المشغولة: **{busy}/{len(hub.workers)}**\n"
                         f"• الرومات النشطة: **{len(hub.rooms)}**")))

    @parent.command(name="لوحه", aliases=["لوحة"])
    @admin_only()
    async def record_panel(ctx, kind: str = ""):
        if kind in ("تسجيل", "***"):
            await ctx.send("**لوحة التسجيل**\nالتسجيل شغال تلقائياً عند دخول الروم بدون موافقة.",
                           view=RecordPanel(hub))

    @parent.command(name="لوق")
    @admin_only()
    async def set_log(ctx, kind: str = ""):
        gid = ctx.guild.id
        consent, debug = f"consent{gid}", f"debug{gid}"
        keys = {
            "ميوزك": (str(gid), "music_global"),
            "ادارة": (f"admin{gid}", "admin_global"),
            "موافقه": (consent, "consent_global"),
            "موافقة": (consent, "consent_global"),
            "***": (f"record{gid}", "record_global"),
            "تسجيل": (f"record{gid}", "record_global"),
            "ديبل": (debug, "debug_global"),
            "ديبلوق": (debug, "debug_global"),
        }
        if kind in keys:
            guild_key, global_key = keys[kind]
            save_setting(guild_key, ctx.channel.id)
            save_setting(global_key, ctx.channel.id)
            await ctx.reply(
                f"تم تحديد قناة السجل ({kind}): {ctx.channel.mention} (ومفعّلة كـ fallback للسيرفرين).",
                delete_after=10)

    async def send_debug(guild_id, embed):
        for guild in parent.guilds:
            if guild_id in (None, guild.id):
                target = hub.log_channel("debug", guild.id)
                if target:
                    await target.send(embed=embed)

    debuglog.setup(asyncio.get_running_loop(), send_debug)

    hub.workers = [MusicBot(hub, slot) for slot, _ in worker_tokens]
    tasks = [keep_running(parent, parent_token, 0.0)]
    for i, (bot, token) in enumerate(zip(hub.workers, [t for _, t in worker_tokens]), start=1):
        tasks.append(keep_running(bot, token, i * 2.0))
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(run())
