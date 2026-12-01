"""Local state: on/off switch (a file), JSON-lines log, publication history (limits, duplicates)."""

import json
import os
import time

from .util import FileLock, atomic_write, iso, redact

LOG_MAX_BYTES = 10 * 1024 * 1024


class State(object):
    def __init__(self, cfg):
        self.dir = cfg["state_dir"]
        os.makedirs(self.dir, exist_ok=True)
        self.paused_file = os.path.join(self.dir, "PAUSED")
        self.state_file = os.path.join(self.dir, "state.json")
        self.log_file = os.path.join(self.dir, "log.jsonl")
        self.lock_file = os.path.join(self.dir, ".lock")

    # ---- on / off switch -------------------------------------------------
    def paused(self):
        return os.path.exists(self.paused_file)

    def pause_reason(self):
        try:
            with open(self.paused_file, encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return ""

    def set_paused(self, flag, reason=""):
        if flag:
            atomic_write(self.paused_file, (reason or "paused at " + iso()) + "\n")
        elif os.path.exists(self.paused_file):
            os.remove(self.paused_file)

    # ---- key/value state -------------------------------------------------
    def _load(self):
        try:
            with open(self.state_file, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save(self, data):
        atomic_write(self.state_file, json.dumps(data, indent=1, ensure_ascii=False))

    def get(self, key, default=None):
        return self._load().get(key, default)

    def set(self, key, value):
        with FileLock(self.lock_file):
            d = self._load()
            d[key] = value
            self._save(d)

    def update(self, fn):
        with FileLock(self.lock_file):
            d = self._load()
            fn(d)
            self._save(d)

    # ---- publication history ---------------------------------------------
    def record_post(self, entry):
        entry = dict(entry, t=time.time())

        def add(d):
            keep = time.time() - 40 * 86400
            d["posts"] = [p for p in d.get("posts", []) if p.get("t", 0) > keep] + [entry]
        self.update(add)

    def posts_since(self, hours):
        limit = time.time() - hours * 3600
        return [p for p in self._load().get("posts", []) if p.get("t", 0) > limit]

    def find_duplicate(self, hashes, days):
        if not days:
            return None
        hashes = set(hashes)
        for p in reversed(self.posts_since(days * 24)):
            if hashes & set(p.get("sha256", [])):
                return p
        return None

    # ---- log -----------------------------------------------------------------
    def log(self, event, **fields):
        rec = {"ts": iso(), "event": event}
        rec.update(fields)
        line = redact(json.dumps(rec, ensure_ascii=False, default=str))
        try:
            if os.path.exists(self.log_file) and os.path.getsize(self.log_file) > LOG_MAX_BYTES:
                os.replace(self.log_file, self.log_file + ".1")
        except OSError:
            pass
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        return rec

    def tail(self, n=10):
        try:
            with open(self.log_file, encoding="utf-8") as f:
                lines = f.readlines()[-n:]
        except OSError:
            return []
        out = []
        for l in lines:
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
        return out
