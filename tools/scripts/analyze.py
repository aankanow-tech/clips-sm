#!/usr/bin/env python3
"""Listen to a whole stream locally and prepare it for picking moments.

  analyze.py work/<id> [--model small.en] [--chunk-min 12]

Writes into work/<id>/:
  transcript.json   segments with word timings (stream time)
  loud.json         seconds where the streamer got much louder than usual
  chat_spikes.json  where chat sped up; laughs.json  where chat flooded with KEKW/OMEGALUL/LUL/
                    LMAO/😂 (from work/<id>/chat.json, or --chat <file> for a Twitch chat export)
  chunks/NN.txt     12-minute slices of the transcript, one line per sentence,
                    with LOUD and CHAT markers inline, for the AI to read
"""
import argparse, json, os, re, statistics, subprocess, sys, glob


def hms(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def ts(s):
    sec = 0.0
    for p in str(s).split(":"):
        sec = sec * 60 + float(p)
    return sec


def merge(wins):
    out = []
    for s, e in sorted(wins):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def subtract(wins, covered):
    """Parts of wins not yet in covered."""
    out = []
    for s, e in wins:
        cur = [(s, e)]
        for cs, ce in covered:
            nxt = []
            for a, b in cur:
                if ce <= a or cs >= b:
                    nxt.append((a, b))
                else:
                    if a < cs:
                        nxt.append((a, cs))
                    if ce < b:
                        nxt.append((ce, b))
            cur = nxt
        out += [(a, b) for a, b in cur if b - a > 1]
    return out


def audio_file(d):
    f = [x for x in glob.glob(os.path.join(d, "audio.*")) if not x.endswith(".part")]
    if not f:
        sys.exit(f"no audio in {d}; run fetch.py audio first")
    return f[0]


def duration(path):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                 "-of", "csv=p=0", path], capture_output=True, text=True).stdout)


def safe_transcribe(model, audio, **kw):
    """faster-whisper can crash computing word timings on odd noise bursts (IndexError in
    find_alignment). Retry with voice filtering; last resort: no word timings, spread each
    sentence's words evenly over its time."""
    for extra in ({}, {"vad_filter": True}):
        try:
            out, info = model.transcribe(audio, word_timestamps=True, **{**kw, **extra})
            return list(out), info
        except (IndexError, ValueError):
            continue
    out, info = model.transcribe(audio, word_timestamps=False, **kw)
    segs = list(out)
    for sg in segs:
        ws = sg.text.split()
        step = (sg.end - sg.start) / max(1, len(ws))
        sg.words = [type("W", (), {"word": w, "start": sg.start + i * step, "end": sg.start + (i + 1) * step})()
                    for i, w in enumerate(ws)]
    return segs, info


def transcribe(path, model_name, language=None, windows=None, block=600):
    """Transcribe the given (start, end) windows (default: everything) in blocks of at most
    10 minutes, so memory stays small on 20-hour streams."""
    import numpy as np
    from faster_whisper import WhisperModel
    model = WhisperModel(model_name, device="auto", compute_type="int8")
    total = duration(path)
    windows = windows or [(0.0, total)]
    jobs = []
    for ws, we in windows:
        t = ws
        while t < min(we, total):
            jobs.append((t, min(block, we - t)))
            t += block
    todo = sum(n for _, n in jobs)
    done = 0.0
    segs, langs = [], {}
    prev = None
    opts = dict(vad_filter=True, condition_on_previous_text=False)
    for t, n in jobs:
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(t), "-t", str(n),
                              "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                             capture_output=True, check=True).stdout
        audio = np.frombuffer(raw, dtype=np.float32)
        lang = language
        if audio.size:
            # Detect the language of every block, so a stream that switches between
            # languages (Spanish streamer, English guest) is transcribed right throughout.
            # An unsure guess (mostly game noise/music) keeps the previous block's language.
            out, info = safe_transcribe(model, audio, language=language, **opts)
            lang = info.language
            if not language and prev and lang != prev and info.language_probability < 0.6:
                out, info = safe_transcribe(model, audio, language=prev, **opts)
                lang = prev
            prev = lang
            for s in out:
                words = [{"w": w.word.strip(), "s": round(t + w.start, 2), "e": round(t + w.end, 2)}
                         for w in (s.words or []) if w.word.strip()]
                segs.append({"s": round(t + s.start, 2), "e": round(t + s.end, 2),
                             "text": s.text.strip(), "words": words, "lang": lang})
            langs[lang] = langs.get(lang, 0) + 1
        done += n
        print(f"  transcribed {hms(done)} / {hms(todo)} (at {hms(t)}) [{lang}]", file=sys.stderr, flush=True)
    print(f"  languages (10-min blocks): {langs}", file=sys.stderr)
    return segs


