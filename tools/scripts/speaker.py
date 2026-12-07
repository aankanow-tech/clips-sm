#!/usr/bin/env python3
"""Keep only the words the STREAMER says (not game characters, NPCs, music or TTS donations).

How: the transcript is split into short speech units; each unit gets a voice fingerprint
(Resemblyzer speaker embedding); units are grouped by voice; the streamer's group is the one
that talks the most AND moves the facecam the most while it talks (a person talking moves).
Words outside that group are dropped from the captions.

  speaker.py clip.mp4 words.json --start 0 --end 30 [--cam x:y:w:h] [--out streamer_words.json]
"""
import argparse, json, re, subprocess, sys
import numpy as np

SR = 16000
_enc = None


def encoder():
    global _enc
    if _enc is None:
        from resemblyzer import VoiceEncoder
        _enc = VoiceEncoder("cpu", verbose=False)
    return _enc


def load_audio(path, start, end):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(start), "-to", str(end), "-i", path,
                          "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def cam_motion(path, start, end, cam, fps=10):
    """Per-frame motion of the facecam region (mean abs difference between frames)."""
    vf = f"fps={fps},"
    if cam:
        x, y, w, h = cam.split(":")
        vf += f"crop={w}:{h}:{x}:{y},"
    vf += "scale=64:48,format=gray"
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(start), "-to", str(end), "-i", path,
                          "-vf", vf, "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    fr = np.frombuffer(raw, np.uint8).reshape(-1, 48, 64).astype(np.float32)
    if len(fr) < 2:
        return np.zeros(1), fps
    m = np.abs(np.diff(fr, axis=0)).mean(axis=(1, 2))
    return np.concatenate([[m[0]], m]), fps


def units_from_words(words, max_gap=0.45, max_len=4.0):
    units, cur = [], []
    for i, w in enumerate(words):
        if cur and (w["s"] - words[cur[-1]]["e"] > max_gap or w["e"] - words[cur[0]]["s"] > max_len):
            units.append(cur)
            cur = []
        cur.append(i)
    if cur:
        units.append(cur)
    return units


TTS = re.compile(r"\b(donated|donates|tipped|cheered|gifted|subscribed|says?:|sent \$|\$\d+|dollars?)\b", re.I)


def _embed_units(audio, words, units):
    embs, spans = [], []
    for u in units:
        s, e = words[u[0]]["s"], words[u[-1]]["e"]
        spans.append((s, e))
        if e - s < 0.8:
            mid = (s + e) / 2
            s, e = max(0.0, mid - 0.4), mid + 0.4
        seg = audio[int(s * SR): int(e * SR)]
        if len(seg) < int(0.3 * SR):
            seg = np.pad(seg, (0, int(0.3 * SR) - len(seg)))
        emb = encoder().embed_utterance(seg.astype(np.float32))
        embs.append(emb / (np.linalg.norm(emb) + 1e-9))
    return np.array(embs), spans


def _cluster(embs, spans, thr):
    order = sorted(range(len(embs)), key=lambda k: -(spans[k][1] - spans[k][0]))
    clusters, label = [], [0] * len(embs)
    for k in order:
        best, bs = None, -1
        for ci, c in enumerate(clusters):
            sim = float(embs[k] @ c[1])
            if sim > bs:
                best, bs = ci, sim
        if best is not None and bs >= thr:
            clusters[best][0].append(k)
            v = embs[clusters[best][0]].mean(axis=0)
            clusters[best][1] = v / (np.linalg.norm(v) + 1e-9)
            label[k] = best
        else:
            clusters.append([[k], embs[k]])
            label[k] = len(clusters) - 1
    return clusters, label


def _unit_motion(motion, fps, span):
    if motion is None or len(motion) < 2:
        return 1.0
    med = float(np.median(motion)) + 1e-6
    a, b = int(span[0] * fps), int(span[1] * fps) + 1
    if a >= len(motion):
        return 1.0
    return float(np.mean(motion[a:min(b, len(motion))])) / med


