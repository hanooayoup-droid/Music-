import asyncio
import ctypes
import ctypes.util
import glob
import importlib.util
import json
import os
import subprocess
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
DISPATCH_HOST = os.environ.get("DISPATCH_HOST", "127.0.0.1")
DISPATCH_PORT = int(os.environ.get("DISPATCH_PORT", "49152"))

DIRECT_AUDIO_EXTS = (".mp3", ".ogg", ".wav", ".m4a", ".aac", ".opus")

guild_queues: dict[int, list[dict]] = {}
guild_current: dict[int, dict | None] = {}
guild_loops: dict[int, bool] = {}
guild_panels: dict[int, discord.Message] = {}
guild_panel_targets: dict[int, tuple[int, int]] = {}
guild_play_started: dict[int, float] = {}
bus_listener_task: asyncio.Task | None = None
_opus_logged = False


def ensure_opus_loaded() -> bool:
    global _opus_logged
    if discord.opus.is_loaded():
        return True

    candidates: list[str] = [
        "libopus.so.0",
        "libopus.so",
        "/usr/lib/x86_64-linux-gnu/libopus.so.0",
        "/usr/lib/aarch64-linux-gnu/libopus.so.0",
        "/usr/lib/libopus.so.0",
    ]

    found = ctypes.util.find_library("opus")
    if found:
        candidates.append(found)

    for pattern in (
        "/usr/lib/**/libopus.so*",
        "/lib/**/libopus.so*",
        "/nix/store/*opus*/lib/libopus.so*",
    ):
        candidates.extend(glob.glob(pattern, recursive=True))

    seen: set[str] = set()
    for path in candidates:
        if not path or path in seen:
            continue
        seen.add(path)
        try:
            ctypes.CDLL(path)
            discord.opus.load_opus(path)
            if discord.opus.is_loaded():
                if not _opus_logged:
                    print(f"[Opus] Loaded: {path}", flush=True)
                    _opus_logged = True
                return True
        except Exception:
            continue

    if not _opus_logged:
        print("[Opus] Warning: libopus not found in system libraries", flush=True)
        _opus_logged = True
    return False


def log_voice_diagnostics():
    has_nacl = importlib.util.find_spec("nacl") is not None
    has_davey = importlib.util.find_spec("davey") is not None
    opus_ok = ensure_opus_loaded()
    print(
        f"[VoiceDiag] discord={discord.__version__} yt_dlp={yt_dlp.version.__version__} "
        f"opus={opus_ok} nacl={has_nacl} davey={has_davey}",
        flush=True,
    )


def build_pcm_source(stream_url: str) -> discord.AudioSource:
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "warning",
        "-reconnect",
        "1",
        "-reconnect_streamed",
        "1",
        "-reconnect_delay_max",
        "5",
        "-user_agent",
        "Mozilla/5.0",
        "-i",
        stream_url,
        "-vn",
        "-f",
        "s16le",
        "-ar",
        "48000",
        "-ac",
        "2",
        "pipe:1",
    ]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
    )

    frame_size = discord.opus.Encoder.FRAME_SIZE

    class _PipePCM(discord.AudioSource):
        def __init__(self, process: subprocess.Popen):
            self.process = process
            self._stdout = process.stdout
            self.frames_sent = 0
            self._buf = bytearray()

        def read(self) -> bytes:
            if not self._stdout:
                return b""
            while len(self._buf) < frame_size:
                if self.process.poll() is not None and not self._buf:
                    return b""
                chunk = self._stdout.read(frame_size - len(self._buf))
                if not chunk:
                    if self.process.poll() is not None:
                        return b""
                    time.sleep(0.01)
                    continue
                self._buf.extend(chunk)
            out = bytes(self._buf[:frame_size])
            del self._buf[:frame_size]
            self.frames_sent += 1
            return out

        def is_opus(self) -> bool:
            return False

        def cleanup(self) -> None:
            try:
                if self._stdout:
                    self._stdout.close()
            except Exception:
                pass
            if self.process and self.process.poll() is None:
                try:
                    self.process.terminate()
                    self.process.wait(timeout=2)
                except Exception:
                    try:
                        self.process.kill()
                    except Exception:
                        pass

    return _PipePCM(proc)


