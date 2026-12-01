"""The publishing flow (official Instagram Graph API):

 1. check the on/off switch, duplicates and the 24 h limit (content_publishing_limit)
 2. validate / fix the media, copy it to the public folder under a random name
 3. POST /{ig-user-id}/media           -> container (image_url / video_url, media_type)
 4. GET  /{container}?fields=status_code until FINISHED
 5. POST /{ig-user-id}/media_publish   -> published media id   (skipped in test mode)
 6. delete the temporary public file, write the log, notify the team
"""

import os
import re
import shutil
import tempfile
import time

from . import media, notify, storage, tokens
from .graph import Graph, GraphError, detect_api
from .state import State
from .util import (ConfigError, DuplicateError, IgpostError, MediaError, PausedError, QuotaError, iso,
                   redact, sha256_file)

KINDS = ("feed", "reels", "story", "carousel")
ALIASES = {"post": "feed", "photo": "feed", "image": "feed", "reel": "reels", "video": "reels",
           "stories": "story", "album": "carousel", "auto": "auto", "": "auto", None: "auto"}
# Extra fields passed straight to the container (see Meta's docs for each one).
EXTRA_FIELDS = {"share_to_feed", "cover_url", "thumb_offset", "audio_name", "location_id", "user_tags",
                "collaborators", "alt_text", "trial_params", "product_tags"}
CAPTION_MAX, HASHTAG_MAX, MENTION_MAX = 2200, 30, 20


def resolve_kind(kind, files):
    kind = ALIASES.get(kind, kind)
    if kind not in KINDS and kind != "auto":
        raise ConfigError("unknown type %r (use feed, reels, story or carousel)" % kind)
    if kind == "auto":
        if len(files) > 1:
            kind = "carousel"
        else:
            kind = "feed" if media.kind_of(files[0]) == "image" else "reels"
    if kind == "feed" and media.kind_of(files[0]) == "video":
        kind = "reels"   # videos in the feed are Reels for the API
    if kind == "carousel":
        if not 2 <= len(files) <= 10:
            raise ConfigError("a carousel needs 2 to 10 files (got %d)" % len(files))
    elif len(files) != 1:
        raise ConfigError("%s takes exactly one file (got %d)" % (kind, len(files)))
    for f in files:
        if media.kind_of(f) is None:
            raise MediaError("unsupported file type: " + os.path.basename(f))
    return kind


def check_caption(caption):
    if len(caption) > CAPTION_MAX:
        raise MediaError("caption has %d characters (max %d)" % (len(caption), CAPTION_MAX))
    if len(re.findall(r"#\w", caption)) > HASHTAG_MAX:
        raise MediaError("caption has more than %d hashtags" % HASHTAG_MAX)
    if len(re.findall(r"(?<![\w.])@[\w.]", caption)) > MENTION_MAX:
        raise MediaError("caption has more than %d @mentions" % MENTION_MAX)


def make_graph(cfg):
    if not str(cfg.get("ig_user_id") or "").strip():
        raise ConfigError('"ig_user_id" is empty. Run: python3 -m igpost find-account --save')
    token = tokens.read_token(cfg)
    api = detect_api(token, cfg.get("api", "auto"))
    return Graph(token, api=api, version=cfg.get("api_version", "v23.0"), base=cfg.get("api_base", ""),
                 timeout=cfg.get("http_timeout", 60), backoff=cfg.get("retry_backoff", 1.0))


def quota(cfg, g, st):
    """Returns {"used", "total"} from Meta, plus the local cap. Raises nothing."""
    info = {}
    if cfg.get("daily_cap"):
        info["local_used"] = len(st.posts_since(24))
        info["local_cap"] = int(cfg["daily_cap"])
    try:
        r = g.get("/%s/content_publishing_limit" % cfg["ig_user_id"], {"fields": "quota_usage,config"})
        d = (r.get("data") or [{}])[0]
        info["used"] = int(d.get("quota_usage") or 0)
        info["total"] = int((d.get("config") or {}).get("quota_total") or 100)
    except GraphError as e:
        info["error"] = str(e)
    return info


def wait_ready(g, cid, cfg):
    deadline = time.time() + float(cfg.get("poll_timeout", 900))
    interval = float(cfg.get("poll_interval", 5))
    while True:
        r = g.get("/" + cid, {"fields": "status_code,status"})
        code = r.get("status_code") or ""
        if code in ("FINISHED", "PUBLISHED"):
            return code
        if code in ("ERROR", "EXPIRED"):
            raise GraphError("Instagram rejected the media (%s): %s" % (code, r.get("status") or "no details"))
        if time.time() > deadline:
            raise GraphError("media still processing after %d s (container %s)" % (cfg.get("poll_timeout"), cid))
        time.sleep(interval)


def create_container(g, cfg, kind, staged, caption, extras):
    ig = cfg["ig_user_id"]
    path = "/%s/media" % ig

    def url_field(item):
        return ("video_url" if item["type"] == "video" else "image_url"), item["url"]

    if kind == "carousel":
        children = []
        for item in staged:
            k, u = url_field(item)
            p = {"is_carousel_item": True, k: u}
            if item["type"] == "video":
                p["media_type"] = "VIDEO"
            cid = g.post(path, p)["id"]
            wait_ready(g, cid, cfg)
            children.append(cid)
        params = dict(extras, media_type="CAROUSEL", children=",".join(children), caption=caption)
    else:
        k, u = url_field(staged[0])
        params = dict(extras)
        params[k] = u
        if kind == "story":
            params["media_type"] = "STORIES"
        elif kind == "reels":
            params["media_type"] = "REELS"
            params.setdefault("share_to_feed", True)
            params["caption"] = caption
        else:
            params["caption"] = caption
    params = {k: v for k, v in params.items() if v not in (None, "")}
    cid = g.post(path, params)["id"]
    wait_ready(g, cid, cfg)
    return cid


