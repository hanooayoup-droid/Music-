import asyncio
import io
import unicodedata
import discord
import music_bot as _mb
from music_bot import MusicBot, PlayerView, build_player_card_bytes

REFRESH_SECONDS = 60


async def render_panel(self, guild_id, voice_channel=None, replace_old=False):
    state = self._state(guild_id)
    guild = self.get_guild(guild_id)
    if not guild:
        return None
    if voice_channel is not None:
        state["panel_voice_channel_id"] = voice_channel.id
    target_ch = voice_channel or self._get_voice_chat_channel(guild, state)
    if not target_ch:
        return None

    async with state["panel_lock"]:
        card = await asyncio.to_thread(build_player_card_bytes, state)

        def make_file():
            if not card:
                return None
            return discord.File(io.BytesIO(card), filename="player_card.png")

        msg = state.get("panel_message")
        if msg is not None and not replace_old and msg.channel.id == target_ch.id:
            try:
                f = make_file()
                if f is not None:
                    await msg.edit(attachments=[f], view=PlayerView(self, guild_id))
                else:
                    await msg.edit(view=PlayerView(self, guild_id))
                return msg
            except Exception as exc:
                print("[PANEL EDIT FAILED]", exc, flush=True)

        if msg is not None:
            try:
                await msg.delete()
            except Exception:
                pass
            state["panel_message"] = None

        try:
            f = make_file()
            if f is not None:
                msg = await target_ch.send(file=f, view=PlayerView(self, guild_id))
            else:
                msg = await target_ch.send(view=PlayerView(self, guild_id))
            state["panel_message"] = msg
            return msg
        except Exception as exc:
            print("[PANEL SEND ERROR]", exc, flush=True)
            return None


def start_panel_ticker(self, guild_id):
    state = self._state(guild_id)
    old = state.get("ticker_task")
    if old and not old.done():
        old.cancel()

    async def ticker():
        try:
            while True:
                await asyncio.sleep(REFRESH_SECONDS)
                guild = self.get_guild(guild_id)
                vc = guild.voice_client if guild else None
                if not guild or not vc or not vc.is_connected():
                    break
                st = self._state(guild_id)
                msg = st.get("panel_message")
                last_id = getattr(vc.channel, "last_message_id", None)
                chat_moved = msg is not None and last_id is not None and last_id != msg.id
                await self.render_panel(guild_id, voice_channel=vc.channel, replace_old=chat_moved)
        except asyncio.CancelledError:
            return

    state["ticker_task"] = asyncio.create_task(ticker())


MusicBot.render_panel = render_panel
MusicBot._start_panel_ticker = start_panel_ticker

_orig_sanitize = _mb._sanitize_for_canvas
_mb._sanitize_for_canvas = lambda text: _orig_sanitize(unicodedata.normalize("NFKC", text or ""))