def _with_voiceprint(audio, words, ref, motion, fps, sim_thr, ref_thr, verbose):
    """Streamer = sounds like the enrolled voiceprint. Shouting can drift from the voiceprint, so a
    weaker match also counts when the facecam is clearly moving (a person talking moves) or when
    the unit's voice group as a whole matches. Donation TTS (a voice that reads 'X donated $1')
    is dropped for the whole clip."""
    ref = ref / (np.linalg.norm(ref) + 1e-9)
    units = units_from_words(words)
    embs, spans = _embed_units(audio, words, units)
    clusters, label = _cluster(embs, spans, sim_thr)
    texts = [" ".join(words[i]["w"] for i in u) for u in units]
    tts = {label[k] for k, t in enumerate(texts) if TTS.search(t)}
    csim = [float(np.mean([embs[k] @ ref for k in c[0]])) for c in clusters]
    keep = []
    for k, u in enumerate(units):
        sim = float(embs[k] @ ref)
        mv = _unit_motion(motion, fps, spans[k])
        ok = label[k] not in tts and (sim >= ref_thr or (sim >= 0.55 and mv >= 1.2)
                                       or csim[label[k]] >= ref_thr - 0.06)
        # a talking streamer moves at least a little: a similar-sounding voice while the facecam
        # is completely still is a game character (e.g. a male protagonist vs a male streamer)
        if ok and motion is not None and len(motion) > 1 and mv < 0.35 and sim < 0.73:
            ok = False
        if ok:
            keep += u
        if verbose:
            print(f"  {'STREAMER' if ok else 'other   '} {spans[k][0]:6.2f}-{spans[k][1]:6.2f} sim={sim:.2f} "
                  f"grp={csim[label[k]]:.2f} move={mv:.1f}{' TTS' if label[k] in tts else ''} {texts[k][:80]}",
                  file=sys.stderr)
    return [words[i] for i in sorted(keep)], {"units": len(units), "mode": "voiceprint",
                                              "kept_words": len(keep), "all_words": len(words)}


def streamer_words(audio, words, motion=None, motion_fps=10, sim_thr=0.72, verbose=False,
                   ref=None, ref_thr=0.68):
    """Return (kept words, info). words: [{w,s,e}] seconds relative to audio start.
    ref: the streamer's enrolled voiceprint (see `speaker.py enroll`). With it, a unit is kept only
    if it sounds like the streamer - TTS donations, game characters and other people are dropped
    even when they talk the most. Without it, the streamer is guessed from talk time + facecam motion."""
    if not words:
        return [], {"units": 0}
    if ref is not None:
        return _with_voiceprint(audio, words, ref, motion, motion_fps, sim_thr, ref_thr, verbose)
    units = units_from_words(words)
    embs, spans = [], []
    for u in units:
        s, e = words[u[0]]["s"], words[u[-1]]["e"]
        if e - s < 0.8:  # too short to fingerprint well: widen the window a little
            mid = (s + e) / 2
            s, e = max(0.0, mid - 0.4), mid + 0.4
        seg = audio[int(s * SR): int(e * SR)]
        if len(seg) < int(0.3 * SR):
            seg = np.pad(seg, (0, int(0.3 * SR) - len(seg)))
        emb = encoder().embed_utterance(seg.astype(np.float32))
        embs.append(emb / (np.linalg.norm(emb) + 1e-9))
        spans.append((words[u[0]]["s"], words[u[-1]]["e"]))
    embs = np.array(embs)

    # greedy clustering, longest units first (they give the cleanest fingerprints)
    order = sorted(range(len(units)), key=lambda k: -(spans[k][1] - spans[k][0]))
    clusters = []  # [ [unit idx...], centroid ]
    for k in order:
        best, bs = None, -1
        for c in clusters:
            sim = float(embs[k] @ c[1])
            if sim > bs:
                best, bs = c, sim
        if best is not None and bs >= sim_thr:
            best[0].append(k)
            v = embs[best[0]].mean(axis=0)
            best[1] = v / (np.linalg.norm(v) + 1e-9)
        else:
            clusters.append([[k], embs[k]])

    # a voice that reads out donations ("X donated $1 ...") is TTS: never the streamer
    tts_units = {k for k, u in enumerate(units) if TTS.search(" ".join(words[i]["w"] for i in u))}
    clusters = [c for c in clusters if not (set(c[0]) & tts_units)] or clusters

    def dur(c):
        return sum(spans[k][1] - spans[k][0] for k in c[0])

    def mot(c):
        if motion is None or len(motion) < 2:
            return 0.0
        vals = []
        for k in c[0]:
            a, b = int(spans[k][0] * motion_fps), int(spans[k][1] * motion_fps) + 1
            if a < len(motion):
                vals.append(float(np.mean(motion[a:min(b, len(motion))])))
        return float(np.mean(vals)) if vals else 0.0

    med = float(np.median(motion)) if motion is not None and len(motion) else 1.0
    scored = []
    for c in clusters:
        m = mot(c) / (med + 1e-6)
        scored.append((dur(c) * (0.5 + min(m, 3.0)), c))
    scored.sort(key=lambda x: -x[0])
    main = scored[0][1]
    keep_units = set(main[0])
    # units that sound like the streamer but landed elsewhere (shouting, whispering)
    for k in range(len(units)):
        if k not in keep_units and k not in tts_units and float(embs[k] @ main[1]) >= sim_thr - 0.07:
            keep_units.add(k)
    keep = sorted(i for k in keep_units for i in units[k])
    info = {"units": len(units), "clusters": [(round(dur(c), 1), round(mot(c) / (med + 1e-6), 2), len(c[0]))
                                              for _, c in scored],
            "kept_words": len(keep), "all_words": len(words)}
    if verbose:
        for k, u in enumerate(units):
            tag = "STREAMER" if k in keep_units else "other   "
            print(f"  {tag} {spans[k][0]:6.2f}-{spans[k][1]:6.2f} sim={float(embs[k] @ main[1]):.2f} "
                  + " ".join(words[i]["w"] for i in u), file=sys.stderr)
    return [words[i] for i in keep], info


