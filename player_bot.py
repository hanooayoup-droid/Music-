import asyncio
import os
import discord
from discord.ext import commands, tasks
import yt_dlp

intents = discord.Intents.default()
intents.guilds = True
intents.voice_states = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)

BOT_ROLE = os.environ.get("BOT_ROLE", "player").strip().lower()  # "panel" أو "player"
PLAYER_BOT_ID = int(os.environ.get("PLAYER_BOT_ID", "0") or "0")

YTDL_OPTS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "default_search": "ytsearch",
    "source_address": "0.0.0.0",
}

FFMPEG_BEFORE = (
    "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 "
    "-nostdin"
)
FFMPEG_OPTIONS = {
    "before_options": FFMPEG_BEFORE,
    "options": "-vn -af loudnorm=I=-14:TP=-1.5:LRA=11",
}

ytdl = yt_dlp.YoutubeDL(YTDL_OPTS)

guild_queues: dict[int, list[dict]] = {}
guild_current: dict[int, dict | None] = {}
guild_loops: dict[int, bool] = {}
guild_panels: dict[int, discord.Message] = {}
guild_panel_targets: dict[int, tuple[int, int]] = {}  # guild_id -> (voice_channel_id, text_channel_id)


async def fetch_audio(query: str) -> dict:
    loop = asyncio.get_running_loop()
    data = await loop.run_in_executor(None, lambda: ytdl.extract_info(query, download=False))
    if "entries" in data and data["entries"]:
        data = data["entries"][0]
    return {
        "title": data.get("title", "مقطع صوتي"),
        "url": data["url"],
        "webpage_url": data.get("webpage_url", ""),
    }


def build_panel_embed(guild: discord.Guild, current: dict | None, voice_channel: discord.VoiceChannel) -> discord.Embed:
    vc: discord.VoiceClient | None = guild.voice_client
    if vc and vc.is_paused():
        state = "متوقف مؤقتاً"
    elif vc and vc.is_playing():
        state = "قيد التشغيل"
    else:
        state = "جاهز للتشغيل"

    title_txt = f"`{current['title']}`" if current else "لا يوجد مقطع حالياً"
    embed = discord.Embed(
        title="لوحة التحكم الصوتية",
        description=(
            f"**الروم:** {voice_channel.mention}\n"
            f"**الحالة:** {state}\n"
            f"**المشغّل الحالي:** {title_txt}"
        ),
        color=0x2B2623,
    )
    queue = guild_queues.get(guild.id, [])
    if queue:
        preview = "\n".join(f"`{i+1}.` {item['title']}" for i, item in enumerate(queue[:5]))
        embed.add_field(name=f"قائمة الانتظار ({len(queue)})", value=preview, inline=False)
    embed.set_footer(text=f"المشغّل: {guild.me.display_name} • تحديث تلقائي كل دقيقة")
    return embed


async def refresh_panel(
    guild: discord.Guild,
    current: dict | None,
    voice_channel: discord.VoiceChannel,
    text_channel: discord.abc.Messageable,
):
    embed = build_panel_embed(guild, current, voice_channel)
    view = ControlPanelView(voice_channel)
    msg = guild_panels.get(guild.id)
    if msg:
        try:
            await msg.edit(embed=embed, view=view)
            return
        except discord.NotFound:
            pass
    guild_panels[guild.id] = await text_channel.send(embed=embed, view=view)


