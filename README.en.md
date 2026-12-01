# Automatic Instagram posting (official API)

[Português](README.md)

Publishes **feed posts, Reels, Stories and carousels** to your Instagram account on its own, through Meta's **official API**. Drop a file in a folder, schedule it in a spreadsheet or send it from your PC (OBS, vMix, video editor) and it goes out, with a team notification if you want.

- No Instagram password, no bot clicking the app, no unofficial library: only the official Graph API.
- Pure Python (standard library), runs on any Linux server with an HTTPS domain.
- Checks and fixes video before upload: H.264/AAC, Stories up to 60 s at 1080x1920, trimming, blurred background, silent audio track when missing.
- On/off switch, Meta's 100-posts-per-24 h limit checked, duplicate guard, JSON log.
- `--test` mode: checks everything with Instagram and **does not publish**.

## How it works

```
your file ─► trigger (folder / schedule / spreadsheet / PC) ─► server
   server: checks and fixes the media ─► temporary public folder (random name)
   ─► Instagram downloads and processes it (container) ─► publish ─► file deleted ─► team notified
```

## What only you do (at Meta)

1. **Professional** Instagram account (Business or Creator).
2. Instagram **linked to a Facebook Page**.
3. **Business portfolio** holding the Page and the Instagram account.
4. **App** in Meta for Developers with `instagram_basic` and `instagram_content_publish`.
5. **System user** with a **never-expiring** token (or a 60-day token, refreshed automatically).
6. Paste the token on the server with `igpost token set`.

Step by step: [docs/meta-setup.en.md](docs/meta-setup.en.md).

## Install

On the server (Debian/Ubuntu):

```sh
git clone https://github.com/magozzx/instagram-autopost.git
cd instagram-autopost
sudo sh deploy/install.sh
sudo nano /etc/igpost/config.json        # public_url, time zone, language, notifications
```

Serve the temporary folder over HTTPS ([nginx](deploy/nginx.conf) or [Caddy](deploy/Caddyfile)). Then:

```sh
igpost token set                 # paste the token (hidden)
igpost find-account --save       # finds the account id
igpost doctor                    # checks everything, publishes nothing
igpost post test.jpg --test      # Instagram accepts the media, nothing is published
igpost post photo.jpg --caption "First automatic post"
```

**Guided install:** [AGENTS.md](AGENTS.md) (and [SKILL.md](SKILL.md)) hold the full runbook, from server to first post, for people who use a coding assistant in the terminal: hand it the repository and follow what it asks.

## Ways to publish

| Trigger | How |
|---|---|
| Server folder | `systemctl enable --now igpost-watch`, drop files in `/srv/igpost/inbox/{feed,reels,story,auto}`. Caption in a `.txt` with the same name. |
| Carousel | a folder in `inbox/carousel/` with the photos/videos, `caption.txt` and a `READY` file |
| From your PC | `python client/send.py video.mp4 --type reels --caption "..."` |
| PC folder (OBS, vMix, editor) | `python client/send.py --watch "D:/Replays" --type reels` |
| Schedule / spreadsheet | local CSV or a Google Sheets CSV link + `igpost-plan.timer` ([example](examples/schedule.example.csv)) |
| Command line | `igpost post file.mp4 --type story` |

Ideas for live streams, shops, events, meetings and video editing: [docs/use-cases.en.md](docs/use-cases.en.md).

## Team notifications

Webhook (HMAC signed), Discord, Slack, Telegram, WhatsApp through the official Cloud API, or any program of yours (`command`). Examples in [examples/notify.examples.json](examples/notify.examples.json). Secrets live in `chmod 600` files, never in the config.

## Day to day

```sh
igpost status
igpost off --reason "holiday"    # pauses everything; queues wait
igpost on
igpost check video.mov --type story --out ready.mp4    # only fixes the video, no upload
```

Log: `/var/lib/igpost/log.jsonl`. Exit codes: 0 ok, 3 switched off, 4 limit, 5 duplicate, 6 media.

## Security

- Token only in `/etc/igpost/token` (600, owner `igpost`). The program refuses a file other users can read and refuses a token inside `config.json`.
- The token travels in the `Authorization` header, never in a URL, and is scrubbed from every error and log line.
- Public files get random 40-character names and are deleted right after publishing; leftovers are swept automatically.
- `media_publish` is never retried blindly: if the answer gets lost, the container is checked first, so nothing is posted twice.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

They run against a simulated API (nothing reaches Instagram). With ffmpeg installed they also test video trimming and conversion.

## License

MIT. Not affiliated with Meta or Instagram.
