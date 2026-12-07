#!/usr/bin/env python3
"""Find the streamer's facecam in a video section.

  find_facecam.py section.mp4 [--preview cam.jpg]

Prints JSON:
  {"layout": "stack", "cam": "x:y:w:h"}   facecam box over gameplay -> facecam on top
  {"layout": "full",  "x": 960}           camera fills the screen -> 9:16 crop around the face
  {"layout": "none"}                      no face found -> look at the preview and decide
The preview image shows the box; always look at it before rendering.
"""
import argparse, json, subprocess, sys
import cv2
import numpy as np


def frames(path, n=14):
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", path], capture_output=True, text=True).stdout)
    cap = cv2.VideoCapture(path)
    out = []
    for i in range(n):
        cap.set(cv2.CAP_PROP_POS_MSEC, (dur * (i + 0.5) / n) * 1000)
        ok, f = cap.read()
        if ok:
            out.append(f)
    return out


def faces(img, det_front, det_prof):
    """Frontal faces plus side-on faces looking either way."""
    g = cv2.equalizeHist(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    h, w = g.shape
    ms = max(28, h // 30)
    found = [tuple(int(v) for v in f) for f in det_front.detectMultiScale(g, 1.1, 6, minSize=(ms, ms))]
    found += [tuple(int(v) for v in f) for f in det_prof.detectMultiScale(g, 1.1, 6, minSize=(ms, ms))]
    for x, y, fw, fh in det_prof.detectMultiScale(cv2.flip(g, 1), 1.1, 6, minSize=(ms, ms)):
        found.append((int(w - x - fw), int(y), int(fw), int(fh)))
    return found


def clusters(boxes, n_frames):
    """Groups of boxes in about the same place; the facecam face is one of the biggest groups."""
    groups, used = [], set()
    for i, b in sorted(enumerate(boxes), key=lambda ib: -ib[1][2]):
        if i in used:
            continue
        cx, cy = b[0] + b[2] / 2, b[1] + b[3] / 2
        grp = [j for j, o in enumerate(boxes) if j not in used
               and abs(o[0] + o[2] / 2 - cx) < b[2] * 0.6 and abs(o[1] + o[3] / 2 - cy) < b[3] * 0.6]
        used.update(grp)
        groups.append([boxes[j] for j in grp])
    groups = [g for g in groups if len(g) >= max(3, n_frames * 0.3)]
    groups.sort(key=len, reverse=True)
    return [tuple(int(np.median([g[i] for g in grp])) for i in range(4)) for grp in groups]


def moves(face, fr):
    """A real face changes a little between frames; a static icon/logo doesn't."""
    x, y, w, h = face
    crops = np.stack([cv2.cvtColor(f[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY).astype(np.float32) for f in fr])
    return float(np.mean(np.std(crops, axis=0))) > 2.0


def static_edges(fr):
    """Edges that stay put across frames: the borders of the facecam overlay."""
    gx = [np.abs(cv2.Sobel(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), cv2.CV_32F, 1, 0, ksize=3)) for f in fr]
    gy = [np.abs(cv2.Sobel(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), cv2.CV_32F, 0, 1, ksize=3)) for f in fr]
    return np.median(np.stack(gx), axis=0), np.median(np.stack(gy), axis=0)


def strongest(profile, lo, hi, prefer_far=False):
    lo, hi = max(0, int(lo)), min(len(profile), int(hi))
    if hi - lo < 3:
        return None
    seg = profile[lo:hi]
    thr = np.mean(profile) + 4 * np.std(profile)
    idx = [i for i in range(len(seg)) if seg[i] > thr]
    if not idx:
        return None
    i = max(idx, key=lambda j: seg[j])
    return lo + i


def cam_box(face, fr):
    H, W = fr[0].shape[:2]
    fx, fy, fw, fh = face
    # default guess: a 16:9 webcam about 3.6 face-widths wide, face slightly above center
    gw = int(fw * 3.6)
    gh = int(gw * 9 / 16)
    gx = int(fx + fw / 2 - gw / 2)
    gy = int(fy + fh / 2 - gh * 0.45)
    ex, ey = static_edges(fr)
    # how much each pixel changes over time: gameplay moves a lot, a webcam's room doesn't
    motion = np.std(np.stack([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32) for f in fr]), axis=0)
    rows = slice(max(0, fy - fh // 2), min(H, fy + fh + fh // 2))
    cols = slice(max(0, fx - fw // 2), min(W, fx + fw + fw // 2))
    colp = ex[rows].mean(axis=0)
    rowp = ey[:, cols].mean(axis=1)
    thr_c = np.mean(colp) + 2 * np.std(colp)
    thr_r = np.mean(rowp) + 2 * np.std(rowp)

    def border(profile, thr, near, far, step, side_motion):
        """Walk outward from the face; the first static edge with much more motion beyond it
        than inside it is the overlay's border."""
        for c in range(int(near), int(far), step):
            if not (0 < c < len(profile) - 1) or profile[c] < thr:
                continue
            inside, outside = side_motion(c)
            if outside > inside * 1.8 + 2:
                return c
        return None

    b = 16
    def mot_x(c, sgn):  # sgn -1: looking left, +1: looking right
        o = motion[rows, max(0, c + sgn * b): c + sgn * 3] if sgn < 0 else motion[rows, c + 3: c + b]
        i = motion[rows, c + 3: c + b] if sgn < 0 else motion[rows, max(0, c - b): c - 3]
        return float(np.mean(i)) if i.size else 0.0, float(np.mean(o)) if o.size else 0.0
    def mot_y(r, sgn):
        o = motion[max(0, r - b): r - 3, cols] if sgn < 0 else motion[r + 3: r + b, cols]
        i = motion[r + 3: r + b, cols] if sgn < 0 else motion[max(0, r - b): r - 3, cols]
        return float(np.mean(i)) if i.size else 0.0, float(np.mean(o)) if o.size else 0.0

    left = border(colp, thr_c, fx - 0.1 * fw, max(-1, fx - 3.5 * fw), -1, lambda c: mot_x(c, -1))
    right = border(colp, thr_c, fx + 1.1 * fw, min(W, fx + fw + 3.5 * fw), 1, lambda c: mot_x(c, 1))
    top = border(rowp, thr_r, fy - 0.1 * fh, max(-1, fy - 2.5 * fh), -1, lambda r: mot_y(r, -1))
    bot = border(rowp, thr_r, fy + 1.1 * fh, min(H, fy + fh + 3 * fh), 1, lambda r: mot_y(r, 1))
    # no border found but the screen edge is close: overlays are usually pinned to the edge
    if left is None and fx < 3.5 * fw:
        left = 0
    if right is None and W - (fx + fw) < 3.5 * fw:
        right = W
    if top is None and fy < 2.5 * fh:
        top = 0
    if bot is None and H - (fy + fh) < 3 * fh:
        bot = H
    # still nothing (e.g. paused/static gameplay): fall back to the strongest static line
    left = left if left is not None else strongest(colp, fx - 3.5 * fw, fx - 0.1 * fw)
    right = right if right is not None else strongest(colp, fx + 1.1 * fw, fx + fw + 3.5 * fw)
    top = top if top is not None else strongest(rowp, fy - 2.5 * fh, fy - 0.1 * fh)
    bot = bot if bot is not None else strongest(rowp, fy + 1.1 * fh, fy + fh + 3 * fh)
    x0 = left if left is not None else (0 if gx < fw * 0.6 else gx)
    x1 = right if right is not None else (W if gx + gw > W - fw * 0.6 else gx + gw)
    y0 = top if top is not None else (0 if gy < fh * 0.6 else gy)
    y1 = bot if bot is not None else (H if gy + gh > H - fh * 0.6 else gy + gh)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(W, x1), min(H, y1)
    # webcams are landscape (16:9 to 4:3). Taller than that means an edge was missed:
    # look for the strongest line where a 16:9-4:3 box would end, else assume 4:3.
    w_ = x1 - x0
    if y1 - y0 > w_ * 0.8:
        if fy + fh / 2 - y0 < (y1 - y0) / 2:  # face in the upper half: the bottom is wrong
            b = strongest(rowp, y0 + w_ * 0.5, y0 + w_ * 0.8)
            y1 = b if b is not None else int(y0 + w_ * 0.75)
        else:  # the top is wrong
            t = strongest(rowp, y1 - w_ * 0.8, y1 - w_ * 0.5)
            y0 = t if t is not None else int(y1 - w_ * 0.75)
    # inset a little so the overlay's border/frame isn't in the crop
    pad = max(2, int(min(x1 - x0, y1 - y0) * 0.015))
    return x0 + pad, y0 + pad, (x1 - x0 - 2 * pad) // 2 * 2, (y1 - y0 - 2 * pad) // 2 * 2


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--preview", default="facecam-preview.jpg")
    a = ap.parse_args()
    fr = frames(a.video)
    if not fr:
        sys.exit("could not read frames")
    H, W = fr[0].shape[:2]
    df = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    dp = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
    boxes = [b for f in fr for b in faces(f, df, dp)]
    face = next((c for c in clusters(boxes, len(fr)) if moves(c, fr)), None)
    prev = fr[len(fr) // 2].copy()
    if face is None:
        res = {"layout": "none"}
    elif face[2] > W * 0.13:  # big face: the camera is the whole screen
        res = {"layout": "full", "x": int(face[0] + face[2] / 2)}
        cw = min(W, H * 9 // 16)
        x0 = max(0, min(W - cw, res["x"] - cw // 2))
        cv2.rectangle(prev, (x0, 0), (x0 + cw, H - 1), (0, 255, 0), 4)
    else:
        x, y, w, h = cam_box(face, fr)
        res = {"layout": "stack", "cam": f"{x}:{y}:{w}:{h}"}
        cv2.rectangle(prev, (x, y), (x + w, y + h), (0, 255, 0), 4)
    if face is not None:
        fx, fy, fw, fh = face
        cv2.rectangle(prev, (fx, fy), (fx + fw, fy + fh), (0, 200, 255), 2)
    cv2.imwrite(a.preview, prev)
    res["preview"] = a.preview
    res["source"] = f"{W}x{H}"
    print(json.dumps(res))


if __name__ == "__main__":
    main()
