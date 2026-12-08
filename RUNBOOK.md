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
   - add the yellow progress bar. drawbox with t does NOT animate; use a sliding overlay:
     `ffmpeg -i in.mp4 -f lavfi -i color=c=0xFFD400:s=1080x16:r=60 -filter_complex "[0:v][1:v]overlay=x='-W+W*t/DUR':y=H-16:shortest=1[v]" -map [v] -map 0:a -c:v libx264 -crf 20 -c:a copy out.mp4`
   - commit the mp4 to `clips/<date>/`
5. **Queue the clips:** one clip per 6 h slot, posted to TikTok, Instagram (Reel) and YouTube (Short) through Buffer, with `schedulingType: automatic`.
   - No #ad in any caption.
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

## Posting queue (every 4 h)
- `queue/queue.json` lists the waiting clips in order; mp4s live in `queue/`.
- Each 4 h run:
  1. Delete any clip already posted in an earlier run: remove it from `queue/` and from `state/posted.json`'s pending-delete list, then push.
  2. Post the first entry to TikTok, Instagram (Reel) and YouTube (Short) with Buffer `shareNow`. Video URL: `https://raw.githubusercontent.com/aankanow-tech/clips-sm/pipeline/queue/<file>`.
  3. Captions:
     - Never use #ad anywhere (owner's instruction).
     - TikTok: `<caption> <tags>`
     - Instagram: `<title> <caption> <tags>`
     - YouTube: ALWAYS a Short (type "short"), never a regular video. Title = `<title> #shorts`; text includes #shorts. Clips must be vertical 1080x1920 and ≤60 s.
  4. Move the entry from queue.json to the pending-delete list.
- When the queue is empty, make the next 6 best clips from ohnePixel's newest finished stream (see above). Do this only if that stream isn't already in `state/processed.json`.
- Buffer channel ids:
  - TikTok: 6b16aeab5ead0a865d4476bf
  - YouTube: 6b16ac9b5ead0a865d4441ff
  - Instagram: 6b16a7035ead0a865d44119c

## Keeping the queue full (owner's standing instructions)
- Work on your own; don't ask the owner for permission or confirmation.
- **Priority 1: new ohnePixel stream.** On every run, check for a newly finished VOD not in state/processed.json. If there is one, cut its 6 best moments and put them at the FRONT of queue/queue.json, ahead of any backfill clips.
- **Priority 2: backfill.** If the queue has fewer than 3 clips left and there is no new stream, fill it back up to 6 with ohnePixel's most-viewed funny/stupid/entertaining moments from earlier streams:
  - Find them via his Twitch top clips over the last 7 days, then 30 days: `python3 tools/lst.py 720 ohnepixel`. Also use chat peaks of older VODs.
  - Always cut the moment yourself from his VOD (vodseg.py, 1080p60). Never download and reupload someone else's clip or edit; that breaks the campaign rules.
  - Skip anything already in state/used.json (by moment/title) and any stream in vods_fully_mined.
  - Same rules apply: ohnePixel only, ≤30 s, payoff included, vertical 1080x1920, watermark + progress bar, no #ad, all content rules.
- After making clips, add their titles to state/used.json.

## Caption & title style (owner's instructions)
- Never tag/mention the streamer (no @ohnepixel or any @handle). Only the caption plus hashtags.
- Titles are simple, real and accurate. Tell viewers what happens, in a funny way, and end with dead/cry emojis (💀😭). Don't overdo it.
  Example: "He took the exit… straight into the void 💀😭"
- The caption is one short funny line, then hashtags.

## Length & dead air (owner's instructions)
- Shorter is better: min 6 s, max 30 s.
- After rendering (streamclip + joins), and BEFORE the watermark and progress bar, run
  `python3 tools/tighten.py raw/X.mp4 tight/X.mp4`. It cuts every stretch where nobody is talking down to a short beat.
- If the payoff is a silent visual (a kill, a crash, a fall), protect it with `--keep start:end`.
- Then add the watermark and the progress bar to the tightened file.

## Picking clips that get views (owner's instructions)
Use common sense. Only queue clips people watch to the end, like, comment on and share. Score every candidate 1–10 on each point below, and queue it only if every score is 7 or higher:
1. **Hook (first 1–2 s):** something funny or wild is already happening, or a strong line lands right away. Never open on slow setup, menus or loading screens.
2. **Payoff:** a clear punchline, fail, win, rage or shock moment near the end. End right after it, so the clip loops and people rewatch.
3. **No context needed:** a random scroller with no idea who ohnePixel is still gets it from sound + picture. No inside jokes or "you had to be there" moments.
4. **Emotion / shareability:** big laugh, absurd quote, rage, shock, or a wholesome win. Ask: would someone send this to a friend, or comment on it?
5. **Proof it's good:** prefer moments with big chat peaks and high viewer-clip views. Top-viewed moments come first.

Always reject:
- talking with no punchline
- "kind of funny" filler
- long explanations
- tournament broadcast footage
- anything you'd skip yourself

If a stream has fewer than 6 moments scoring 7+, take fewer from it and fill the rest from older top moments. Never queue a weak clip just to fill a slot.

## When ohnePixel has nothing: campaign fallback (owner's instructions)
Priority when the queue needs clips:
1. A new finished ohnePixel stream.
2. A new finished stream of a fallback campaign streamer in `state/campaigns.json` (currently Furi, twitch.tv/furi).
3. ohnePixel's older most-viewed moments.
4. The campaign streamers' older most-viewed moments.

Rules:
- For each campaign use its own watermark, voice profile and tags from campaigns.json, and follow its rules.
- Same quality, length and dead-air rules as for ohnePixel.
- Every queue entry gets a "streamer" field.
- Re-check https://www.clipster.com/discover?type=clipping now and then (render with Playwright and click the cards) for new streamer-clipping campaigns that fit a gaming/streamer page. Never use gambling, betting or crypto-casino campaigns.
- When you add a campaign, write it into campaigns.json and tell the owner its name so they can join.

## YouTube daily limit
Buffer allows only 3 YouTube posts per ROLLING 24 hours (not per calendar day). A post sent or due inside that window counts even if it fails with "daily posting limit".
With a clip every 4h (6/day), YouTube can carry about every other clip. Each run:
- List YouTube posts (sent + scheduled). The next free slot is 24h + 5 min after the 3rd-most-recent sent/scheduled YouTube post, or now if fewer than 3 in the last 24h.
- Slot is now: shareNow. Slot is later: customScheduled at that slot, but only if fewer than 2 YouTube posts are already scheduled. Otherwise skip YouTube for this clip.
- Record scheduled ones in state/posted.json "ytScheduled" {file: {post, dueAt}}.
Never delete a clip's mp4 while a scheduled Buffer post still needs it. Check get_post for each ytScheduled entry and delete the file only once its status is "sent". If a YouTube post errors, reschedule it into the next free slot.
