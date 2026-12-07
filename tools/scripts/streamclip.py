#!/usr/bin/env python3
"""Cut a 16:9 stream VOD into a vertical "facecam on top, gameplay below" Short.

Style (from the reference Short, see STYLE.md):
  0-860     facecam, cropped and scaled to fill the width; small credit tag bottom-right
  ~810-910  captions ON THE SEAM between camera and gameplay: the STREAMER's words only
            (game/NPC voices filtered out by voice), one word at a time, shown exactly
            while it is spoken
  860-1920  gameplay, cropped to leave out the stream's own burned-in captions
  title     two lines in the gameplay below the caption zone (white, then yellow + emoji)
            for the first few seconds. Every text element has its own zone: no overlaps.
  look      a little extra saturation, contrast and sharpness; loudness -14 LUFS

Example:
  python3 streamclip.py vod.mp4 --start 1:02:10 --end 1:02:48 \
      --cam 0:0:640:360 --platform kick --channel xqc \
      --title "Jynxzi Crashed Out On Xqc|After He Said Pc Is Better" --emoji 😭
"""
import argparse, json, os, re, subprocess, sys, tempfile
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT = os.path.join(HERE, "..", "fonts", "Anton.ttf")
LOGO_FONT = os.path.join(HERE, "..", "fonts", "RubikMonoOne.ttf")
EMOJI_FONT = os.path.join(HERE, "..", "fonts", "NotoColorEmoji.ttf")

W, H = 1080, 1920
CAM_H = 860            # facecam panel 0..860, gameplay 860..1920; captions sit on the seam
BANNER_H = 0
GAME_Y = CAM_H
GAME_H = H - GAME_Y
SEAM_CAP_SIZE = 96     # caption font size on the seam (Anton)
TITLE_Y = GAME_Y + 95  # hook title starts below the caption zone (seam +/- ~55 px)
YELLOW = (255, 229, 0)
# swear words in the burned-in captions get a star (f*ck): uncensored text can limit reach
CENSOR = re.compile(r"(fuck|shit|bitch|cunt|dick|pussy|nigg)", re.I)
PLATFORMS = {  # logo text, logo color, url pattern
    "kick": ("KICK", (83, 252, 24), "KICK.COM/{}"),
    "twitch": ("TWITCH", (169, 112, 255), "TWITCH.TV/{}"),
    "youtube": ("YOUTUBE", (255, 0, 51), "YOUTUBE.COM/@{}"),
}


def ts(s):
    """'1:02:10', '62:10', '3730.5' -> seconds."""
    parts = [float(p) for p in str(s).split(":")]
    sec = 0.0
    for p in parts:
        sec = sec * 60 + p
    return sec


def box(s):
    x, y, w, h = (int(v) for v in s.split(":"))
    return x, y, w, h


def font(path, size):
    return ImageFont.truetype(path, size)


def credit_png(path, platform, channel):
    """Small credit tag, e.g. [TWITCH] twitch.tv/lacy (rounded, semi-transparent)."""
    logo, color, url = PLATFORMS[platform]
    f1, f2 = font(LOGO_FONT, 26), font(FONT, 34)
    text = url.format(channel).lower() if channel else ""
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    w1 = tmp.textlength(logo, font=f1)
    w2 = tmp.textlength(text, font=f2) if text else 0
    pad, gap, h = 16, 14, 52
    wid = int(pad + w1 + (gap + w2 if text else 0) + pad)
    img = Image.new("RGBA", (wid, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, wid - 1, h - 1), 14, fill=(0, 0, 0, 170))
    d.text((pad, h / 2), logo, font=f1, fill=color, anchor="lm")
    if text:
        d.text((pad + w1 + gap, h / 2 + 1), text, font=f2, fill="white", anchor="lm")
    img.save(path)
    return wid, h


