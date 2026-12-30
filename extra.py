import asyncio
import io
import os
import sys
import time
import traceback

import discord

import music_bot as m

r = sys.modules["__main__"]
Hub, Bot = m.مدير_هب_الميوزك, m.بوت_الميوزك
HERE = os.path.dirname(os.path.abspath(__file__))


# --- join voice: show the real error and retry once
_summon = Bot.summon


async def summon(self, guild, channel, text=None):
    for attempt in (1, 2):
        try:
            return await _summon(self, guild, channel, text)
        except Exception:
            print(f"[JOIN FAILED {attempt}] slot={self.slot}", traceback.format_exc(), flush=True)
            mine = self.get_guild(guild.id)
            if mine and mine.voice_client:
                await mine.voice_client.disconnect(force=True)
            await asyncio.sleep(3)


Bot.summon = summon

# --- allow a new room even if the member already owns one
_create = Hub.إنشاء_روم_مؤقت_للعضو


async def create(self, member, client, رقم_الكريت=1):
    mine = [d for d in self.temp_rooms.values() if d["owner_id"] == member.id]
    for d in mine:
        d["owner_id"] = None
    try:
        await _create(self, member, client, رقم_الكريت=رقم_الكريت)
    finally:
        for d in mine:
            if d["owner_id"] is None:
                d["owner_id"] = member.id


Hub.إنشاء_روم_مؤقت_للعضو = create


# --- name = server nickname (no tight limit), avatar separately
async def set_avatar(bot, data):
    try:
        await asyncio.wait_for(bot.user.edit(avatar=data), 8)
        return "الصورة تمام"
    except Exception as exc:
        print("[AVATAR FAILED]", repr(exc), flush=True)
        return "ديسكورد رفض الصورة مؤقتاً"


async def set_nick(bot, name):
    for guild in bot.guilds:
        try:
            await guild.me.edit(nick=name)
        except Exception as exc:
            print("[NICK FAILED]", guild.name, repr(exc), flush=True)


async def apply_identity(self, slot, member, client):
    bot = self.slots[slot]["bot_ref"]
    await set_nick(bot, member.display_name[:32])
    url = member.display_avatar.with_format("png").with_size(256).url
    data = await asyncio.to_thread(m._تحميل_بايتات, url)
    return await set_avatar(bot, data) if data else "بدون صورة"


async def restore_identity(self, slot):
    info = self.slots.get(slot)
    bot = info.get("bot_ref") if info else None
    if not bot:
        return
    await set_nick(bot, None)
    path = os.path.join(HERE, "default_avatar.png")
    if os.path.exists(path):
        with open(path, "rb") as f:
            data = f.read()
    else:
        data = info.get("default_avatar_bytes")
    if data:
        await set_avatar(bot, data)


Hub.تطبيق_هوية_العضو_على_البوت = apply_identity
Hub.استعادة_هوية_البوت_الأصلية = restore_identity

# --- search YouTube and SoundCloud together
_search = m.البحث_عن_مقطع


def search_both(query, engine=None):
    # runs in a worker thread, so it uses its own small pool
    from concurrent.futures import ThreadPoolExecutor
    text = " ".join((query or "").split())
    if not text or m._هل_رابط(text):
        return _search(query, engine)
    flags = (m._هل_بحث_قرآن(text), m._هل_بحث_بودكاست(text))
    with ThreadPoolExecutor(2) as pool:
        lists = list(pool.map(lambda e: m._تشغيل_محرك_بحث(e, text, 10, *flags), ("sc", "yt")))
    mixed = []
    for i in range(10):
        mixed += [x[i] for x in lists if i < len(x)]
    return mixed


m.البحث_عن_مقطع = search_both


# --- play: if one source refuses, try the next
async def resolve(self, item):
    loop = asyncio.get_running_loop()

    async def stream(track):
        url = await loop.run_in_executor(m.منفذ_البحث, m.استخراج_رابط_البث, track["url"])
        return {**track, "stream": url}, url

    try:
        return await stream(item)
    except Exception as exc:
        print("[SOURCE FAILED]", str(exc)[-150:], flush=True)
    query = m._تنظيف_استعلام_بديل(item.get("title", ""), "")
    found = await loop.run_in_executor(m.منفذ_البحث, m._تشغيل_محرك_بحث, "sc", query, 10)
    for other in found[:6]:
        try:
            return await stream({**item, "url": other["url"], "source": "sc"})
        except Exception:
            continue
    raise RuntimeError("المصدر رفض، وما لقيت نسخة شغالة.")


Bot._استخراج_مع_بديل = resolve

# --- count position so rewind/forward work
_Volume = discord.PCMVolumeTransformer


class Source(_Volume):
    frames = 0
    offset = 0

    def read(self):
        self.frames += 1
        return super().read()


