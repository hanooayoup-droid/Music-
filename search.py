"""Search (Spotify + YouTube + SoundCloud) and stream extraction."""
import atexit
import base64
import json
import os
import re
import tempfile
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait

import yt_dlp

from debuglog import report

POOL = ThreadPoolExecutor(max_workers=6)       # jobs started by the bot
_ENGINES = ThreadPoolExecutor(max_workers=6)   # parallel engines inside one search
BLOCKED_WORDS = ("drm", "preview", "snippet", "teaser", "trailer", "reaction",
                 "mixtape", "dj set", "full album")
LONG_OK = ("quran", "surah", "recitation", "قرآن", "قران", "سورة", "سوره", "تلاوة",
           "تلاوه", "مصحف", "podcast", "episode", "interview", "بودكاست", "حلقة", "لقاء")
DIRECT = (".mp3", ".ogg", ".wav", ".m3u8", ".aac", ".flac", ".opus")
_search_cache, _stream_cache = {}, {}
_token = [None, 0.0]
_yt_blocked = [0.0]      # لحد متين نتجاوز يوتيوب بعد ما يحجبنا


def yt_blocked():
    return time.monotonic() < _yt_blocked[0]


def _is_youtube(url):
    host = urllib.parse.urlparse(url or "").netloc.lower()
    return "youtube.com" in host or "youtu.be" in host


def _note_block(exc):
    if "sign in to confirm" in str(exc).lower():
        _yt_blocked[0] = time.monotonic() + 600


def _cookie_file():
    """Optional: put the content of a YouTube cookies.txt in the YT_COOKIES variable."""
    data = os.getenv("YT_COOKIES", "").strip()
    if not data:
        return None
    handle = tempfile.NamedTemporaryFile("w", delete=False, suffix=".txt")
    handle.write(data + "\n")
    handle.close()
    atexit.register(lambda: os.path.exists(handle.name) and os.unlink(handle.name))
    return handle.name


_COOKIES = _cookie_file()


def _ydl(**extra):
    opts = {"quiet": True, "no_warnings": True, "skip_download": True,
            "socket_timeout": 8, "noplaylist": True, **extra}
    if _COOKIES:
        opts["cookiefile"] = _COOKIES
    return yt_dlp.YoutubeDL(opts)


def is_url(text):
    return text.lower().startswith(("http://", "https://"))


def _is_direct(url):
    return is_url(url) and urllib.parse.urlparse(url).path.lower().endswith(DIRECT)


def _track(item, source, url=None):
    thumbs = item.get("thumbnails") or []
    url = url or item.get("webpage_url") or item.get("url")
    return {
        "title": (item.get("title") or "بدون عنوان").strip(),
        "uploader": (item.get("uploader") or item.get("channel") or "غير معروف").strip(),
        "duration": item.get("duration"),
        "thumbnail": item.get("thumbnail") or (thumbs[-1].get("url") if thumbs else None),
        "url": url,
        "source": source,
    }


def _engine(source, query, long_ok, limit=10):
    prefix = {"yt": "ytsearch", "sc": "scsearch"}[source]
    try:
        with _ydl(extract_flat=True) as ydl:
            data = ydl.extract_info(f"{prefix}{limit}:{query}", download=False)
    except Exception as exc:
        report(f"البحث ({source})", str(exc))
        return []
    found = []
    for item in (data or {}).get("entries") or []:
        if not item:
            continue
        track = _track(item, source)
        url, title, length = track["url"] or "", track["title"].lower(), track["duration"]
        if not url or any(part in url.lower() for part in ("/sets/", "/albums/", "/playlists/")):
            continue
        if not long_ok:
            if any(word in title for word in BLOCKED_WORDS):
                continue
            if length and not 60 <= length <= 3600:
                continue
        found.append(track)
    return found


# ---------------- Spotify (metadata only: it gives no audio) ----------------
def _spotify(path):
    cid, secret = os.getenv("SPOTIFY_CLIENT_ID", ""), os.getenv("SPOTIFY_CLIENT_SECRET", "")
    if not cid or not secret:
        return None
    try:
        if time.monotonic() >= _token[1]:
            auth = base64.b64encode(f"{cid}:{secret}".encode()).decode()
            request = urllib.request.Request(
                "https://accounts.spotify.com/api/token", b"grant_type=client_credentials",
                {"Authorization": "Basic " + auth})
            with urllib.request.urlopen(request, timeout=5) as response:
                data = json.load(response)
            _token[:] = [data["access_token"], time.monotonic() + data["expires_in"] - 60]
        request = urllib.request.Request("https://api.spotify.com/v1/" + path,
                                         headers={"Authorization": "Bearer " + _token[0]})
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)
    except Exception as exc:
        report("سبوتيفاي", exc)
        return None


def _spotify_track(item):
    artists = ", ".join(a["name"] for a in item.get("artists") or [])
    images = (item.get("album") or {}).get("images") or []
    return {"title": item["name"], "uploader": artists or "غير معروف",
            "duration": int(item.get("duration_ms", 0) / 1000) or None,
            "thumbnail": images[0]["url"] if images else None,
            "url": None, "source": "sp"}


