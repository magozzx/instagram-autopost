"""Schedule / spreadsheet trigger. Run it every minute (cron or the systemd timer in deploy/).

Source: a local .csv or .json file, or the CSV link of a spreadsheet (Google Sheets:
File > Share > Publish to the web > CSV). Columns:

  when       2026-12-24 18:00   (local time in config "timezone"; ISO with offset also works)
  type       feed | reels | story | carousel | auto
  media      path (relative to the plan file) or https URL; several for a carousel, separated by |
  caption    text
  options    optional JSON, e.g. {"share_to_feed": false}
  status     optional: rows with "skip", "done" or "pause" are ignored

Rows are published once (remembered in state.json). Rows older than plan.max_late_minutes are
marked "missed" instead of posting late by surprise.
"""

import csv
import datetime
import hashlib
import io
import json
import os
import shutil
import tempfile
import urllib.parse
import urllib.request

from . import publisher
from .graph import USER_AGENT
from .state import State
from .util import ConfigError, IgpostError, MediaError, iso

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None


def _tz(cfg):
    name = cfg.get("timezone") or "UTC"
    if name.upper() == "UTC" or ZoneInfo is None:
        return datetime.timezone.utc
    try:
        return ZoneInfo(name)
    except Exception:
        raise ConfigError("unknown timezone %r" % name)


def parse_when(text, tz):
    text = (text or "").strip().replace("/", "-")
    if not text:
        raise ValueError("empty date")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S",
                "%d-%m-%Y %H:%M", "%d-%m-%Y %H:%M:%S"):
        try:
            return datetime.datetime.strptime(text, fmt).replace(tzinfo=tz)
        except ValueError:
            pass
    dt = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=tz)


def _fetch(url, limit_mb=5):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read(limit_mb * 1048576 + 1)
    if len(data) > limit_mb * 1048576:
        raise IgpostError("plan source too large")
    return data


def load_rows(source):
    if source.startswith(("http://", "https://")):
        raw = _fetch(source).decode("utf-8-sig")
        base = None
        is_json = raw.lstrip().startswith("[")
    else:
        with open(source, encoding="utf-8-sig") as f:
            raw = f.read()
        base = os.path.dirname(os.path.abspath(source))
        is_json = source.lower().endswith(".json")
    if is_json:
        rows = json.loads(raw)
    else:
        rows = list(csv.DictReader(io.StringIO(raw)))
    clean = []
    for r in rows:
        r = {str(k).strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in r.items() if k}
        if any(r.values()):
            clean.append(r)
    return clean, base


def row_id(r):
    key = "|".join(str(r.get(k, "")) for k in ("when", "type", "media", "caption"))
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def download(url, folder, max_mb):
    name = os.path.basename(urllib.parse.urlparse(url).path) or "media"
    dst = os.path.join(folder, name)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    limit = int(max_mb * 1048576)
    got = 0
    with urllib.request.urlopen(req, timeout=120) as r, open(dst, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            got += len(chunk)
            if got > limit:
                raise MediaError("download bigger than %d MB: %s" % (max_mb, url))
            f.write(chunk)
    return dst


def run(cfg, source, now=None, dry=False, retry_failed=False, log=print):
    st = State(cfg)
    tz = _tz(cfg)
    now = now or datetime.datetime.now(datetime.timezone.utc)
    late = float((cfg.get("plan") or {}).get("max_late_minutes", 180))
    rows, base = load_rows(source)
    done = st.get("plan_done", {}) or {}
    out = []
    for r in rows:
        rid = row_id(r)
        if (r.get("status") or "").lower() in ("skip", "done", "pause", "paused"):
            continue
        prev = done.get(rid)
        if prev and (prev != "failed" or not retry_failed):
            continue
        try:
            when = parse_when(r.get("when"), tz)
        except ValueError:
            log("row with bad date ignored: %r" % r.get("when"))
            continue
        if when > now:
            continue
        if (now - when).total_seconds() > late * 60:
            if not dry:
                st.update(lambda d: d.setdefault("plan_done", {}).__setitem__(rid, "missed"))
            st.log("plan_missed", row=rid, when=r.get("when"))
            out.append({"row": rid, "ok": False, "error": "missed (too late)"})
            continue
        if dry:
            out.append({"row": rid, "would_publish": r})
            continue
        if st.paused():
            out.append({"row": rid, "ok": False, "error": "paused"})
            break
        tmp = tempfile.mkdtemp(prefix="igpost-plan-")
        try:
            files = []
            for m in [x.strip() for x in (r.get("media") or "").split("|") if x.strip()]:
                if m.startswith(("http://", "https://")):
                    files.append(download(m, tmp, (cfg.get("media") or {}).get("max_download_mb", 500)))
                else:
                    files.append(m if os.path.isabs(m) or base is None else os.path.join(base, m))
            if not files:
                raise MediaError("row without media")
            opts = r.get("options") or {}
            if isinstance(opts, str):
                opts = json.loads(opts) if opts.strip() else {}
            res = publisher.publish(cfg, r.get("type") or "auto", files, r.get("caption") or "", opts,
                                    source="plan:" + rid)
        except (IgpostError, ValueError) as e:
            res = {"ok": False, "error": str(e), "retryable": False}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        res["row"] = rid
        out.append(res)
        if res.get("ok"):
            mark = "done"
        elif res.get("retryable"):
            mark = None   # paused / quota / temporary: try again next minute
        else:
            mark = "failed"
        if mark:
            st.update(lambda d, m=mark: d.setdefault("plan_done", {}).__setitem__(rid, m))
        log("%s row %s -> %s" % (iso(), rid, res.get("permalink") or res.get("error") or "ok"))
        if res.get("error_code") in ("paused", "quota"):
            break
    return out
