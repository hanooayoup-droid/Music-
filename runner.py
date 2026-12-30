import asyncio
import time

import discord

import music_bot as m

print("[START] runner", flush=True)

try:
    import zakhrafa_fix  # noqa: F401
except Exception as exc:
    print("[ZAKHRAFA FAILED]", exc, flush=True)

REFRESH = 120

# 1) voice connect
_orig_connect = discord.abc.Connectable.connect


async def _connect(self, *args, **kwargs):
    kwargs.pop("self_deaf", None)
    return await _orig_connect(self, *args, **kwargs)


discord.abc.Connectable.connect = _connect

# 2) one panel at a time per room
_orig_update = m.مدير_هب_الميوزك.تحديث_لوحة_الروم_المؤقت
_locks, _waiting, _last = {}, {}, {}


async def _update(self, room_id, إجبار_الإرسال=False):
    if room_id in _waiting:
        _waiting[room_id] = _waiting[room_id] or إجبار_الإرسال
        return
    _waiting[room_id] = إجبار_الإرسال
    async with _locks.setdefault(room_id, asyncio.Lock()):
        await asyncio.sleep(1)
        force = _waiting.pop(room_id, False)
        _last[room_id] = time.monotonic()
        await _orig_update(self, room_id, force)


m.مدير_هب_الميوزك.تحديث_لوحة_الروم_المؤقت = _update

# 3) emoji buttons (name in server, fallback)
BUTTONS = [
    ("play", "1_", "▶"), ("pause", "3_", "⏸"), ("stop", "2_", "⏹"),
    ("prev", "11_", "⏮"), ("next", "10_", "⏭"),
    ("loop", "loop", "🔁"), ("auto", "smartautoplay", "🔀"),
    ("down", "10_low", "🔉"), ("up", "10raf", "🔊"), ("queue", "12_", "📜"),
    ("rename", "rename", "✏"), ("limit", "limit", "👥"),
    ("lock_toggle", "lock", "🔒"), ("hide_toggle", "hide", "🙈"),
    ("chat_toggle", "lock_chat", "💬"),
    ("mute", "mute_all", "🔇"), ("deafen", "unmute_all", "🎧"),
    ("move", "invite", "📥"), ("kick", "clear_chat", "👢"), ("ban", "ban", "⛔"),
    ("unban", "unban", "✅"), ("trust", "trust", "🤝"), ("untrust", "untrust", "➖"),
    ("reset_avatar", "bot", "🤖"), ("delete_room", "exit", "🚪"),
]
PLAYBACK = ("pause", "stop", "prev", "next", "loop", "auto", "down", "up", "queue")


def _emoji(hub, guild, name, fallback):
    emojis = list(guild.emojis) if guild else []
    bots = [hub.parent_bot] + [s.get("bot_ref") for s in hub.slots.values()]
    for bot in bots:
        if bot:
            emojis += list(bot.emojis)
    for emoji in emojis:
        if emoji.name.lower() == name and emoji.available:
            return emoji
    return fallback


class _Choice:
    def __init__(self, hub, room_id, value):
        self.هب, self.معرف_الروم, self.values = hub, room_id, [value]


async def _playback(hub, room_id, action, interaction):
    data = hub.temp_rooms.get(room_id)
    if not data or interaction.user.id != data["owner_id"]:
        await interaction.response.send_message("لصاحب الروم فقط.", ephemeral=True)
        return
    if not await m.تأجيل_آمن(interaction):
        return
    bot = hub.slots[data["slot"]]["bot_ref"]
    gid = interaction.guild.id
    state = bot._state(gid)
    voice = interaction.guild.voice_client
    text = "تم."
    try:
        if action == "pause":
            if voice and voice.is_paused():
                voice.resume()
                text = "استمر التشغيل."
            elif voice and voice.is_playing():
                voice.pause()
                text = "إيقاف مؤقت."
            else:
                text = "ما في أغنية شغالة."
        elif action == "stop":
            state["stopped_manually"] = True
            state["play_generation"] += 1
            state["current"] = None
            if voice:
                voice.stop()
        elif action == "next":
            if state["queue"]:
                await bot.تشغيل_مقطع(gid, state["queue"].pop(0))
            elif not (state["autoplay"] and await _auto(bot, gid)):
                text = "ما في أغنية بعدها."
        elif action == "prev":
            if state["history"]:
                if state.get("current"):
                    state["queue"].insert(0, state["current"])
                state["back"] = True
                await bot.تشغيل_مقطع(gid, state["history"].pop())
            else:
                text = "ما في أغنية قبلها."
        elif action in ("loop", "auto"):
            key = "loop" if action == "loop" else "autoplay"
            state[key] = not state[key]
            text = ("اشتغل " if state[key] else "اتقفل ") + ("التكرار." if action == "loop" else "التشغيل التلقائي.")
        elif action in ("up", "down"):
            step = 0.1 if action == "up" else -0.1
            state["volume"] = round(min(1.0, max(0.0, state["volume"] + step)), 1)
            if voice and voice.source:
                voice.source.volume = state["volume"]
            text = f"الصوت {int(state['volume'] * 100)}%"
        elif action == "queue":
            names = [f"{i}. {x['title'][:60]}" for i, x in enumerate(state["queue"][:10], 1)]
            text = "\n".join(names) or "القائمة فاضية."
    except Exception as exc:
        print("[BUTTON FAILED]", action, exc, flush=True)
        text = "حصل خطأ، شوف السجل."
    await m.إرسال_متابعة_آمن(interaction, content=text, ephemeral=True)


