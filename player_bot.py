import asyncio
import ctypes
import importlib.util
import json
import os
import subprocess
import time
import discord
from discord.ext import commands


def load_opus_if_needed() -> bool:
    if discord.opus.is_loaded():
        return True
    candidates = (
        "libopus.so.0",
        "libopus.so",
        "/usr/lib/x86_64-linux-gnu/libopus.so.0",
        "/usr/lib/aarch64-linux-gnu/libopus.so.0",
    )
    for lib in candidates:
        try:
            ctypes.CDLL(lib)
            discord.opus.load_opus(lib)
            if discord.opus.is_loaded():
                return True
        except Exception:
            continue
    return False


def resolve_audio_url(query_or_url: str) -> tuple[str, str]:
    text = query_or_url.strip()
    lower = text.lower().split("?")[0]
    if lower.endswith((".mp3", ".ogg", ".wav", ".m4a", ".aac", ".opus")):
        return text, text

    target = text if text.startswith(("http://", "https://")) else f"ytsearch1:{text}"
    cmd = [
        "yt-dlp",
        "-J",
        "--no-playlist",
        "-f",
        "bestaudio[ext=opus]/bestaudio[ext=m4a]/bestaudio/best",
        target,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=35)
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(f"yt-dlp failed: {proc.stderr.strip()[:250]}")

    data = json.loads(proc.stdout)
    if "entries" in data and data["entries"]:
        data = data["entries"][0]

    title = data.get("title") or text
    if data.get("url"):
        return data["url"], title

    for fmt in reversed(data.get("formats") or []):
        if fmt.get("acodec") != "none" and fmt.get("url"):
            return fmt["url"], title

    raise RuntimeError("No playable audio URL found")


class PCMStreamSource(discord.AudioSource):
    def __init__(self, stream_url: str):
        self.frame_size = discord.opus.Encoder.FRAME_SIZE
        self.frames = 0
        self.buf = bytearray()
        self.proc = subprocess.Popen(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-reconnect",
                "1",
                "-reconnect_streamed",
                "1",
                "-reconnect_delay_max",
                "5",
                "-i",
                stream_url,
                "-vn",
                "-af",
                "loudnorm=I=-16:TP=-1.5:LRA=11",
                "-f",
                "s16le",
                "-ar",
                "48000",
                "-ac",
                "2",
                "pipe:1",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )

    def read(self) -> bytes:
        while len(self.buf) < self.frame_size:
            if self.proc.poll() is not None and not self.buf:
                return b""
            chunk = self.proc.stdout.read(self.frame_size - len(self.buf))
            if not chunk:
                if self.proc.poll() is not None:
                    return b""
                time.sleep(0.01)
                continue
            self.buf.extend(chunk)

        frame = bytes(self.buf[: self.frame_size])
        del self.buf[: self.frame_size]
        self.frames += 1
        return frame

    def cleanup(self):
        try:
            if self.proc.stdout:
                self.proc.stdout.close()
        except Exception:
            pass
        if self.proc.poll() is None:
            try:
                self.proc.kill()
            except Exception:
                pass


class MusicBot(commands.Bot):
    def __init__(self, prefix: str = "!"):
        intents = discord.Intents.default()
        intents.guilds = True
        intents.voice_states = True
        intents.message_content = True
        super().__init__(command_prefix=prefix, intents=intents)

    async def on_ready(self):
        opus_ok = load_opus_if_needed()
        davey_ok = importlib.util.find_spec("davey") is not None
        print(
            f"[Ready] user={self.user} pycord={discord.__version__} opus={opus_ok} davey={davey_ok}",
            flush=True,
        )


bot = MusicBot(prefix=os.getenv("BOT_PREFIX", "!"))


async def connect_clean_vc(ctx: commands.Context, channel: discord.VoiceChannel) -> discord.VoiceClient:
    vc = ctx.voice_client
    if isinstance(vc, discord.VoiceClient):
        if vc.channel != channel:
            await vc.disconnect(force=True)
            vc = None
    if vc is None:
        vc = await channel.connect(reconnect=True, timeout=20.0)
    await ctx.guild.change_voice_state(channel=channel, self_deaf=True, self_mute=False)
    return vc


@bot.command(name="play")
async def play_cmd(ctx: commands.Context, *, query: str):
    if not ctx.author.voice or not isinstance(ctx.author.voice.channel, discord.VoiceChannel):
        await ctx.reply("ادخل روم صوتي أولاً.")
        return

    status_msg = await ctx.reply("جاري تجهيز البث...")
    vc = await connect_clean_vc(ctx, ctx.author.voice.channel)

    if vc.is_playing() or vc.is_paused():
        vc.stop()

    try:
        stream_url, title = await asyncio.to_thread(resolve_audio_url, query)
    except Exception as e:
        await status_msg.edit(content=f"تعذر جلب الصوت: `{e}`")
        return

    source = PCMStreamSource(stream_url)
    loop = asyncio.get_running_loop()

    def after_play(err):
        stderr_out = ""
        try:
            if source.proc.stderr:
                stderr_out = source.proc.stderr.read().decode("utf-8", errors="ignore").strip()
        except Exception:
            pass
        source.cleanup()
        print(f"[AudioDone] title={title!r} frames={source.frames} err={err} stderr={stderr_out[:200]}", flush=True)
        if err:
            asyncio.run_coroutine_threadsafe(
                ctx.send(f"توقف البث بسبب خطأ: `{err}`"),
                loop,
            )

    vc.play(source, after=after_play)
    await status_msg.edit(content=f"جاري التشغيل: **{title}**")

    async def probe():
        for sec in (5, 15):
            await asyncio.sleep(sec if sec == 5 else 10)
            if not vc.is_connected():
                break
            print(
                f"[AudioProbe {sec}s] playing={vc.is_playing()} frames={source.frames} rc={source.proc.poll()}",
                flush=True,
            )

    asyncio.create_task(probe())


@bot.command(name="stop")
async def stop_cmd(ctx: commands.Context):
    vc = ctx.voice_client
    if isinstance(vc, discord.VoiceClient):
        if vc.is_playing() or vc.is_paused():
            vc.stop()
        await vc.disconnect(force=True)
        await ctx.reply("تم إيقاف البث والخروج من الروم.")


if __name__ == "__main__":
    token = os.getenv("BOT_TOKEN_1") or os.getenv("DISCORD_TOKEN") or os.getenv("TEST_BOT_TOKEN")
    if not token:
        raise RuntimeError("Missing BOT_TOKEN_1")
    bot.run(token)
