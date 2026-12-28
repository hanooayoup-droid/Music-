import asyncio
import json
import os
import time
import discord
from discord.ext import commands, tasks
import yt_dlp

intents = discord.Intents.default()
intents.guilds = True
intents.voice_states = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)

BOT_ROLE = os.environ.get("BOT_ROLE", "child").strip().lower()
BOT_INDEX = int(os.environ.get("BOT_INDEX", "0") or "0")
DISPATCH_CHANNEL_ID = int(os.environ.get("DISPATCH_CHANNEL_ID", "0") or "0")

YTDL_OPTS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "default_search": "ytsearch",
    "source_address": "0.0.0.0",
}
FFMPEG_OPTIONS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 -nostdin",
    "options": "-vn -af loudnorm=I=-14:TP=-1.5:LRA=11",
}
ytdl = yt_dlp.YoutubeDL(YTDL_OPTS)

guild_queues: dict[int, list[dict]] = {}
guild_current: dict[int, dict | None] = {}
guild_loops: dict[int, bool] = {}
guild_panels: dict[int, discord.Message] = {}
guild_panel_targets: dict[int, tuple[int, int]] = {}
seen_dispatches: set[str] = set()


async def safe_reply(interaction: discord.Interaction, text: str, ephemeral: bool = True):
    try:
        if not interaction.response.is_done():
            await interaction.response.send_message(text, ephemeral=ephemeral)
        else:
            await interaction.followup.send(text, ephemeral=ephemeral)
    except discord.HTTPException:
        pass


async def fetch_audio(query: str) -> dict:
    loop = asyncio.get_running_loop()
    data = await loop.run_in_executor(None, lambda: ytdl.extract_info(query, download=False))
    if "entries" in data and data["entries"]:
        data = data["entries"][0]
    return {"title": data.get("title", "مقطع صوتي"), "url": data["url"]}


def build_embed(guild: discord.Guild, vc: discord.VoiceChannel) -> discord.Embed:
    client_vc = guild.voice_client
    status = "متوقف مؤقتاً" if (client_vc and client_vc.is_paused()) else ("قيد التشغيل" if (client_vc and client_vc.is_playing()) else "جاهز")
    cur = guild_current.get(guild.id)
    emb = discord.Embed(
        title="لوحة التحكم الصوتية",
        description=f"**الروم:** {vc.mention}\n**الحالة:** {status}\n**المشغّل:** `{cur['title']}`" if cur else f"**الروم:** {vc.mention}\n**الحالة:** {status}",
        color=0x2B2623,
    )
    q = guild_queues.get(guild.id, [])
    if q:
        emb.add_field(name=f"القائمة ({len(q)})", value="\n".join(f"`{i+1}.` {x['title']}" for i, x in enumerate(q[:5])), inline=False)
    emb.set_footer(text=f"بوت #{BOT_INDEX}: {guild.me.display_name} • تحديث كل دقيقة")
    return emb


async def refresh_panel(guild: discord.Guild, vc: discord.VoiceChannel, tc: discord.abc.Messageable):
    emb = build_embed(guild, vc)
    view = ControlView(vc)
    msg = guild_panels.get(guild.id)
    if msg:
        try:
            await msg.edit(embed=emb, view=view)
            return
        except discord.NotFound:
            pass
    guild_panels[guild.id] = await tc.send(embed=emb, view=view)


async def play_next(guild: discord.Guild, vc: discord.VoiceChannel, tc: discord.abc.Messageable):
    client_vc = guild.voice_client
    if not client_vc or not client_vc.is_connected():
        return
    q = guild_queues.get(guild.id, [])
    if not q:
        guild_current[guild.id] = None
        await refresh_panel(guild, vc, tc)
        return
    track = q.pop(0)
    guild_current[guild.id] = track
    if guild_loops.get(guild.id, False):
        q.append(track)

    src = discord.FFmpegPCMAudio(track["url"], **FFMPEG_OPTIONS)

    def _after(err):
        if err:
            print(f"[Audio Error] {err}")
        asyncio.run_coroutine_threadsafe(play_next(guild, vc, tc), bot.loop)

    client_vc.play(src, after=_after)
    await refresh_panel(guild, vc, tc)


async def child_join(guild: discord.Guild, vc: discord.VoiceChannel, fallback_tc: discord.abc.Messageable):
    client_vc = guild.voice_client
    if client_vc and client_vc.is_connected():
        if client_vc.channel.id != vc.id:
            await client_vc.move_to(vc)
    else:
        await vc.connect(reconnect=True, self_deaf=True)

    guild_queues.setdefault(guild.id, [])
    tc = vc if vc.permissions_for(guild.me).send_messages else fallback_tc
    guild_panel_targets[guild.id] = (vc.id, tc.id)
    await refresh_panel(guild, vc, tc)


@tasks.loop(seconds=60)
async def auto_refresh():
    if BOT_ROLE != "child":
        return
    for gid, (vc_id, tc_id) in list(guild_panel_targets.items()):
        g = bot.get_guild(gid)
        if not g or not g.voice_client or not g.voice_client.is_connected():
            guild_panel_targets.pop(gid, None)
            continue
        vc = g.get_channel(vc_id)
        tc = g.get_channel(tc_id)
        if isinstance(vc, discord.VoiceChannel) and tc:
            try:
                await refresh_panel(g, vc, tc)
            except discord.HTTPException:
                pass