async def play_next(guild: discord.Guild, text_channel: discord.abc.Messageable, voice_channel: discord.VoiceChannel):
    vc: discord.VoiceClient | None = guild.voice_client
    if not vc or not vc.is_connected():
        return

    queue = guild_queues.get(guild.id, [])
    if not queue:
        guild_current[guild.id] = None
        await refresh_panel(guild, None, voice_channel, text_channel)
        return

    track = queue.pop(0)
    guild_current[guild.id] = track
    if guild_loops.get(guild.id, False):
        queue.append(track)

    source = discord.FFmpegPCMAudio(track["url"], **FFMPEG_OPTIONS)

    def _after(error: Exception | None):
        if error:
            print(f"[Audio Error] {guild.id}: {error}")
        fut = asyncio.run_coroutine_threadsafe(
            play_next(guild, text_channel, voice_channel), bot.loop
        )
        try:
            fut.result()
        except Exception as exc:
            print(f"[Queue Error] {guild.id}: {exc}")

    vc.play(source, after=_after)
    await refresh_panel(guild, track, voice_channel, text_channel)


@tasks.loop(seconds=60)
async def auto_refresh_panels():
    if BOT_ROLE != "player":
        return
    for guild_id, (vc_id, tc_id) in list(guild_panel_targets.items()):
        guild = bot.get_guild(guild_id)
        if not guild or not guild.voice_client or not guild.voice_client.is_connected():
            guild_panel_targets.pop(guild_id, None)
            continue
        vc = guild.get_channel(vc_id)
        tc = guild.get_channel(tc_id)
        if isinstance(vc, discord.VoiceChannel) and tc:
            try:
                await refresh_panel(guild, guild_current.get(guild_id), vc, tc)
            except Exception as exc:
                print(f"[Panel Refresh Error] {guild_id}: {exc}")


class ControlPanelView(discord.ui.View):
    def __init__(self, voice_channel: discord.VoiceChannel):
        super().__init__(timeout=None)
        self.voice_channel = voice_channel

    @discord.ui.button(label="إيقاف / استئناف", style=discord.ButtonStyle.secondary, emoji="⏯️")
    async def pause_resume(self, button: discord.ui.Button, interaction: discord.Interaction):
        vc = interaction.guild.voice_client
        if not vc:
            return await interaction.response.send_message("المشغّل غير متصل بروم صوتي.", ephemeral=True)
        if vc.is_paused():
            vc.resume()
            await interaction.response.send_message("تم الاستئناف.", ephemeral=True)
        elif vc.is_playing():
            vc.pause()
            await interaction.response.send_message("تم الإيقاف المؤقت.", ephemeral=True)
        else:
            await interaction.response.send_message("لا يوجد مقطع قيد التشغيل.", ephemeral=True)
        text_ch = interaction.channel
        if text_ch:
            await refresh_panel(interaction.guild, guild_current.get(interaction.guild.id), self.voice_channel, text_ch)

    @discord.ui.button(label="تخطي", style=discord.ButtonStyle.primary, emoji="⏭️")
    async def skip(self, button: discord.ui.Button, interaction: discord.Interaction):
        vc = interaction.guild.voice_client
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
            await interaction.response.send_message("تم التخطي.", ephemeral=True)
        else:
            await interaction.response.send_message("لا يوجد مقطع لتخطيه.", ephemeral=True)

    @discord.ui.button(label="تكرار", style=discord.ButtonStyle.secondary, emoji="🔁")
    async def toggle_loop(self, button: discord.ui.Button, interaction: discord.Interaction):
        gid = interaction.guild.id
        guild_loops[gid] = not guild_loops.get(gid, False)
        state = "مفعّل" if guild_loops[gid] else "متوقف"
        await interaction.response.send_message(f"وضع التكرار الآن: **{state}**.", ephemeral=True)

    @discord.ui.button(label="مغادرة", style=discord.ButtonStyle.danger, emoji="⏏️")
    async def leave(self, button: discord.ui.Button, interaction: discord.Interaction):
        vc = interaction.guild.voice_client
        gid = interaction.guild.id
        guild_queues[gid] = []
        guild_current.pop(gid, None)
        guild_panel_targets.pop(gid, None)
        if vc:
            await vc.disconnect()
        msg = guild_panels.pop(gid, None)
        if msg:
            try:
                await msg.delete()
            except discord.HTTPException:
                pass
        await interaction.response.send_message("تمت المغادرة وتنظيف اللوحة.", ephemeral=True)


