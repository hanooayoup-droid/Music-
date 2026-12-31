"""سجل المشاكل بالعربي: يطبع في Railway ويرسل لقناة !لوق ديبل."""
import asyncio
import re
import time

import discord

_loop = None
_sender = None
_recent = {}

REASONS = (
    ("sign in to confirm", "يوتيوب حاجب سيرفر Railway وطالب تأكيد إنك ما روبوت. الحل: ضيف متغير YT_COOKIES من حساب احتياطي."),
    ("video unavailable", "الفيديو غير متاح أو محذوف."),
    ("private video", "الفيديو خاص."),
    ("drm", "المقطع محمي وما بيتشغل."),
    ("403", "الطلب اترفض (403): رابط الصوت انتهى، أو صلاحية ناقصة في ديسكورد."),
    ("429", "طلبات كتيرة ورا بعض، المصدر وقفنا مؤقتًا."),
    ("rate limit", "طلبات كتيرة ورا بعض، انتظر شوية."),
    ("missing permissions", "البوت ما عنده الصلاحية المطلوبة. راجع رتبة البوت."),
    ("missing access", "البوت ما شايف القناة دي."),
    ("unknown channel", "القناة اتحذفت."),
    ("unknown message", "الرسالة اتحذفت."),
    ("timed out", "المهلة انتهت (الشبكة أو المصدر بطيء)."),
    ("timeout", "المهلة انتهت (الشبكة أو المصدر بطيء)."),
    ("ffmpeg", "مشكلة في ffmpeg (مشغل الصوت)."),
    ("opus", "مشكلة في مكتبة الصوت opus."),
    ("dave", "مشكلة في تشفير صوت ديسكورد (DAVE)."),
    ("start_recording", "نسخة py-cord دي ما بتدعم التسجيل. راجع requirements.txt."),
    ("no audio stream", "المصدر ما رجع صوت."),
)


def translate(detail):
    low = detail.lower()
    for key, arabic in REASONS:
        if key in low:
            return arabic
    return "مشكلة غير مصنفة، شوف التفاصيل تحت."


def setup(loop, sender):
    """sender(guild_id or None, embed) هي coroutine بترسل للقناة."""
    global _loop, _sender
    _loop, _sender = loop, sender


def report(where, error, guild_id=None):
    """آمنة من أي thread."""
    detail = error if isinstance(error, str) else repr(error)
    detail = re.sub(r"(https?://[^\s?]+)\?\S+", r"\1", detail)[:600]
    print(f"[ERROR] {where}: {detail}", flush=True)
    if not _loop or _loop.is_closed():
        return
    reason = translate(detail)
    key = (where, reason, guild_id)
    if time.monotonic() - _recent.get(key, -999) < 60:
        return
    _recent[key] = time.monotonic()
    embed = discord.Embed(title=f"مشكلة: {where}", description=reason, color=0xC0392B,
                          timestamp=discord.utils.utcnow())
    embed.add_field(name="التفاصيل", value=f"```{detail[:900]}```", inline=False)

    async def send():
        try:
            await _sender(guild_id, embed)
        except Exception as exc:
            print("[DEBUG LOG FAILED]", repr(exc), flush=True)

    _loop.call_soon_threadsafe(lambda: _loop.create_task(send()))
