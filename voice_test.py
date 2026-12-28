import asyncio
import ctypes
import importlib.util
import json
import os
import subprocess
import time
import urllib.request
import discord

intents = discord.Intents.default()
intents.guilds = True
intents.voice_states = True
intents.message_content = True

client = discord.Client(intents=intents)

TOKEN = os.environ["TEST_BOT_TOKEN"]
GUILD_ID = int(os.environ["TEST_GUILD_ID"])
VC_ID = int(os.environ["TEST_VC_ID"])
AUDIO_URL = os.environ["TEST_AUDIO_URL"].strip()

FALLBACK_AUDIO_URL = "https://www2.cs.uic.edu/~i101/SoundFiles/BabyElephantWalk60.wav"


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


def expand_redirect(url: str) -> str:
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            final_url = resp.geturl()
            if final_url and final_url != url:
                print(f"[TestRedirect] {url} -> {final_url}", flush=True)
            return final_url or url
    except Exception as e:
        print(f"[TestRedirect] err={e}", flush=True)
        return url


def resolve_stream_url(url: str) -> str:
    clean = expand_redirect(url)
    lower = clean.lower().split("?")[0]
    if lower.endswith((".mp3", ".ogg", ".wav", ".m4a", ".aac", ".opus")):
        print(f"[TestResolve] direct audio url", flush=True)
        return clean

    for cmd in (
        ["yt-dlp", "-J", "--no-playlist", clean],
        ["python3", "-m", "yt_dlp", "-J", "--no-playlist", clean],
    ):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if proc.returncode == 0 and proc.stdout:
                data = json.loads(proc.stdout)
                if data.get("url"):
                    print(f"[TestResolve] ok proto={data.get('protocol')}", flush=True)
                    return data["url"]
                for fmt in reversed(data.get("formats") or []):
                    if fmt.get("acodec") != "none" and fmt.get("url"):
                        print(
                            f"[TestResolve] fmt={fmt.get('format_id')} proto={fmt.get('protocol')}",
                            flush=True,
                        )
                        return fmt["url"]
            print(
                f"[TestResolve] rc={proc.returncode} stderr={proc.stderr.strip()[:220]}",
                flush=True,
            )
        except FileNotFoundError:
            continue
        except Exception as e:
            print(f"[TestResolve] exc={e}", flush=True)

    print(f"[TestResolve] fallback to {FALLBACK_AUDIO_URL}", flush=True)
    return FALLBACK_AUDIO_URL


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
    print(
        f"[TestVC] connected={voice_client.is_connected()} endpoint={voice_client.endpoint}",
        flush=True,
    )

    resolved_url = resolve_stream_url(AUDIO_URL)
    src = PipePCM(resolved_url)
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

    for i in range(1, 5):
        await asyncio.sleep(5)
        print(
            f"[TestProbe {i*5}s] playing={voice_client.is_playing()} frames={src.frames} "
            f"rc={src.proc.poll()}",
            flush=True,
        )

    await done.wait()
    await voice_client.disconnect()
    await client.close()


client.run(TOKEN)
