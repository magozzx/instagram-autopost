"""Watched folder trigger (runs on the server).

inbox/
  feed/       photo.jpg  (+ photo.txt = caption, + photo.json = {"caption", "options", "test"})
  reels/      clip.mp4
  story/      clip.mp4 or card.jpg
  auto/       images become feed posts, videos become Reels
  carousel/
    my-album/ 01.jpg 02.jpg 03.mp4 caption.txt READY   <- published when READY exists
  _done/      processed files (kept watch.keep_days days, then deleted)
  _failed/    files that failed, with a .error.json beside them
Files and folders starting with "." or "_" are ignored, so uploads can land in .incoming/ and be
moved in atomically. A file is picked up only after it stopped changing for settle_seconds.
"""

import json
import os
import shutil
import time

from . import media, publisher
from .state import State
from .util import iso

TYPES = ("feed", "reels", "story", "auto")
SIDE_EXT = (".txt", ".json")


def ensure_dirs(cfg):
    """Create the inbox. On Unix the folders are group-writable (setgid), so a person's SSH user in
    the igpost group can drop files and the service can move them."""
    base = cfg["inbox_dir"]
    for d in TYPES + ("carousel", "_done", "_failed", ".incoming"):
        p = os.path.join(base, d)
        if not os.path.isdir(p):
            os.makedirs(p, exist_ok=True)
            if os.name == "posix":
                try:
                    os.chmod(p, 0o2775)
                except OSError:
                    pass


def _sidecars(path):
    stem = os.path.splitext(path)[0]
    return [p for p in (stem + ".txt", stem + ".json") if os.path.isfile(p)]


def read_meta(path_or_dir, caption_file=None):
    """Caption and options from sidecar files."""
    meta = {"caption": "", "options": {}, "test": False, "allow_duplicate": False}
    if os.path.isdir(path_or_dir):
        txt, js = os.path.join(path_or_dir, "caption.txt"), os.path.join(path_or_dir, "post.json")
    else:
        stem = os.path.splitext(path_or_dir)[0]
        txt, js = stem + ".txt", stem + ".json"
    if os.path.isfile(txt):
        with open(txt, encoding="utf-8-sig") as f:
            meta["caption"] = f.read().strip()
    if os.path.isfile(js):
        with open(js, encoding="utf-8-sig") as f:
            data = json.load(f)
        for k in ("caption", "options", "test", "allow_duplicate", "type"):
            if k in data:
                meta[k] = data[k]
    return meta


def _stable(path, settle):
    """No change for `settle` seconds (size and mtime of the file or of everything in the folder)."""
    newest = 0.0
    if os.path.isdir(path):
        for root, _, names in os.walk(path):
            for n in names:
                newest = max(newest, os.path.getmtime(os.path.join(root, n)))
    else:
        newest = os.path.getmtime(path)
    return time.time() - newest >= settle


def _archive(cfg, items, ok, result):
    after = (cfg.get("watch") or {}).get("after", "move")
    base = cfg["inbox_dir"]
    if ok and after == "delete":
        for p in items:
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.exists(p):
                os.remove(p)
        return None
    dest = os.path.join(base, "_done" if ok else "_failed", time.strftime("%Y-%m-%d"))
    os.makedirs(dest, exist_ok=True)
    stamp = time.strftime("%H%M%S-")
    moved = None
    for p in items:
        if os.path.exists(p):
            target = os.path.join(dest, stamp + os.path.basename(p))
            shutil.move(p, target)
            moved = moved or target
    if not ok and moved:
        with open(moved + ".error.json", "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
    return moved


def _cleanup_done(cfg):
    days = (cfg.get("watch") or {}).get("keep_days", 7)
    if not days:
        return
    root = os.path.join(cfg["inbox_dir"], "_done")
    limit = time.time() - days * 86400
    for d in os.listdir(root) if os.path.isdir(root) else []:
        p = os.path.join(root, d)
        if os.path.isdir(p) and os.path.getmtime(p) < limit:
            shutil.rmtree(p, ignore_errors=True)


def pending(cfg):
    """List (kind, main_path, files, all_items) ready to publish."""
    base = cfg["inbox_dir"]
    settle = float((cfg.get("watch") or {}).get("settle_seconds", 8))
    out = []
    for kind in TYPES:
        folder = os.path.join(base, kind)
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            p = os.path.join(folder, name)
            if name.startswith((".", "_")) or not os.path.isfile(p) or name.lower().endswith(SIDE_EXT):
                continue
            if media.kind_of(p) is None or not _stable(p, settle):
                continue
            out.append((kind, p, [p], [p] + _sidecars(p)))
    cdir = os.path.join(base, "carousel")
    if os.path.isdir(cdir):
        for name in sorted(os.listdir(cdir)):
            p = os.path.join(cdir, name)
            if name.startswith((".", "_")) or not os.path.isdir(p):
                continue
            if not os.path.exists(os.path.join(p, "READY")) or not _stable(p, settle):
                continue
            files = [os.path.join(p, n) for n in sorted(os.listdir(p)) if media.kind_of(n)]
            out.append(("carousel", p, files, [p]))
    return out


def run_once(cfg, log=print):
    st = State(cfg)
    ensure_dirs(cfg)
    _cleanup_done(cfg)
    results = []
    if st.paused():
        return results
    for kind, main, files, items in pending(cfg):
        try:
            meta = read_meta(main)
        except ValueError as e:
            meta = None
            res = {"ok": False, "error": "invalid sidecar JSON: %s" % e, "files": [os.path.basename(main)]}
        if meta is not None:
            res = publisher.publish(cfg, meta.get("type") or kind, files, meta["caption"], meta["options"],
                                    test=bool(meta["test"]), allow_duplicate=bool(meta["allow_duplicate"]),
                                    source="watch:" + os.path.relpath(main, cfg["inbox_dir"]))
            if res.get("retryable"):
                log("%s waiting: %s" % (os.path.basename(main), res.get("error")))
                results.append(res)
                if res.get("error_code") in ("paused", "quota"):
                    break   # nothing else will pass either; try again next round
                continue
        moved = _archive(cfg, items, res.get("ok"), res)
        res["archived_to"] = moved
        log("%s %s -> %s" % (iso(), os.path.basename(main),
                             res.get("permalink") or res.get("container") or res.get("error")))
        results.append(res)
    return results


def loop(cfg, log=print):
    interval = float((cfg.get("watch") or {}).get("interval", 5))
    log("watching %s (Ctrl+C to stop)" % cfg["inbox_dir"])
    while True:
        try:
            run_once(cfg, log)
        except Exception as e:  # keep the service alive; the error is in the journal
            log("watch error: %s" % e)
        time.sleep(interval)
