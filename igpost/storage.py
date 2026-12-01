"""Public temporary folder. Instagram downloads the media from a public HTTPS URL, so each file
gets a random, unguessable name, stays only while Instagram fetches it, and is deleted after."""

import os
import secrets
import shutil
import time

from .util import ConfigError

PREFIX = "igp_"


def _check(cfg):
    if not cfg.get("public_url", "").startswith(("https://", "http://")):
        raise ConfigError('set "public_url" (the https address that serves public_dir)')
    os.makedirs(cfg["public_dir"], exist_ok=True)


def stage(cfg, src):
    _check(cfg)
    ext = os.path.splitext(src)[1].lower() or ".bin"
    name = PREFIX + secrets.token_hex(20) + ext
    dst = os.path.join(cfg["public_dir"], name)
    shutil.copyfile(src, dst)
    try:
        os.chmod(dst, 0o644)
    except OSError:
        pass
    return dst, cfg["public_url"].rstrip("/") + "/" + name


def unstage(path):
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def sweep(cfg, hours=None):
    """Remove files we staged and forgot (crash, power loss). Only touches our own prefix."""
    hours = cfg.get("leftover_hours", 6) if hours is None else hours
    folder = cfg.get("public_dir")
    if not folder or not os.path.isdir(folder):
        return 0
    limit = time.time() - hours * 3600
    n = 0
    for name in os.listdir(folder):
        p = os.path.join(folder, name)
        if name.startswith(PREFIX) and os.path.isfile(p) and os.path.getmtime(p) < limit:
            if unstage(p):
                n += 1
    return n


def copy_into(folder, src):
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, os.path.basename(src))
    shutil.copyfile(src, dst)
    return dst