discord.PCMVolumeTransformer = Source

# --- second message with the remaining emojis
MORE = [
    ("back10", "4_", "⏪"), ("fwd10", "5_", "⏩"), ("show", "show", "👁"),
    ("unlock", "unlock", "🔓"), ("unlock_chat", "unlock_chat", "🗨"),
    ("sleep", "sleep", "🌙"), ("info", "label", "ℹ"),
]
FORCE = {
    "lock_toggle": ("locked", True), "unlock": ("locked", False),
    "hide_toggle": ("hidden", True), "show": ("hidden", False),
    "chat_toggle": ("chat_locked", True), "unlock_chat": ("chat_locked", False),
}
REAL = {"unlock": "lock_toggle", "show": "hide_toggle", "unlock_chat": "chat_toggle"}
sleepers = {}


async def room_action(hub, room_id, action, interaction):
    data = hub.temp_rooms.get(room_id)
    if not data or interaction.user.id != data["owner_id"]:
        await interaction.response.send_message("لصاحب الروم فقط.", ephemeral=True)
        return
    if action in FORCE:
        key, wanted = FORCE[action]
        data[key] = not wanted
        choice = r._Choice(hub, room_id, REAL.get(action, action))
        await m.قائمة_تحكم_الروم.callback(choice, interaction)
        return
    if not await m.تأجيل_آمن(interaction):
        return
    bot = hub.slots[data["slot"]]["bot_ref"]
    state = bot._state(interaction.guild.id)
    voice = interaction.guild.voice_client
    now = state.get("current")
    if action == "info":
        text = now["title"] if now else "ما في أغنية شغالة."
    elif action == "sleep":
        old = sleepers.pop(room_id, None)
        if old and not old.done():
            old.cancel()
            text = "اتلغى مؤقت النوم."
        else:
            async def later():
                await asyncio.sleep(1800)
                await hub.حذف_روم_مؤقت(room_id)

            sleepers[room_id] = asyncio.create_task(later())
            text = "الروم هيتقفل بعد 30 دقيقة."
    elif voice and voice.source and now and now.get("stream"):
        old = voice.source
        pos = old.offset + old.frames * 0.02
        pos = max(0, pos + (10 if action == "fwd10" else -10))
        new = Source(discord.FFmpegPCMAudio(
            now["stream"],
            before_options=f"-nostdin -reconnect 1 -reconnect_streamed 1 -ss {pos:.0f}",
            options="-vn",
        ), volume=state["volume"])
        new.offset = pos
        voice.source = new
        old.cleanup()
        text = f"الموضع {int(pos) // 60}:{int(pos) % 60:02d}"
    else:
        text = "ما في أغنية شغالة."
    await m.إرسال_متابعة_آمن(interaction, content=text, ephemeral=True)


class More(discord.ui.View):
    def __init__(self, hub, room_id, guild):
        super().__init__(timeout=None)
        for i, (action, name, fallback) in enumerate(MORE):
            button = discord.ui.Button(emoji=r._emoji(hub, guild, name, fallback), row=i // 5)
            button.callback = self.make(hub, room_id, action)
            self.add_item(button)

    def make(self, hub, room_id, action):
        async def run(interaction):
            await room_action(hub, room_id, action, interaction)
        return run


# lock / hide / chat on the first panel now only close
class Panel(r.Panel):
    def _action(self, action):
        if action not in FORCE:
            return super()._action(action)

        async def run(interaction):
            await room_action(self.hub, self.room_id, action, interaction)
        return run


m.لوحة_تحكم_الروم_المؤقت = Panel

# --- delete empty rooms, and send the second message under the panel
_update = Hub.تحديث_لوحة_الروم_المؤقت
locks = {}


async def update(self, room_id, إجبار_الإرسال=False):
    async with locks.setdefault(room_id, asyncio.Lock()):
        data = self.temp_rooms.get(room_id)
        if not data:
            return
        born = data.setdefault("born", time.monotonic())
        room = self.parent_bot.get_channel(room_id)
        if room and time.monotonic() - born > 30 and all(x.bot for x in room.members):
            await self.حذف_روم_مؤقت(room_id)
            return
        before = data.get("panel_message")
        await _update(self, room_id, إجبار_الإرسال)
        panel = data.get("panel_message")
        if panel and panel is not before:
            try:
                if data.get("extra_message"):
                    await data["extra_message"].delete()
            except Exception:
                pass
            try:
                view = More(self, room_id, panel.guild)
                data["extra_message"] = await panel.channel.send(view=view)
            except Exception as exc:
                print("[EXTRA PANEL FAILED]", exc, flush=True)


Hub.تحديث_لوحة_الروم_المؤقت = update