def _spotify_search(query):
    data = _spotify("search?" + urllib.parse.urlencode({"q": query, "type": "track", "limit": 5}))
    return [_spotify_track(x) for x in ((data or {}).get("tracks") or {}).get("items") or []]


def _from_link(url):
    if _is_direct(url):
        name = os.path.basename(urllib.parse.urlparse(url).path) or "بث مباشر"
        return [_track({"title": name, "uploader": "رابط مباشر"}, "link", url)]
    if "open.spotify.com" in url:
        match = re.search(r"/track/([A-Za-z0-9]+)", url)
        data = _spotify("tracks/" + match.group(1)) if match else None
        if data:
            return [_spotify_track(data)]
        try:  # works without Spotify keys (title only)
            link = "https://open.spotify.com/oembed?url=" + urllib.parse.quote(url, safe="")
            with urllib.request.urlopen(link, timeout=5) as response:
                title = json.load(response).get("title", "")
            return search(title)[:1] if title else []
        except Exception:
            return []
    try:
        with _ydl() as ydl:
            return [_track(ydl.extract_info(url, download=False), "link", url)]
    except Exception as exc:
        _note_block(exc)
        report("فتح الرابط", str(exc))
        if _is_youtube(url):          # نجيب العنوان ونشغلها من ساوند كلاود
            try:
                link = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(url, safe="")
                with urllib.request.urlopen(link, timeout=5) as response:
                    title = json.load(response).get("title", "")
                return _engine("sc", _clean(title), True, 5)[:1] if title else []
            except Exception as error:
                report("عنوان يوتيوب", error)
        return []


def search(query):
    query = " ".join((query or "").split())
    if not query:
        return []
    if query.startswith("spotify:"):
        query = "https://open.spotify.com/" + query[8:].replace(":", "/")
    if is_url(query):
        return _from_link(query)
    key = query.lower()
    hit = _search_cache.get(key)
    if hit and time.monotonic() - hit[0] < 300:
        return [dict(x) for x in hit[1]]
    long_ok = any(word in key for word in LONG_OK)
    jobs = {"sp": _ENGINES.submit(_spotify_search, query),
            "yt": _ENGINES.submit(_engine, "yt", query, long_ok, 8),
            "sc": _ENGINES.submit(_engine, "sc", query, long_ok, 8)}
    # ما ننتظر المصدر البطيء: بعد 3.5 ثانية نعرض الوصل
    done, _ = wait(jobs.values(), timeout=3.5)
    if not any(job.result() for job in done):
        done, _ = wait(jobs.values(), timeout=12)
    got = {name: (job.result() if job in done else []) for name, job in jobs.items()}
    complete = len(done) == len(jobs)
    order = ("sc", "yt") if yt_blocked() else ("yt", "sc")
    results = got["sp"][:4]
    for i in range(8):
        results += [got[n][i] for n in order if i < len(got[n])]
    results = results[:24]
    if results and complete:
        if len(_search_cache) > 200:
            _search_cache.clear()
        _search_cache[key] = (time.monotonic(), [dict(x) for x in results])
    return results


# ---------------- stream ----------------
def _extract(url):
    if _is_direct(url):
        return url, None
    hit = _stream_cache.get(url)
    if hit and time.monotonic() - hit[0] < 1200:
        return hit[1], hit[2]
    with _ydl(format="bestaudio/best") as ydl:
        info = ydl.extract_info(url, download=False)
    stream = (info or {}).get("url")
    if not stream:
        raise RuntimeError("no audio stream")
    agent = (info.get("http_headers") or {}).get("User-Agent")
    if len(_stream_cache) > 300:
        _stream_cache.clear()
    _stream_cache[url] = (time.monotonic(), stream, agent)
    return stream, agent


def _clean(title):
    title = re.sub(r"\([^)]*\)|\[[^\]]*\]|\.(m4a|mp3)\b", " ", title)
    title = re.sub(r"(?i)official|music video|audio|lyrics|[|]", " ", title)
    return " ".join(title.split())[:90]


def resolve(track):
    """Return (track, stream_url, user_agent). If one source refuses, try others."""
    url = track["url"]
    if url and not (yt_blocked() and _is_youtube(url)):
        try:
            return (track, *_extract(url))
        except Exception as exc:
            _note_block(exc)
            report("مصدر الأغنية", str(exc))
    artist = "" if track["uploader"] == "غير معروف" else track["uploader"]
    title = _clean(track["title"])
    queries = list(dict.fromkeys([_clean(f"{artist} {title}"), title]))
    for source in ("yt", "sc"):
        for query in queries:
            if source == "yt" and yt_blocked():
                break
            for other in _engine(source, query, True, 5)[:3]:
                if other["duration"] and other["duration"] < 45:
                    continue          # مقطع تجريبي
                try:
                    stream, agent = _extract(other["url"])
                except Exception as exc:
                    _note_block(exc)
                    if source == "yt" and yt_blocked():
                        break
                    continue
                merged = {**track, "url": other["url"],
                          "duration": other["duration"] or track["duration"],
                          "thumbnail": track["thumbnail"] or other["thumbnail"]}
                return merged, stream, agent
    raise RuntimeError("المصدر رفض، وما لقيت نسخة شغالة." +
                       (" sign in to confirm" if yt_blocked() else ""))
