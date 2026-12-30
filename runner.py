import asyncio
import time

import discord

import music_bot as m

try:
    import zakhrafa_fix  # noqa: F401
except Exception as exc:
    print("[ZAKHRAFA FAILED]", exc, flush=True)

REFRESH = 120

# 1) voice connect
_orig_connect = discord.abc.Connectable.connect


async def _connect(self, *args, **kwargs):
    deaf = kwargs.pop("self_deaf", False)
    voice = await _orig_connect(self, *args, **kwargs)
    if deaf:
        try:
            await self.guild.change_voice_state(channel=self, self_deaf=True)
        except Exception as exc:
            print("[DEAF FAILED]", exc, flush=True)
    return voice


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

# 3) all controls as buttons
BUTTONS = [
    ("rename", "الاسم"), ("limit", "العدد"), ("lock_toggle", "قفل/فتح"),
    ("hide_toggle", "إخفاء/إظهار"), ("chat_toggle", "الشات"),
    ("mute", "ميوت"), ("deafen", "ديفن"), ("move", "سحب"),
    ("kick", "طرد"), ("ban", "حظر"),
    ("unban", "فك حظر"), ("trust", "ثقة"), ("untrust", "إزالة ثقة"),
    ("reset_avatar", "صورة البوت"), ("delete_room", "حذف الروم"),
]


class _Choice:
    def __init__(self, hub, room_id, value):
        self.هب, self.معرف_الروم, self.values = hub, room_id, [value]


class Panel(m.لوحة_تحكم_الروم_المؤقت):
    def __init__(self, hub, room_id, السيرفر=None):
        super().__init__(hub, room_id, السيرفر=السيرفر)
        for item in list(self.children):
            if isinstance(item, discord.ui.Select):
                self.remove_item(item)
        for i, (value, label) in enumerate(BUTTONS):
            style = discord.ButtonStyle.danger if value == "delete_room" else discord.ButtonStyle.secondary
            button = discord.ui.Button(label=label, style=style, row=1 + i // 5)
            button.callback = self._action(value)
            self.add_item(button)

    def _action(self, value):
        async def run(interaction):
            choice = _Choice(self.هب, self.معرف_الروم, value)
            await m.قائمة_تحكم_الروم.callback(choice, interaction)
        return run


m.لوحة_تحكم_الروم_المؤقت = Panel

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
