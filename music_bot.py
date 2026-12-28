import asyncio
import ctypes.util
import importlib.util
import json
import subprocess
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


def _is_song_item(item: dict) -> bool:
    url = (item.get("webpage_url") or item.get("url") or "").lower()
    if not url or any(p in url for p in BLOCKED_URL_PARTS):
        return False

    title = (item.get("title") or "").lower()
    if any(w in title for w in BLOCKED_WORDS):
        return False

    duration = item.get("duration")
    if isinstance(duration, (int, float)) and duration > 720:
        return False

    return True


def _run_sc_search(query: str, limit: int = 20):
    p = subprocess.run(
        [
            "yt-dlp",
            "--dump-single-json",
            "--flat-playlist",
            "--no-warnings",
            "--playlist-end",
            str(limit),
            f"scsearch{limit}:{query}",
        ],
        capture_output=True,
        text=True,
        timeout=45,
    )
    if p.returncode != 0 or not p.stdout.strip():
        return []
    data = json.loads(p.stdout)
    results = []
    seen_urls = set()
    for item in data.get("entries") or []:
        if not item or not _is_song_item(item):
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
    q = query.strip()
    variants = [q]
    q_low = q.lower()
    if any(k in q_low for k in ("سوداني", "sudan", "حقيبة", "تمبور")):
        variants.append(f"{q} sudanese")
    elif any(k in q_low for k in ("مصري", "مهرجان", "شعبي")):
        variants.append(f"{q} egyptian")
    elif any(k in q_low for k in ("سعودي", "شيلة", "جلسات")):
        variants.append(f"{q} saudi")

    combined = []
    seen = set()
    last_err = None
    for v in variants:
        try:
            items = _run_sc_search(v, limit=20)
            for it in items:
                if it["url"] not in seen:
                    seen.add(it["url"])
                    combined.append(it)
            if len(combined) >= 15:
                break
        except Exception as exc:
            last_err = exc

    if not combined and last_err:
        raise RuntimeError(str(last_err)[-500:])
    return combined[:25]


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
        timeout=45,
    )
    err = (p.stderr or "").strip()
    if "DRM protected" in err or p.returncode != 0 or not p.stdout.strip():
        raise RuntimeError((err or "Could not resolve audio stream")[-500:])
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
        "panel_task": None,
        "idle_task": None,
    }


