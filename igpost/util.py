"""Shared helpers: secret redaction, errors, atomic writes, a tiny file lock."""

import datetime
import hashlib
import os
import tempfile
import time

_SECRETS = set()


def register_secret(value):
    """Remember a secret so redact() can scrub it from any text we print or log."""
    if value and len(value) >= 8:
        _SECRETS.add(value)


def redact(text):
    if text is None:
        return None
    s = str(text)
    for sec in _SECRETS:
        if sec in s:
            s = s.replace(sec, "***")
    return s


class IgpostError(Exception):
    """Base error. `retryable` errors leave the item in the queue for the next run."""

    exit_code = 1
    retryable = False
    code = "error"

    def __init__(self, message):
        super().__init__(redact(message))


class ConfigError(IgpostError):
    exit_code = 2
    code = "config"


class PausedError(IgpostError):
    exit_code = 3
    retryable = True
    code = "paused"


class QuotaError(IgpostError):
    exit_code = 4
    retryable = True
    code = "quota"


class DuplicateError(IgpostError):
    exit_code = 5
    code = "duplicate"


class MediaError(IgpostError):
    exit_code = 6
    code = "media"


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc)


def iso(dt=None):
    return (dt or now_utc()).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write(path, data, mode=0o644):
    """Write bytes to `path` atomically. The temp file is created 0600 before chmod."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


class FileLock(object):
    """Cross-platform lock file (O_EXCL). Stale locks older than `stale` seconds are broken."""

    def __init__(self, path, timeout=60, stale=300):
        self.path, self.timeout, self.stale = path, timeout, stale

    def __enter__(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        start = time.time()
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > self.stale:
                        os.remove(self.path)
                        continue
                except OSError:
                    continue
                if time.time() - start > self.timeout:
                    raise IgpostError("could not get lock " + self.path)
                time.sleep(0.1)

    def __exit__(self, *exc):
        try:
            os.remove(self.path)
        except OSError:
            pass
