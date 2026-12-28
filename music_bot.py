import asyncio
import ctypes.util
import importlib.util
import json
import subprocess
import discord
from discord.ext import commands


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


def soundcloud_search(query: str):
    p = subprocess.run(
        ["yt-dlp", "--dump-single-json", "--flat-playlist", "--no-warnings",
         "--playlist-end", "5", f"scsearch5:{query}"],
        capture_output=True, text=True, timeout=45,
    )
    if p.returncode != 0 or not p.stdout.strip():
        raise RuntimeError((p.stderr or "SoundCloud search returned no results")[-500:])
    data = json.loads(p.stdout)
    results = []
    for item in data.get("entries") or []:
        if not item:
            continue
        results.append({
            "title": item.get("title") or "Untitled",
            "url": item.get("webpage_url") or item.get("url"),
            "thumbnail": item.get("thumbnail"),
            "duration": item.get("duration"),
            "uploader": item.get("uploader") or item.get("channel") or "Unknown artist",
        })
    return results


def resolve_stream(url: str):
    p = subprocess.run(
        ["yt-dlp", "-f", "bestaudio/best", "-g", "--no-playlist", url],
        capture_output=True, text=True, timeout=45,
    )
    if p.returncode != 0 or not p.stdout.strip():
        raise RuntimeError((p.stderr or "Could not resolve audio stream")[-500:])
    return p.stdout.strip().splitlines()[0]


def fmt_time(seconds):
    if not seconds:
        return "غير معروف"
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def new_state():
    return {"queue": [], "current": None, "volume": 0.5, "loop": False}


class MusicBot(commands.Bot):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.parent_bot = None
        self.players = {}

    async def on_ready(self):
        print(
            f"[MUSIC READY] {self.user} | py-cord={discord.__version__} "
            f"opus={load_opus()} davey={importlib.util.find_spec('davey') is not None}",
            flush=True,
        )

    async def connect_vc(self, guild, channel):
        load_opus()
        guild = self.get_guild(guild.id); channel = guild.get_channel(channel.id); existing = guild.voice_client
        if existing and existing.is_connected():
            if existing.channel != channel:
                await existing.move_to(channel)
            return existing
        return await channel.connect(timeout=25, reconnect=True)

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

    async def summon(self, guild, channel, text_channel):
        vc = await self.connect_vc(guild, channel)
        state = self.players.setdefault(guild.id, new_state())
        await text_channel.send(
            embed=self.make_embed(state, "متصل بالروم ومستعد للتشغيل"),
            view=PlayerView(self, guild.id),
        )
        return vc

    def make_embed(self, state, note=None):
        item = state.get("current")
        title = item["title"] if item else "لا توجد أغنية قيد التشغيل"
        desc = f"**{title}**"
        if item:
            desc += f"\nالفنان: {item.get('uploader', 'غير معروف')}\nالمدة: {fmt_time(item.get('duration'))}"
            if item.get("url"):
                desc += f"\n[SoundCloud]({item['url']})"
        desc += f"\nالصوت: {int(state.get('volume', 0.5) * 100)}% | التكرار: {'مفعل' if state.get('loop') else 'متوقف'}"
        if note:
            desc += f"\n\n{note}"
        embed = discord.Embed(title="🎵 مشغل الموسيقى", description=desc, color=0xF26B38)
        if item and item.get("thumbnail"):
            embed.set_thumbnail(url=item["thumbnail"])
        queue = state.get("queue", [])
        if queue:
            embed.add_field(
                name="التالي",
                value="\n".join(f"{i + 1}. {x['title']}" for i, x in enumerate(queue[:5])),
                inline=False,
            )
        return embed

    async def play_next(self, guild_id):
        state = self.players.get(guild_id)
        guild = self.get_guild(guild_id); print(f"[NEXT] queue={len(state['queue']) if state else None}", flush=True)
        if not state or not guild or not guild.voice_client:
            return
        if state["loop"] and state.get("current"):
            item = state["current"]
        elif state["queue"]:
            item = state["queue"].pop(0)
            state["current"] = item
        else:
            state["current"] = None
            return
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
            state["current"] = item
            print(f"[PLAYING] {item['title']}", flush=True)
        except Exception as exc:
            print(f"[PLAY ERROR] {exc}", flush=True)
            state["current"] = None
            await self.play_next(guild_id)

    async def enqueue_search(self, guild_id, query):
        results = await asyncio.to_thread(soundcloud_search, query)
        if not results:
            raise RuntimeError("لم أجد نتائج في SoundCloud.")
        state = self.players.setdefault(guild_id, new_state())
        state["queue"].extend(results)
        guild = self.get_guild(guild_id); print(f"[SEARCH] guild={bool(guild)} vc={bool(guild and guild.voice_client)} playing={guild.voice_client.is_playing() if guild and guild.voice_client else None}", flush=True)
        if guild and guild.voice_client and not guild.voice_client.is_playing():
            await self.play_next(guild_id)
        return results


