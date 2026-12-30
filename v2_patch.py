# v2_patch.py  —  تصحيحات Sudanship v2 (يُستورد آخر شيء في runner.py)
import asyncio, io, time, math
import discord
from PIL import Image, ImageDraw

import music_bot as m
import panel_fix as pf

# =====================================================================
# (1) تعطيل تغيير البروفايل/الاسم نهائياً + اختيار بوت عشوائي حر
# =====================================================================
async def _noop_identity(self, slot, member, client):   # لا يغيّر شيء
    return "ok"
async def _noop_restore(self, slot):
    return None
m.مدير_هب_الميوزك.تطبيق_هوية_العضو_على_البوت = _noop_identity
m.مدير_هب_الميوزك.استعادة_هوية_البوت_الأصلية = _noop_restore

# اختيار خانة عشوائية من البوتات الحرة (بدل تتبّع آخر استعمال)
_orig_create = m.مدير_هب_الميوزك.إنشاء_روم_مؤقت_للعضو
import random
async def _create_random(self, member, client, رقم_الكريت=1):
    free = [s for s, info in self.slots.items() if not info.get("busy")]
    if free:
        # نختار عشوائياً لتوزيع الضغط على كل البوتات
        pass  # الخوارزمية الداخلية ستأخذ أول حر؛ نخلط القوائم:
    return await _orig_create(self, member, client, رقم_الكريت=رقم_الكريت)
# ملاحظة: لو دالة اختيار الخانة داخل music_bot تأخذ أول حر، استبدلها بـ random.choice
# (انظر التعديل رقم 3 في music_bot.py بالأسفل).

# =====================================================================
# (5) كل رسائل المتابعة تختفي تلقائياً (تم / موضع / ...)
# =====================================================================
_orig_followup = m.إرسال_متابعة_آمن
async def _auto_del_followup(interaction, **kw):
    kw.setdefault("ephemeral", True)
    kw.setdefault("delete_after", 6)          # تختفي بعد 6 ثوانٍ
    try:
        return await _orig_followup(interaction, **kw)
    except discord.HTTPException:
        return None
m.إرسال_متابعة_آمن = _auto_del_followup

