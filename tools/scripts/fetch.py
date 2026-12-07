#!/usr/bin/env python3
"""Get a stream's audio (never the whole video), its chat replay, and later only the minutes needed.

  fetch.py audio <url-or-file> [--work work] [--cookies chrome]
      -> work/<id>/audio.*, meta.json, chat.json (YouTube replays with chat)
  fetch.py section <work/<id>> <start> <end> --out section.mp4 [--cookies chrome]
      -> just that part of the video, cut exactly (for rendering a clip)
  fetch.py find [--query "gta 6"] [--limit 15]
      -> today's biggest matching YouTube streams (live now + recent long VODs)
"""
import argparse, glob, json, os, re, shutil, subprocess, sys


def ydl(opts, cookies):
    from yt_dlp import YoutubeDL
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, **opts}
    if cookies:
        opts["cookiesfrombrowser"] = (cookies,)
    return YoutubeDL(opts)


def platform_of(url, extractor=""):
    s = (url + " " + extractor).lower()
    for p in ("twitch", "kick", "youtube"):
        if p in s:
            return p
    return "youtube"


def hms(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def cmd_audio(a):
    os.makedirs(a.work, exist_ok=True)
    if os.path.exists(a.src):  # a local file (uploaded VOD)
        src = os.path.abspath(a.src)
        sid = re.sub(r"[^A-Za-z0-9_-]", "_", os.path.splitext(os.path.basename(src))[0])[:60]
        d = os.path.join(a.work, sid)
        os.makedirs(d, exist_ok=True)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-vn", "-ac", "1",
                        "-c:a", "aac", "-b:a", "64k", os.path.join(d, "audio.m4a")], check=True)
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                    "-of", "csv=p=0", src], capture_output=True, text=True).stdout)
        meta = {"id": sid, "url": src, "local": True, "title": sid, "channel": a.channel or "",
                "handle": a.channel or "", "platform": a.platform or "kick", "duration": dur}
    else:
        with ydl({"skip_download": True}, a.cookies) as y:
            info = y.extract_info(a.src, download=False)
        sid = info["id"]
        d = os.path.join(a.work, sid)
        os.makedirs(d, exist_ok=True)
        if info.get("is_live"):
            sys.exit("This stream is still live. Clip the VOD/replay once it ends "
                     "(or pass the replay link).")
        print(f"downloading audio only: {info.get('title')} ({hms(info.get('duration') or 0)})",
              file=sys.stderr)
        with ydl({"format": "bestaudio/audio_only/worstaudio/worst",
                  "outtmpl": os.path.join(d, "audio.%(ext)s")}, a.cookies) as y:
            y.download([a.src])
        handle = (info.get("uploader_id") or info.get("channel") or info.get("uploader") or "").lstrip("@")
        meta = {"id": sid, "url": info.get("webpage_url") or a.src, "local": False,
                "title": info.get("title"), "channel": info.get("channel") or info.get("uploader"),
                "handle": a.channel or handle,
                "platform": a.platform or platform_of(a.src, info.get("extractor_key", "")),
                "duration": info.get("duration"), "upload_date": info.get("upload_date"),
                "chapters": [{"start": hms(c["start_time"]), "end": hms(c["end_time"]), "title": c.get("title")}
                             for c in (info.get("chapters") or [])]}
        if meta["platform"] == "youtube":  # chat replay, for chat-speed spikes
            try:
                with ydl({"skip_download": True, "writesubtitles": True,
                          "subtitleslangs": ["live_chat"],
                          "outtmpl": os.path.join(d, "chat")}, a.cookies) as y:
                    y.download([a.src])
                for f in glob.glob(os.path.join(d, "chat*.json")):
                    shutil.move(f, os.path.join(d, "chat.json"))
            except Exception as e:  # no chat replay is fine
                print(f"no chat replay ({e.__class__.__name__})", file=sys.stderr)
    with open(os.path.join(d, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    print(d)


def ts(s):
    sec = 0.0
    for p in str(s).split(":"):
        sec = sec * 60 + float(p)
    return sec


def hls_section(url, s, e, out, cookies):
    """Twitch/Kick VODs are HLS: download just the ~10 s segments that cover s..e
    (through Python, so proxies work), then cut exactly with ffmpeg. False if not HLS."""
    from urllib.parse import urljoin
    import tempfile
    with ydl({"skip_download": True}, cookies) as y:
        info = y.extract_info(url, download=False)
        fmts = [f for f in info.get("formats", [])
                if str(f.get("protocol", "")).startswith("m3u8") and f.get("vcodec") != "none"
                and f.get("acodec") != "none" and (f.get("height") or 0) <= 1080]
        if not fmts:
            return False
        f = max(fmts, key=lambda f: ((f.get("height") or 0), (f.get("fps") or 0)))
        playlist = y.urlopen(f["url"]).read().decode()
        segs, t, dur = [], 0.0, 0.0
        for line in playlist.splitlines():
            if line.startswith("#EXTINF:"):
                dur = float(line[8:].split(",")[0])
            elif line and not line.startswith("#"):
                if t + dur > s and t < e:
                    segs.append((t, urljoin(f["url"], line)))
                t += dur
        if not segs:
            sys.exit(f"{s}-{e} is outside the stream")
        with tempfile.NamedTemporaryFile(suffix=".ts", delete=False) as tmp:
            for _, u in segs:
                tmp.write(y.urlopen(u).read())
    t0 = segs[0][0]
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", str(s - t0), "-to", str(e - t0),
                    "-i", tmp.name, "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                    "-c:a", "aac", "-b:a", "192k", out], check=True)
    os.remove(tmp.name)
    return True


def cmd_section(a):
    meta = json.load(open(os.path.join(a.stream, "meta.json")))
    s, e = ts(a.start), ts(a.end)
    if meta.get("local"):
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", str(s), "-to", str(e),
                        "-i", meta["url"], "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                        "-c:a", "aac", "-b:a", "192k", a.out], check=True)
    elif hls_section(meta["url"], s, e, a.out, a.cookies):
        pass
    else:
        from yt_dlp.utils import download_range_func
        tmpl = os.path.splitext(a.out)[0] + ".%(ext)s"
        with ydl({"format": "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b",
                  "download_ranges": download_range_func(None, [(s, e)]),
                  "force_keyframes_at_cuts": True, "merge_output_format": "mp4",
                  "outtmpl": tmpl}, a.cookies) as y:
            y.download([meta["url"]])
    print(a.out)


def cmd_find(a):
    # YouTube search, live-now filter, plus long recent uploads (stream VODs)
    q = a.query.replace(" ", "+")
    found = {}
    for label, url in (("LIVE", f"https://www.youtube.com/results?search_query={q}&sp=EgJAAQ%253D%253D"),
                       ("VOD", f"https://www.youtube.com/results?search_query={q}+stream&sp=EgQIAhAB")):
        try:
            with ydl({"extract_flat": True, "playlistend": 40}, a.cookies) as y:
                res = y.extract_info(url, download=False)
        except Exception as e:
            print(f"{label} search failed: {e}", file=sys.stderr)
            continue
        for v in res.get("entries") or []:
            if not v or v.get("id") in found:
                continue
            dur = v.get("duration") or 0
            if label == "VOD" and dur < 3600:  # streams, not edited videos
                continue
            found[v["id"]] = {"kind": label, "title": v.get("title"), "channel": v.get("channel"),
                              "views": v.get("view_count") or v.get("concurrent_view_count") or 0,
                              "duration": hms(dur) if dur else "live",
                              "url": f"https://www.youtube.com/watch?v={v['id']}"}
    rows = sorted(found.values(), key=lambda r: -r["views"])[: a.limit]
    print(json.dumps(rows, indent=2, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("audio")
    p.add_argument("src")
    p.add_argument("--work", default="work")
    p.add_argument("--cookies", help="browser to read logins from (chrome, safari, firefox) "
                                     "for age-restricted YouTube or Kick")
    p.add_argument("--platform", choices=["youtube", "twitch", "kick"])
    p.add_argument("--channel", help="streamer's channel name for the banner")
    p = sub.add_parser("section")
    p.add_argument("stream")
    p.add_argument("start")
    p.add_argument("end")
    p.add_argument("--out", required=True)
    p.add_argument("--cookies")
    p = sub.add_parser("find")
    p.add_argument("--query", default="gta 6")
    p.add_argument("--limit", type=int, default=15)
    p.add_argument("--cookies")
    a = ap.parse_args()
    {"audio": cmd_audio, "section": cmd_section, "find": cmd_find}[a.cmd](a)


if __name__ == "__main__":
    main()
