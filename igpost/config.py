"""Configuration: one JSON file. Secrets never live here, only paths to secret files."""

import copy
import json
import os

from .util import ConfigError

DEFAULTS = {
    "ig_user_id": "",
    "token_file": "/etc/igpost/token",
    "api": "auto",              # auto | facebook (EAA... token) | instagram (IGAA... token)
    "api_version": "v23.0",
    "api_base": "",             # override the Graph host (tests / proxies)
    "public_dir": "/var/www/igpost-tmp",
    "public_url": "",           # https URL that serves public_dir, e.g. https://example.com/igpost-tmp/
    "state_dir": "/var/lib/igpost",
    "inbox_dir": "/srv/igpost/inbox",
    "language": "en",           # notification language: en | pt
    "timezone": "UTC",          # used by the schedule (plan) trigger
    "poll_interval": 5,
    "poll_timeout": 900,
    "http_timeout": 60,
    "retry_backoff": 1.0,
    "daily_cap": 0,             # own limit per 24 h (0 = only Meta's limit of 100)
    "duplicate_days": 7,        # refuse the same file again within N days (0 = off)
    "caption_footer": "",
    "leftover_hours": 6,        # delete forgotten files in public_dir after N hours
    "media": {
        "fix": True,            # re-encode / trim / resize automatically (needs ffmpeg)
        "fit": "blur",          # blur | pad | crop : how to reach 9:16 or 4:5
        "ffmpeg": "ffmpeg",
        "ffprobe": "ffprobe",
        "story_max_seconds": 60,
        "reels_max_seconds": 900,
        "reels_vertical": True,  # force Reels to 1080x1920
        "max_download_mb": 500,
        "require_probe": False,  # refuse videos when ffprobe is missing
    },
    "watch": {"interval": 5, "settle_seconds": 8, "after": "move", "keep_days": 7},
    "plan": {"max_late_minutes": 180},
    "notify": [],
}

PATH_KEYS = ("token_file", "public_dir", "state_dir", "inbox_dir")
SEARCH = ("igpost.json", os.path.join(os.path.expanduser("~"), ".config", "igpost", "config.json"),
          "/etc/igpost/config.json")


def _merge(base, extra):
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def find_path(path=None):
    if path:
        return path
    if os.environ.get("IGPOST_CONFIG"):
        return os.environ["IGPOST_CONFIG"]
    for p in SEARCH:
        if os.path.isfile(p):
            return p
    return None


def load(path=None):
    path = find_path(path)
    if not path or not os.path.isfile(path):
        raise ConfigError("config file not found (use --config, IGPOST_CONFIG or /etc/igpost/config.json)")
    with open(path, encoding="utf-8") as f:
        try:
            data = json.load(f)
        except ValueError as e:
            raise ConfigError("invalid JSON in %s: %s" % (path, e))
    for bad in ("token", "access_token", "ig_token"):
        if bad in data:
            raise ConfigError('remove "%s" from the config: the token goes only in token_file' % bad)
    cfg = _merge(DEFAULTS, data)
    base = os.path.dirname(os.path.abspath(path))
    for k in PATH_KEYS:
        if cfg.get(k) and not os.path.isabs(cfg[k]):
            cfg[k] = os.path.normpath(os.path.join(base, cfg[k]))
    cfg["_path"] = os.path.abspath(path)
    return cfg


def save_value(cfg, key, value):
    """Write one top-level key back to the config file (used by find-account --save)."""
    path = cfg["_path"]
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data[key] = value
    from .util import atomic_write
    atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", 0o644)
    cfg[key] = value
