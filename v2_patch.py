# v2_patch.py - تحسينات إضافية (اختياري)
import asyncio
import io
import time

import discord
from PIL import Image, ImageDraw

import music_bot as m

print("[V2 PATCH] Loading additional improvements...", flush=True)

# =====================================================================
# كاش الأعضاء لتقليل طلبات ديسكورد
# =====================================================================
_members_cache = {}

async def _all_members(guild):
    now = time.monotonic()
    hit = _members_cache.get(guild.id)
    if hit and now - hit[0] < 300:
        return hit[1]
    try:
        ms = await guild.fetch_members().flatten()
    except Exception:
        ms = list(guild.members)
    ms = [x for x in ms if not x.bot]
    _members_cache[guild.id] = (now, ms)
    return ms

# =====================================================================
# صورة الأعضاء مع الأفاتار
# =====================================================================
def _members_image(members, title):
    W, H = 760, 64 + 92 * ((len(members) + 3) // 4)
    img = Image.new("RGBA", (W, H), (20, 12, 10, 255))
    d = ImageDraw.Draw(img)
    d.text((16, 18), title, fill=(255, 240, 220, 255))
    for i, mem in enumerate(members[:24]):
        col, row = i % 4, i // 4
        x, y = 16 + col * 186, 64 + row * 92
        try:
            data = m._تحميل_بايتات(mem.display_avatar.with_format("png").with_size(64).url)
            av = Image.open(io.BytesIO(data)).convert("RGBA").resize((64, 64))
            mask = Image.new("L", (64, 64), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, 63, 63), fill=255)
            img.paste(av, (x, y), mask)
        except Exception:
            d.ellipse((x, y, x + 63, y + 63), fill=(90, 60, 40, 255))
        d.text((x + 70, y + 8), f"{i + 1}. {mem.display_name[:16]}", fill=(255, 250, 244, 255))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return discord.File(buf, "members.png")

# =====================================================================
# تنظيف دوري للكاش
# =====================================================================
async def _cache_cleaner():
    while True:
        await asyncio.sleep(3600)  # كل ساعة
        now = time.monotonic()
        # تنظيف كاش البحث
        for key in list(m.كاش_البحث.keys()):
            if now - m.كاش_البحث[key][0] > m.SEARCH_CACHE_TTL:
                del m.كاش_البحث[key]
        # تنظيف كاش الأعضاء
        for gid in list(_members_cache.keys()):
            if now - _members_cache[gid][0] > 600:
                del _members_cache[gid]
        print("[CACHE CLEANED]", flush=True)

asyncio.create_task(_cache_cleaner())

print("[V2 PATCH] All improvements loaded!", flush=True)
