import asyncio
import ctypes.util
import importlib.util
import json
import re
import subprocess
import urllib.parse
import urllib.request
import discord
from discord.ext import commands


BLOCKED_WORDS = (
    "drm",
    "preview",
    "snippet",
    "teaser",
    "trailer",
    "reaction",
    "podcast",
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
    "قرآن",
    "قران",
    "quran",
    "سورة",
    "سوره",
    "تلاوة",
    "تلاوه",
    "مصحف",
    "الرقية",
    "الرقيه",
)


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


def _is_quran_query(text: str) -> bool:
    low = (text or "").lower()
    return any(k in low for k in QURAN_KEYWORDS)


def _extract_spotify_query(text: str) -> str | None:
    s = (text or "").strip()
    if "open.spotify.com" not in s and not s.startswith("spotify:"):
        return None

    # محاولة قراءة العنوان من oEmbed الخاص بـ Spotify بدون مفاتيح
    normalized = s
    if s.startswith("spotify:"):
        parts = s.split(":")
        if len(parts) >= 3:
            normalized = f"https://open.spotify.com/{parts[1]}/{parts[2]}"
    try:
        oembed_url = "https://open.spotify.com/oembed?url=" + urllib.parse.quote(normalized, safe="")
        req = urllib.request.Request(oembed_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            title = (data.get("title") or "").strip()
            if title:
                title = re.sub(r"\s*[-|–]\s*song and lyrics by.*$", "", title, flags=re.I)
                return title.strip()
    except Exception:
        pass

    # fallback من مسار الرابط
    m = re.search(r"open\.spotify\.com/(?:intl-[a-z-]+/)?(track|episode|album|playlist)/([A-Za-z0-9]+)", normalized)
    if m:
        return f"{m.group(1)} {m.group(2)}"
    return None


def _is_song_item(item: dict, allow_long: bool = False) -> bool:
    url = (item.get("webpage_url") or item.get("url") or "").lower()
    if not url or any(p in url for p in BLOCKED_URL_PARTS):
        return False

    title = (item.get("title") or "").lower()
    if not allow_long and any(w in title for w in BLOCKED_WORDS):
        return False

    duration = item.get("duration")
    if not allow_long and isinstance(duration, (int, float)) and duration > 720:
        return False

    return True


def _run_sc_search_fast(query: str, limit: int = 16, allow_long: bool = False):
    p = subprocess.run(
        [
            "yt-dlp",
            "--dump-single-json",
            "--flat-playlist",
            "--no-warnings",
            "--skip-download",
            "--playlist-end",
            str(limit),
            f"scsearch{limit}:{query}",
        ],
        capture_output=True,
        text=True,
        timeout=18,
    )
    if p.returncode != 0 or not p.stdout.strip():
        return []
    data = json.loads(p.stdout)
    results = []
    seen_urls = set()
    for item in data.get("entries") or []:
        if not item:
            continue
        if not _is_song_item(item, allow_long=allow_long):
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
        })
    return results


def soundcloud_search(query: str):
    raw = " ".join((query or "").strip().split())
    if not raw:
        return []

    spotify_q = _extract_spotify_query(raw)
    q = spotify_q or raw
    allow_long = _is_quran_query(q)

    items = _run_sc_search_fast(q, limit=18, allow_long=allow_long)
    if len(items) < 6:
        seen = {x["url"] for x in items}
        candidates = []
        words = q.split()
        if len(words) > 3:
            candidates.append(" ".join(words[:3]))
        if not allow_long:
            candidates.append(f"{q} audio")
        else:
            candidates.append(f"{q} mp3")
        for cand in candidates:
            if cand == q:
                continue
            extra = _run_sc_search_fast(cand, limit=14, allow_long=allow_long)
            for it in extra:
                if it["url"] not in seen:
                    seen.add(it["url"])
                    items.append(it)
            if len(items) >= 12:
                break
    return items[:25]


def resolve_stream(url: str):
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
        timeout=18,
    )
    err = (p.stderr or "").strip()
    if "DRM protected" in err or p.returncode != 0 or not p.stdout.strip():
        raise RuntimeError((err or "Could not resolve audio stream")[-300:])
    return p.stdout.strip().splitlines()[0]