class SummonView(discord.ui.View):
    def __init__(self, child):
        super().__init__(timeout=None)
        self.child = child

    @discord.ui.button(label="استدعاء بوت الموسيقى", emoji="🎧", style=discord.ButtonStyle.success, custom_id="music:summon")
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
        self.query = discord.ui.InputText(label="اسم الأغنية أو الفنان", placeholder="اكتب اسم الأغنية")
        self.add_item(self.query)

    async def callback(self, interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            results = await self.bot.enqueue_search(self.guild_id, self.query.value)
            text = "\n".join(f"{i + 1}. **{x['title']}** — {x['uploader']}" for i, x in enumerate(results[:5]))
            await interaction.followup.send("أضفت نتائج البحث إلى قائمة الانتظار:\n" + text, ephemeral=True)
        except Exception as exc:
            await interaction.followup.send(f"فشل البحث أو التشغيل: `{exc}`", ephemeral=True)


class PlayerView(discord.ui.View):
    def __init__(self, bot, guild_id):
        super().__init__(timeout=None)
        self.bot = bot
        self.guild_id = guild_id

    def state(self):
        return self.bot.players.setdefault(self.guild_id, new_state())

    @discord.ui.button(label="بحث", emoji="🔎", style=discord.ButtonStyle.primary, row=0)
    async def search(self, button, interaction):
        await interaction.response.send_modal(SearchModal(self.bot, self.guild_id))

    @discord.ui.button(label="تخطي", emoji="⏭️", style=discord.ButtonStyle.secondary, row=0)
    async def skip(self, button, interaction):
        vc = interaction.guild.voice_client
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
            await interaction.response.send_message("تم تخطي الأغنية.", ephemeral=True)
        else:
            await interaction.response.send_message("ما في أغنية شغالة.", ephemeral=True)

    @discord.ui.button(label="إيقاف مؤقت", emoji="⏸️", style=discord.ButtonStyle.secondary, row=0)
    async def pause(self, button, interaction):
        vc = interaction.guild.voice_client
        if vc and vc.is_playing():
            vc.pause()
            msg = "تم الإيقاف المؤقت."
        else:
            msg = "ما في تشغيل حالي."
        await interaction.response.send_message(msg, ephemeral=True)

    @discord.ui.button(label="استئناف", emoji="▶️", style=discord.ButtonStyle.secondary, row=0)
    async def resume(self, button, interaction):
        vc = interaction.guild.voice_client
        if vc and vc.is_paused():
            vc.resume()
            msg = "تم الاستئناف."
        else:
            msg = "التشغيل غير متوقف مؤقتاً."
        await interaction.response.send_message(msg, ephemeral=True)

    @discord.ui.button(label="خفض الصوت", emoji="🔉", style=discord.ButtonStyle.secondary, row=1)
    async def down(self, button, interaction):
        s = self.state()
        s["volume"] = max(0.0, s["volume"] - 0.1)
        vc = interaction.guild.voice_client
        if vc and vc.source and hasattr(vc.source, "volume"):
            vc.source.volume = s["volume"]
        await interaction.response.send_message(f"الصوت {int(s['volume'] * 100)}%", ephemeral=True)

    @discord.ui.button(label="رفع الصوت", emoji="🔊", style=discord.ButtonStyle.secondary, row=1)
    async def up(self, button, interaction):
        s = self.state()
        s["volume"] = min(1.0, s["volume"] + 0.1)
        vc = interaction.guild.voice_client
        if vc and vc.source and hasattr(vc.source, "volume"):
            vc.source.volume = s["volume"]
        await interaction.response.send_message(f"الصوت {int(s['volume'] * 100)}%", ephemeral=True)

    @discord.ui.button(label="تكرار", emoji="🔁", style=discord.ButtonStyle.secondary, row=1)
    async def repeat(self, button, interaction):
        s = self.state()
        s["loop"] = not s["loop"]
        await interaction.response.send_message(f"التكرار {'مفعل' if s['loop'] else 'متوقف'}.", ephemeral=True)

    @discord.ui.button(label="قائمة الانتظار", emoji="📜", style=discord.ButtonStyle.secondary, row=1)
    async def queue(self, button, interaction):
        s = self.state()
        lines = [f"{i + 1}. {x['title']}" for i, x in enumerate(s["queue"][:15])]
        await interaction.response.send_message("\n".join(lines) if lines else "قائمة الانتظار فارغة.", ephemeral=True)

    @discord.ui.button(label="خروج", emoji="⏹️", style=discord.ButtonStyle.danger, row=2)
    async def leave(self, button, interaction):
        vc = interaction.guild.voice_client
        if vc:
            vc.stop()
            await vc.disconnect(force=True)
        await interaction.response.send_message("خرج بوت الموسيقى من الروم.", ephemeral=True)

    @discord.ui.button(label="تحديث اللوحة", emoji="🔄", style=discord.ButtonStyle.secondary, row=2)
    async def refresh(self, button, interaction):
        await interaction.response.edit_message(embed=self.bot.make_embed(self.state()), view=self)