async def safe_reply(interaction: discord.Interaction, text: str, ephemeral: bool = True):
    try:
        if not interaction.response.is_done():
            await interaction.response.send_message(text, ephemeral=ephemeral)
        else:
            await interaction.followup.send(text, ephemeral=ephemeral)
    except discord.HTTPException:
        pass


async def send_bus_dispatch(payload: dict) -> dict:
    reader, writer = await asyncio.open_connection(DISPATCH_HOST, DISPATCH_PORT)
    try:
        req = (json.dumps({"type": "dispatch", "payload": payload}) + "\n").encode("utf-8")
        writer.write(req)
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout=5)
        if not line:
            return {"ok": False, "reason": "empty"}
        return json.loads(line.decode("utf-8"))
    finally:
        writer.close()
        await writer.wait_closed()


async def child_bus_listener():
    while True:
        try:
            reader, writer = await asyncio.open_connection(DISPATCH_HOST, DISPATCH_PORT)
            reg = (json.dumps({"type": "register_child", "index": BOT_INDEX}) + "\n").encode("utf-8")
            writer.write(reg)
            await writer.drain()

            while True:
                line = await reader.readline()
                if not line:
                    break
                msg = json.loads(line.decode("utf-8"))
                if msg.get("type") == "join":
                    p = msg["payload"]
                    guild = bot.get_guild(int(p["guild_id"]))
                    if not guild:
                        continue
                    vc = guild.get_channel(int(p["vc_id"]))
                    tc = guild.get_channel(int(p["tc_id"])) or vc
                    if isinstance(vc, discord.VoiceChannel):
                        asyncio.create_task(child_join(guild, vc, tc))
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[Child Bus #{BOT_INDEX}] {e}", flush=True)
            await asyncio.sleep(2)


def _pick_stream_url(info: dict | None) -> tuple[str | None, str]:
    if not info:
        return None, "none"

    formats = info.get("formats") or []
    progressive_candidates = []
    hls_candidates = []

    for fmt in formats:
        url = fmt.get("url")
        if not url or fmt.get("acodec") == "none":
            continue
        proto = (fmt.get("protocol") or "").lower()
        fmt_id = (fmt.get("format_id") or "").lower()
        if "preview" in fmt_id:
            continue
        if "http" in proto and "m3u8" not in proto:
            progressive_candidates.append((fmt.get("abr") or 0, url, proto))
        elif "m3u8" in proto:
            hls_candidates.append((fmt.get("abr") or 0, url, proto))

    if progressive_candidates:
        progressive_candidates.sort(key=lambda x: x[0], reverse=True)
        _, best_url, proto = progressive_candidates[0]
        return best_url, f"progressive:{proto}"

    if hls_candidates:
        hls_candidates.sort(key=lambda x: x[0], reverse=True)
        _, best_url, proto = hls_candidates[0]
        return best_url, f"hls:{proto}"

    if info.get("url"):
        return info["url"], "direct"
    return None, "none"


def _extract_soundcloud_sync(query: str) -> dict:
    clean = query.strip()
    is_url = clean.startswith(("http://", "https://"))
    if is_url and ("youtube.com" in clean or "youtu.be" in clean):
        raise ValueError("روابط يوتيوب معطلة حالياً. ابحث باسم المقطع أو استخدم رابط SoundCloud.")

    lower = clean.lower().split("?", 1)[0]
    if is_url and "soundcloud.com" not in lower and lower.endswith(DIRECT_AUDIO_EXTS):
        print("[Stream] kind=direct_file title=مقطع صوتي مباشر", flush=True)
        return {"title": "مقطع صوتي مباشر", "url": clean}

    base_opts = {
        "format": "bestaudio/best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 12,
        "source_address": "0.0.0.0",
    }

    with yt_dlp.YoutubeDL(base_opts) as ydl:
        if is_url:
            data = ydl.extract_info(clean, download=False)
            url, kind = _pick_stream_url(data)
            if not url:
                raise RuntimeError("تعذر استخراج رابط الصوت من الرابط المباشر.")
            print(f"[Stream] kind={kind} title={(data or {}).get('title')}", flush=True)
            return {
                "title": (data or {}).get("title") or "مقطع صوتي",
                "url": url,
            }

        search_opts = {**base_opts, "extract_flat": True}
        with yt_dlp.YoutubeDL(search_opts) as search_ydl:
            search_data = search_ydl.extract_info(f"scsearch15:{clean}", download=False)

        entries = [e for e in ((search_data or {}).get("entries") or []) if e]
        if not entries:
            raise RuntimeError("لم يتم العثور على نتيجة في SoundCloud.")

        errors: list[str] = []
        for entry in entries:
            candidate = entry.get("url") or entry.get("webpage_url")
            if not candidate:
                continue
            try:
                info = ydl.extract_info(candidate, download=False)
                duration = (info or {}).get("duration") or 0
                if duration and duration <= 35:
                    continue
                url, kind = _pick_stream_url(info)
                if url:
                    title = (info or {}).get("title") or entry.get("title") or "مقطع صوتي"
                    print(f"[Stream] kind={kind} dur={duration}s title={title}", flush=True)
                    return {"title": title, "url": url}
            except Exception as exc:
                msg = f"{type(exc).__name__}: {exc}".strip()
                if msg not in errors:
                    errors.append(msg)

        summary = " | ".join(errors[-2:]) if errors else "كل النتائج محمية بـ DRM أو غير متاحة."
        raise RuntimeError(summary)


async def fetch_audio(query: str) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: _extract_soundcloud_sync(query))


