#!/usr/bin/env python3
"""Shortlist the windows of a long stream most likely to hold funny/reaction moments.

  shortlist.py work/<id> [--top 60] [--window 90] [--from 4:02:42 --to 23:13:09] [--mode funny]

Scores sliding windows of the transcript on the streamer's reaction signals (and, with a chat
replay, where chat flooded with KEKW/OMEGALUL/LUL/LMAO - by far the strongest funny signal) and writes
work/<id>/shortlist.txt: the top windows, best first, with their full text. The AI reads that
instead of the whole transcript (19 hours is too much to read line by line), then picks.

Modes: funny (laughing, disbelief, roasting, swearing, chat talk), hype (shock, discoveries),
all (both). The scores are a filter, not a verdict: read the windows and judge.
"""
import argparse, json, os, re

SIGNALS = {
    "funny": [
        (r"\b(ha){2,}|\bhehe|\blmao|\blol\b|\blaugh", 4),           # laughing
        (r"\b(bro|bruh|dude|buddy|homie)\b", 1.5),
        (r"\bchat\b", 1.5),                                      # talking to chat = commentary
        (r"\b(what|why|how)\b[^.]*\?", 1.5),                     # disbelief questions
        (r"\b(no way|ain'?t no way|are you serious|you'?re kidding|stop it|shut up)\b", 3),
        (r"\b(oh my god|omg|holy|jesus|yo+)\b", 2),
        (r"\b(fuck|shit|damn|hell)", 1.5),
        (r"\b(i don'?t care|whatever|it'?s fine|i'?m fine|trust me|i swear|i knew it)\b", 3),
        (r"\b(this game is|this guy|this dude|this man|look at (this|him|her))\b", 2),
        (r"\b(stupid|dumb|idiot|clown|bozo|crazy|insane|wild|ridiculous)\b", 2),
        (r"\b(sorry|my bad|oops|whoops)\b", 2),
    ],
    "hype": [
        (r"\b(no way|ain'?t no way|oh my god|holy|let'?s go|what the)\b", 3),
        (r"\b(insane|crazy|unreal|realistic|graphics|physics|look at (this|that))\b", 2.5),
        (r"\b(wait|hold on)\b", 1.5),
        (r"!", 0.5),
    ],
}
SIGNALS["all"] = SIGNALS["funny"] + SIGNALS["hype"]


def hms(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def ts(s):
    sec = 0.0
    for p in str(s).split(":"):
        sec = sec * 60 + float(p)
    return sec


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stream")
    ap.add_argument("--top", type=int, default=60)
    ap.add_argument("--window", type=float, default=90)
    ap.add_argument("--mode", choices=list(SIGNALS), default="funny")
    ap.add_argument("--from", dest="frm", default="0")
    ap.add_argument("--to")
    ap.add_argument("--exclude", help="moments.json whose windows to skip (already clipped)")
    a = ap.parse_args()
    segs = json.load(open(os.path.join(a.stream, "transcript.json")))
    loud = json.load(open(os.path.join(a.stream, "loud.json"))) if os.path.exists(
        os.path.join(a.stream, "loud.json")) else []
    frm = ts(a.frm)
    to = ts(a.to) if a.to else max(s["e"] for s in segs)
    segs = [s for s in segs if frm <= s["s"] < to]
    lpath = os.path.join(a.stream, "laughs.json")
    laughs = json.load(open(lpath)) if os.path.exists(lpath) else []
    pats = [(re.compile(p, re.I), w) for p, w in SIGNALS[a.mode]]
    skip = []
    if a.exclude and os.path.exists(a.exclude):
        skip = [(ts(m["start"]) - 30, ts(m["end"]) + 30) for m in json.load(open(a.exclude))]

    step = a.window / 3
    scored = []
    t = frm
    i0 = 0
    while t < to:
        while i0 < len(segs) and segs[i0]["e"] < t:
            i0 += 1
        win = []
        j = i0
        while j < len(segs) and segs[j]["s"] < t + a.window:
            win.append(segs[j])
            j += 1
        if win and not any(s <= t < e for s, e in skip):
            text = " ".join(s["text"] for s in win)
            words = len(text.split())
            score = sum(w * len(p.findall(text)) for p, w in pats)
            score += 2.5 * sum(1 for p in loud if t <= p["t"] < t + a.window and p["db_over"] >= 12)
            # chat laughing (KEKW/OMEGALUL/LMAO...) is the strongest funny signal there is.
            # Chat reacts 5-15 s late, so count spikes up to 20 s after the window too.
            if a.mode != "hype":
                import math
                score += sum(12 + 4 * math.log(max(1.0, p["x"])) for p in laughs
                             if t + 10 <= p["t"] < t + a.window + 20)
            # rapid back-and-forth (short lines) reads like live reaction, long lines like cutscenes
            short = sum(1 for s in win if len(s["text"].split()) <= 6)
            score += 0.15 * short
            # repeated identical lines are usually transcription glitches over music/noise
            if len(set(s["text"] for s in win)) < len(win) * 0.6:
                score *= 0.4
            if words < 25:  # almost silent
                score *= 0.5
            scored.append((score, t, win))
        t += step

    scored.sort(key=lambda x: -x[0])
    picked = []
    for score, t, win in scored:
        if any(abs(t - p[1]) < a.window for p in picked):
            continue
        picked.append((score, t, win))
        if len(picked) >= a.top:
            break
    out = os.path.join(a.stream, "shortlist.txt")
    with open(out, "w", encoding="utf-8") as f:
        f.write(f"# {len(picked)} windows ({a.mode}), best first. Read them and judge; the score is a filter.\n")
        for rank, (score, t, win) in enumerate(picked, 1):
            marks = {p["t"]: p["db_over"] for p in loud if t <= p["t"] < t + a.window}
            f.write(f"\n## #{rank}  {hms(t)} - {hms(t + a.window)}  score {score:.1f}\n")
            lw = [p for p in laughs if t <= p["t"] < t + a.window + 20]
            if lw:
                f.write("CHAT LAUGHED: " + ", ".join(
                    f"{hms(p['t'])} x{p['x']} ({' '.join(p.get('emotes', []))})" for p in lw) + "\n")
            for s in win:
                tag = "".join(f"[LOUD +{marks[m]}dB] " for m in sorted(marks) if s["s"] - 2 <= m < s["e"])
                f.write(f"[{hms(s['s'])}] {tag}{s['text']}\n")
    print(out)


if __name__ == "__main__":
    main()