def enroll(clips, out):
    """Voiceprint from clips where ONLY the streamer talks: [(video, start, end), ...]."""
    embs = []
    for v, s, e in clips:
        a = load_audio(v, s, e)
        from resemblyzer import preprocess_wav
        wav = preprocess_wav(a, source_sr=SR)  # trims silences
        if len(wav) > SR:
            embs.append(encoder().embed_utterance(wav))
    ref = np.mean(embs, axis=0)
    np.save(out, ref / (np.linalg.norm(ref) + 1e-9))
    return out


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "enroll":
        ap = argparse.ArgumentParser(prog="speaker.py enroll",
                                     description="Make a streamer voiceprint from clips where only they talk.")
        ap.add_argument("_")
        ap.add_argument("clips", nargs="+", help="video[:start:end] ...")
        ap.add_argument("--out", required=True, help="e.g. voices/ishowspeed.npy")
        a = ap.parse_args()
        cl = []
        for c in a.clips:
            parts = c.split(":")
            cl.append((parts[0], float(parts[1]) if len(parts) > 1 else 0, float(parts[2]) if len(parts) > 2 else 600))
        print(enroll(cl, a.out))
        return
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("words")
    ap.add_argument("--start", type=float, default=0)
    ap.add_argument("--end", type=float, required=True)
    ap.add_argument("--cam", help="facecam box x:y:w:h (motion evidence); omit for camera-only streams")
    ap.add_argument("--out")
    ap.add_argument("--voice", help="streamer voiceprint .npy (from `speaker.py enroll`)")
    a = ap.parse_args()
    words = json.load(open(a.words))
    audio = load_audio(a.video, a.start, a.end)
    motion, fps = cam_motion(a.video, a.start, a.end, a.cam)
    ref = np.load(a.voice) if a.voice else None
    kept, info = streamer_words(audio, words, motion, fps, verbose=True, ref=ref)
    print(json.dumps(info))
    if a.out:
        json.dump(kept, open(a.out, "w"))


if __name__ == "__main__":
    main()
