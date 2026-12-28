import asyncio
import os
import discord
from discord.ext import commands
from music_bot import MusicBot

def token(name):
    value=os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing Railway variable: {name}")
    return value

async def main():
    intents=discord.Intents.default()
    intents.guilds=True
    intents.voice_states=True
    intents.message_content=True

    child=MusicBot(command_prefix="!", intents=intents)
    parent=commands.Bot(command_prefix="!", intents=intents)

    child.parent_bot=parent

    @parent.event
    async def on_ready():
        print(f"[PARENT READY] {parent.user}", flush=True)

    @parent.command(name="panel")
    async def parent_panel(ctx):
        from music_bot import SummonView
        await ctx.reply(
            "🎧 **لوحة استدعاء الموسيقى**\nاضغط الزر لاستدعاء بوت الموسيقى إلى رومك الصوتي.",
            view=SummonView(child)
        )

    async def start_child():
        await child.start(token("CHILD_TOKEN"))

    async def start_parent():
        await parent.start(token("PARENT_TOKEN"))

    await asyncio.gather(start_parent(), start_child())

if __name__=="__main__":
    asyncio.run(main())