def build_embed(guild: discord.Guild, vc: discord.VoiceChannel) -> discord.Embed:
    client_vc = guild.voice_client
    status = (
        "متوقف مؤقتاً"
        if (client_vc and client_vc.is_paused())
        else ("قيد التشغيل" if (client_vc and client_vc.is_playing()) else "جاهز")
    )
    cur = guild_current.get(guild.id)
    desc = f"**الروم:** {vc.mention}\n**الحالة:** {status}"
    if cur:
        desc += f"\n**المشغّل:** `{cur['title']}`"
    emb = discord.Embed(title="لوحة التحكم الصوتية", description=desc, color=0x2B2623)
    q = guild_queues.get(guild.id, [])
    if q:
        emb.add_field(
            name=f"القائمة ({len(q)})",
            value="\n".join(f"`{i+1}.` {x['title']}" for i, x in enumerate(q[:5])),
            inline=False,
        )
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


async def _probe_playback(guild: discord.Guild, src, started_at: float):
    await asyncio.sleep(5)
    client_vc = guild.voice_client
    proc = getattr(src, "process", None)
    rc = proc.poll() if proc else None
    frames = getattr(src, "frames_sent", 0)
    playing = bool(client_vc and client_vc.is_playing())
    connected = bool(client_vc and client_vc.is_connected())
    print(
        f"[AudioProbe] connected={connected} playing={playing} frames={frames} "
        f"proc_rc={rc} elapsed={time.monotonic() - started_at:.1f}s",
        flush=True,
    )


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

    if not ensure_opus_loaded():
        raise RuntimeError("مكتبة Opus غير متوفرة في البيئة الحالية.")

    stream_url = (track.get("url") or "").strip()
    if not stream_url:
        print("[Audio Error] Empty stream URL", flush=True)
        asyncio.run_coroutine_threadsafe(play_next(guild, vc, tc), bot.loop)
        return

    src = build_pcm_source(stream_url)
    started_at = time.monotonic()
    guild_play_started[guild.id] = started_at

    def _after(err):
        elapsed = time.monotonic() - started_at
        frames = getattr(src, "frames_sent", 0)
        stderr_msg = ""
        try:
            if getattr(src, "process", None) and src.process.stderr:
                stderr_msg = src.process.stderr.read().decode("utf-8", errors="ignore").strip()
        except Exception:
            pass
        src.cleanup()
        if err:
            print(f"[Audio Error] {err} (after {elapsed:.1f}s, frames={frames})", flush=True)
        else:
            print(f"[Audio Done] {track['title']} (after {elapsed:.1f}s, frames={frames})", flush=True)
        if stderr_msg:
            print(f"[FFmpeg Stderr] {stderr_msg[:300]}", flush=True)
        asyncio.run_coroutine_threadsafe(play_next(guild, vc, tc), bot.loop)

    client_vc.play(src, after=_after)
    asyncio.create_task(_probe_playback(guild, src, started_at))
    await refresh_panel(guild, vc, tc)


