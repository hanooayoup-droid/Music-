# Two-bot Discord music prototype

Railway variables:
- PARENT_TOKEN: token for the control/parent bot
- CHILD_TOKEN: token for the music/child bot

Both bots must be invited to the same server. Enable Message Content Intent for the parent if using `!panel`.
Run `!panel` in a text channel, then press the summon button while connected to a voice channel.

The music bot uses yt-dlp's SoundCloud search (`scsearch5`) and FFmpeg. Respect SoundCloud terms and creator rights. This is a prototype; test voice playback and logs before production.
