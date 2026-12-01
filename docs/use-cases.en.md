# Use cases

Everything below uses the same three pieces: **a file** (photo or video), **a trigger** (folder, schedule, spreadsheet) and, if you want, **a notification** to your team.

## Live streaming
- **OBS replay buffer**: in *Settings → Output → Recording*, point the replay folder to a folder watched by `send.py --watch ... --type reels`. Hit the save-replay hotkey and the play becomes a Reel.
- **OBS Story of the moment**: a second watched folder with `--type story`. The clip is cut to 60 s and fitted to 9:16 automatically.
- **vMix**: point the recording or replay export folder to the watched folder. Every exported replay becomes a post.
- **After the stream**: trim the recording in your editor and export straight into the watched folder.
- **Team chat alert** (Telegram, Discord, WhatsApp) with the post link as soon as it is live, so everyone shares it.

## Business and shops
- **Monthly calendar in a spreadsheet**: date, type, image link, caption. Publish the sheet as CSV and `plan` posts on time.
- **Daily Story** with opening hours, the menu of the day or a flash sale, scheduled in the sheet.
- **New product**: drop the photos in `carousel/launch/`, add the `READY` file and the carousel goes out.
- **Real estate, cars, events**: one folder per listing becomes a carousel, description in `caption.txt`.
- **Other systems**: your online shop, CRM or form writes the file into the inbox and the post goes out without anyone opening Instagram.

## Meetings, classes and events
- **Recorded talk or meeting**: export short clips to the Reels folder.
- **Event photos**: the photographer drops photos into a folder synced with the server; each batch with `READY` becomes a carousel.
- **Weekly agenda** as a Story every Monday at 8 am, from the sheet.
- **Churches, schools, clubs**: announcements scheduled ahead, published even when everybody is busy that day.

## Video editors
- **Premiere, DaVinci, CapCut, Final Cut**: point the export to the watched folder. Exported means published.
- **Podcast clips**: vertical cuts in a folder, one per hour, through the sheet.
- **Horizontal video**: goes to Reels at 1080x1920 on a blurred background (`media.fit = blur`), black bars (`pad`) or cropped (`crop`).

## Safety
- `igpost off` pauses everything (queues wait); `igpost on` resumes.
- The same file is not posted twice within 7 days (configurable).
- `daily_cap` is your own 24 h limit, below Meta's 100.
- `--test` on any post checks everything with Instagram without publishing.
