import asyncio
import contextlib
import json
import re
import time
import urllib.parse
import urllib.request

import discord
import yt_dlp

import music_bot as m

print("[START] runner v2 (sudanship | Music)", flush=True)

try:
    import zakhrafa_fix  # noqa: F401
except Exception as exc:
    print("[ZAKHRAFA FAILED]", exc, flush=True)

REFRESH_SECONDS = 45
AUTO_DELETE_EPHEMERAL_SEC = 7
SEARCH_ENGINE_LABEL = "sudanship | Music"
EMPTY_ROOM_GRACE_SEC = 1.5

# ---------------------------------------------------------------------------
# 1) Voice connect (safe for py-cord Connectable.connect)
# ---------------------------------------------------------------------------
_orig_connect = discord.abc.Connectable.connect


async def _connect(self, *args, **kwargs):
    kwargs.pop("self_deaf", None)
    return await _orig_connect(self, *args, **kwargs)


discord.abc.Connectable.connect = _connect

# ---------------------------------------------------------------------------
# 2) Clean audio (anti-bass / anti-clipping / clear vocal & instrument path)
# ---------------------------------------------------------------------------
_orig_ffmpeg = discord.FFmpegPCMAudio


def _clean_ffmpeg(
    source,
    *,
    executable="ffmpeg",
    pipe=False,
    stderr=None,
    before_options="",
    options="",
):
    audio_filter = (
        "highpass=f=45,lowpass=f=15800,"
        "acompressor=threshold=-16dB:ratio=2.5:attack=15:release=180:makeup=1.5dB,"
        "loudnorm=I=-16:TP=-1.5:LRA=11"
    )
    extra_opts = f'-af "{audio_filter}" -vn'
    merged_opts = f"{options} {extra_opts}".strip()
    return _orig_ffmpeg(
        source,
        executable=executable,
        pipe=pipe,
        stderr=stderr,
        before_options=before_options,
        options=merged_opts,
    )


discord.FFmpegPCMAudio = _clean_ffmpeg

# ---------------------------------------------------------------------------
# 3) Fast ephemeral response + auto-delete helper
# ---------------------------------------------------------------------------
async def reply_ephemeral_auto(
    interaction: discord.Interaction,
    content: str,
    delay: int = AUTO_DELETE_EPHEMERAL_SEC,
):
    try:
        if not interaction.response.is_done():
            await interaction.response.send_message(content, ephemeral=True)
        else:
            await interaction.followup.send(content, ephemeral=True, wait=True)
    except Exception:
        return None

    async def _delete_later():
        await asyncio.sleep(delay)
        with contextlib.suppress(Exception):
            await interaction.delete_original_response()

    asyncio.create_task(_delete_later())
    return True


# ---------------------------------------------------------------------------
# 4) Guild-wide member cache & selector helpers (checkbox-style multi select)
# ---------------------------------------------------------------------------
async def ensure_guild_members(guild: discord.Guild | None) -> list[discord.Member]:
    if not guild:
        return []
    if not guild.chunked or len(guild.members) <= 1:
        with contextlib.suppress(Exception):
            await guild.chunk(cache=True)
    members = [mb for mb in guild.members if not mb.bot]
    members.sort(key=lambda x: (x.display_name or x.name).lower())
    return members[:25]


class MemberSelectView(discord.ui.View):
    def __init__(
        self,
        members: list[discord.Member],
        placeholder: str,
        on_pick,
        max_values: int = 1,
    ):
        super().__init__(timeout=45)
        self.on_pick = on_pick
        options = [
            discord.SelectOption(
                label=(mb.display_name or mb.name)[:100],
                value=str(mb.id),
                description=f"@{mb.name}"[:100],
            )
            for mb in members[:25]
        ]
        select = discord.ui.Select(
            placeholder=placeholder[:150],
            min_values=1,
            max_values=min(max_values, max(1, len(options))),
            options=options or [discord.SelectOption(label="لا يوجد أعضاء", value="0")],
        )
        select.callback = self._callback
        self.add_item(select)

    async def _callback(self, interaction: discord.Interaction):
        ids = [int(v) for v in interaction.data.get("values", []) if v != "0"]
        await self.on_pick(interaction, ids)
        with contextlib.suppress(Exception):
            await interaction.edit_original_response(content="تم التنفيذ.", view=None)
        await asyncio.sleep(2)
        with contextlib.suppress(Exception):
            await interaction.delete_original_response()


