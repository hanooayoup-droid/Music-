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
from concurrent.futures import ThreadPoolExecutor

import yt_dlp

POOL = ThreadPoolExecutor(max_workers=6)       # jobs started by the bot
_ENGINES = ThreadPoolExecutor(max_workers=6)   # parallel engines inside one search
BLOCKED_WORDS = ("drm", "preview", "snippet", "teaser", "trailer", "reaction",
                 "mixtape", "dj set", "full album")
LONG_OK = ("quran", "surah", "recitation", "قرآن", "قران", "سورة", "سوره", "تلاوة",
           "تلاوه", "مصحف", "podcast", "episode", "interview", "بودكاست", "حلقة", "لقاء")
DIRECT = (".mp3", ".ogg", ".wav", ".m3u8", ".aac", ".flac", ".opus")
_search_cache, _stream_cache = {}, {}
_token = [None, 0.0]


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
        print("[SEARCH FAILED]", source, str(exc)[:200], flush=True)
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
        print("[SPOTIFY FAILED]", exc, flush=True)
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
        print("[LINK FAILED]", str(exc)[:200], flush=True)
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
    spotify = _ENGINES.submit(_spotify_search, query)
    youtube = _ENGINES.submit(_engine, "yt", query, long_ok)
    cloud = _ENGINES.submit(_engine, "sc", query, long_ok)
    results = spotify.result()[:4]
    youtube, cloud = youtube.result(), cloud.result()
    for i in range(10):
        results += [group[i] for group in (youtube, cloud) if i < len(group)]
    results = results[:24]
    if results:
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


def resolve(track):
    """Return (track, stream_url, user_agent). If one source refuses, try others."""
    if track["url"]:
        try:
            return (track, *_extract(track["url"]))
        except Exception as exc:
            print("[SOURCE FAILED]", str(exc)[:200], flush=True)
    artist = "" if track["uploader"] == "غير معروف" else track["uploader"]
    query = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", f"{artist} {track['title']}")
    query = " ".join(query.split())[:90]
    for source in ("yt", "sc"):
        for other in _engine(source, query, True, 5)[:3]:
            try:
                stream, agent = _extract(other["url"])
            except Exception:
                continue
            merged = {**track, "url": other["url"],
                      "duration": other["duration"] or track["duration"],
                      "thumbnail": track["thumbnail"] or other["thumbnail"]}
            return merged, stream, agent
    raise RuntimeError("المصدر رفض، وما لقيت نسخة شغالة.")