class ControlView(discord.ui.View):
    def __init__(self, vc: discord.VoiceChannel):
        super().__init__(timeout=None)
        self.vc = vc

    @discord.ui.button(label="إيقاف/استئناف", style=discord.ButtonStyle.secondary, emoji="⏯️")
    async def pause_resume(self, button: discord.ui.Button, interaction: discord.Interaction):
        client_vc = interaction.guild.voice_client
        if not client_vc:
            return await safe_reply(interaction, "غير متصل.")
        if client_vc.is_paused():
            client_vc.resume()
            await safe_reply(interaction, "تم الاستئناف.")
        elif client_vc.is_playing():
            client_vc.pause()
            await safe_reply(interaction, "تم الإيقاف.")
        else:
            await safe_reply(interaction, "لا يوجد تشغيل.")
        if interaction.channel:
            await refresh_panel(interaction.guild, self.vc, interaction.channel)

    @discord.ui.button(label="تخطي", style=discord.ButtonStyle.primary, emoji="⏭️")
    async def skip(self, button: discord.ui.Button, interaction: discord.Interaction):
        client_vc = interaction.guild.voice_client
        if client_vc and (client_vc.is_playing() or client_vc.is_paused()):
            client_vc.stop()
            await safe_reply(interaction, "تم التخطي.")
        else:
            await safe_reply(interaction, "لا يوجد مقطع.")

    @discord.ui.button(label="تكرار", style=discord.ButtonStyle.secondary, emoji="🔁")
    async def toggle_loop(self, button: discord.ui.Button, interaction: discord.Interaction):
        gid = interaction.guild.id
        guild_loops[gid] = not guild_loops.get(gid, False)
        await safe_reply(interaction, f"التكرار: **{'مفعّل' if guild_loops[gid] else 'متوقف'}**")

    @discord.ui.button(label="مغادرة", style=discord.ButtonStyle.danger, emoji="⏏️")
    async def leave(self, button: discord.ui.Button, interaction: discord.Interaction):
        gid = interaction.guild.id
        guild_queues[gid] = []
        guild_current.pop(gid, None)
        guild_panel_targets.pop(gid, None)
        if interaction.guild.voice_client:
            await interaction.guild.voice_client.disconnect()
        msg = guild_panels.pop(gid, None)
        if msg:
            try:
                await msg.delete()
            except discord.HTTPException:
                pass
        await safe_reply(interaction, "تمت المغادرة.")


class EntryView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="إدخال", style=discord.ButtonStyle.success, custom_id="voice_join_btn", emoji="🎧")
    async def join_btn(self, button: discord.ui.Button, interaction: discord.Interaction):
        if BOT_ROLE != "parent":
            return
        member = interaction.user
        if not isinstance(member, discord.Member) or not member.voice or not member.voice.channel:
            return await safe_reply(interaction, "ادخل روم صوتي أولاً.")
        vc = member.voice.channel
        if not isinstance(vc, discord.VoiceChannel):
            return await safe_reply(interaction, "غير مدعوم.")

        await safe_reply(interaction, f"جاري استدعاء مشغّل إلى {vc.mention}...")
        ch = interaction.guild.get_channel(DISPATCH_CHANNEL_ID) if DISPATCH_CHANNEL_ID else None
        if isinstance(ch, discord.TextChannel):
            payload = {"id": str(interaction.id), "guild_id": interaction.guild.id, "vc_id": vc.id, "tc_id": interaction.channel.id if interaction.channel else vc.id, "ts": int(time.time())}
            await ch.send(f"DISPATCH:{json.dumps(payload)}")


@bot.command(name="panel")
async def panel_cmd(ctx: commands.Context):
    if BOT_ROLE != "parent":
        return
    emb = discord.Embed(title="لوحة الميوزك", description="اضغط **إدخال** ليدخل بوت صوتي إلى رومك.", color=0x1F1F22)
    await ctx.send(embed=emb, view=EntryView())


@bot.command(name="play")
async def play_cmd(ctx: commands.Context, *, query: str):
    if BOT_ROLE != "child":
        return
    if not ctx.author.voice or not ctx.author.voice.channel:
        return await ctx.reply("ادخل روم صوتي أولاً.")
    vc = ctx.author.voice.channel
    await child_join(ctx.guild, vc, ctx.channel)
    track = await fetch_audio(query)
    guild_queues.setdefault(ctx.guild.id, []).append(track)
    tc = vc if vc.permissions_for(ctx.guild.me).send_messages else ctx.channel
    client_vc = ctx.guild.voice_client
    if client_vc and not client_vc.is_playing() and not client_vc.is_paused():
        await play_next(ctx.guild, vc, tc)
    else:
        await refresh_panel(ctx.guild, vc, tc)


@bot.event
async def on_message(message: discord.Message):
    if BOT_ROLE == "child" and DISPATCH_CHANNEL_ID and message.channel.id == DISPATCH_CHANNEL_ID and message.content.startswith("DISPATCH:"):
        try:
            data = json.loads(message.content.removeprefix("DISPATCH:"))
            did = str(data.get("id", ""))
            if not did or did in seen_dispatches:
                return
            seen_dispatches.add(did)
            guild = bot.get_guild(int(data["guild_id"]))
            if not guild:
                return
            vc = guild.get_channel(int(data["vc_id"]))
            tc = guild.get_channel(int(data["tc_id"])) or vc
            if not isinstance(vc, discord.VoiceChannel):
                return
            client_vc = guild.voice_client
            if client_vc and client_vc.is_connected() and client_vc.channel.id != vc.id and BOT_INDEX != 2:
                return
            await child_join(guild, vc, tc)
        except Exception as e:
            print(f"[Dispatch Error] {e}")
        return
    await bot.process_commands(message)


@bot.event
async def on_ready():
    bot.add_view(EntryView())
    if BOT_ROLE == "child" and not auto_refresh.is_running():
        auto_refresh.start()
    print(f"Ready: {bot.user} | role={BOT_ROLE} | idx={BOT_INDEX}")


bot.run(os.environ["DISCORD_BOT_TOKEN"])