def emoji_img(ch, size):
    f = ImageFont.truetype(EMOJI_FONT, 109)  # the only size this color font has
    im = Image.new("RGBA", (136, 128), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((0, 0), ch, font=f, embedded_color=True)
    im = im.crop(im.getbbox() or (0, 0, 1, 1))
    return im.resize((int(im.width * size / im.height), size), Image.LANCZOS)


def title_png(path, lines, emoji, size=92):
    f = font(FONT, size)
    stroke = max(4, size // 14)
    img = Image.new("RGBA", (W, (size + 20) * len(lines) + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    y = 20
    for i, text in enumerate(lines):
        last = i == len(lines) - 1
        em = emoji_img(emoji, int(size * 0.85)) if (last and emoji) else None
        tw = d.textlength(text, font=f) + (em.width + 16 if em else 0)
        while tw > W - 160 and size > 40:  # shrink a line that doesn't fit
            return title_png(path, lines, emoji, size - 6)
        x = (W - tw) / 2
        fill = "white" if (i == 0 and len(lines) > 1) else YELLOW
        # soft drop shadow, then outlined text
        d.text((x + 5, y + 7), text, font=f, fill=(0, 0, 0, 160),
               stroke_width=stroke, stroke_fill=(0, 0, 0, 160))
        d.text((x, y), text, font=f, fill=fill, stroke_width=stroke, stroke_fill="black")
        if em:
            ex = int(x + d.textlength(text, font=f) + 16)
            img.alpha_composite(em, (ex, int(y + size * 0.18)))
        y += size + 20
    img.save(path)
    return img.height


def disclosure_png(path, text):
    f = font(FONT, 44)
    img = Image.new("RGBA", (W, 110), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    tw = d.textlength(text, font=f)
    d.rounded_rectangle(((W - tw) / 2 - 24, 18, (W + tw) / 2 + 24, 92), 16, fill=(0, 0, 0, 190))
    d.text((W / 2, 55), text, font=f, fill="white", anchor="mm")
    img.save(path)


def transcribe(src, start, end, model, tmp):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(start), "-to", str(end),
                          "-i", src, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    audio = np.frombuffer(raw, dtype=np.float32)
    from faster_whisper import WhisperModel
    m = WhisperModel(model, device="cpu", compute_type="int8")
    segs, _ = m.transcribe(audio, word_timestamps=True, vad_filter=True)
    return [{"w": w.word.strip(), "s": w.start, "e": w.end} for s in segs for w in s.words if w.word.strip()]


def ass_time(t):
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def chunks(words, max_words=3, max_chars=16, max_gap=0.35):
    """Group words into short caption chunks that read naturally (break on pauses/punctuation)."""
    out, cur = [], []
    for w in words:
        t = w["w"].strip()
        if not t:
            continue
        if cur and (len(cur) >= max_words
                    or len(" ".join(x["w"] for x in cur + [w])) > max_chars
                    or w["s"] - cur[-1]["e"] > max_gap
                    or cur[-1]["w"].rstrip()[-1:] in ".!?,"):
            out.append(cur)
            cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return out


def clean(t, censor):
    t = t.strip().strip(".,!?\"'").replace("{", "").replace("}", "").replace("\\", "")
    if censor:
        t = CENSOR.sub(lambda m: m.group(0)[0] + "*" + m.group(0)[2:], t)
    return t.upper()


def write_ass(path, words, y=CAM_H, size=SEAM_CAP_SIZE, censor=True, max_hold=0.7, min_show=0.12):
    """One word on screen at a time, exactly while it is said: it appears the instant the word
    starts and disappears when it ends (no chunks, no lingering, no animation delay).
    Centered at y (default: on the camera/gameplay seam)."""
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Anton,{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,1,0,1,{max(5, size // 11)},3,5,40,40,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ws = sorted((w for w in words if clean(w["w"], censor)), key=lambda w: w["s"])
    lines = []
    for i, w in enumerate(ws):
        s0 = max(0.0, w["s"])
        # transcription sometimes stretches a word over a long scream/pause: cap the hold
        e0 = min(w["e"], s0 + max_hold)
        nxt = ws[i + 1]["s"] if i + 1 < len(ws) else None
        if e0 - s0 < min_show:
            e0 = s0 + min_show
        if nxt is not None:
            e0 = min(e0, nxt)  # never two words at once
        if e0 <= s0:
            continue
        lines.append(f"Dialogue: 0,{ass_time(s0)},{ass_time(e0)},Cap,,0,0,0,,"
                     f"{{\\pos({W // 2},{y})}}{clean(w['w'], censor)}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(head + "\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("--start", required=True, help="clip start, e.g. 1:02:10")
    ap.add_argument("--end", required=True, help="clip end, e.g. 1:02:48")
    ap.add_argument("--cam", help="facecam box in the source, x:y:w:h in pixels (stacked layout)")
    ap.add_argument("--full", type=int, metavar="X",
                    help="full-screen layout: 9:16 crop of the whole frame centered on source x=X "
                         "(for streams where the camera fills the screen)")
    ap.add_argument("--game", help="gameplay box x:y:w:h (default: top 90%% of the frame, away from the cam)")
    ap.add_argument("--full-cut-bottom", type=float, default=0.12,
                    help="full layout: fraction of the source's bottom to leave out (stream captions)")
    ap.add_argument("--platform", choices=PLATFORMS, default="kick")
    ap.add_argument("--channel", default="", help="streamer's channel name for the banner URL")
    ap.add_argument("--no-url", action="store_true", help="logo only, no URL in the banner")
    ap.add_argument("--title", default="", help='hook, two lines split with "|"')
    ap.add_argument("--emoji", default="", help="emoji after the second title line")
    ap.add_argument("--title-secs", type=float, default=4.0, help="how long the title stays")
    ap.add_argument("--disclosure", default="", help='e.g. "Paid partnership with Brand" (campaign clips)')
    ap.add_argument("--disclosure-secs", type=float, default=4.0)
    ap.add_argument("--no-captions", action="store_true")
    ap.add_argument("--no-censor", action="store_true", help="keep swear words uncensored in captions")
    ap.add_argument("--voice", help="streamer voiceprint .npy (speaker.py enroll): most reliable "
                                    "streamer-only captions (beats TTS donations and talkative NPCs)")
    ap.add_argument("--all-speakers", action="store_true",
                    help="caption everyone (default: only the streamer's voice; game/NPC lines dropped)")
    ap.add_argument("--words", help="word timings JSON ([{w,s,e}], seconds from clip start) instead of transcribing")
    ap.add_argument("--model", default="small", help="faster-whisper model (tiny, base, small, medium)")
    ap.add_argument("--out", default="clip.mp4")
    a = ap.parse_args()

    start, end = ts(a.start), ts(a.end)
    if end <= start:
        sys.exit("--end must be after --start")
    if not a.cam and a.full is None:
        sys.exit("give --cam x:y:w:h or --full X")
    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
         "-of", "json", a.input], capture_output=True, text=True, check=True).stdout)["streams"][0]
    sw, sh = probe["width"], probe["height"]
    if a.game:
        gx, gy, gw, gh = box(a.game)
    else:  # top 90% (the bottom is where streams burn in their own captions), as wide as the
        gh, gy = int(sh * 0.9) // 2 * 2, 0  # bottom panel needs, slid away from the facecam
        gw = min(sw, int(gh * W / GAME_H)) // 2 * 2
        gx = (sw - gw) // 2
        if a.cam:
            cx0, _, cw0, _ = box(a.cam)
            if cx0 + cw0 / 2 > sw / 2 and gx + gw > cx0:  # cam on the right
                gx = max(0, cx0 - gw)
            elif cx0 + cw0 / 2 <= sw / 2 and gx < cx0 + cw0:  # cam on the left
                gx = min(sw - gw, cx0 + cw0)

    with tempfile.TemporaryDirectory() as tmp:
        credit = os.path.join(tmp, "credit.png")
        cw_, ch_ = credit_png(credit, a.platform, a.channel if not a.no_url else "")
        inputs = ["-ss", str(start), "-to", str(end), "-i", a.input, "-loop", "1", "-framerate", "30", "-i", credit]
        title_y, cap_y, cap_size = TITLE_Y, CAM_H, SEAM_CAP_SIZE
        look = "eq=saturation=1.2:contrast=1.05,unsharp=5:5:0.7"
        if a.full is not None:
            # leave out the bottom of the source, where streams burn in their own captions
            fh = int(sh * (1 - a.full_cut_bottom)) // 2 * 2
            cw = min(sw, fh * 9 // 16) // 2 * 2
            cx = max(0, min(sw - cw, a.full - cw // 2))
            fc = [f"[0:v]crop={cw}:{fh}:{cx}:0,scale={W}:{H},setsar=1,{look}[base]",
                  f"[1:v]format=rgba,setsar=1[cr]",
                  f"[base][cr]overlay={W - cw_ - 30}:1480:shortest=1[v0]"]
            title_y, cap_y = 420, 1300
        else:
            cx, cy, cw, chh = box(a.cam)
            fc = [
                f"[0:v]split=2[c0][g0]",
                f"[c0]crop={cw}:{chh}:{cx}:{cy},scale={W}:{CAM_H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{CAM_H},setsar=1[cam]",
                f"[g0]crop={gw}:{gh}:{gx}:{gy},scale={W}:{GAME_H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{GAME_H},setsar=1[game]",
                f"[cam][game]vstack=2,{look}[st]",
                f"[1:v]format=rgba,setsar=1[cr]",
                # credit tag in the camera's bottom-right corner, clear of the seam captions
                f"[st][cr]overlay={W - cw_ - 24}:{CAM_H - 70 - ch_}:shortest=1[v0]",
            ]
        last, n = "v0", 2
        if a.title:
            tpng = os.path.join(tmp, "title.png")
            title_png(tpng, [t.strip() for t in a.title.split("|") if t.strip()], a.emoji)
            inputs += ["-loop", "1", "-framerate", "30", "-i", tpng]
            fc.append(f"[{last}][{n}:v]overlay=0:{title_y}:enable='lt(t,{a.title_secs})':shortest=1[v{n}]")
            last, n = f"v{n}", n + 1
        if a.disclosure:
            dpng = os.path.join(tmp, "disc.png")
            disclosure_png(dpng, a.disclosure)
            inputs += ["-loop", "1", "-framerate", "30", "-i", dpng]
            # below the apps' top tabs, which cover roughly the first 300 px
            fc.append(f"[{last}][{n}:v]overlay=0:300:enable='lt(t,{a.disclosure_secs})':shortest=1[v{n}]")
            last, n = f"v{n}", n + 1
        if not a.no_captions:
            if a.words:
                with open(a.words) as f:
                    words = json.load(f)
            else:
                print("transcribing...", file=sys.stderr)
                words = transcribe(a.input, start, end, a.model, tmp)
            if not a.all_speakers and words:
                # captions for the streamer only: drop game characters, NPCs, music, TTS
                sys.path.insert(0, HERE)
                import speaker
                audio = speaker.load_audio(a.input, start, end)
                motion, mfps = speaker.cam_motion(a.input, start, end, a.cam if a.full is None else None)
                ref = None
                if a.voice:
                    import numpy as np
                    ref = np.load(a.voice)
                words, info = speaker.streamer_words(audio, words, motion, mfps, ref=ref)
                print(f"captions: streamer-only, kept {info['kept_words']}/{info['all_words']} words",
                      file=sys.stderr)
            ass = os.path.join(tmp, "words.ass")
            write_ass(ass, words, cap_y, cap_size, not a.no_censor)
            fdir = os.path.join(HERE, "..", "fonts")
            fc.append(f"[{last}]ass={ass}:fontsdir={fdir}[vs]")
            last = "vs"
        fc.append(f"[{last}]format=yuv420p[vout]")
        cmd = ["ffmpeg", "-loglevel", "error", "-y", *inputs,
               "-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "0:a?",
               "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000",
               "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "19",
               "-r", "30", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
               "-shortest", a.out]
        subprocess.run(cmd, check=True)
    print(a.out)


if __name__ == "__main__":
    main()