class JoinEntryView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="إدخال", style=discord.ButtonStyle.success, custom_id="voice_join_btn", emoji="🎧")
    async def join_button(self, button: discord.ui.Button, interaction: discord.Interaction):
        if BOT_ROLE != "player":
            return

        member = interaction.user
        if not isinstance(member, discord.Member) or not member.voice or not member.voice.channel:
            return await interaction.response.send_message(
                "ادخل روم صوتي أولاً ثم اضغط **إدخال**.", ephemeral=True
            )

        target_channel = member.voice.channel
        if not isinstance(target_channel, discord.VoiceChannel):
            return await interaction.response.send_message("هذا النوع من الرومات غير مدعوم.", ephemeral=True)

        await interaction.response.defer(ephemeral=True)

        vc = interaction.guild.voice_client
        if vc and vc.is_connected():
            if vc.channel.id != target_channel.id:
                await vc.move_to(target_channel)
        else:
            vc = await target_channel.connect(reconnect=True)

        guild_queues.setdefault(interaction.guild.id, [])
        panel_channel = target_channel if target_channel.permissions_for(interaction.guild.me).send_messages else interaction.channel
        guild_panel_targets[interaction.guild.id] = (target_channel.id, panel_channel.id)
        await refresh_panel(interaction.guild, guild_current.get(interaction.guild.id), target_channel, panel_channel)

        await interaction.followup.send(
            f"دخل المشغّل **{interaction.guild.me.display_name}** إلى {target_channel.mention} ونزّل لوحة التحكم.",
            ephemeral=True,
        )


@bot.command(name="panel")
@commands.has_permissions(manage_guild=True)
async def send_entry_panel(ctx: commands.Context):
    if BOT_ROLE != "panel":
        return

    player_mention = f"<@{PLAYER_BOT_ID}>" if PLAYER_BOT_ID else "بوت المشغّل"
    embed = discord.Embed(
        title="بوابة الدخول الصوتي",
        description=(
            f"اضغط **إدخال** ليستشعر البوت الروم الذي تجلس فيه وينضم {player_mention} "
            "مع إنزال لوحة التحكم وتحديثها تلقائياً كل دقيقة."
        ),
        color=0x1F1F22,
    )
    await ctx.send(embed=embed, view=JoinEntryView())


@bot.command(name="play")
async def play_cmd(ctx: commands.Context, *, query: str):
    if BOT_ROLE != "player":
        return
    if not ctx.author.voice or not ctx.author.voice.channel:
        return await ctx.reply("ادخل روم صوتي أولاً.")

    target_channel = ctx.author.voice.channel
    vc = ctx.voice_client
    if not vc or not vc.is_connected():
        vc = await target_channel.connect(reconnect=True)
    elif vc.channel.id != target_channel.id:
        await vc.move_to(target_channel)

    track = await fetch_audio(query)
    guild_queues.setdefault(ctx.guild.id, []).append(track)

    panel_channel = target_channel if target_channel.permissions_for(ctx.guild.me).send_messages else ctx.channel
    guild_panel_targets[ctx.guild.id] = (target_channel.id, panel_channel.id)

    if not vc.is_playing() and not vc.is_paused():
        await play_next(ctx.guild, panel_channel, target_channel)
    else:
        await refresh_panel(ctx.guild, guild_current.get(ctx.guild.id), target_channel, panel_channel)
        await ctx.reply(f"تمت إضافة **{track['title']}** إلى القائمة.", mention_author=False)


@bot.event
async def on_ready():
    bot.add_view(JoinEntryView())
    if BOT_ROLE == "player" and not auto_refresh_panels.is_running():
        auto_refresh_panels.start()
    print(f"Logged in as {bot.user} ({bot.user.id}) | role={BOT_ROLE}")


bot.run(os.environ["DISCORD_BOT_TOKEN"])
