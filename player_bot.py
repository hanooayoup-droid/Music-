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

BOT_ROLE = os.environ.get("BOT_ROLE", "child").strip().lower()  # "parent" أو "child"
BOT_INDEX = int(os.environ.get("BOT_INDEX", "0") or "0")
DISPATCH_CHANNEL_ID = int(os.environ.get("DISPATCH_CHANNEL_ID", "0") or "0")

YTDL_OPTS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "default_search": "ytsearch",
    "source_address": "0.0.0.0",
}

FFMPEG_BEFORE = "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 -nostdin"
FFMPEG_OPTIONS = {
    "before_options": FFMPEG_BEFORE,
    "options": "-vn -af loudnorm=I=-14:TP=-1.5:LRA=11",
}

ytdl = yt_dlp.YoutubeDL(YTDL_OPTS)

guild_queues: dict[int, list[dict]] = {}
guild_current: dict[int, dict | None] = {}
guild_loops: dict[int, bool] = {}
guild_panels: dict[int, discord.Message] = {}
guild_panel_targets: dict[int, tuple[int, int]] = {}
processed_dispatches: set[str] = set()


async def safe_reply(interaction: discord.Interaction, content: str, ephemeral: bool = True):
    try:
        if not interaction.response.is_done():
            await interaction.response.send_message(content, ephemeral=ephemeral)
        else:
            await interaction.followup.send(content, ephemeral=ephemeral)
    except discord.HTTPException:
        pass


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
    embed.set_footer(text=f"الابن #{BOT_INDEX}: {guild.me.display_name} • تحديث تلقائي كل دقيقة")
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


async def force_join_and_panel(guild: discord.Guild, voice_channel: discord.VoiceChannel, fallback_channel: discord.abc.Messageable):
    # محاولة الدخول حتى لو الروم ممتلئ (تعتمد على صلاحيات البوت في السيرفر)
    vc = guild.voice_client
    try:
        if vc and vc.is_connected():
            if vc.channel.id != voice_channel.id:
                await vc.move_to(voice_channel)
        else:
            vc = await voice_channel.connect(reconnect=True, self_deaf=True)
    except discord.ClientException:
        vc = await voice_channel.connect(reconnect=True, self_deaf=True)

    guild_queues.setdefault(guild.id, [])
    panel_channel = voice_channel if voice_channel.permissions_for(guild.me).send_messages else fallback_channel
    guild_panel_targets[guild.id] = (voice_channel.id, panel_channel.id)
    await refresh_panel(guild, guild_current.get(guild.id), voice_channel, panel_channel)


@tasks.loop(seconds=60)
async def auto_refresh_panels():
    if BOT_ROLE != "child":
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
                await refresh_panel(guild, guild_current.get(guild.id), vc, tc)
            except discord.HTTPException:
                pass


class ControlPanelView(discord.ui.View):
    def __init__(self, voice_channel: discord.VoiceChannel):
        super().__init__(timeout=None)
        self.voice_channel = voice_channel

    @discord.ui.button(label="إيقاف / استئناف", style=discord.ButtonStyle.secondary, emoji="⏯️")
    async def pause_resume(self, button: discord.ui.Button, interaction: discord.Interaction):
        vc = interaction.guild.voice_client
        if not vc:
            return await safe_reply(interaction, "المشغّل غير متصل بروم صوتي.")
        if vc.is_paused():
            vc.resume()
            await safe_reply(interaction, "تم الاستئناف.")
        elif vc.is_playing():
            vc.pause()
            await safe_reply(interaction, "تم الإيقاف المؤقت.")
        else:
            await safe_reply(interaction, "لا يوجد مقطع قيد التشغيل.")
        if interaction.channel:
            try:
                await refresh_panel(interaction.guild, guild_current.get(interaction.guild.id), self.voice_channel, interaction.channel)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="تخطي", style=discord.ButtonStyle.primary, emoji="⏭️")
    async def skip(self, button: discord.ui.Button, interaction: discord.Interaction):
        vc = interaction.guild.voice_client
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
            await safe_reply(interaction, "تم التخطي.")
        else:
            await safe_reply(interaction, "لا يوجد مقطع لتخطيه.")

    @discord.ui.button(label="تكرار", style=discord.ButtonStyle.secondary, emoji="🔁")
    async def toggle_loop(self, button: discord.ui.Button, interaction: discord.Interaction):
        gid = interaction.guild.id
        guild_loops[gid] = not guild_loops.get(gid, False)
        state = "مفعّل" if guild_loops[gid] else "متوقف"
        await safe_reply(interaction, f"وضع التكرار الآن: **{state}**.")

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
        await safe_reply(interaction, "تمت المغادرة وتنظيف اللوحة.")


