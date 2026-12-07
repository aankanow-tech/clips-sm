#!/usr/bin/env python3
"""Find exactly where a Twitch clip sits in the full VOD, by matching audio.

  align_clip.py <vod url> <clip file> --guess <seconds into the VOD> [--search 150]

Viewers' clips are the best "this was funny" signal, but they're short and cut by viewers.
This locates one in the VOD so a better window (setup + payoff) can be cut from it.
Prints JSON {"offset": <VOD seconds where the clip starts>, "confidence": <0..1>}.
Guess: clip creation time - VOD start time - clip duration (Twitch clips end at creation).
"""
import argparse, json, subprocess, sys, tempfile, os
import numpy as np

SR = 2000  # Hz; an energy envelope at this rate is plenty to align speech + game audio


def audio(path, start=None, dur=None):
    cmd = ["ffmpeg", "-loglevel", "error"]
    if start is not None:
        cmd += ["-ss", str(start)]
    if dur is not None:
        cmd += ["-t", str(dur)]
    cmd += ["-i", path, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, np.float32)


def envelope(x, hop=20):
    n = len(x) // hop
    e = np.sqrt(np.mean(x[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-9)
    e = np.log(e)
    return (e - e.mean()) / (e.std() + 1e-9)


def vod_audio(url, s, e):
    """Audio of the VOD between s and e, fetched as HLS segments (proxy-safe)."""
    from urllib.parse import urljoin
    from yt_dlp import YoutubeDL
    with YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True}) as y:
        info = y.extract_info(url, download=False)
        f = next((f for f in info["formats"] if f.get("format_id") == "Audio_Only"), None) or \
            min((f for f in info["formats"] if f.get("acodec") != "none"), key=lambda f: f.get("tbr") or 1e9)
        pl = y.urlopen(f["url"]).read().decode()
        segs, t, dur = [], 0.0, 0.0
        for line in pl.splitlines():
            if line.startswith("#EXTINF:"):
                dur = float(line[8:].split(",")[0])
            elif line and not line.startswith("#"):
                if t + dur > s and t < e:
                    segs.append((t, urljoin(f["url"], line)))
                t += dur
        tmp = tempfile.NamedTemporaryFile(suffix=".ts", delete=False)
        for _, u in segs:
            tmp.write(y.urlopen(u).read())
        tmp.close()
    a = audio(tmp.name, s - segs[0][0], e - s)
    os.remove(tmp.name)
    return a


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("vod")
    ap.add_argument("clip")
    ap.add_argument("--guess", type=float, required=True)
    ap.add_argument("--search", type=float, default=150, help="seconds either side of the guess")
    a = ap.parse_args()
    c = audio(a.clip)
    s0 = max(0.0, a.guess - a.search)
    v = vod_audio(a.vod, s0, a.guess + a.search + len(c) / SR)
    ce, ve = envelope(c), envelope(v)
    if len(ve) <= len(ce):
        sys.exit("search window too small")
    # normalized cross-correlation of the envelopes
    n = len(ce)
    corr = np.correlate(ve, ce, mode="valid") / n
    k = int(np.argmax(corr))
    hop_s = 20 / SR
    second = np.sort(corr)[-int(2 / hop_s)] if len(corr) > 2 / hop_s else 0
    print(json.dumps({"offset": round(s0 + k * hop_s, 2), "confidence": round(float(corr[k]), 3),
                      "runner_up": round(float(second), 3)}))


if __name__ == "__main__":
    main()
