sudanship | Music
Run: python runner.py (Railway uses the Dockerfile).
Variables
PARENT_TOKEN control bot (enable Server Members and Message Content intents)
CHILD_TOKEN, CHILD_TOKEN_2 ... CHILD_TOKEN_10 music bots
CREATOR_CHANNEL_ID_1, CREATOR_CHANNEL_ID_2
SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET optional, adds Spotify search results
YT_COOKIES optional, content of a cookies.txt (use a spare account) if YouTube refuses the server
MUSIC_LOG_FILE settings file; put it on a Railway volume so it survives redeploys
Commands
!بانل status
!لوق ميوزك / !لوق ادارة set the music log / admin notice channel
-ايقاف / -تشغيل (room owner) stop updating / resend the panel
Spotify provides no audio: the song is played from YouTube or SoundCloud.
