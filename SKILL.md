---
name: instagram-autopost
description: Set up automatic Instagram posting (feed, Reels, Stories, carousels) for the user through Meta's official Graph API, on their own server, triggered by a watched folder, their PC (OBS, vMix, editor export folder), a schedule or a spreadsheet, with optional team notifications. Use when someone wants posts to go out on Instagram automatically.
---

# Set up automatic Instagram posting

If the repository is not checked out yet, clone it first:
`git clone https://github.com/magozzx/instagram-autopost.git` and work from that folder.
Everything below refers to files in it.

You are setting up `igpost` for the person you are working with: their own system that publishes
feed posts, Reels, Stories and carousels to **their** Instagram account through Meta's **official**
Graph API, triggered by a folder, a schedule or a spreadsheet, with an optional team notification.

Talk to the person in their language. Be short and concrete. Do everything you can yourself; ask the
person only for what needs their login or their decision.

## Hard rules

1. **Official API only.** Never automate the Instagram app or website, never use unofficial libraries,
   never ask for the Instagram password.
2. **The token never passes through you.** The person pastes it into `igpost token set` in a terminal
   they control. Never print it, log it, put it in code, config, commits, URLs or messages. If they paste it
   in the chat anyway, tell them to revoke it in Business Settings and generate a new one.
3. **Nothing goes live without a yes.** Always run `--test` first (it creates the container on Instagram,
   waits until it is accepted and publishes nothing). The first real post happens only after the person
   explicitly says so, with the exact file and caption shown to them.
4. **Do not change what you were not asked to change** on the server (other sites, firewall, other
   services). Show any web server change before reloading it.
5. **Keep the off switch working.** `igpost off` must stop all publishing. Never delete the `PAUSED` file
   the person created.

## What only the person can do

Hand them `docs/meta-setup.md` (Portuguese) or `docs/meta-setup.en.md` and walk them through it **one step
at a time**, waiting for "done" before the next:

1. Instagram professional account (Business or Creator).
2. Instagram linked to a Facebook Page.
3. Business portfolio holding the Page and the Instagram account.
4. App in Meta for Developers linked to the portfolio, Instagram product with Facebook login.
5. Permissions `instagram_basic`, `instagram_content_publish` (+ `pages_show_list`, `pages_read_engagement`).
6. System user in Business Settings, assets assigned, token generated with expiration **Never**.
   Alternative without a Page: Instagram-login token (`IGAA...`), 60 days, refreshed automatically.