def loudness(path, min_gap=20, rise_db=9.0):
    """Per-second loudness; a peak is a second well above the surrounding 5 minutes."""
    out = subprocess.run(
        ["ffmpeg", "-nostats", "-i", path, "-vn", "-ac", "1", "-af",
         "aresample=8000,asetnsamples=n=8000,astats=metadata=1:reset=1,"
         "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-", "-f", "null", "-"],
        capture_output=True, text=True).stdout
    levels = [float(v) if v not in ("-inf", "inf", "nan") else -90.0
              for v in re.findall(r"RMS_level=(\S+)", out)]
    peaks = []
    win = 150
    for i, v in enumerate(levels):
        ctx = levels[max(0, i - win): i + win]
        base = statistics.median(ctx) if ctx else -90
        if v > -40 and v - base >= rise_db:
            peaks.append({"t": i, "db_over": round(v - base, 1)})
    merged = []  # keep the loudest second of each burst
    for p in peaks:
        if merged and p["t"] - merged[-1]["t"] < min_gap:
            if p["db_over"] > merged[-1]["db_over"]:
                merged[-1] = p
        else:
            merged.append(p)
    return merged


# Chat laughing: Twitch emotes (incl. common 7TV/BTTV/FFZ ones), text and emoji.
LAUGH = re.compile(
    r"\b(KEKW|KEKL|KEKG|OMEGALUL|OMEGALULiguess|LULW?|LUL|ICANT|pepeLaugh|pepeLa|forsenLUL|"
    r"xqcL(?:UL|aughing)|EleGiggle|4Head|LMF?AO+|LMFAOO+|ROFL|LOL+|LOLW|DEADGE|"
    r"HAHA[HA]*|haha[ha]*|JAJA[JA]*|jaja[ja]*|KKK+|kkk+|xD+|XD+|ahaha+|💀+|😂+|🤣+)",
)


def load_chat(path):
    """Chat replay as [(seconds, text)], from any of:
    YouTube live_chat .json (yt-dlp, one JSON per line), TwitchDownloader .json
    ({"comments": [{"content_offset_seconds", "message": {"body"}}]}), chat-downloader .json
    ([{"time_in_seconds", "message"}]), or a CSV/TSV "seconds<sep>message" file."""
    out = []
    with open(path, encoding="utf-8") as f:
        head = f.read(2048)
        f.seek(0)
        if head.lstrip().startswith("{") and '"comments"' in head or path.endswith(".json") and \
                head.lstrip().startswith("{") and "replayChatItemAction" not in head:
            data = json.load(f)
            for c in data.get("comments", []):
                msg = c.get("message", {})
                text = msg.get("body") or " ".join(fr.get("text", "") for fr in msg.get("fragments", []))
                out.append((float(c.get("content_offset_seconds", 0)), text))
        elif head.lstrip().startswith("["):
            for c in json.load(f):
                t = c.get("time_in_seconds", c.get("content_offset_seconds"))
                if t is not None:
                    out.append((float(t), str(c.get("message", ""))))
        elif "replayChatItemAction" in head:
            for line in f:
                try:
                    act = json.loads(line)["replayChatItemAction"]
                    t = int(act["videoOffsetTimeMsec"]) / 1000
                    text = ""
                    for a in act.get("actions", []):
                        item = a.get("addChatItemAction", {}).get("item", {})
                        for r in item.get("liveChatTextMessageRenderer", {}).get("message", {}).get("runs", []):
                            text += r.get("text") or " ".join(
                                r.get("emoji", {}).get("shortcuts", [])[:1]) or ""
                    out.append((t, text))
                except (KeyError, ValueError, json.JSONDecodeError):
                    continue
        else:
            for line in f:
                parts = re.split(r"[\t,]", line.rstrip("\n"), maxsplit=1)
                try:
                    out.append((ts(parts[0]), parts[1] if len(parts) > 1 else ""))
                except ValueError:
                    continue
    out.sort()
    return out