# ---------------------------------------------------------------------------
# 5) Multi-source search (Spotify oEmbed + YouTube + SoundCloud) with LRU cap
# ---------------------------------------------------------------------------
_SEARCH_CACHE: dict[str, tuple[float, list[dict]]] = {}
_SEARCH_TTL = 900
_SEARCH_MAX = 250


def _resolve_spotify_query(query: str) -> str:
    match = re.search(
        r"open\.spotify\.com/(track|album|playlist)/([A-Za-z0-9]+)",
        query,
    )
    if not match:
        return query
    try:
        oembed_url = "https://open.spotify.com/oembed?url=" + urllib.parse.quote(
            query, safe=""
        )
        req = urllib.request.Request(
            oembed_url, headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            title = (data.get("title") or "").strip()
            if title:
                return title
    except Exception:
        pass
    return query


def _ytdlp_search(prefix: str, query: str, limit: int = 5) -> list[dict]:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "socket_timeout": 8,
    }
    out = []
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"{prefix}{limit}:{query}", download=False)
        for entry in (info or {}).get("entries") or []:
            if not entry:
                continue
            url = entry.get("webpage_url") or entry.get("url")
            if not url:
                continue
            thumbs = entry.get("thumbnails") or []
            out.append({
                "title": (entry.get("title") or "Untitled").strip(),
                "url": url,
                "thumbnail": entry.get("thumbnail")
                or (thumbs[-1].get("url") if thumbs else None),
                "duration": entry.get("duration"),
                "uploader": (
                    entry.get("uploader")
                    or entry.get("channel")
                    or SEARCH_ENGINE_LABEL
                ).strip(),
                "engine": SEARCH_ENGINE_LABEL,
            })
    except Exception as exc:
        print("[SEARCH ERR]", prefix, str(exc)[:140], flush=True)
    return out


async def multi_search(query: str) -> list[dict]:
    clean = _resolve_spotify_query((query or "").strip())
    if not clean:
        return []
    key = clean.lower()
    cached = _SEARCH_CACHE.get(key)
    if cached and (time.monotonic() - cached[0]) < _SEARCH_TTL:
        return [dict(x) for x in cached[1]]

    loop = asyncio.get_running_loop()
    executor = getattr(m, "منفذ_البحث", None)
    tasks = [
        loop.run_in_executor(executor, _ytdlp_search, "ytsearch", clean, 5),
        loop.run_in_executor(executor, _ytdlp_search, "scsearch", clean, 5),
    ]
    results = []
    seen = set()
    for batch in await asyncio.gather(*tasks, return_exceptions=True):
        if isinstance(batch, list):
            for item in batch:
                if item["url"] not in seen:
                    seen.add(item["url"])
                    results.append(item)
    if results:
        if len(_SEARCH_CACHE) >= _SEARCH_MAX:
            oldest_key = min(_SEARCH_CACHE, key=lambda k: _SEARCH_CACHE[k][0])
            _SEARCH_CACHE.pop(oldest_key, None)
        _SEARCH_CACHE[key] = (time.monotonic(), [dict(x) for x in results[:12]])
    return results[:12]


# ---------------------------------------------------------------------------
# 6) Profile refresh: reconnect bot so voice-list avatar/name updates
# ---------------------------------------------------------------------------
async def refresh_bot_in_voice(
    bot: discord.Client,
    guild: discord.Guild | None,
    channel: discord.VoiceChannel | None,
):
    if not guild or not channel:
        return
    vc = guild.voice_client
    with contextlib.suppress(Exception):
        if vc and vc.is_connected():
            await vc.disconnect(force=True)
            await asyncio.sleep(0.6)
    with contextlib.suppress(Exception):
        await channel.connect(reconnect=True)


# ---------------------------------------------------------------------------
# 7) Ordered Panel View: Room controls on top, Music controls on bottom rows
# ---------------------------------------------------------------------------
ROOM_BUTTONS = [
    ("rename", "✏", "تعديل الاسم"),
    ("limit", "👥", "الحد"),
    ("lock_toggle", "🔒", "قفل/فتح"),
    ("hide_toggle", "🙈", "إخفاء/إظهار"),
    ("chat_toggle", "💬", "الشات"),
]

TRUST_BUTTONS = [
    ("trust", "🤝", "ثقة"),
    ("untrust", "➖", "سحب الثقة"),
    ("kick", "👢", "طرد"),
    ("ban", "⛔", "حظر"),
    ("delete_room", "🚪", "حذف الروم"),
]