class MusicBot(commands.Bot):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.parent_bot = None
        self.players = {}
        self._views_registered = False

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
        if member.bot:
            return
        guild = member.guild
        vc = guild.voice_client
        if not vc or not vc.is_connected() or not vc.channel:
            return
        channel = vc.channel
        if before.channel != channel and after.channel != channel:
            return
        state = self.players.get(guild.id)
        if state and state.get("idle_task") and not state["idle_task"].done():
            state["idle_task"].cancel()
        if state is not None:
            state["idle_task"] = asyncio.create_task(self._check_empty_after_delay(guild.id, channel.id))

    async def _check_empty_after_delay(self, guild_id: int, channel_id: int):
        try:
            await asyncio.sleep(3)
            guild = self.get_guild(guild_id)
            if not guild or not guild.voice_client:
                return
            vc = guild.voice_client
            if not vc.is_connected() or not vc.channel or vc.channel.id != channel_id:
                return
            humans = [m for m in vc.channel.members if not m.bot]
            if not humans:
                await self.leave_guild(guild_id)
        except asyncio.CancelledError:
            return

    async def leave_guild(self, guild_id: int):
        state = self.players.get(guild_id)
        if state:
            for key in ("panel_task", "idle_task"):
                task = state.get(key)
                if task and not task.done():
                    task.cancel()
                state[key] = None
            state["queue"].clear()
            state["current"] = None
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
            await vc.disconnect(force=True)

    async def connect_vc(self, guild, channel):
        load_opus()
        guild = self.get_guild(guild.id)
        channel = guild.get_channel(channel.id)
        existing = guild.voice_client
        if existing and existing.is_connected():
            if existing.channel != channel:
                await existing.move_to(channel)
            return existing
        return await channel.connect(timeout=25, reconnect=True)

    async def _delete_old_panel(self, state):
        old_msg = state.get("panel_message")
        state["panel_message"] = None
        if old_msg:
            try:
                await old_msg.delete()
            except Exception:
                pass

    def _get_voice_chat_channel(self, guild, state):
        vc_id = state.get("panel_voice_channel_id")
        if vc_id:
            ch = guild.get_channel(vc_id)
            if ch:
                return ch
        if guild.voice_client and guild.voice_client.channel:
            return guild.voice_client.channel
        return None

    async def render_panel(self, guild_id: int, voice_channel=None, note=None, delete_old: bool = True):
        state = self.players.setdefault(guild_id, new_state())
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

    def _start_panel_loop(self, guild_id: int):
        state = self.players.setdefault(guild_id, new_state())
        task = state.get("panel_task")
        if task and not task.done():
            task.cancel()

        async def _loop():
            while True:
                await asyncio.sleep(60)
                guild = self.get_guild(guild_id)
                vc = guild.voice_client if guild else None
                if not guild or not vc or not vc.is_connected():
                    break
                humans = [m for m in vc.channel.members if not m.bot] if vc.channel else []
                if not humans:
                    await self.leave_guild(guild_id)
                    break
                try:
                    await self.render_panel(guild_id, voice_channel=vc.channel, delete_old=True)
                except asyncio.CancelledError:
                    break
                except Exception as exc:
                    print(f"[PANEL LOOP ERROR] {exc}", flush=True)

        state["panel_task"] = asyncio.create_task(_loop())

    async def play_tone(self, guild, channel):
        vc = await self.connect_vc(guild, channel)
        if vc.is_playing():
            vc.stop()
        src = discord.FFmpegPCMAudio(
            "sine=frequency=440:duration=5",
            before_options="-f lavfi",
            options="-vn -loglevel warning",
        )

        def after(error):
            print(f"[TONE DONE] err={error}", flush=True)

        vc.play(src, after=after)

    async def summon(self, guild, channel, text_channel=None):
        vc = await self.connect_vc(guild, channel)
        state = self.players.setdefault(guild.id, new_state())
        await self.render_panel(
            guild.id,
            voice_channel=channel,
            note="متصل بالروم ومستعد للتشغيل",
            delete_old=True,
        )
        self._start_panel_loop(guild.id)
        humans = [m for m in channel.members if not m.bot]
        if not humans:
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

    async def play_item(self, guild_id: int, item: dict):
        state = self.players.setdefault(guild_id, new_state())
        guild = self.get_guild(guild_id)
        if not guild or not guild.voice_client:
            return
        state["current"] = item
        if guild.voice_client.is_playing() or guild.voice_client.is_paused():
            guild.voice_client.stop()
        try:
            stream = await asyncio.to_thread(resolve_stream, item["url"])
            source = discord.PCMVolumeTransformer(
                discord.FFmpegPCMAudio(
                    stream,
                    before_options="-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
                    options="-vn -loglevel warning",
                ),
                volume=state["volume"],
            )

            def after(error):
                if error:
                    print(f"[VOICE ERROR] {error}", flush=True)
                fut = asyncio.run_coroutine_threadsafe(self.play_next(guild_id), self.loop)
                try:
                    fut.result()
                except Exception as exc:
                    print(f"[NEXT ERROR] {exc}", flush=True)

            guild.voice_client.play(source, after=after)
            print(f"[PLAYING] {item['title']}", flush=True)
            vc_ch = guild.voice_client.channel
            await self.render_panel(guild_id, voice_channel=vc_ch, delete_old=True)
        except Exception as exc:
            err_msg = str(exc)
            if "DRM protected" in err_msg:
                print(f"[SKIP DRM] {item['title']} | {item['url']}", flush=True)
            else:
                print(f"[PLAY ERROR] {exc}", flush=True)
            state["current"] = None
            await self.play_next(guild_id)

    async def play_next(self, guild_id):
        state = self.players.get(guild_id)
        guild = self.get_guild(guild_id)
        print(f"[NEXT] queue={len(state['queue']) if state else None}", flush=True)
        if not state or not guild or not guild.voice_client:
            return
        if state["loop"] and state.get("current"):
            item = state["current"]
        elif state["queue"]:
            item = state["queue"].pop(0)
        else:
            state["current"] = None
            await self.render_panel(guild_id, voice_channel=guild.voice_client.channel, delete_old=True)
            return
        await self.play_item(guild_id, item)

    async def replace_search_queue(self, guild_id, query, voice_channel=None):
        results = await asyncio.to_thread(soundcloud_search, query)
        if not results:
            raise RuntimeError("لم أجد نتائج صوتية مناسبة في SoundCloud.")
        state = self.players.setdefault(guild_id, new_state())
        state["queue"] = list(results)
        if voice_channel is not None:
            state["panel_voice_channel_id"] = voice_channel.id

        guild = self.get_guild(guild_id)
        if guild and guild.voice_client:
            await self.play_next(guild_id)
        else:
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
            label="اسم الأغنية أو الفنان",
            placeholder="مثال: سولجا، عربي، إنجليزي، سوداني، سعودي، مصري",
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
                for i, x in enumerate(results[:10])
            )
            await interaction.followup.send(
                "تم استبدال قائمة الانتظار بنتائج البحث الجديد:\n" + text,
                ephemeral=True,
            )
        except Exception as exc:
            await interaction.followup.send(f"فشل البحث أو التشغيل: `{exc}`", ephemeral=True)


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
            placeholder="اختر أغنية من قائمة الانتظار للتشغيل وعرض غلافها",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction):
        guild_id = interaction.guild.id if interaction.guild else self.guild_id
        idx = int(self.values[0])
        state = self.bot.players.setdefault(guild_id, new_state())
        if idx < 0 or idx >= len(state["queue"]):
            await interaction.response.send_message("القائمة تغيرت، افتح قائمة الانتظار مرة ثانية.", ephemeral=True)
            return
        chosen = state["queue"].pop(idx)
        await interaction.response.defer(ephemeral=True)
        await self.bot.play_item(guild_id, chosen)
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

    def state(self, guild_id: int):
        return self.bot.players.setdefault(guild_id, new_state())

    @discord.ui.button(label="بحث", style=discord.ButtonStyle.secondary, row=0, custom_id="player:search")
    async def search(self, button, interaction):
        await interaction.response.send_modal(SearchModal(self.bot, self._gid(interaction)))

    @discord.ui.button(label="تخطي", style=discord.ButtonStyle.secondary, row=0, custom_id="player:skip")
    async def skip(self, button, interaction):
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
            await interaction.response.send_message("تم تخطي الأغنية.", ephemeral=True)
        else:
            await interaction.response.send_message("ما في أغنية شغالة.", ephemeral=True)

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
        s = self.state(gid)
        s["volume"] = max(0.0, s["volume"] - 0.1)
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and vc.source and hasattr(vc.source, "volume"):
            vc.source.volume = s["volume"]
        await interaction.response.send_message(f"الصوت {int(s['volume'] * 100)}%", ephemeral=True)

    @discord.ui.button(label="رفع الصوت", style=discord.ButtonStyle.secondary, row=1, custom_id="player:vol_up")
    async def up(self, button, interaction):
        gid = self._gid(interaction)
        s = self.state(gid)
        s["volume"] = min(1.0, s["volume"] + 0.1)
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and vc.source and hasattr(vc.source, "volume"):
            vc.source.volume = s["volume"]
        await interaction.response.send_message(f"الصوت {int(s['volume'] * 100)}%", ephemeral=True)

    @discord.ui.button(label="تكرار", style=discord.ButtonStyle.secondary, row=1, custom_id="player:loop")
    async def repeat(self, button, interaction):
        gid = self._gid(interaction)
        s = self.state(gid)
        s["loop"] = not s["loop"]
        await interaction.response.send_message(f"التكرار {'مفعل' if s['loop'] else 'متوقف'}.", ephemeral=True)

    @discord.ui.button(label="قائمة الانتظار", style=discord.ButtonStyle.secondary, row=1, custom_id="player:queue")
    async def queue(self, button, interaction):
        gid = self._gid(interaction)
        s = self.state(gid)
        items = s.get("queue") or []
        if not items:
            await interaction.response.send_message("قائمة الانتظار فارغة.", ephemeral=True)
            return
        embed = discord.Embed(title="قائمة الانتظار", color=0x1F2328)
        for item in items[:5]:
            if item.get("thumbnail"):
                embed.set_image(url=item["thumbnail"])
                break
        view = QueueSelectView(self.bot, gid, items)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @discord.ui.button(label="خروج", style=discord.ButtonStyle.secondary, row=2, custom_id="player:leave")
    async def leave(self, button, interaction):
        gid = self._gid(interaction)
        await self.bot.leave_guild(gid)
        await interaction.response.send_message("خرج بوت الموسيقى من الروم.", ephemeral=True)

    @discord.ui.button(label="تحديث اللوحة", style=discord.ButtonStyle.secondary, row=2, custom_id="player:refresh")
    async def refresh(self, button, interaction):
        gid = self._gid(interaction)
        await interaction.response.defer(ephemeral=True)
        vc_ch = interaction.guild.voice_client.channel if interaction.guild and interaction.guild.voice_client else None
        await self.bot.render_panel(gid, voice_channel=vc_ch, delete_old=True)
        await interaction.followup.send("تم تحديث اللوحة.", ephemeral=True)
