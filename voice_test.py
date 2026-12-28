import asyncio
import ctypes
import importlib.util
import os
import subprocess
import time
import discord

intents = discord.Intents.default()
intents.guilds = True
intents.voice_states = True
intents.message_content = True

client = discord.Client(intents=intents)

TOKEN = os.environ["TEST_BOT_TOKEN"]
GUILD_ID = int(os.environ["TEST_GUILD_ID"])
VC_ID = int(os.environ["TEST_VC_ID"])
AUDIO_URL = os.environ["TEST_AUDIO_URL"]


def load_opus():
    if discord.opus.is_loaded():
        return True
    for lib in ("libopus.so.0", "libopus.so", "/usr/lib/x86_64-linux-gnu/libopus.so.0"):
        try:
            ctypes.CDLL(lib)
            discord.opus.load_opus(lib)
            if discord.opus.is_loaded():
                print(f"[TestOpus] Loaded {lib}", flush=True)
                return True
        except Exception:
            pass
    return False


class PipePCM(discord.AudioSource):
    def __init__(self, url: str):
        self.frame_size = discord.opus.Encoder.FRAME_SIZE
        self.frames = 0
        self.buf = bytearray()
        self.proc = subprocess.Popen(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "warning",
                "-reconnect",
                "1",
                "-reconnect_streamed",
                "1",
                "-i",
                url,
                "-vn",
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
        out = bytes(self.buf[: self.frame_size])
        del self.buf[: self.frame_size]
        self.frames += 1
        return out

    def cleanup(self):
        try:
            if self.proc.stdout:
                self.proc.stdout.close()
        except Exception:
            pass
        if self.proc.poll() is None:
            self.proc.kill()


@client.event
async def on_ready():
    print(
        f"[TestDiag] user={client.user} discord={discord.__version__} "
        f"opus={load_opus()} nacl={importlib.util.find_spec('nacl') is not None} "
        f"davey={importlib.util.find_spec('davey') is not None}",
        flush=True,
    )
    guild = client.get_guild(GUILD_ID)
    vc = guild.get_channel(VC_ID) if guild else None
    if not isinstance(vc, discord.VoiceChannel):
        print("[TestErr] Invalid guild or voice channel", flush=True)
        return

    voice_client = await vc.connect(reconnect=True)
    await guild.change_voice_state(channel=vc, self_deaf=True, self_mute=False)
    print(f"[TestVC] connected={voice_client.is_connected()} endpoint={voice_client.endpoint}", flush=True)

    src = PipePCM(AUDIO_URL)
    done = asyncio.Event()

    def after(err):
        err_txt = ""
        try:
            if src.proc.stderr:
                err_txt = src.proc.stderr.read().decode("utf-8", errors="ignore").strip()
        except Exception:
            pass
        src.cleanup()
        print(f"[TestDone] err={err} frames={src.frames} stderr={err_txt[:250]}", flush=True)
        client.loop.call_soon_threadsafe(done.set)

    voice_client.play(src, after=after)

    for i in range(1, 4):
        await asyncio.sleep(5)
        print(
            f"[TestProbe {i*5}s] playing={voice_client.is_playing()} frames={src.frames} "
            f"rc={voice_client.proc.poll() if hasattr(voice_client, 'proc') else src.proc.poll()}",
            flush=True,
        )

    await done.wait()
    await voice_client.disconnect()
    await client.close()


client.run(TOKEN)