MUSIC_ROW_1 = [
    ("play", "▶", SEARCH_ENGINE_LABEL),
    ("pause", "⏸", "إيقاف مؤقت"),
    ("stop", "⏹", "إيقاف"),
    ("prev", "⏮", "السابق"),
    ("next", "⏭", "التالي"),
]

MUSIC_ROW_2 = [
    ("loop", "🔁", "تكرار"),
    ("auto", "🔀", "تلقائي"),
    ("down", "🔉", "خفض الصوت"),
    ("up", "🔊", "رفع الصوت"),
    ("queue", "📜", "القائمة"),
]


class OrderedPanelView(discord.ui.View):
    def __init__(self, hub, room_id: int, السيرفر=None):
        super().__init__(timeout=None)
        self.hub = hub
        self.room_id = room_id
        self.guild = السيرفر
        self._add_row(ROOM_BUTTONS, row=0)
        self._add_row(TRUST_BUTTONS, row=1)
        self._add_row(MUSIC_ROW_1, row=2)
        self._add_row(MUSIC_ROW_2, row=3)

    def _add_row(self, items, row: int):
        for action, emoji, label in items:
            btn = discord.ui.Button(
                label=label,
                emoji=emoji,
                style=discord.ButtonStyle.secondary,
                row=row,
                custom_id=f"sd_panel:{self.room_id}:{action}",
            )
            btn.callback = self._make_cb(action)
            self.add_item(btn)

    def _make_cb(self, action: str):
        async def callback(interaction: discord.Interaction):
            data = self.hub.temp_rooms.get(self.room_id)
            if not data or interaction.user.id != data.get("owner_id"):
                await reply_ephemeral_auto(interaction, "لصاحب الروم فقط.")
                return

            guild = interaction.guild or self.guild
            if not guild:
                await reply_ephemeral_auto(interaction, "تعذر تحديد السيرفر.")
                return

            if action in ("trust", "untrust", "kick", "ban"):
                members = await ensure_guild_members(guild)
                max_pick = len(members) if action in ("trust", "untrust") else 1

                async def on_pick(sel_inter: discord.Interaction, ids: list[int]):
                    room = guild.get_channel(self.room_id)
                    if not isinstance(room, discord.VoiceChannel):
                        return
                    for uid in ids:
                        target = guild.get_member(uid)
                        if not target:
                            continue
                        if action == "trust":
                            await room.set_permissions(target, connect=True, speak=True)
                        elif action == "untrust":
                            await room.set_permissions(target, overwrite=None)
                        elif action == "kick":
                            if target.voice and target.voice.channel == room:
                                await target.move_to(None)
                        elif action == "ban":
                            await room.set_permissions(
                                target, connect=False, view_channel=False
                            )
                            if target.voice and target.voice.channel == room:
                                await target.move_to(None)
                    await reply_ephemeral_auto(sel_inter, "تم التحديث.")

                view = MemberSelectView(
                    members,
                    f"اختر أعضاء ({action})",
                    on_pick,
                    max_values=max_pick,
                )
                await interaction.response.send_message(
                    "اختر من القائمة:", view=view, ephemeral=True
                )
                return

            if action == "play":
                modal = discord.ui.Modal(title=SEARCH_ENGINE_LABEL)
                inp = discord.ui.InputText(
                    label="اسم الأغنية أو رابط (Spotify / YT / SC)",
                    required=True,
                )
                modal.add_item(inp)

                async def on_submit(m_inter: discord.Interaction):
                    q = inp.value.strip()
                    await reply_ephemeral_auto(
                        m_inter, f"جاري البحث عبر {SEARCH_ENGINE_LABEL}..."
                    )
                    items = await multi_search(q)
                    if not items:
                        await reply_ephemeral_auto(m_inter, "ما لقيت نتيجة.")
                        return
                    slot_bot = self.hub.slots.get(data["slot"], {}).get("bot_ref")
                    if slot_bot:
                        await slot_bot.تشغيل_مقطع(
                            guild.id, items[0], الطالب=m_inter.user
                        )

                modal.callback = on_submit
                await interaction.response.send_modal(modal)
                return

            slot_data = self.hub.slots.get(data["slot"], {})
            bot = slot_data.get("bot_ref")
            state = bot._state(guild.id) if bot else None
            vc = guild.voice_client

            if action == "pause" and vc:
                if vc.is_paused():
                    vc.resume()
                elif vc.is_playing():
                    vc.pause()
            elif action == "stop" and state and vc:
                state["stopped_manually"] = True
                state["play_generation"] += 1
                state["current"] = None
                vc.stop()
            elif action == "up" and state:
                state["volume"] = min(1.0, round(state.get("volume", 0.7) + 0.1, 2))
                if vc and vc.source:
                    vc.source.volume = state["volume"]
            elif action == "down" and state:
                state["volume"] = max(0.0, round(state.get("volume", 0.7) - 0.1, 2))
                if vc and vc.source:
                    vc.source.volume = state["volume"]
            elif action == "loop" and state:
                state["loop"] = not state.get("loop", False)
            elif action == "auto" and state:
                state["autoplay"] = not state.get("autoplay", False)
            elif action == "queue" and state:
                names = [
                    f"{i}. {x.get('title', '')[:50]}"
                    for i, x in enumerate(state.get("queue", [])[:8], 1)
                ]
                await reply_ephemeral_auto(
                    interaction, "\n".join(names) or "القائمة فاضية."
                )
                return
            elif action == "delete_room":
                await reply_ephemeral_auto(interaction, "جاري حذف الروم...")
                await self.hub.حذف_روم_مؤقت(self.room_id)
                return
            else:
                choice = type(
                    "Choice",
                    (),
                    {"هب": self.hub, "معرف_الروم": self.room_id, "values": [action]},
                )()
                with contextlib.suppress(Exception):
                    await m.قائمة_تحكم_الروم.callback(choice, interaction)

            await reply_ephemeral_auto(interaction, "تم.")

        return callback