class JoinEntryView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="إدخال", style=discord.ButtonStyle.success, custom_id="voice_join_btn", emoji="🎧")
    async def join_button(self, button: discord.ui.Button, interaction: discord.Interaction):
        if BOT_ROLE != "parent":
            return

        member = interaction.user
        if not isinstance(member, discord.Member) or not member.voice or not member.voice.channel:
            return await safe_reply(interaction, "ادخل روم صوتي أولاً ثم اضغط **إدخال**.")

        target_channel = member.voice.channel
        if not isinstance(target_channel, discord.VoiceChannel):
            return await safe_reply(interaction, "هذا النوع من الرومات غير مدعوم.")

        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)

        dispatch_ch = interaction.guild.get_channel(DISPATCH_CHANNEL_ID) if DISPATCH_CHANNEL_ID else None
        payload = {
            "id": f"{interaction.id}",
            "guild_id": interaction.guild.id,
            "voice_channel_id": target_channel.id,
            "fallback_channel_id": interaction.channel.id if interaction.channel else target_channel.id,
            "ts": int(time.time()),
        }

        if isinstance(dispatch_ch, discord.TextChannel):
            await dispatch_ch.send(f"DISPATCH:{json.dumps(payload)}")
            await safe_reply(
                interaction,
                f"تم إرسال إشعار فوري للبوتات الأبناء للدخول إلى {target_channel.mention}.",
            )
        else:
            await safe_reply(interaction, "اضبط `DISPATCH_CHANNEL_ID` لقناة الإشعارات المخفية أولاً.")


@bot.command(name="panel")
@commands.has_permissions(manage_guild=True)
async def send_entry_panel(ctx: commands.Context):
    if BOT_ROLE != "parent":
        return

    embed = discord.Embed(
        title="Sudanship Music • بوابة الدخول",
        description="اضغط **إدخال** ليستشعر البوت الأب رومك ويرسل إشعاراً فورياً لأحد الأبناء للدخول وإنزال اللوحة.",
        color=0x1F1F22,
    )
    await ctx.send(embed=embed, view=JoinEntryView())


@bot.command(name="play")
async def play_cmd(ctx: commands.Context, *, query: str):
    if BOT_ROLE != "child":
        return
    if not ctx.author.voice or not ctx.author.voice.channel:
        return await ctx.reply("ادخل روم صوتي أولاً.")

    target_channel = ctx.author.voice.channel
    await force_join_and_panel(ctx.guild, target_channel, ctx.channel)

    track = await fetch_audio(query)
    guild_queues.setdefault(ctx.guild.id, []).append(track)

    vc = ctx.voice_client
    panel_channel = target_channel if target_channel.permissions_for(ctx.guild.me).send_messages else ctx.channel
    if vc and not vc.is_playing() and not vc.is_paused():
        await play_next(ctx.guild, panel_channel, target_channel)
    else:
        await refresh_panel(ctx.guild, guild_current.get(ctx.guild.id), target_channel, panel_channel)
        await ctx.reply(f"تمت إضافة **{track['title']}** إلى القائمة.", mention_author=False)


@bot.event
async def on_message(message: discord.Message):
    if BOT_ROLE == "child" and DISPATCH_CHANNEL_ID and message.channel.id == DISPATCH_CHANNEL_ID:
        if message.content.startswith("DISPATCH:"):
            try:
                data = json.loads(message.content.removeprefix("DISPATCH:"))
                dispatch_id = str(data.get("id", ""))
                if not dispatch_id or dispatch_id in processed_dispatches:
                    return
                processed_dispatches.add(dispatch_id)

                guild = bot.get_guild(int(data["guild_id"]))
                if not guild:
                    return
                vc = guild.get_channel(int(data["voice_channel_id"]))
                fb = guild.get_channel(int(data["fallback_channel_id"])) or vc
                if not isinstance(vc, discord.VoiceChannel):
                    return

                # يختار أول ابن غير مشغول حالياً؛ وإذا الكل مشغول يدخل الابن #1 (أو الأقل ضغطاً)
                current_vc = guild.voice_client
                already_busy = current_vc is not None and current_vc.is_connected() and current_vc.channel.id != vc.id
                if already_busy and BOT_INDEX != 2:
                    return

                await force_join_and_panel(guild, vc, fb)
            except Exception as exc:
                print(f"[Dispatch Error] {exc}")
            return

    await bot.process_commands(message)


@bot.event
async def on_ready():
    bot.add_view(JoinEntryView())
    if BOT_ROLE == "child" and not auto_refresh_panels.is_running():
        auto_refresh_panels.start()
    print(f"Logged in as {bot.user} ({bot.user.id}) | role={BOT_ROLE} index={BOT_INDEX}")


bot.run(os.environ["DISCORD_BOT_TOKEN"])
