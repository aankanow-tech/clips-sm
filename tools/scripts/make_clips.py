#!/usr/bin/env python3
"""Render the picked moments of a stream into ready-to-post clips.

  make_clips.py work/<id> [--top 3] [--min-score 70] [--out clips] [--cookies chrome]
                [--only 2] [--cam x:y:w:h | --full X]

Reads work/<id>/moments.json (written by the AI after reading the chunks):
  [{"start": "1:02:10", "end": "1:02:48", "score": 86,
    "title": "Tim Can't Believe|Who's Streaming Inside GTA 6", "emoji": "😭",
    "caption": "Tim found a streamer INSIDE GTA 6 😭", "hashtags": ["#gta6", "#timthetatman"],
    "why": "...",
    "game": "550:190:820:810"}]          (optional: gameplay crop that avoids overlays)
For each of the best moments (score order, no overlaps) it downloads only those minutes,
finds the facecam, and renders clips/<id>/clip-NN.mp4 + clip-NN.txt (title, caption, hashtags)
+ clip-NN-facecam.jpg (where it found the face; look at it).
"""
import argparse, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PAD = 3.0  # seconds fetched either side, so the cut can be nudged without re-downloading


def ts(s):
    sec = 0.0
    for p in str(s).split(":"):
        sec = sec * 60 + float(p)
    return sec


def run(*args):
    return subprocess.run([sys.executable, *args], capture_output=True, text=True)


def pick(moments, top, min_score):
    chosen = []
    for m in sorted(moments, key=lambda m: -m.get("score", 0)):
        if m.get("score", 0) < min_score:
            continue
        s, e = ts(m["start"]), ts(m["end"])
        if not 10 <= e - s <= 75:
            print(f"skip {m['start']}: {e - s:.0f}s long", file=sys.stderr)
            continue
        if any(s < ts(c["end"]) and ts(c["start"]) < e for c in chosen):
            continue
        chosen.append(m)
        if len(chosen) >= top:
            break
    return chosen


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stream")
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--min-score", type=int, default=70)
    ap.add_argument("--only", type=int, help="re-render just clip number N of the picked list")
    ap.add_argument("--cam", help="override the facecam box x:y:w:h")
    ap.add_argument("--full", type=int, help="override: full-screen layout centered on x")
    ap.add_argument("--out", default="clips")
    ap.add_argument("--cookies")
    ap.add_argument("--voice", help="streamer voiceprint .npy (speaker.py enroll) for streamer-only captions")
    a = ap.parse_args()

    meta = json.load(open(os.path.join(a.stream, "meta.json")))
    moments = json.load(open(os.path.join(a.stream, "moments.json")))
    segs = json.load(open(os.path.join(a.stream, "transcript.json")))
    words = [w for s in segs for w in s.get("words", [])]
    chosen = pick(moments, a.top, a.min_score)
    if not chosen:
        sys.exit("no moment scored high enough; lower --min-score or pick again")
    out = os.path.join(a.out, meta["id"])
    os.makedirs(out, exist_ok=True)
    secdir = os.path.join(a.stream, "sections")
    os.makedirs(secdir, exist_ok=True)

    results = []
    for n, m in enumerate(chosen, 1):
        if a.only and n != a.only:
            continue
        s, e = ts(m["start"]), ts(m["end"])
        fs = max(0.0, s - PAD)
        sec = os.path.join(secdir, f"{int(s)}-{int(e)}.mp4")
        if not os.path.exists(sec):
            print(f"[{n}] downloading {m['start']}-{m['end']} only...", file=sys.stderr)
            cmd = [os.path.join(HERE, "fetch.py"), "section", a.stream, str(fs), str(e + PAD), "--out", sec]
            if a.cookies:
                cmd += ["--cookies", a.cookies]
            r = run(*cmd)
            if r.returncode or not os.path.exists(sec):
                print(f"[{n}] download failed: {r.stderr[-400:]}", file=sys.stderr)
                continue
        base = os.path.join(out, f"clip-{n:02d}")
        if a.cam or a.full is not None:
            cam = {"layout": "full", "x": a.full} if a.full is not None else {"layout": "stack", "cam": a.cam}
        else:
            r = run(os.path.join(HERE, "find_facecam.py"), sec, "--preview", base + "-facecam.jpg")
            cam = json.loads(r.stdout or '{"layout": "none"}')
        if cam["layout"] == "none":
            print(f"[{n}] no facecam found; look at {base}-facecam.jpg and rerun with "
                  f"--only {n} --cam x:y:w:h (or --full X)", file=sys.stderr)
            continue
        # word timings relative to the clip's first frame (streamclip seeks to the clip start,
        # so its output - and the captions - start at 0 there, not at the start of the section)
        wj = base + "-words.json"
        clip_words = [{"w": w["w"], "s": round(w["s"] - s, 2), "e": round(w["e"] - s, 2)}
                      for w in words if s - 0.05 <= w["s"] < e]
        json.dump(clip_words, open(wj, "w"))
        cmd = [os.path.join(HERE, "streamclip.py"), sec, "--start", str(s - fs), "--end", str(e - fs),
               "--platform", meta.get("platform", "youtube"), "--channel", meta.get("handle") or "",
               "--title", m.get("title", ""), "--emoji", m.get("emoji", ""), "--words", wj,
               "--out", base + ".mp4"]
        cmd += ["--full", str(cam["x"])] if cam["layout"] == "full" else ["--cam", cam["cam"]]
        if m.get("game"):  # gameplay crop x:y:w:h, e.g. to leave out a chat overlay or stream captions
            cmd += ["--game", m["game"]]
        if a.voice:
            cmd += ["--voice", a.voice]
        if m.get("disclosure"):
            cmd += ["--disclosure", m["disclosure"]]
        r = run(*cmd)
        os.remove(wj)
        if r.returncode:
            print(f"[{n}] render failed: {r.stderr[-600:]}", file=sys.stderr)
            continue
        title = m.get("title", "").replace("|", " ") + (" " + m["emoji"] if m.get("emoji") else "")
        tags = " ".join(m.get("hashtags", []))
        with open(base + ".txt", "w", encoding="utf-8") as f:
            f.write(f"TITLE: {title}\n\nCAPTION:\n{m.get('caption', title)}\n\n{tags}\n\n"
                    f"SOURCE: {meta.get('channel')} - {meta.get('url')} @ {m['start']}\n"
                    f"SCORE: {m.get('score')}  WHY: {m.get('why', '')}\n")
        results.append({"clip": base + ".mp4", "start": m["start"], "end": m["end"],
                         "layout": cam["layout"], "facecam_preview": cam.get("preview")})
        print(f"[{n}] {base}.mp4", file=sys.stderr)
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
