"""Access token handling. The token lives only in `token_file` (chmod 600) on the server."""

import getpass
import json
import os
import sys
import time
import urllib.parse
import urllib.request

from .graph import INSTAGRAM_HOST, USER_AGENT, detect_api
from .util import ConfigError, atomic_write, redact, register_secret

REFRESH_AFTER_DAYS = 20   # long-lived Instagram-login tokens last 60 days


def check_permissions(path):
    if os.name != "posix":
        return  # Windows has no Unix modes; keep the file in a folder only you can read
    mode = os.stat(path).st_mode
    if mode & 0o007:
        raise ConfigError("%s can be read by other users. Run: chmod 600 %s" % (path, path))


def read_token(cfg):
    path = cfg["token_file"]
    if not os.path.isfile(path):
        raise ConfigError("token file %s not found. Save it with: python3 -m igpost token set" % path)
    check_permissions(path)
    with open(path, encoding="utf-8") as f:
        raw = f.read().strip()
    # also accept a KEY=value line, for people who already have an env-style file
    for line in raw.splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            if k.strip().upper() in ("IG_TOKEN", "TOKEN", "ACCESS_TOKEN", "IGPOST_TOKEN"):
                raw = v.strip().strip("\"'")
                break
    if not raw or any(c.isspace() for c in raw):
        raise ConfigError("token file %s is empty or malformed" % path)
    register_secret(raw)
    return raw


def write_token(cfg, token):
    token = (token or "").strip()
    if not token or any(c.isspace() for c in token):
        raise ConfigError("that does not look like a token")
    register_secret(token)
    atomic_write(cfg["token_file"], token + "\n", 0o600)


def prompt_and_save(cfg):
    """Read the token without echo (or from stdin when piped) and save it."""
    if sys.stdin.isatty():
        token = getpass.getpass("Paste the access token (nothing will show): ")
    else:
        token = sys.stdin.readline()
    write_token(cfg, token)
    return detect_api(token.strip(), cfg.get("api", "auto"))


def refresh_instagram_token(cfg, state, force=False):
    """Instagram-login tokens (IGAA...) last 60 days and must be refreshed. System-user tokens
    (EAA...) never expire, so nothing happens for them. Never raises: failures are reported."""
    token = read_token(cfg)
    if detect_api(token, cfg.get("api", "auto")) != "instagram":
        return {"refreshed": False, "reason": "token does not expire"}
    last = state.get("token_refreshed_at")
    if not force and last and time.time() - float(last) < REFRESH_AFTER_DAYS * 86400:
        return {"refreshed": False, "reason": "recent"}
    host = (cfg.get("api_base") or INSTAGRAM_HOST).rstrip("/")
    q = urllib.parse.urlencode({"grant_type": "ig_refresh_token", "access_token": token})
    try:
        req = urllib.request.Request(host + "/refresh_access_token?" + q, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=cfg.get("http_timeout", 60)) as r:
            data = json.loads(r.read().decode("utf-8"))
        new = data.get("access_token")
        if not new:
            raise ValueError("no access_token in answer")
        write_token(cfg, new)
        state.set("token_refreshed_at", time.time())
        return {"refreshed": True, "expires_in_days": round(int(data.get("expires_in", 0)) / 86400, 1)}
    except Exception as e:
        if not last:
            state.set("token_refreshed_at", time.time())  # brand-new tokens cannot refresh in the first 24 h
        return {"refreshed": False, "reason": redact("refresh failed: %s" % e)}