class Panel(discord.ui.View):
    def __init__(self, hub, room_id, السيرفر=None):
        super().__init__(timeout=None)
        self.hub, self.room_id = hub, room_id
        for i, (action, name, fallback) in enumerate(BUTTONS):
            button = discord.ui.Button(
                emoji=_emoji(hub, السيرفر, name, fallback),
                style=discord.ButtonStyle.secondary,
                row=i // 5,
            )
            button.callback = self._action(action)
            self.add_item(button)

    def _action(self, action):
        async def run(interaction):
            if action == "play":
                await _old_panel._تشغيل(_Play(self.hub, self.room_id), interaction)
            elif action in PLAYBACK:
                await _playback(self.hub, self.room_id, action, interaction)
            else:
                choice = _Choice(self.hub, self.room_id, action)
                await m.قائمة_تحكم_الروم.callback(choice, interaction)
        return run


class _Play:
    def __init__(self, hub, room_id):
        self.هب, self.معرف_الروم = hub, room_id


_old_panel = m.لوحة_تحكم_الروم_المؤقت
m.لوحة_تحكم_الروم_المؤقت = Panel

# history and autoplay
_play = m.بوت_الميوزك.تشغيل_مقطع
_finished = m.بوت_الميوزك.عند_انتهاء_المقطع


async def _play_item(self, gid, item, الطالب=None):
    state = self._state(gid)
    old, back = state.get("current"), state.pop("back", False)
    if old and not back and old.get("url") != item.get("url"):
        state["history"] = (state["history"] + [old])[-20:]
    await _play(self, gid, item, الطالب=الطالب)


async def _auto(bot, gid):
    state = bot._state(gid)
    now = state.get("current")
    if not now:
        return False
    query = now.get("uploader")
    if not query or query == "غير معروف":
        query = now.get("title")
    found = await asyncio.get_running_loop().run_in_executor(m.منفذ_البحث, m.البحث_عن_مقطع, query)
    used = {x.get("url") for x in state["history"] + [now]}
    for item in found:
        if item["url"] not in used:
            await bot.تشغيل_مقطع(gid, item)
            return True
    return False


async def _finished_item(self, gid, generation=None):
    state = self._state(gid)
    if generation is not None and state.get("play_generation") != generation:
        return
    if state["autoplay"] and not state["loop"] and not state["queue"] and not state["stopped_manually"]:
        if await _auto(self, gid):
            return
    await _finished(self, gid, generation)


m.بوت_الميوزك.تشغيل_مقطع = _play_item
m.بوت_الميوزك.عند_انتهاء_المقطع = _finished_item


# if YouTube refuses, try SoundCloud
async def _fallback(self, item):
    loop = asyncio.get_running_loop()
    try:
        url = await loop.run_in_executor(m.منفذ_البحث, m.استخراج_رابط_البث, item["url"])
        return item, url
    except Exception as exc:
        print("[TRY SOUNDCLOUD]", str(exc)[-150:], flush=True)
    query = m._تنظيف_استعلام_بديل(item.get("title", ""), "")
    found = await loop.run_in_executor(m.منفذ_البحث, m._تشغيل_محرك_بحث, "sc", query, 8)
    for other in found[:5]:
        try:
            url = await loop.run_in_executor(m.منفذ_البحث, m.استخراج_رابط_البث, other["url"])
            return {**item, "url": other["url"], "source": "sc"}, url
        except Exception:
            continue
    raise RuntimeError("يوتيوب رفض، وما لقيتها في ساوند كلاود.")


m.بوت_الميوزك._استخراج_مع_بديل = _fallback

# 4) only the parent manages rooms, and it stays in creator room 1
Bot = m.بوت_الميوزك
_ready, _voice, _message = Bot.on_ready, Bot.on_voice_state_update, Bot.on_message


async def _stay(bot):
    channel = bot.get_channel(m.معرف_كريت_روم_1)
    if channel is None:
        print("[PARENT] creator room 1 not found", flush=True)
        return
    voice = channel.guild.voice_client
    if voice and voice.is_connected():
        return
    try:
        await bot.connect_vc(channel.guild, channel)
    except Exception as exc:
        print("[PARENT JOIN FAILED]", exc, flush=True)


async def _loop(bot):
    while not bot.is_closed():
        await _stay(bot)
        for room_id in list(bot.hub.temp_rooms):
            if time.monotonic() - _last.get(room_id, 0) >= REFRESH:
                try:
                    await bot.hub.تحديث_لوحة_الروم_المؤقت(room_id)
                except Exception as exc:
                    print("[REFRESH FAILED]", exc, flush=True)
        await asyncio.sleep(10)


async def on_ready(self):
    if self.slot != 0:
        return await _ready(self)
    print(f"[PARENT READY] {self.user}", flush=True)
    if getattr(self, "_room_loop", None) is None:
        self._room_loop = asyncio.create_task(_loop(self))


async def on_voice_state_update(self, member, before, after):
    if self.slot == 0 and before.channel != after.channel:
        await _voice(self, member, before, after)


async def on_message(self, message):
    if self.slot == 0:
        await _message(self, message)


Bot.on_ready = on_ready
Bot.on_voice_state_update = on_voice_state_update
Bot.on_message = on_message

asyncio.run(m.run_sudanship_hub())