7. Paste the token with `igpost token set` (they type it, you don't see it).

Also theirs: choosing the server, buying a domain if they have none, approving the first real post.

## Step by step (you do these)

### 0. Ask (one message, multiple choice where possible)
- Which Instagram account (just the @, to confirm later with `find-account`).
- Server: do they have a Linux server with a domain and HTTPS? If not, suggest a small VPS plus a domain;
  Instagram downloads the media from a **public HTTPS URL**, so a home PC alone does not work.
- How posts will be triggered: folder on the server, their PC sending files (OBS / vMix / editing
  software export folder), schedule file, spreadsheet, or several.
- Team notification: none, webhook, Discord, Slack, Telegram, WhatsApp (official Cloud API or their own
  bridge via `command`).
- Language of the notifications (`pt` or `en`) and time zone.

### 1. Server
```sh
git clone https://github.com/magozzx/instagram-autopost.git igpost && cd igpost
sudo sh deploy/install.sh          # user igpost, /opt/igpost, /etc/igpost, /var/lib/igpost, /srv/igpost/inbox
```
Edit `/etc/igpost/config.json`: `public_url` (e.g. `https://their-domain/igpost-tmp/`), `timezone`,
`language`, `daily_cap` (suggest 25), `notify`.

Web server: add `deploy/nginx.conf` inside their HTTPS `server {}` (or `deploy/Caddyfile`), test the
config (`nginx -t`), show the change, reload. No directory listing.

### 2. Meta (person) → token (person)
Guide `docs/meta-setup.md`. When they say the token is saved:
```sh
igpost find-account --save     # fills ig_user_id
igpost doctor                  # all "ok": true except optional ffmpeg/switch
```
Fix every failing check before going on. `public URL serves files` failing = web server/HTTPS problem.

### 3. Test with Instagram, publishing nothing
Make or ask for one image and one short vertical video. Then:
```sh
igpost post sample.jpg --type feed --caption "test" --test
igpost post sample.mp4 --type story --test
```
Both must return `"ok": true, "test": true`. Show the person the JSON summary.

### 4. First real post (only after an explicit yes)
Show file + type + caption, wait for "yes", then run without `--test`. Send them the `permalink`.

### 5. Triggers (what they chose in step 0)
- **Server folder**: `sudo cp deploy/systemd/igpost-watch.service /etc/systemd/system/ && sudo systemctl enable --now igpost-watch`.
  Files go in `/srv/igpost/inbox/{feed,reels,story,auto}`; carousels as a folder in `carousel/` with a
  `READY` file. Caption in a `.txt` with the same name, options in a `.json`.
- **Their PC** (OBS replay buffer / recordings, vMix replays or recordings, editor export folder): add their
  SSH user to the `igpost` group (`sudo usermod -aG igpost <user>`), set up an SSH key from their PC, put
  `client/send.py` and a `send.config.json` (`examples/send.config.example.json`) on the PC, and run
  `python send.py --watch "<folder>" --type reels`. Optionally create a startup task so it runs at login.
  Test with `--test` first.
- **Schedule / spreadsheet**: `examples/schedule.example.csv` → `/etc/igpost/schedule.csv`, or the CSV link of a
  Google Sheet (File → Share → Publish to web → CSV) in `igpost-plan.service`; then enable
  `igpost-plan.timer`. Run `igpost plan --source ... --dry` first and show what would be posted.
- **Token of 60 days** (path B only): enable `igpost-token-refresh.timer`.

### 6. Notifications
Copy the chosen channels from `examples/notify.examples.json`. Secrets (webhook secret, bot tokens,
URLs with keys) go in files under `/etc/igpost/` with `chmod 600` and owner `igpost`, never in the config.
Send a test by running a `--test` post with `"on": ["test", ...]` on the channel.

### 7. Hand over
Tell the person, in a few lines:
- how to post (drop a file / send.py / schedule row),
- how to stop everything: `igpost off` (and `igpost on`), and `igpost status`,
- where the log is: `/var/lib/igpost/log.jsonl`,
- the limit: Instagram allows 100 posts per 24 h; `daily_cap` is their own safety limit.

## Reference

| Command | What it does |
|---|---|
| `igpost post FILE... --type feed\|reels\|story\|carousel --caption "..." [--test]` | publish (or test) |
| `igpost watch [--once]` | process the inbox folders |
| `igpost plan --source FILE_OR_URL [--dry]` | publish due schedule rows |
| `igpost on` / `off [--reason ...]` / `status` | switch and overview |
| `igpost doctor` | check config, token, public URL, account, limit |
| `igpost find-account [--save]` | list accounts the token can publish to |
| `igpost token set` / `refresh` | save the token / refresh a 60-day token |
| `igpost check FILE --type story [--out fixed.mp4]` | validate and fix media locally |

Exit codes: 0 ok, 1 error, 2 config, 3 switched off, 4 limit reached, 5 duplicate, 6 media problem.

Media rules applied automatically (needs ffmpeg; without it problems are reported, not fixed):
video H.264 + AAC, 23-60 fps, faststart; Story 3-60 s at 1080x1920; Reels 3 s-15 min at 1080x1920;
carousel video up to 60 s at 1080x1350; images JPEG up to 8 MB, feed aspect 4:5 to 1.91:1.
Too long → cut; wrong size → fitted on a blurred background (`media.fit`: blur, pad or crop);
no audio → silent track added.

API flow: `POST /{ig-user-id}/media` (container) → `GET /{container}?fields=status_code` until `FINISHED`
→ `POST /{ig-user-id}/media_publish`. Limit: `GET /{ig-user-id}/content_publishing_limit`.

Tests (no network): `python3 -m unittest discover -s tests -v`.
