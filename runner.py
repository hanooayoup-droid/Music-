import asyncio

import discord

import music_bot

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

try:
    import zakhrafa_fix  # noqa: F401
except Exception as exc:
    print("[ZAKHRAFA FAILED]", exc, flush=True)

asyncio.run(music_bot.run_sudanship_hub())
