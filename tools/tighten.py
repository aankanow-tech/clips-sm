"""Cut dead air out of a rendered clip (before watermark + progress bar).

Any gap with no speech longer than --maxgap seconds is shortened so that only
--pad seconds of quiet stay on each side. The result is also limited to 6-30 s.

  python3 tools/tighten.py in.mp4 out.mp4 [--maxgap 0.9] [--pad 0.3] [--keep 12.5:15.0 ...]

--keep start:end protects a span (e.g. a silent visual payoff) from being cut.
"""
import argparse, subprocess, numpy as np
from faster_whisper import WhisperModel

ap = argparse.ArgumentParser()
ap.add_argument('inp'); ap.add_argument('out')
ap.add_argument('--maxgap', type=float, default=0.9)
ap.add_argument('--pad', type=float, default=0.3)
ap.add_argument('--keep', nargs='*', default=[])
ap.add_argument('--min', type=float, default=6.0)
ap.add_argument('--max', type=float, default=30.0)
a = ap.parse_args()

dur = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', a.inp],
                           capture_output=True, text=True).stdout)
pcm = subprocess.run(['ffmpeg', '-v', 'error', '-i', a.inp, '-f', 'f32le', '-ac', '1', '-ar', '16000', '-'],
                     capture_output=True).stdout
audio = np.frombuffer(pcm, np.float32)
segs, _ = WhisperModel('small.en', compute_type='int8').transcribe(audio, word_timestamps=True, vad_filter=True)
words = [(w.start, w.end) for s in segs for w in (s.words or [])]
keeps = [tuple(map(float, k.split(':'))) for k in a.keep]

# speech spans (+pad), merged; protected spans added as-is
spans = [(max(0, s - a.pad), min(dur, e + a.pad)) for s, e in words] + keeps
spans.sort()
merged = []
for s, e in spans:
    if merged and s - merged[-1][1] <= a.maxgap - 2 * a.pad:
        merged[-1] = (merged[-1][0], max(merged[-1][1], e))
    else:
        merged.append((s, e))
if not merged:
    merged = [(0, dur)]
# never start later than the first span / always keep the very start (title card)
merged[0] = (0.0, merged[0][1])

total = sum(e - s for s, e in merged)
if total < a.min:                       # too short after cutting: keep original
    merged, total = [(0.0, dur)], dur
# trim from the FRONT if over max, so the payoff at the end is never cut
while total > a.max and len(merged) > 1:
    s, e = merged[0]
    over = total - a.max
    if e - s <= over:
        merged.pop(0); total -= e - s
    else:
        merged[0] = (s + over, e); total -= over
if total > a.max:
    s, e = merged[0]; merged[0] = (e - a.max, e); total = a.max

f = ''.join(f"[0:v]trim={s:.3f}:{e:.3f},setpts=PTS-STARTPTS[v{i}];[0:a]atrim={s:.3f}:{e:.3f},asetpts=PTS-STARTPTS[a{i}];"
            for i, (s, e) in enumerate(merged))
f += ''.join(f'[v{i}][a{i}]' for i in range(len(merged))) + f'concat=n={len(merged)}:v=1:a=1[v][a]'
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', a.inp, '-filter_complex', f, '-map', '[v]', '-map', '[a]',
                '-c:v', 'libx264', '-crf', '18', '-preset', 'medium', '-c:a', 'aac', '-b:a', '192k', a.out], check=True)
print(f'{a.inp}: {dur:.1f}s -> {total:.1f}s, {len(merged)} pieces')