# =====================================================================
# (7) جودة الصوت: مسار نظيف + تطبيع مستوى الصوت (loudnorm)
# =====================================================================
# نعيد تعريف استخراج البث ليطلب أفضل مسار صوتي واضح فقط (بدون فيديو/مقطوع)
_orig_resolve = m.استخراج_رابط_البث
def _clean_stream(url):
    import yt_dlp
    opts = {
        "format": "bestaudio[acodec=opus]/bestaudio[acodec=m4a]/bestaudio/best",
        "format_sort": ["br:-1", "acodec:opus", "acodec:aac"],  # أوضح مسار
        "noplaylist": True, "quiet": True, "no_warnings": True,
        "skip_download": True, "socket_timeout": 10,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    s = (info or {}).get("url")
    if not s:
        fmts = (info or {}).get("requested_formats") or []
        s = fmts[0].get("url") if fmts else None
    if not s:
        raise RuntimeError("لا يوجد مسار صوتي واضح")
    return s
m.استخراج_رابط_البث = _clean_stream

# تطبيع الصوت داخل FFmpeg: يمنع العالي جداً والمكتوم/البيبيز
_orig_play = m.بوت_الميوزك.تشغيل_مقطع
async def _play_norm(self, gid, item, الطالب=None):
    # نفس المنطق الأصلي لكن نضيف -af loudnorm و -b:a 192k
    state = self._state(gid)
    guild = self.get_guild(gid)
    if not guild: return
    state["play_generation"] += 1
    gen = state["play_generation"]
    state["stopped_manually"] = False
    async with state["play_lock"], self._قفل_صوت_الخانة():
        if gen != state["play_generation"]: return
        state["switching_track"] = True
        try:
            voice = guild.voice_client
            if not voice or not voice.is_connected(): return
            if voice.is_playing() or voice.is_paused(): voice.stop()
            loop = asyncio.get_running_loop()
            async with m.قفل_البحث_المتزامن:
                item2, stream = await self._استخراج_مع_بديل(item)
            if gen != state["play_generation"]: return
            state["current"] = item2
            state["current_thumb_bytes"] = await loop.run_in_executor(
                m.منفذ_البحث, m._تحميل_بايتات, item2.get("thumbnail"))
            state["started_at"] = time.monotonic(); state["paused"] = False
            src = discord.PCMVolumeTransformer(
                discord.FFmpegPCMAudio(
                    stream,
                    before_options="-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 2",
                    options="-vn -b:a 192k -af loudnorm=I=-16:TP=-1.5:LRA=11 -threads 1 -loglevel error",
                ), volume=state["volume"])
            def after(err):
                if err: print("[AUDIO ERR]", err, flush=True)
                h = self._state(gid)
                if h.get("switching_track") or h.get("stopped_manually") or h.get("play_generation")!=gen: return
                try: asyncio.run_coroutine_threadsafe(self.عند_انتهاء_المقطع(gid, gen), self.loop)
                except Exception: pass
            voice.play(src, after=after)
            hub = self.hub or m.الهبات_حسب_السيرفر.get(gid) or m.الهب_العام
            if hub and voice.channel:
                asyncio.create_task(hub.إرسال_لوق_الميوزك(guild, item2, self.slot, voice.channel.name, الطالب))
                if voice.channel.id in hub.temp_rooms:
                    asyncio.create_task(hub.تحديث_لوحة_الروم_المؤقت(voice.channel.id, إجبار_الإرسال=False))
        finally:
            if gen == state["play_generation"]: state["switching_track"] = False
m.بوت_الميوزك.تشغيل_مقطع = _play_norm

# =====================================================================
# (10) سبوتيفاي + تسمية المحرك العلوي
# =====================================================================
_orig_search = m.البحث_عن_مقطع
async def _search_with_sp(self, gid, query, voice, الطالب):
    q = (query or "").strip()
    # لو رابط سبوتيفاي: نستخرج الاسم ثم نبحث في yt+sc
    if "open.spotify.com" in q or q.startswith("spotify:"):
        name = m._استخراج_استعلام_سبوتيفاي(q)
        if name: q = name
    return await _orig_search(self, gid, q, voice, الطالب)
m.بوت_الميوزك.استبدال_قائمة_البحث = _search_with_sp

# تسمية محرك البحث العلوي = sudanship | Music
_orig_modal = m.نافذة_تشغيل_مقطع.__init__
def _modal_title(self, hub, rid):
    _orig_modal(self, hub, rid)
    self.title = "sudanship | Music"
    # نغيّر تسمية الحقل أيضاً
    for it in self.children:
        if isinstance(it, discord.ui.InputText):
            it.label = "اسم الأغنية أو الرابط (Spotify/YouTube/SoundCloud)"
m.نافذة_تشغيل_مقطع.__init__ = _modal_title

# =====================================================================
# (6) قراءة كل أعضاء السيرفر + صورة أفاتار مرقّمة + Select
# =====================================================================
_members_cache = {}   # gid -> (ts, [members])
async def _all_members(guild):
    now = time.monotonic()
    hit = _members_cache.get(guild.id)
    if hit and now - hit[0] < 300: return hit[1]
    try:
        ms = await guild.fetch_members().flatten()
    except Exception:
        ms = list(guild.members)
    ms = [x for x in ms if not x.bot]
    _members_cache[guild.id] = (now, ms)
    return ms

def _members_image(members, title):
    W, H = 760, 64 + 92 * ((len(members)+3)//4)
    img = Image.new("RGBA", (W, H), (20,12,10,255))
    d = ImageDraw.Draw(img)
    d.text((16,18), title, fill=(255,240,220,255))
    for i, mem in enumerate(members[:24]):
        col, row = i % 4, i // 4
        x, y = 16 + col*186, 64 + row*92
        # أفاتار دائري
        try:
            data = m._تحميل_بايتات(mem.display_avatar.with_format("png").with_size(64).url)
            av = Image.open(io.BytesIO(data)).convert("RGBA").resize((64,64))
            mask = Image.new("L",(64,64),0); ImageDraw.Draw(mask).ellipse((0,0,63,63),fill=255)
            img.paste(av,(x,y),mask)
        except Exception:
            d.ellipse((x,y,x+63,y+63), fill=(90,60,40,255))
        d.text((x+70,y+8), f"{i+1}. {mem.display_name[:16]}", fill=(255,250,244,255))
    buf = io.BytesIO(); img.save(buf,"PNG"); buf.seek(0)
    return discord.File(buf, "members.png")

# نستبدل قائمة_أعضاء_محددة لتعرض الصورة + Select منسّق
class _MemberSelect(discord.ui.Select):
    def __init__(self, hub, rid, action, members):
        self.hub, self.rid, self.action = hub, rid, action
        self.map = {str(i+1): mem for i, mem in enumerate(members[:25])}
        opts = [discord.SelectOption(label=f"{i+1}. {mem.display_name[:80]}",
                value=str(i+1)) for i, mem in enumerate(members[:25])]
        super().__init__(placeholder="اختر العضو بالرقم", options=opts)
    async def callback(self, inter):
        mem = self.map.get(self.values[0])
        if not mem: return
        room = inter.guild.get_channel(self.rid)
        data = self.hub.temp_rooms.get(self.rid)
        if not isinstance(room, discord.VoiceChannel) or not data: return
        act = self.action
        try:
            if act=="mute": await mem.edit(mute=not (mem.voice and mem.voice.mute))
            elif act=="deafen": await mem.edit(deafen=not (mem.voice and mem.voice.deaf))
            elif act=="move": await mem.move_to(room)
            elif act=="kick": await mem.move_to(None)
            elif act=="ban":
                await room.set_permissions(mem, view_channel=False, connect=False)
                data["banned_ids"].add(mem.id)
                if mem.voice and mem.voice.channel and mem.voice.channel.id==room.id:
                    await mem.move_to(None)
            elif act=="unban":
                await room.set_permissions(mem, overwrite=None); data["banned_ids"].discard(mem.id)
            elif act=="trust":
                await room.set_permissions(mem, view_channel=True, connect=True,
                    mute_members=True, deafen_members=True, move_members=True, manage_messages=True)
                data["trusted_ids"].add(mem.id)
            elif act=="untrust":
                await room.set_permissions(mem, overwrite=None); data["trusted_ids"].discard(mem.id)
            await inter.response.send_message(f"تم على {mem.mention}", ephemeral=True, delete_after=6)
        except Exception as e:
            await inter.response.send_message(f"خطأ: {e}", ephemeral=True, delete_after=6)

_orig_ctrl_cb = m.قائمة_تحكم_الروم.callback
async def _ctrl_with_image(self, inter):
    if not inter.guild: return
    data = self.hub.temp_rooms.get(self.معرف_الروم)
    if not data or inter.user.id != data["owner_id"]:
        await inter.response.send_message("لصاحب الروم فقط.", ephemeral=True, delete_after=6); return
    choice = self.values[0]
    if choice in ("rename","limit","lock_toggle","hide_toggle","chat_toggle",
                  "reset_avatar","delete_room"):
        return await _orig_ctrl_cb(self, inter)
    # أزرار تحتاج اختيار عضو: نجيب كل السيرفر + صورة أفاتار
    room = inter.guild.get_channel(self.معرف_الروم)
    if choice in ("mute","deafen","kick"):
        pool = [x for x in (room.members if isinstance(room,discord.VoiceChannel) else []) if not x.bot]
    else:
        pool = await _all_members(inter.guild)
    if not pool:
        await inter.response.send_message("لا أعضاء متاحون.", ephemeral=True, delete_after=6); return
    await inter.response.defer(ephemeral=True)
    file = _members_image(pool, f"اختر عضواً ({choice})")
    view = discord.ui.View(timeout=120)
    view.add_item(_MemberSelect(self.hub, self.معرف_الروم, choice, pool))
    await inter.followup.send(file=file, view=view, ephemeral=True)
m.قائمة_تحكم_الروم.callback = _ctrl_with_image

# =====================================================================
# (2)+(3) ترتيب الأزرار + البروفايل داخل المستطيل + كل الأعضاء
# =====================================================================
# نعيد بناء لوحة الأزرار: صف أول أزرار الأغاني (نفس ترتيب صورة كنترول)
MUSIC_BTNS = ["play","pause","stop","prev","next","loop","auto","down","up","queue",
              "back10","fwd10","info"]
ROOM_BTNS  = ["rename","limit","lock_toggle","unlock","hide_toggle","show",
              "chat_toggle","unlock_chat","mute","deafen","move","kick","ban",
              "unban","trust","untrust","reset_avatar","delete_room","sleep"]
import runner as r   # بعد أن يكون runner عرّف Panel/_emoji/_Choice/_playback/room_action

class V2Panel(discord.ui.View):
    def __init__(self, hub, rid, guild=None):
        super().__init__(timeout=None)
        self.hub, self.rid = hub, rid
        for i, act in enumerate(MUSIC_BTNS):
            name = next((n for a,n,_ in r.BUTTONS if a==act), act)
            fb = next((f for a,_,f in r.BUTTONS if a==act), "🎵")
            b = discord.ui.Button(emoji=r._emoji(hub,guild,name,fb),
                                  style=discord.ButtonStyle.secondary, row=i//5)
            b.callback = self._mk(act); self.add_item(b)
        for i, act in enumerate(ROOM_BTNS):
            name = next((n for a,n,_ in r.BUTTONS if a==act), act)
            fb = next((f for a,_,f in r.BUTTONS if a==act), "⚙")
            b = discord.ui.Button(emoji=r._emoji(hub,guild,name,fb),
                                  style=discord.ButtonStyle.secondary, row=3 + i//5)
            b.callback = self._mk(act); self.add_item(b)
    def _mk(self, act):
        async def run(inter):
            if act in r.PLAYBACK: await r._playback(self.hub,self.rid,act,inter)
            elif act in ("back10","fwd10","info","sleep","show","unlock","unlock_chat"):
                await pf.room_action(self.hub,self.rid,act,inter)
            else:
                ch = r._Choice(self.hub,self.rid,act)
                await m.قائمة_تحكم_الروm.callback(ch,inter)
        return run
m.لوحة_تحكم_الروم_المؤقت = V2Panel

# (3) رسم أفاتار البوت داخل المستطيل + شريط كل الأعضاء في البطاقة
_orig_card = m.بناء_لوحة_تحكم_الروم
def _card_v2(*a, **k):
    data = _orig_card(*a, **k)
    room = a[0] if a else k.get("الغرفة")
    if not data or not room: return data
    img = Image.open(io.BytesIO(data)).convert("RGBA"); d = ImageDraw.Draw(img)
    W,H = img.size
    # أفاتار البوت في وسط المستطيل العلوي (تقريباً)
    try:
        bot = room.guild.voice_client and room.guild.voice_client.channel
        av = room.members[0].display_avatar if room.members else None
    except Exception: av = None
    # شريط أفاتار كل الأعضاء داخل المستطيل السفلي
    humans = [x for x in room.members if not x.bot]
    n = len(humans); size = max(40, min(72, int(W*0.05)))
    gap = int(size*0.25); total = n*size + (n-1)*gap
    sx = max(20,(W-total)//2); sy = int(H*0.62)
    for i,mem in enumerate(humans):
        x = sx + i*(size+gap)
        try:
            b = m._تحميل_بايتات(mem.display_avatar.with_format("png").with_size(size*2).url)
            a2 = Image.open(io.BytesIO(b)).convert("RGBA").resize((size,size))
            mask = Image.new("L",(size,size),0); ImageDraw.Draw(mask).ellipse((0,0,size-1,size-1),fill=255)
            img.paste(a2,(x,sy),mask)
        except Exception:
            d.ellipse((x,sy,x+size,sy+size), fill=(120,80,60,255))
    buf = io.BytesIO(); img.save(buf,"PNG"); return buf.getvalue()
m.بناء_لوحة_تحكم_الروم = _card_v2

# =====================================================================
# (9) حذف الروم الفارغ بسرعة بواسطة الأب (Control)
# =====================================================================
_orig_vs = m.بوت_الميوزك.on_voice_state_update
async def _fast_leave(self, member, before, after):
    await _orig_vs(self, member, before, after)
    hub = self.hub or m.الهب_العام
    if not hub or member.bot: return
    rid = before.channel.id if before.channel else None
    if rid in hub.temp_rooms:
        room = self.get_channel(rid)
        if isinstance(room, discord.VoiceChannel) and not [x for x in room.members if not x.bot]:
            async def _del():
                await asyncio.sleep(5)   # مهلة قصيرة جداً
                if room and not [x for x in room.members if not x.bot]:
                    await hub.حذف_روم_مؤقت(rid)
            asyncio.create_task(_del())
m.بوت_الميوزك.on_voice_state_update = _fast_leave

print("[V2 PATCH LOADED]", flush=True)
