# ohnePixel auto-clipper — runbook for scheduled runs

Every 6 hours a scheduled run follows this file.

## Each run
1. **New stream?** `yt-dlp --flat-playlist -J "https://www.twitch.tv/ohnepixel/videos?filter=archives&sort=time"`.
   Compare the newest finished VOD id with `state/processed.json`. Skip a VOD that is still live.
2. **If there's a new finished VOD:** find the 4 best moments.
   - Chat peaks: `python3 tools/peaks.py ohnepixel <vod_start_ts> <duration>` (logs.zonian.dev).
   - Most-viewed viewer clips: `python3 tools/lst.py 30 ohnepixel` (used only to locate moments; never reupload them).
   - Screen 360p windows (`tools/vodseg.py <vod> 360p <dir> name:start:end`) with transcripts and frame strips.
3. **Render** each moment from the VOD at 1080p60 with `tools/scripts/streamclip.py`:
   - streamer-only word captions, with `--voice voices/ohnepixel.npy`
   - a two-line hook title
   - **30 s max**, ending after the payoff
4. **Finish** each clip:
   - add the watermark: `tools/scripts/add_logo.py assets/watermark.png ... --width 300`
   - add the yellow progress bar
   - commit the mp4 to `clips/<date>/`
5. **Queue the clips:** one clip per 6 h slot, posted to TikTok, Instagram (Reel) and YouTube (Short) through Buffer, with `schedulingType: automatic`.
   - TikTok and Instagram captions start with `#ad`. YouTube gets no #ad.
   - Video URL comes from the clip file in this repo (needs a public URL).
6. If nothing new and the queue is empty, do nothing. Never post filler.

## Content rules (ohnePixel campaign)
- Only ohnePixel's own moments, self-edited from his VOD. No reuploads of other accounts' clips.
- Skip:
  - gambling and case openings
  - caster-only CS Major broadcast moments
  - sexual content or innuendo, slurs
  - real police incidents or crimes, politics
  - ads and sponsor reads
- Titles must be accurate. Include the payoff; never cut before the big moment. No mediocre clips.
