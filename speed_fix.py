import concurrent.futures
import time

import yt_dlp

import music_bot as _mb

_orig_media_search = _mb.media_search

_PREFIX = {"yt": "ytsearch", "sc": "scsearch", "bc": "bcsearch"}
_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=8)
STREAM_CACHE = {}
STREAM_TTL = 1800


def _search_one(engine, query, limit, allow_quran, allow_podcast):
    prefix = _PREFIX.get(engine)
    if not prefix:
        return []
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "socket_timeout": 8,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            data = ydl.extract_info(f"{prefix}{limit}:{query}", download=False)
    except Exception as exc:
        print("[SEARCH FAIL]", engine, str(exc)[:150], flush=True)
        return []
    results = []
    seen = set()
    for item in (data or {}).get("entries") or []:
        if not item:
            continue
        is_pod = allow_podcast or _mb._is_podcast_query(item.get("title") or "")
        if not _mb._is_valid_media_item(item, allow_quran=allow_quran, allow_podcast=is_pod):
            continue
        url = item.get("webpage_url") or item.get("url")
        if not url or url in seen:
            continue
        seen.add(url)
        thumbs = item.get("thumbnails") or []
        thumb = item.get("thumbnail") or (thumbs[-1].get("url") if thumbs else None)
        results.append({
            "title": (item.get("title") or "Untitled").strip(),
            "url": url,
            "thumbnail": thumb,
            "duration": item.get("duration"),
            "uploader": (item.get("uploader") or item.get("channel") or "Unknown artist").strip(),
            "source": engine,
        })
    return results


def media_search(query, preferred_engine=None):
    raw = " ".join((query or "").strip().split())
    if not raw or _mb._is_url(raw) or _mb._is_direct_audio_url(raw):
        return _orig_media_search(query, preferred_engine)

    allow_quran = _mb._is_quran_query(raw)
    allow_podcast = _mb._is_podcast_query(raw)
    order = list(_mb.ALLOWED_SEARCH_ENGINES)
    if preferred_engine:
        order = [preferred_engine] + [e for e in order if e != preferred_engine]

    key = f"{','.join(order)}|{raw.lower()}|q={allow_quran}|p={allow_podcast}"
    cached = _mb.SEARCH_CACHE.get(key)
    if cached and (time.monotonic() - cached[0]) < _mb.SEARCH_CACHE_TTL:
        return [dict(x) for x in cached[1]]

    futures = [
        _POOL.submit(_search_one, e, raw, 14, allow_quran, allow_podcast)
        for e in order
    ]
    items = []
    seen = set()
    for f in futures:
        try:
            batch = f.result(timeout=12)
        except Exception:
            batch = []
        for it in batch:
            if it["url"] not in seen:
                seen.add(it["url"])
                items.append(it)

    final = items[:25]
    if final:
        _mb._prune_search_cache()
        _mb.SEARCH_CACHE[key] = (time.monotonic(), [dict(x) for x in final])
    return final


def resolve_stream(url):
    if _mb._is_direct_audio_url(url):
        return url
    hit = STREAM_CACHE.get(url)
    if hit and (time.monotonic() - hit[0]) < STREAM_TTL:
        return hit[1]
    opts = {
        "format": "bestaudio[protocol!*=m3u8]/bestaudio/best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "socket_timeout": 10,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise RuntimeError(str(exc)[-300:]) from exc
    stream = (info or {}).get("url")
    if not stream:
        fmts = (info or {}).get("requested_formats") or []
        stream = fmts[0].get("url") if fmts else None
    if not stream:
        raise RuntimeError("Could not resolve audio stream")
    if len(STREAM_CACHE) > 300:
        STREAM_CACHE.clear()
    STREAM_CACHE[url] = (time.monotonic(), stream)
    return stream


_mb.media_search = media_search
_mb.resolve_stream = resolve_stream
