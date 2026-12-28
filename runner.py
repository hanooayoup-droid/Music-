import asyncio
import os
import discord
from discord.ext import commands
from music_bot import MusicBot, SummonView


def token(name):
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing Railway variable: {name}")
    return value


async def main():
    intents = discord.Intents.default()
    intents.guilds = True
    intents.voice_states = True
    intents.message_content = True

    child = MusicBot(command_prefix="!", intents=intents)
    parent = commands.Bot(command_prefix="!", intents=intents)
    child.parent_bot = parent

    @parent.event
    async def on_ready():
        print(f"[PARENT READY] {parent.user}", flush=True)

    @parent.command(name="panel")
    async def parent_panel(ctx):
        await ctx.reply(
            "🎧 **لوحة استدعاء الموسيقى**\nاضغط الزر لاستدعاء بوت الموسيقى إلى رومك الصوتي.",
            view=SummonView(child),
        )

    @parent.command(name="tone")
    async def parent_tone(ctx):
        if not ctx.author.voice or not isinstance(ctx.author.voice.channel, discord.VoiceChannel):
            await ctx.reply("ادخل روم صوتي أولاً.")
            return
        try:
            await child.play_tone(ctx.guild, ctx.author.voice.channel)
            await ctx.reply("شغلت نغمة تجريبية لمدة خمس ثواني. سمعتها؟")
        except Exception as exc:
            print(f"[TONE ERROR] {exc}", flush=True)
            await ctx.reply(f"فشلت التجربة: `{exc}`")

    await asyncio.gather(
        parent.start(token("PARENT_TOKEN")),
        child.start(token("CHILD_TOKEN")),
    )


if __name__ == "__main__":
    asyncio.run(main())