def spikes(times, bin_s=10, factor=3.0, min_count=8, ctx=30):
    """Bins where the count jumps to factor x the surrounding median; one peak per burst."""
    if not times:
        return []
    n = int(max(times) // bin_s) + 1
    counts = [0] * n
    for t in times:
        counts[int(t // bin_s)] += 1
    raw = []
    for i, c in enumerate(counts):
        base = max(1.0, statistics.median(counts[max(0, i - ctx): i + ctx]))
        if c >= factor * base and c >= min_count:
            raw.append({"t": i * bin_s, "x": round(c / base, 1), "msgs": c})
    merged = []
    for p in raw:
        if merged and p["t"] - merged[-1]["t"] <= 2 * bin_s:
            if p["msgs"] > merged[-1]["msgs"]:
                merged[-1] = p
        else:
            merged.append(p)
    return merged


def chat_signals(path):
    """(chat spikes, laugh spikes). Laugh spikes: bursts of KEKW/OMEGALUL/LUL/LMAO/😂...
    Chat reacts 5-15 s after the moment, so the funny part sits just before each spike."""
    chat = load_chat(path)
    allspk = spikes([t for t, _ in chat])
    laughs = []
    for p in spikes([t for t, m in chat if LAUGH.search(m)], factor=3.0, min_count=6):
        top = {}
        for t, m in chat:
            if p["t"] <= t < p["t"] + 10:
                for e in LAUGH.findall(m):
                    top[e] = top.get(e, 0) + 1
        p["emotes"] = [e for e, _ in sorted(top.items(), key=lambda kv: -kv[1])[:3]]
        laughs.append(p)
    return allspk, laughs


def write_chunks(d, segs, loud, chat, chunk_s, laughs=()):
    cdir = os.path.join(d, "chunks")
    os.makedirs(cdir, exist_ok=True)
    for f in glob.glob(os.path.join(cdir, "*.txt")):
        os.remove(f)
    end = max([s["e"] for s in segs] + [0])
    marks = [(p["t"], f"[LOUD +{p['db_over']}dB]") for p in loud] + \
            [(c["t"], f"[CHAT x{c['x']}]") for c in chat] + \
            [(c["t"], f"[LAUGH x{c['x']} {' '.join(c.get('emotes', []))}]") for c in laughs]
    marks.sort()
    i, k, start = 0, 0, 0.0
    files = []
    while start < end:
        stop = start + chunk_s
        lines = []
        while i < len(segs) and segs[i]["s"] < stop:
            s = segs[i]
            tags = []
            while k < len(marks) and marks[k][0] < s["e"]:
                if marks[k][0] >= s["s"] - 2:
                    tags.append(marks[k][1])
                k += 1
            lines.append(f"[{hms(s['s'])}] {' '.join(tags) + ' ' if tags else ''}{s['text']}")
            i += 1
        while k < len(marks) and marks[k][0] < stop:  # markers with no speech
            lines.append(f"[{hms(marks[k][0])}] {marks[k][1]} (no speech)")
            k += 1
        if not any(not l.endswith("(no speech)") for l in lines):  # nothing transcribed here
            start = stop
            continue
        name = os.path.join(cdir, f"{len(files) + 1:02d}.txt")
        with open(name, "w", encoding="utf-8") as f:
            lg = sorted({s.get("lang") for s in segs if start <= s["s"] < stop and s.get("lang")})
            f.write(f"# {hms(start)} - {hms(stop)}" + (f"  language: {', '.join(lg)}" if lg else "")
                    + "\n" + "\n".join(lines) + "\n")
        files.append(name)
        start = stop
    return files


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stream", help="work/<id> folder from fetch.py audio")
    ap.add_argument("--model", default="small",
                    help="faster-whisper model: small (default, any language), medium (better, slower), "
                         "base (fastest); English-only streams can use small.en")
    ap.add_argument("--language", help="force the language, e.g. es or en (default: detect)")
    ap.add_argument("--chunk-min", type=float, default=12)
    ap.add_argument("--from", dest="frm", default="0", help="start of the part to analyze, e.g. 4:02:42")
    ap.add_argument("--to", help="end of the part to analyze (default: the end)")
    ap.add_argument("--chat", help="chat replay file to use (TwitchDownloader/chat-downloader JSON, "
                                   "YouTube live_chat JSON, or CSV 'seconds,message'); copied to work/<id>/chat.json")
    ap.add_argument("--focus-laughs", type=int, metavar="N",
                    help="fast funny pass: transcribe only the ~2 minutes before each of the N biggest "
                         "chat laugh spikes (needs a chat replay)")
    ap.add_argument("--focus", type=int, metavar="N",
                    help="fast first pass: transcribe only the minutes around the N loudest moments. "
                         "Run again without --focus later to fill in the rest.")
    a = ap.parse_args()
    d = a.stream
    audio = audio_file(d)
    total = duration(audio)
    frm, to = ts(a.frm), (ts(a.to) if a.to else total)

    lpath = os.path.join(d, "loud.json")
    if os.path.exists(lpath):
        loud = json.load(open(lpath))
    else:
        print("measuring loudness...", file=sys.stderr)
        loud = loudness(audio)
        json.dump(loud, open(lpath, "w"))
    loud_in = [p for p in loud if frm <= p["t"] < to]

    chat, laughs = [], []
    cpath_chat = os.path.join(d, "chat.json")
    if a.chat:
        import shutil
        shutil.copy(a.chat, cpath_chat)
    if os.path.exists(cpath_chat):
        chat, laughs = chat_signals(cpath_chat)
        chat = [c for c in chat if frm <= c["t"] < to]
        laughs = [c for c in laughs if frm <= c["t"] < to]
        json.dump(chat, open(os.path.join(d, "chat_spikes.json"), "w"))
        json.dump(laughs, open(os.path.join(d, "laughs.json"), "w"))
        print(f"chat: {len(chat)} spikes, {len(laughs)} laugh spikes", file=sys.stderr)
    elif a.focus_laughs:
        sys.exit("--focus-laughs needs a chat replay: pass --chat <file>")

    if a.focus_laughs:  # chat laughs 5-15 s after the moment: 100 s before the spike, 20 s after
        top = sorted(laughs, key=lambda p: -p["msgs"])[: a.focus_laughs]
        wins = merge([(max(frm, p["t"] - 100), min(to, p["t"] + 20)) for p in top])
    elif a.focus:  # windows around the loudest moments: 90 s before (the setup), 45 s after
        top = sorted(loud_in, key=lambda p: -p["db_over"])[: a.focus]
        wins = merge([(max(frm, p["t"] - 90), min(to, p["t"] + 45)) for p in top])
    else:
        wins = [(frm, to)]
    tpath, cpath = os.path.join(d, "transcript.json"), os.path.join(d, "covered.json")
    segs = json.load(open(tpath)) if os.path.exists(tpath) else []
    covered = json.load(open(cpath)) if os.path.exists(cpath) else ([[0, total]] if segs else [])
    todo = subtract(wins, covered)
    if todo:
        print(f"transcribing {hms(sum(e - s for s, e in todo))} of audio locally ({a.model})...",
              file=sys.stderr)
        # 30-minute pieces, saved after each one: a stopped run keeps its work, and picking can
        # start on the finished part (re-run analyze.py; done parts are skipped)
        pieces = []
        for ws, we in todo:
            while ws < we:
                pieces.append((ws, min(we, ws + 1800)))
                ws += 1800
        for piece in pieces:
            segs = sorted(segs + transcribe(audio, a.model, a.language, [piece]), key=lambda x: x["s"])
            covered = merge([tuple(c) for c in covered] + [piece])
            json.dump(segs, open(tpath + ".tmp", "w"))
            os.replace(tpath + ".tmp", tpath)
            json.dump(covered, open(cpath, "w"))
    else:
        print("already transcribed", file=sys.stderr)
    loud = loud_in
    files = write_chunks(d, segs, loud, chat, a.chunk_min * 60, laughs)
    print(json.dumps({"segments": len(segs), "loud_moments": len(loud), "chat_spikes": len(chat), "laugh_spikes": len(laughs),
                      "chunks": files}, indent=2))


if __name__ == "__main__":
    main()