m.لوحة_تحكم_الروم_المؤقت = OrderedPanelView

# ---------------------------------------------------------------------------
# 8) Fast empty-room cleanup by parent (Control) bot + per-room debounce
# ---------------------------------------------------------------------------
_orig_on_voice = m.بوت_الميوزك.on_voice_state_update
_cleanup_tasks: dict[int, asyncio.Task] = {}


async def fast_on_voice_state_update(
    self,
    member: discord.Member,
    before: discord.VoiceState,
    after: discord.VoiceState,
):
    if getattr(self, "slot", 0) != 0:
        return
    await _orig_on_voice(self, member, before, after)

    ch = before.channel
    if ch and ch.id in self.hub.temp_rooms:
        humans = [mb for mb in ch.members if not mb.bot]
        if not humans:
            old_task = _cleanup_tasks.get(ch.id)
            if old_task and not old_task.done():
                old_task.cancel()

            async def _delayed_delete(room_id: int, guild: discord.Guild):
                try:
                    await asyncio.sleep(EMPTY_ROOM_GRACE_SEC)
                    fresh_ch = guild.get_channel(room_id)
                    if fresh_ch and not [
                        mb for mb in fresh_ch.members if not mb.bot
                    ]:
                        with contextlib.suppress(Exception):
                            await self.hub.حذف_روم_مؤقت(room_id)
                except asyncio.CancelledError:
                    return
                finally:
                    _cleanup_tasks.pop(room_id, None)

            _cleanup_tasks[ch.id] = asyncio.create_task(
                _delayed_delete(ch.id, member.guild)
            )


m.بوت_الميوزك.on_voice_state_update = fast_on_voice_state_update

# ---------------------------------------------------------------------------
# 9) Parent stays in creator room 1 & lightweight periodic panel refresh
# ---------------------------------------------------------------------------
_orig_ready = m.بوت_الميوزك.on_ready
_last_refresh: dict[int, float] = {}


async def _parent_loop(bot):
    while not bot.is_closed():
        creator = bot.get_channel(m.معرف_كريت_روم_1)
        if creator and not creator.guild.voice_client:
            with contextlib.suppress(Exception):
                await bot.connect_vc(creator.guild, creator)
        for room_id in list(bot.hub.temp_rooms):
            if time.monotonic() - _last_refresh.get(room_id, 0) >= REFRESH_SECONDS:
                _last_refresh[room_id] = time.monotonic()
                with contextlib.suppress(Exception):
                    await bot.hub.تحديث_لوحة_الروم_المؤقت(room_id)
        await asyncio.sleep(10)


async def patched_on_ready(self):
    if getattr(self, "slot", 0) != 0:
        return await _orig_ready(self)
    print(f"[CONTROL READY] {self.user}", flush=True)
    if getattr(self, "_ctrl_loop", None) is None:
        self._ctrl_loop = asyncio.create_task(_parent_loop(self))


m.بوت_الميوزك.on_ready = patched_on_ready

asyncio.run(m.run_sudanship_hub())
