#!/usr/bin/env python3
"""Stamp a campaign's official logo onto finished clips, visible for the whole clip.

  add_logo.py logo.png clip1.mp4 [clip2.mp4 ...] [--width 220] [--pos top-right] [--out-dir with-logo]

Many campaign briefs require the creator's official logo on screen at all times. Use the file the
campaign provides (never a look-alike). Default spot: top-right of the camera panel, below the
apps' top tabs and clear of the seam captions, the hook title and the disclosure label.
"""
import argparse, os, subprocess

POS = {  # (x, y) expressions for ffmpeg overlay on a 1080x1920 clip
    "top-right": ("W-w-36", "150"),
    "top-left": ("36", "150"),
    "cam-bottom-left": ("36", "860-h-90"),
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logo")
    ap.add_argument("clips", nargs="+")
    ap.add_argument("--width", type=int, default=220, help="logo width in px on the 1080-wide clip")
    ap.add_argument("--pos", choices=POS, default="top-right")
    ap.add_argument("--opacity", type=float, default=1.0)
    ap.add_argument("--out-dir", default="with-logo")
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    x, y = POS[a.pos]
    for c in a.clips:
        out = os.path.join(a.out_dir, os.path.basename(c))
        fc = (f"[1:v]scale={a.width}:-1,format=rgba,colorchannelmixer=aa={a.opacity}[lg];"
              f"[0:v][lg]overlay={x}:{y}:shortest=0:eof_action=repeat,format=yuv420p[v]")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", c, "-loop", "1", "-i", a.logo,
                        "-filter_complex", fc, "-map", "[v]", "-map", "0:a?", "-c:v", "libx264",
                        "-profile:v", "high", "-preset", "medium", "-crf", "19", "-c:a", "copy",
                        "-shortest", "-movflags", "+faststart", out], check=True)
        print(out)


if __name__ == "__main__":
    main()