async def enqueue_and_play(guild: discord.Guild, vc: discord.VoiceChannel, tc: discord.abc.Messageable, query: str) -> str:
    if not ensure_opus_loaded():
        raise RuntimeError("مكتبة Opus غير متوفرة في البيئة الحالية.")
    await child_join(guild, vc, tc)
    track = await fetch_audio(query)
    guild_queues.setdefault(guild.id, []).append(track)
    panel_tc = vc if vc.permissions_for(guild.me).send_messages else tc
    client_vc = guild.voice_client
    if client_vc and not client_vc.is_playing() and not client_vc.is_paused():
        await play_next(guild, vc, panel_tc)
    else:
        await refresh_panel(guild, vc, panel_tc)
    return track["title"]


async def child_join(guild: discord.Guild, vc: discord.VoiceChannel, fallback_tc: discord.abc.Messageable):
    ensure_opus_loaded()
    client_vc = guild.voice_client
    if client_vc and client_vc.is_connected():
        if client_vc.channel.id != vc.id:
            await client_vc.move_to(vc)
    else:
        client_vc = await vc.connect(reconnect=True)

    try:
        await guild.change_voice_state(channel=vc, self_deaf=True, self_mute=False)
    except Exception:
        pass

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


class SearchModal(discord.ui.Modal):
    def __init__(self, vc: discord.VoiceChannel):
        super().__init__(title="بحث SoundCloud")
        self.vc = vc
        self.query_input = discord.ui.InputText(
            label="اسم المقطع أو رابط SoundCloud",
            placeholder="مثال: سودانيات أو رابط صوتي مباشر",
            required=True,
        )
        self.add_item(self.query_input)

    async def callback(self, interaction: discord.Interaction):
        query = self.query_input.value.strip()
        if not query:
            return await safe_reply(interaction, "اكتب اسم المقطع أولاً.")

        member = interaction.user
        target_vc = (
            member.voice.channel
            if isinstance(member, discord.Member) and member.voice and isinstance(member.voice.channel, discord.VoiceChannel)
            else self.vc
        )
        await interaction.response.defer(ephemeral=True)
        try:
            title = await enqueue_and_play(interaction.guild, target_vc, interaction.channel, query)
            await interaction.followup.send(f"تم التشغيل: **{title}**", ephemeral=True)
        except Exception as e:
            detail = f"{type(e).__name__}: {e}".strip()
            print(f"[Search Error] {detail}", flush=True)
            await interaction.followup.send(f"تعذر التشغيل: {detail[:180]}", ephemeral=True)


