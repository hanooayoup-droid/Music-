"""تسجيل صوتي بموافقة: ما بيتسجل إلا الزول الضغط تأكيد."""
import asyncio
import io
import os
import shutil
import subprocess
import tempfile
import threading
import time

import discord

from debuglog import report

RATE = 48000 * 2 * 2          # بايت في الثانية: 48kHz ستيريو 16bit
SEGMENT = 300                 # ملف كل 5 دقايق

try:   # خلل معروف في py-cord: الاستقبال بيقيف بعد دقايق
    from discord.voice.receive.reader import UDPKeepAlive
    UDPKeepAlive.delay = 5
except Exception:
    pass


class Session:
    def __init__(self, guild_id, room_name):
        self.guild_id, self.room_name = guild_id, room_name
        self.allowed = set()
        self.choices = {}       # member_id -> True/False
        self.asked = {}         # member_id -> رسالة السؤال
        self.lock = threading.Lock()
        self.sink = None
        self._new_segment()

    def _new_segment(self):
        self.folder = tempfile.mkdtemp(prefix="rec_")
        self.files = {}
        self.start = time.monotonic()

    def write(self, user_id, pcm):
        """بتشتغل في thread الاستقبال."""
        with self.lock:
            if user_id not in self.allowed:
                return
            handle = self.files.get(user_id)
            if not handle:
                handle = self.files[user_id] = open(os.path.join(self.folder, f"{user_id}.pcm"), "wb")
            gap = int((time.monotonic() - self.start) * RATE) - len(pcm) - handle.tell()
            if gap > RATE // 4:                       # سكوت: نحافظ على التوقيت
                handle.write(bytes(gap - gap % 4))
            handle.write(pcm)

    def drop(self, user_id):
        with self.lock:
            self.allowed.discard(user_id)
            handle = self.files.pop(user_id, None)
            if handle:
                handle.close()
                os.unlink(handle.name)

    def rotate(self):
        with self.lock:
            folder, files = self.folder, list(self.files.values())
            for handle in files:
                handle.close()
            self._new_segment()
        return folder, [h.name for h in files]


class ConsentSink(discord.sinks.Sink):
    def __init__(self, session):
        super().__init__()
        self.session = session

    def write(self, data, user):
        pcm = getattr(data, "pcm", data)
        if user is not None and pcm:
            self.session.write(getattr(user, "id", user), pcm)


def mix(paths):
    command = ["ffmpeg", "-nostdin", "-loglevel", "error"]
    for path in paths:
        command += ["-f", "s16le", "-ar", "48000", "-ac", "2", "-i", path]
    if len(paths) > 1:
        command += ["-filter_complex", f"amix=inputs={len(paths)}:duration=longest:normalize=0"]
    command += ["-ac", "1", "-b:a", "64k", "-f", "mp3", "pipe:1"]
    return subprocess.run(command, capture_output=True, check=True, timeout=180).stdout


def ensure(session, voice):
    """يشغل الاستقبال لو في زول موافق وما شغال."""
    if not session.allowed or not voice or not voice.is_connected():
        return
    try:
        if session.sink is not None and voice.is_recording():
            return
        session.sink = ConsentSink(session)
        voice.start_recording(session.sink)
    except Exception as exc:
        session.sink = None
        report("التسجيل", f"start_recording: {exc!r}", session.guild_id)


def halt(session, voice):
    session.sink = None
    try:
        if voice and voice.is_recording():
            voice.stop_recording()
    except Exception as exc:
        report("إيقاف التسجيل", exc, session.guild_id)


async def upload(session, folder, paths, channel):
    try:
        if not paths or not channel:
            return
        audio = await asyncio.to_thread(mix, paths)
        names = " ".join(f"<@{os.path.basename(p)[:-4]}>" for p in paths)
        await channel.send(
            f"تسجيل روم **{session.room_name}** | الموافقين: {names}"[:1900],
            file=discord.File(io.BytesIO(audio), filename=f"rec_{int(time.time())}.mp3"),
            allowed_mentions=discord.AllowedMentions.none())
    except Exception as exc:
        report("رفع التسجيل", exc, session.guild_id)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