def fmt_time(seconds):
    if not seconds:
        return "غير معروف"
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def new_state():
    return {
        "queue": [],
        "current": None,
        "volume": 0.5,
        "loop": False,
        "panel_message": None,
        "panel_voice_channel_id": None,
        "idle_task": None,
        "switching_track": False,
        "play_lock": None,
        "play_generation": 0,
        "skip_streak": 0,
    }


class MusicBot(commands.Bot):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.parent_bot = None
        self.players = {}
        self._views_registered = False

    def _state(self, guild_id: int):
        st = self.players.setdefault(guild_id, new_state())
        if st.get("play_lock") is None:
            st["play_lock"] = asyncio.Lock()
        return st

    async def on_ready(self):
        if not self._views_registered:
            self.add_view(PlayerView(self, guild_id=0))
            self._views_registered = True
        print(
            f"[MUSIC READY] {self.user} | py-cord={discord.__version__} "
            f"opus={load_opus()} davey={importlib.util.find_spec('davey') is not None}",
            flush=True,
        )

    async def on_voice_state_update(self, member, before, after):
        guild = member.guild
        vc = guild.voice_client

        if self.user and member.id == self.user.id:
            if before.channel != after.channel and after.channel is not None:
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
            state["panel_voice_channel_id"] = new_channel.id
            await self.render_panel(
                guild_id,
                voice_channel=new_channel,
                note="تم نقل البوت وإعادة ضبط المشغل",
                delete_old=True,
            )
            if not [m for m in new_channel.members if not m.bot]:
                state["idle_task"] = asyncio.create_task(self._check_empty_after_delay(guild_id, new_channel.id))
        finally:
            state["switching_track"] = False

    async def _check_empty_after_delay(self, guild_id: int, channel_id: int):
        try:
            await asyncio.sleep(3)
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
            task = state.get("idle_task")
            if task and not task.done():
                task.cancel()
            state["idle_task"] = None
            state["queue"].clear()
            state["current"] = None
            state["skip_streak"] = 0
            await self._delete_old_panel(state)
            guild = self.get_guild(guild_id)
            if guild and guild.voice_client:
                vc = guild.voice_client
                if vc.is_playing() or vc.is_paused():
                    vc.stop()
                await vc.disconnect(force=True)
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
        return await channel.connect(timeout=20, reconnect=True)

    async def _delete_old_panel(self, state):
        old_msg = state.get("panel_message")
        state["panel_message"] = None
        if old_msg:
            try:
                await old_msg.delete()
            except Exception:
                pass

    def _get_voice_chat_channel(self, guild, state):
        if guild.voice_client and guild.voice_client.channel:
            return guild.voice_client.channel
        vc_id = state.get("panel_voice_channel_id")
        if vc_id:
            return guild.get_channel(vc_id)
        return None

    async def render_panel(self, guild_id: int, voice_channel=None, note=None, delete_old: bool = True):
        state = self._state(guild_id)
        guild = self.get_guild(guild_id)
        if not guild:
            return
        if voice_channel is not None:
            state["panel_voice_channel_id"] = voice_channel.id

        target_ch = voice_channel or self._get_voice_chat_channel(guild, state)
        if not target_ch:
            return

        if delete_old:
            await self._delete_old_panel(state)

        try:
            msg = await target_ch.send(
                embed=self.make_embed(state, note=note, voice_name=target_ch.name),
                view=PlayerView(self, guild_id),
            )
            state["panel_message"] = msg
            return msg
        except Exception as exc:
            print(f"[PANEL SEND ERROR] ch={target_ch.id} err={exc}", flush=True)
            return None

    async def summon(self, guild, channel, text_channel=None):
        state = self._state(guild.id)
        state["switching_track"] = False
        state["play_lock"] = asyncio.Lock()
        vc = await self.connect_vc(guild, channel)
        await self.render_panel(
            guild.id,
            voice_channel=channel,
            note="متصل بالروم ومستعد للتشغيل",
            delete_old=True,
        )
        if not [m for m in channel.members if not m.bot]:
            state["idle_task"] = asyncio.create_task(self._check_empty_after_delay(guild.id, channel.id))
        return vc

    def make_embed(self, state, note=None, voice_name=None):
        item = state.get("current")
        title = item["title"] if item else "لا توجد أغنية قيد التشغيل"
        desc = f"**{title}**"
        if voice_name:
            desc += f"\nالروم: {voice_name}"
        if item:
            desc += f"\nالفنان: {item.get('uploader', 'غير معروف')}\nالمدة: {fmt_time(item.get('duration'))}"
            if item.get("url"):
                desc += f"\n[SoundCloud]({item['url']})"
        desc += f"\nالصوت: {int(state.get('volume', 0.5) * 100)}% | التكرار: {'مفعل' if state.get('loop') else 'متوقف'}"
        if note:
            desc += f"\n\n{note}"
        embed = discord.Embed(title="مشغل الموسيقى", description=desc, color=0x1F2328)
        if item and item.get("thumbnail"):
            embed.set_image(url=item["thumbnail"])
        queue = state.get("queue", [])
        if queue:
            embed.add_field(
                name=f"قائمة الانتظار ({len(queue)})",
                value="\n".join(f"{i + 1}. {x['title']}" for i, x in enumerate(queue[:5])),
                inline=False,
            )
        return embed

    async def play_item(self, guild_id: int, item: dict, from_queue_select: bool = False):
        state = self._state(guild_id)
        guild = self.get_guild(guild_id)
        if not guild:
            return

        state["play_generation"] += 1
        gen = state["play_generation"]

        async with state["play_lock"]:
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

                state["current"] = item
                stream = await asyncio.to_thread(resolve_stream, item["url"])
                if gen != state["play_generation"]:
                    return

                source = discord.PCMVolumeTransformer(
                    discord.FFmpegPCMAudio(
                        stream,
                        before_options="-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 2",
                        options="-vn -loglevel error",
                    ),
                    volume=state["volume"],
                )

                def after(error):
                    if error:
                        print(f"[VOICE ERROR] {error}", flush=True)
                    st = self._state(guild_id)
                    if st.get("switching_track") or st.get("play_generation") != gen:
                        return
                    asyncio.run_coroutine_threadsafe(self.on_track_finished(guild_id, gen), self.loop)

                vc = guild.voice_client
                if not vc or not vc.is_connected():
                    return
                vc.play(source, after=after)
                state["skip_streak"] = 0
                print(f"[PLAYING] {item['title']}", flush=True)
                asyncio.create_task(self.render_panel(guild_id, voice_channel=vc.channel, delete_old=True))
            except Exception as exc:
                err_msg = str(exc)
                if "DRM protected" in err_msg:
                    print(f"[SKIP DRM] {item['title']} | {item['url']}", flush=True)
                else:
                    print(f"[PLAY ERROR] {exc}", flush=True)
                state["current"] = None
                state["skip_streak"] = state.get("skip_streak", 0) + 1
                if not from_queue_select and gen == state["play_generation"] and state["skip_streak"] <= 6:
                    asyncio.create_task(self.on_track_finished(guild_id, gen))
            finally:
                if gen == state["play_generation"]:
                    state["switching_track"] = False

    async def on_track_finished(self, guild_id: int, expected_gen: int | None = None):
        state = self._state(guild_id)
        if expected_gen is not None and state.get("play_generation") != expected_gen:
            return
        guild = self.get_guild(guild_id)
        if not guild or not guild.voice_client or not guild.voice_client.is_connected():
            return
        if state["loop"] and state.get("current"):
            await self.play_item(guild_id, state["current"])
            return
        if state["queue"]:
            next_item = state["queue"].pop(0)
            await self.play_item(guild_id, next_item)
            return
        state["current"] = None
        state["skip_streak"] = 0
        await self.render_panel(
            guild_id,
            voice_channel=guild.voice_client.channel,
            note="انتهى التشغيل",
            delete_old=True,
        )

    async def replace_search_queue(self, guild_id, query, voice_channel=None):
        results = await asyncio.to_thread(soundcloud_search, query)
        if not results:
            raise RuntimeError("لم أجد نتائج مناسبة في SoundCloud.")
        state = self._state(guild_id)
        state["queue"] = list(results)
        state["skip_streak"] = 0
        if voice_channel is not None:
            state["panel_voice_channel_id"] = voice_channel.id

        guild = self.get_guild(guild_id)
        if guild:
            vc = guild.voice_client
            if (not vc or not vc.is_connected()) and voice_channel:
                vc = await self.connect_vc(guild, voice_channel)
            if vc and vc.is_connected():
                first_item = state["queue"].pop(0)
                await self.play_item(guild_id, first_item)
                return results
        await self.render_panel(guild_id, voice_channel=voice_channel, delete_old=True)
        return results


