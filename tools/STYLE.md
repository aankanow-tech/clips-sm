# Stream clip style ("facecam over gameplay")

Learned from the reference Short "Jynxzi Crashed Out On XQC 😭" (@goldnnclips), see
`reference-frame.jpg`. YouTube blocked downloading the full video, so this is based on its
1080x1920 thumbnail and three preview frames, not the audio or full motion.

## Layout v2 (current, 1080x1920)
| Zone | What |
|---|---|
| 0-860 | Facecam; small credit tag ([TWITCH] twitch.tv/name) in its bottom-right corner |
| ~810-910 | Captions ON THE SEAM: 1-3 words, uppercase Anton, white with black outline, spoken word yellow |
| 860-1920 | Gameplay; the bottom 10% of the source is left out (streams burn in their own captions there) |
| 955+ | Hook title, first 4 s, below the caption zone |
Full-screen layout (IRL / camera-only streams): captions at y 1300, title at 420, bottom 12% of the
source left out. Every text element has its own zone, so nothing overlaps.

## Layout v1 (the original reference Short)

| Zone | Pixels | What |
|---|---|---|
| Facecam | y 0–790 | Streamer's camera, cropped tight and scaled to fill the width |
| Source banner | y 790–860 | Black bar: platform logo text left (KICK in green), `KICK.COM/<CHANNEL>` right, the spoken word in the middle |
| Gameplay | y 860–1920 | Game footage center-cropped to fill |
| Title / hook | top of the gameplay, first ~4 s | 2 lines, bold condensed font, black outline: line 1 white, line 2 yellow + one emoji |

## Text
- **Title:** a story in two short lines. *Who* did *what* to *whom*, then *why*:
  "Jynxzi Crashed Out On Xqc" / "After He Said Pc Is Better 😭". Title Case, one emoji at the end.
- **Captions:** one word at a time, lowercase, small, white, centered in the banner, timed to speech.
- **Video title/caption:** same hook + emoji + `#<streamer>` hashtag.

## Look
Slightly boosted saturation and contrast, sharpened. Loudness normalized to -14 LUFS.

## Moments that fit this format
Two-streamer drama, arguments and "crash outs" (rage), hot takes, reactions to the game,
roasting. The title names both people and the trigger. Keep clips 20–45 s, starting just before
the trigger line and ending on the peak reaction.

## Making a clip
```bash
python3 streamclip.py vod.mp4 --start 1:02:10 --end 1:02:48 \
  --cam 1500:20:400:300 --platform kick --channel xqc \
  --title "Streamer Crashed Out On Xqc|After He Said Pc Is Better" --emoji 😭
```
- `--cam x:y:w:h` is the facecam box in the source video (pixels). Find it from a frame:
  `ffmpeg -ss 60 -i vod.mp4 -frames:v 1 frame.png`
- `--game x:y:w:h` (optional) the gameplay area. The default is the whole frame.
- `--platform kick|twitch|youtube`, `--channel` for the banner URL.
- Captions transcribe automatically (faster-whisper, local). `--model medium` for better accuracy,
  `--no-captions` to skip.
- `--disclosure "Paid partnership with <brand>"` for paid campaign clips (shown at the top for 4 s).
  Clipping campaigns require it, together with `#ad` first in the caption.

## Permission
Only clip streamers who allow it (an official clipping program / Whop or Content Rewards campaign,
or a public clipping policy), or your own streams. Keep the source banner: it credits the streamer.