def publish_container(g, cfg, cid):
    """media_publish is never retried blindly: after a network error we look at the container
    first, so a slow answer can't turn into a double post."""
    ig = cfg["ig_user_id"]
    for attempt in range(4):
        try:
            return g.post("/%s/media_publish" % ig, {"creation_id": cid}, retries=0)["id"]
        except GraphError as e:
            not_ready = e.gcode == 9007 or e.subcode == 2207027
            if not (e.retryable or not_ready) or attempt == 3:
                raise
            time.sleep(float(cfg.get("poll_interval", 5)) * (attempt + 1))
            try:
                status = g.get("/" + cid, {"fields": "status_code"}).get("status_code")
            except GraphError:
                status = None
            if status == "PUBLISHED":
                latest = g.get("/%s/media" % ig, {"fields": "id", "limit": 1}).get("data") or [{}]
                return latest[0].get("id") or "unknown"


def publish(cfg, kind, files, caption="", options=None, test=False, allow_duplicate=False, do_notify=True,
            source=None):
    """Publish one feed post, Reel, Story or carousel. Returns a result dict (never contains the token).
    Raises nothing for expected problems: look at result["ok"] / result["error_code"]."""
    st = State(cfg)
    files = [os.path.abspath(f) for f in files]
    result = {"ok": False, "test": bool(test), "kind": kind, "files": [os.path.basename(f) for f in files],
              "source": source, "notes": []}
    staged, workdir, event = [], tempfile.mkdtemp(prefix="igpost-"), "failed"
    try:
        swept = storage.sweep(cfg)
        if swept:
            result["notes"].append("removed %d forgotten temporary file(s)" % swept)
        if st.paused() and not test:
            raise PausedError("publishing is switched off (%s). Turn on with: python3 -m igpost on"
                              % (st.pause_reason() or "PAUSED file"))
        for f in files:
            if not os.path.isfile(f):
                raise MediaError("file not found: " + f)
        kind = resolve_kind(kind, files)
        result["kind"] = kind
        options = dict(options or {})
        unknown = set(options) - EXTRA_FIELDS
        if unknown:
            raise ConfigError("unknown option(s): %s" % ", ".join(sorted(unknown)))
        caption = (caption or "").strip()
        if cfg.get("caption_footer") and kind != "story":
            caption = (caption + "\n\n" + cfg["caption_footer"]).strip()
        if kind == "story":
            if caption:
                result["notes"].append("Stories have no caption through the API; caption ignored")
            caption = ""
        check_caption(caption)
        result["caption"] = caption

        hashes = [sha256_file(f) for f in files]
        if not test and not allow_duplicate:
            dup = st.find_duplicate(hashes, cfg.get("duplicate_days", 7))
            if dup:
                raise DuplicateError("this file was already published (%s, %s). Use --allow-duplicate to post again"
                                     % (dup.get("permalink") or dup.get("media_id"), dup.get("ts")))

        prepared = []
        for f in files:
            p, notes = media.prepare(f, kind, cfg, workdir)
            prepared.append({"path": p, "type": media.kind_of(f)})
            result["notes"] += notes

        g = make_graph(cfg)
        ref = tokens.refresh_instagram_token(cfg, st)
        if ref.get("refreshed"):
            result["notes"].append("token refreshed")
            g = make_graph(cfg)
        q = quota(cfg, g, st)
        result["quota"] = q
        if not test:
            if q.get("local_cap") and q["local_used"] >= q["local_cap"]:
                raise QuotaError("own daily cap reached (%d in 24 h)" % q["local_cap"])
            if "used" in q and q["used"] >= q["total"]:
                raise QuotaError("Instagram limit reached (%d of %d posts in 24 h)" % (q["used"], q["total"]))

        for item in prepared:
            path, url = storage.stage(cfg, item["path"])
            staged.append(path)
            item["url"] = url
        cid = create_container(g, cfg, kind, prepared, caption, options)
        result["container"] = cid
        if test:
            result.update(ok=True, status="FINISHED")
            event = "test"
            return result
        mid = publish_container(g, cfg, cid)
        result.update(ok=True, media_id=mid)
        try:
            result["permalink"] = g.get("/" + mid, {"fields": "permalink"}).get("permalink")
        except GraphError:
            result["permalink"] = None
        st.record_post({"ts": iso(), "kind": kind, "media_id": mid, "permalink": result.get("permalink"),
                        "sha256": hashes, "files": result["files"]})
        event = "published"
        return result
    except IgpostError as e:
        result.update(ok=False, error=str(e), error_code=e.code, retryable=e.retryable, exit_code=e.exit_code)
        event = "deferred" if e.retryable else "failed"
        return result
    except Exception as e:  # unexpected: still clean up, log and report
        result.update(ok=False, error=redact("%s: %s" % (type(e).__name__, e)), error_code="internal",
                      retryable=False, exit_code=1)
        return result
    finally:
        for p in staged:
            storage.unstage(p)
        shutil.rmtree(workdir, ignore_errors=True)
        if do_notify:
            result["notify"] = notify.send_all(cfg, event, result)
        st.log(event, **{k: v for k, v in result.items() if k != "caption"})
