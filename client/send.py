#!/usr/bin/env python3
"""Send files from your computer to the server's inbox (standard library + OpenSSH).
Works on Windows, macOS and Linux. The server publishes them (python3 -m igpost watch).

One file:
  python send.py clip.mp4 --type reels --caption "Tonight's best moment"
  python send.py card.jpg --type story
  python send.py a.jpg b.jpg c.jpg --type carousel --caption "Event photos"
  python send.py clip.mp4 --type reels --test        (server checks it with Instagram, publishes nothing)

Watch a folder (OBS replay buffer / recordings, vMix replays, your editor's export folder):
  python send.py --watch "D:/Replays" --type reels --caption "Replay of the day"

Settings (host, inbox...) can live in send.config.json next to this file:
  {"host": "myserver", "inbox": "/srv/igpost/inbox", "type": "reels"}
"host" is anything `ssh` accepts: an alias from ~/.ssh/config or user@server.
"""

import argparse
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

MEDIA_EXT = {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".m4v", ".mkv", ".webm"}
HERE = os.path.dirname(os.path.abspath(__file__))
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def load_settings(path):
    path = path or os.path.join(HERE, "send.config.json")
    if os.path.isfile(path):
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    return {}


def run(cmd):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError("%s failed: %s" % (cmd[0], r.stderr.decode("utf-8", "replace")[-300:]))
    return r.stdout.decode("utf-8", "replace")


def safe_name(path):
    stem, ext = os.path.splitext(os.path.basename(path))
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-.") or "media"
    return "%s-%s%s" % (stem[:60], secrets.token_hex(3), ext.lower())


def send(files, kind, caption, s, test=False, options=None):
    host, inbox = s["host"], s.get("inbox", "/srv/igpost/inbox").rstrip("/")
    tmp = tempfile.mkdtemp(prefix="igpost-send-")
    try:
        batch = "%s/.incoming/%s" % (inbox, secrets.token_hex(8))
        names = [safe_name(f) for f in files]
        stage = os.path.join(tmp, "batch")
        os.makedirs(stage)
        for f, n in zip(files, names):
            shutil.copyfile(f, os.path.join(stage, n))
        meta = {"caption": caption or "", "test": bool(test), "options": options or {}}
        if kind == "carousel":
            with open(os.path.join(stage, "post.json"), "w", encoding="utf-8") as fp:
                json.dump(meta, fp, ensure_ascii=False)
            open(os.path.join(stage, "READY"), "w").close()
        else:
            with open(os.path.join(stage, os.path.splitext(names[0])[0] + ".json"), "w", encoding="utf-8") as fp:
                json.dump(meta, fp, ensure_ascii=False)
        port = ["-P", str(s["port"])] if s.get("port") else []
        sshp = ["-p", str(s["port"])] if s.get("port") else []
        base = ["-o", "ConnectTimeout=20", "-o", "BatchMode=yes"]
        run(["ssh"] + base + sshp + [host, "mkdir -p %s" % shlex.quote(batch)])
        run(["scp", "-q"] + base + port + [os.path.join(stage, n) for n in os.listdir(stage)]
            + ["%s:%s/" % (host, batch)])
        if kind == "carousel":
            dest = "%s/carousel/%s" % (inbox, os.path.splitext(names[0])[0])
            remote = "mkdir -p %s && mv %s %s" % (shlex.quote(inbox + "/carousel"), shlex.quote(batch),
                                                   shlex.quote(dest))
        else:
            dest_dir = "%s/%s" % (inbox, kind)
            # move the sidecar first, the media last: the watcher only reacts to the media file
            remote = "mkdir -p {d} && mv {b}/*.json {d}/ && mv {b}/{m} {d}/ && rmdir {b}".format(
                d=shlex.quote(dest_dir), b=shlex.quote(batch), m=shlex.quote(names[0]))
            dest = dest_dir + "/" + names[0]
        run(["ssh"] + base + sshp + [host, remote])
        return dest
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def watch(folder, kind, caption, s, after="move", settle=6, interval=3, test=False):
    sent_dir = os.path.join(folder, "sent")
    seen = {}
    print("watching %s -> %s (%s). Ctrl+C to stop." % (folder, s["host"], kind))
    while True:
        for name in sorted(os.listdir(folder)):
            p = os.path.join(folder, name)
            if not os.path.isfile(p) or os.path.splitext(name)[1].lower() not in MEDIA_EXT:
                continue
            st = os.stat(p)
            sig = (st.st_size, st.st_mtime)
            if seen.get(p) != sig:          # still being written: wait for it to settle
                seen[p] = sig
                continue
            if time.time() - st.st_mtime < settle:
                continue
            try:
                cap = caption.replace("{name}", os.path.splitext(name)[0])
                side = os.path.splitext(p)[0] + ".txt"
                if os.path.isfile(side):
                    with open(side, encoding="utf-8-sig") as f:
                        cap = f.read().strip()
                dest = send([p], kind, cap, s, test=test)
                print(time.strftime("%H:%M:%S"), "sent", name, "->", dest)
                if after == "delete":
                    os.remove(p)
                elif after == "move":
                    os.makedirs(sent_dir, exist_ok=True)
                    shutil.move(p, os.path.join(sent_dir, name))
                    if os.path.isfile(side):
                        shutil.move(side, os.path.join(sent_dir, os.path.basename(side)))
                seen.pop(p, None)
            except Exception as e:
                print(time.strftime("%H:%M:%S"), "FAILED", name, e, file=sys.stderr)
                seen.pop(p, None)
        time.sleep(interval)


def main():
    ap = argparse.ArgumentParser(description="Send media to the igpost server inbox.")
    ap.add_argument("files", nargs="*")
    ap.add_argument("--type", "-t", help="feed | reels | story | carousel | auto")
    ap.add_argument("--caption", "-c", default="")
    ap.add_argument("--caption-file")
    ap.add_argument("--test", "--teste", action="store_true")
    ap.add_argument("--host")
    ap.add_argument("--inbox")
    ap.add_argument("--port", type=int)
    ap.add_argument("--settings")
    ap.add_argument("--watch", metavar="FOLDER")
    ap.add_argument("--after", choices=["move", "delete", "keep"], default="move")
    a = ap.parse_args()
    s = load_settings(a.settings)
    for k in ("host", "inbox", "port"):
        if getattr(a, k):
            s[k] = getattr(a, k)
    if not s.get("host"):
        ap.error("set --host (or 'host' in send.config.json)")
    kind = a.type or s.get("type") or "auto"
    caption = a.caption
    if a.caption_file:
        with open(a.caption_file, encoding="utf-8-sig") as f:
            caption = f.read().strip()
    if a.watch:
        try:
            watch(a.watch, kind, caption, s, after=a.after, test=a.test)
        except KeyboardInterrupt:
            return 0
    if not a.files:
        ap.error("give files to send or --watch FOLDER")
    if kind not in ("carousel",) and len(a.files) > 1:
        for f in a.files:
            print(send([f], kind, caption, s, test=a.test))
    else:
        print(send(a.files, kind, caption, s, test=a.test))
    return 0


if __name__ == "__main__":
    sys.exit(main())