class ControlView(discord.ui.View):
    def __init__(self, vc: discord.VoiceChannel):
        super().__init__(timeout=None)
        self.vc = vc

    @discord.ui.button(label="بحث", style=discord.ButtonStyle.success)
    async def search_btn(self, button: discord.ui.Button, interaction: discord.Interaction):
        await interaction.response.send_modal(SearchModal(self.vc))

    @discord.ui.button(label="إيقاف / استئناف", style=discord.ButtonStyle.secondary)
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

    @discord.ui.button(label="تخطي", style=discord.ButtonStyle.primary)
    async def skip(self, button: discord.ui.Button, interaction: discord.Interaction):
        client_vc = interaction.guild.voice_client
        if client_vc and (client_vc.is_playing() or client_vc.is_paused()):
            client_vc.stop()
            await safe_reply(interaction, "تم التخطي.")
        else:
            await safe_reply(interaction, "لا يوجد مقطع.")

    @discord.ui.button(label="تكرار", style=discord.ButtonStyle.secondary)
    async def toggle_loop(self, button: discord.ui.Button, interaction: discord.Interaction):
        gid = interaction.guild.id
        guild_loops[gid] = not guild_loops.get(gid, False)
        await safe_reply(interaction, f"التكرار: **{'مفعّل' if guild_loops[gid] else 'متوقف'}**")

    @discord.ui.button(label="مغادرة", style=discord.ButtonStyle.danger)
    async def leave(self, button: discord.ui.Button, interaction: discord.Interaction):
        gid = interaction.guild.id
        guild_queues[gid] = []
        guild_current.pop(gid, None)
        guild_panel_targets.pop(gid, None)
        guild_play_started.pop(gid, None)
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

    @discord.ui.button(label="إدخال", style=discord.ButtonStyle.success, custom_id="voice_join_btn")
    async def join_btn(self, button: discord.ui.Button, interaction: discord.Interaction):
        if BOT_ROLE != "parent":
            return
        member = interaction.user
        if not isinstance(member, discord.Member) or not member.voice or not member.voice.channel:
            return await safe_reply(interaction, "ادخل روم صوتي أولاً.")
        vc = member.voice.channel
        if not isinstance(vc, discord.VoiceChannel):
            return await safe_reply(interaction, "غير مدعوم.")

        payload = {
            "guild_id": interaction.guild.id,
            "vc_id": vc.id,
            "tc_id": interaction.channel.id if interaction.channel else vc.id,
        }
        try:
            res = await send_bus_dispatch(payload)
            if res.get("ok"):
                await safe_reply(interaction, f"دخل المشغّل #{res.get('child')} إلى {vc.mention}.")
            else:
                await safe_reply(interaction, f"تعذر الاستدعاء ({res.get('reason')}).")
        except Exception as e:
            await safe_reply(interaction, f"خطأ في الربط الداخلي: {e}")


@bot.command(name="panel")
async def panel_cmd(ctx: commands.Context):
    if BOT_ROLE != "parent":
        return
    emb = discord.Embed(title="لوحة الميوزك", description="اضغط إدخال ليدخل بوت صوتي إلى رومك.", color=0x1F1F22)
    await ctx.send(embed=emb, view=EntryView())


@bot.command(name="play")
async def play_cmd(ctx: commands.Context, *, query: str):
    if BOT_ROLE != "child":
        return
    if not ctx.author.voice or not ctx.author.voice.channel:
        return await ctx.reply("ادخل روم صوتي أولاً.")
    vc = ctx.author.voice.channel
    try:
        title = await enqueue_and_play(ctx.guild, vc, ctx.channel, query)
        await ctx.reply(f"تمت إضافة **{title}** إلى القائمة.", mention_author=False)
    except Exception as e:
        await ctx.reply(f"تعذر التشغيل: {str(e)[:180]}", mention_author=False)


@bot.event
async def on_ready():
    global bus_listener_task
    log_voice_diagnostics()
    bot.add_view(EntryView())
    if BOT_ROLE == "child":
        if not auto_refresh.is_running():
            auto_refresh.start()
        if bus_listener_task is None or bus_listener_task.done():
            bus_listener_task = bot.loop.create_task(child_bus_listener())
    print(f"Ready: {bot.user} | role={BOT_ROLE} | idx={BOT_INDEX} | source=soundcloud", flush=True)


bot.run(os.environ["DISCORD_BOT_TOKEN"])