class SummonView(discord.ui.View):
    def __init__(self, child):
        super().__init__(timeout=None)
        self.child = child

    @discord.ui.button(
        label="استدعاء بوت الموسيقى",
        style=discord.ButtonStyle.secondary,
        custom_id="music:summon",
    )
    async def summon_button(self, button, interaction):
        member = interaction.user
        if not member.voice or not isinstance(member.voice.channel, discord.VoiceChannel):
            await interaction.response.send_message("ادخل روم صوتي أولاً.", ephemeral=True)
            return
        if not self.child.is_ready():
            await interaction.response.send_message("بوت الموسيقى لسه ما جاهز.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            await self.child.summon(interaction.guild, member.voice.channel, interaction.channel)
            await interaction.followup.send("تم استدعاء بوت الموسيقى.", ephemeral=True)
        except Exception as exc:
            print(f"[SUMMON ERROR] {exc}", flush=True)
            await interaction.followup.send(f"تعذر الاستدعاء: `{exc}`", ephemeral=True)


class SearchModal(discord.ui.Modal):
    def __init__(self, bot, guild_id):
        super().__init__(title="البحث في SoundCloud")
        self.bot = bot
        self.guild_id = guild_id
        self.query = discord.ui.InputText(
            label="اسم الأغنية أو الفنان أو رابط Spotify",
            placeholder="",
        )
        self.add_item(self.query)

    async def callback(self, interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            guild_id = interaction.guild.id if interaction.guild else self.guild_id
            voice_ch = interaction.user.voice.channel if interaction.user.voice else None
            results = await self.bot.replace_search_queue(
                guild_id,
                self.query.value,
                voice_channel=voice_ch,
            )
            text = "\n".join(
                f"{i + 1}. {x['title']} — {x['uploader']}"
                for i, x in enumerate(results[:8])
            )
            await interaction.followup.send("تم تحديث القائمة:\n" + text, ephemeral=True)
        except Exception as exc:
            await interaction.followup.send(f"تعذر البحث: `{exc}`", ephemeral=True)


class QueueSelect(discord.ui.Select):
    def __init__(self, bot, guild_id, items):
        self.bot = bot
        self.guild_id = guild_id
        self.items = items[:25]
        options = []
        for idx, item in enumerate(self.items):
            label = f"{idx + 1}. {item['title']}"[:100]
            desc = (item.get("uploader") or "غير معروف")[:100]
            options.append(discord.SelectOption(label=label, description=desc, value=str(idx)))
        super().__init__(
            placeholder="اختر أغنية أو تلاوة للتشغيل الفوري",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction):
        guild_id = interaction.guild.id if interaction.guild else self.guild_id
        idx = int(self.values[0])
        state = self.bot._state(guild_id)
        if idx < 0 or idx >= len(state["queue"]):
            await interaction.response.send_message("القائمة تغيرت، افتحها مرة ثانية.", ephemeral=True)
            return
        chosen = state["queue"].pop(idx)
        await interaction.response.defer(ephemeral=True)
        await self.bot.play_item(guild_id, chosen, from_queue_select=True)
        await interaction.followup.send(f"جاري تشغيل: {chosen['title']}", ephemeral=True)


class QueueSelectView(discord.ui.View):
    def __init__(self, bot, guild_id, items):
        super().__init__(timeout=180)
        self.add_item(QueueSelect(bot, guild_id, items))


class PlayerView(discord.ui.View):
    def __init__(self, bot, guild_id):
        super().__init__(timeout=None)
        self.bot = bot
        self.guild_id = guild_id

    def _gid(self, interaction: discord.Interaction) -> int:
        return interaction.guild.id if interaction.guild else self.guild_id

    @discord.ui.button(label="بحث", style=discord.ButtonStyle.secondary, row=0, custom_id="player:search")
    async def search(self, button, interaction):
        await interaction.response.send_modal(SearchModal(self.bot, self._gid(interaction)))

    @discord.ui.button(label="تخطي", style=discord.ButtonStyle.secondary, row=0, custom_id="player:skip")
    async def skip(self, button, interaction):
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
            await interaction.response.send_message("تم التخطي.", ephemeral=True)
        else:
            await interaction.response.send_message("ما في تشغيل حالي.", ephemeral=True)

    @discord.ui.button(label="إيقاف مؤقت", style=discord.ButtonStyle.secondary, row=0, custom_id="player:pause")
    async def pause(self, button, interaction):
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and vc.is_playing():
            vc.pause()
            msg = "تم الإيقاف المؤقت."
        else:
            msg = "ما في تشغيل حالي."
        await interaction.response.send_message(msg, ephemeral=True)

    @discord.ui.button(label="استئناف", style=discord.ButtonStyle.secondary, row=0, custom_id="player:resume")
    async def resume(self, button, interaction):
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and vc.is_paused():
            vc.resume()
            msg = "تم الاستئناف."
        else:
            msg = "التشغيل غير متوقف مؤقتاً."
        await interaction.response.send_message(msg, ephemeral=True)

    @discord.ui.button(label="خفض الصوت", style=discord.ButtonStyle.secondary, row=1, custom_id="player:vol_down")
    async def down(self, button, interaction):
        gid = self._gid(interaction)
        s = self.bot._state(gid)
        s["volume"] = max(0.0, s["volume"] - 0.1)
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and vc.source and hasattr(vc.source, "volume"):
            vc.source.volume = s["volume"]
        await interaction.response.send_message(f"الصوت {int(s['volume'] * 100)}%", ephemeral=True)

    @discord.ui.button(label="رفع الصوت", style=discord.ButtonStyle.secondary, row=1, custom_id="player:vol_up")
    async def up(self, button, interaction):
        gid = self._gid(interaction)
        s = self.bot._state(gid)
        s["volume"] = min(1.0, s["volume"] + 0.1)
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and vc.source and hasattr(vc.source, "volume"):
            vc.source.volume = s["volume"]
        await interaction.response.send_message(f"الصوت {int(s['volume'] * 100)}%", ephemeral=True)

    @discord.ui.button(label="تكرار", style=discord.ButtonStyle.secondary, row=1, custom_id="player:loop")
    async def repeat(self, button, interaction):
        gid = self._gid(interaction)
        s = self.bot._state(gid)
        s["loop"] = not s["loop"]
        await interaction.response.send_message(f"التكرار {'مفعل' if s['loop'] else 'متوقف'}.", ephemeral=True)

    @discord.ui.button(label="قائمة الانتظار", style=discord.ButtonStyle.secondary, row=1, custom_id="player:queue")
    async def queue(self, button, interaction):
        gid = self._gid(interaction)
        s = self.bot._state(gid)
        items = s.get("queue") or []
        if not items:
            await interaction.response.send_message("قائمة الانتظار فارغة.", ephemeral=True)
            return
        embed = discord.Embed(title="قائمة الانتظار", color=0x1F2328)
        for item in items[:5]:
            if item.get("thumbnail"):
                embed.set_image(url=item["thumbnail"])
                break
        await interaction.response.send_message(embed=embed, view=QueueSelectView(self.bot, gid, items), ephemeral=True)

    @discord.ui.button(label="خروج", style=discord.ButtonStyle.secondary, row=2, custom_id="player:leave")
    async def leave(self, button, interaction):
        gid = self._gid(interaction)
        await self.bot.leave_guild(gid)
        await interaction.response.send_message("خرج البوت من الروم.", ephemeral=True)

    @discord.ui.button(label="تحديث اللوحة", style=discord.ButtonStyle.secondary, row=2, custom_id="player:refresh")
    async def refresh(self, button, interaction):
        gid = self._gid(interaction)
        await interaction.response.defer(ephemeral=True)
        vc_ch = interaction.guild.voice_client.channel if interaction.guild and interaction.guild.voice_client else None
        await self.bot.render_panel(gid, voice_channel=vc_ch, delete_old=True)
        await interaction.followup.send("تم تحديث اللوحة.", ephemeral=True)
