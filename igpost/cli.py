"""Command line. Every command prints JSON (easy for scripts) except `status`.

  python3 -m igpost post FILE [FILE...] --type reels --caption "..." [--test]
  python3 -m igpost watch [--once]               watched folder trigger
  python3 -m igpost plan --source plan.csv       schedule / spreadsheet trigger
  python3 -m igpost on | off [--reason ...] | status
  python3 -m igpost doctor                       check everything without publishing
  python3 -m igpost find-account [--save]        discover the Instagram account id
  python3 -m igpost token set | refresh
  python3 -m igpost check FILE --type story [--out fixed.mp4]
  python3 -m igpost init                         create folders from the config
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
import urllib.request

from . import __version__, config, media, plan, publisher, storage, tokens, watch
from .graph import USER_AGENT, Graph, GraphError, detect_api
from .state import State
from .util import ConfigError, IgpostError, redact


def out(obj):
    sys.stdout.write(redact(json.dumps(obj, ensure_ascii=False, indent=1, default=str)) + "\n")


def _options(pairs):
    opts = {}
    for p in pairs or []:
        if "=" not in p:
            raise ConfigError("--option needs key=value, got %r" % p)
        k, v = p.split("=", 1)
        try:
            opts[k.strip()] = json.loads(v)
        except ValueError:
            opts[k.strip()] = v
    return opts


def cmd_post(cfg, a):
    caption = a.caption or ""
    if a.caption_file:
        with open(a.caption_file, encoding="utf-8-sig") as f:
            caption = f.read()
    res = publisher.publish(cfg, a.type, a.files, caption, _options(a.option), test=a.test,
                            allow_duplicate=a.allow_duplicate, do_notify=not a.no_notify, source="cli")
    out(res)
    return 0 if res.get("ok") else int(res.get("exit_code") or 1)


def cmd_watch(cfg, a):
    if a.once:
        out(watch.run_once(cfg, log=lambda m: sys.stderr.write(m + "\n")))
        return 0
    watch.loop(cfg, log=lambda m: (sys.stdout.write(m + "\n"), sys.stdout.flush()))
    return 0


def cmd_plan(cfg, a):
    out(plan.run(cfg, a.source, dry=a.dry, retry_failed=a.retry_failed,
                 log=lambda m: sys.stderr.write(m + "\n")))
    return 0


def cmd_switch(cfg, a):
    st = State(cfg)
    st.set_paused(a.cmd == "off", getattr(a, "reason", "") or "")
    st.log("switch", on=a.cmd == "on")
    out({"ok": True, "publishing": "off" if st.paused() else "on"})
    return 0


def cmd_status(cfg, a):
    st = State(cfg)
    print("igpost %s | config %s" % (__version__, cfg["_path"]))
    print("publishing: %s" % ("OFF (" + st.pause_reason() + ")" if st.paused() else "ON"))
    print("posts in the last 24 h (this server): %d" % len(st.posts_since(24)))
    try:
        g = publisher.make_graph(cfg)
        q = publisher.quota(cfg, g, st)
        if "used" in q:
            print("Instagram limit: %d of %d in 24 h" % (q["used"], q["total"]))
        else:
            print("Instagram limit: unknown (%s)" % q.get("error"))
    except IgpostError as e:
        print("Instagram: not configured (%s)" % e)
    print("last events:")
    for e in st.tail(a.n):
        print("  %s %-10s %s %s" % (e.get("ts"), e.get("event"), e.get("kind") or "",
                                   e.get("permalink") or e.get("error") or e.get("container") or ""))
    return 0


def cmd_doctor(cfg, a):
    checks = []

    def add(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": redact(detail)})

    add("config", True, cfg["_path"])
    for tool in ("ffmpeg", "ffprobe"):
        add(tool, media._tool(cfg, tool), media._tool(cfg, tool) or "not found: videos will not be fixed")
    st = None
    try:
        st = State(cfg)
        add("state_dir writable", True, cfg["state_dir"])
        add("switch", not st.paused(), "OFF: " + st.pause_reason() if st.paused() else "ON")
    except OSError as e:
        add("state_dir writable", False, str(e))
    try:
        token = tokens.read_token(cfg)
        add("token file", True, "%s (%s token)" % (cfg["token_file"], detect_api(token, cfg.get("api", "auto"))))
    except IgpostError as e:
        add("token file", False, str(e))
        token = None
    # public URL round trip
    try:
        tmp = tempfile.NamedTemporaryFile("wb", suffix=".txt", delete=False)
        marker = os.urandom(16).hex()
        tmp.write(marker.encode())
        tmp.close()
        path, url = storage.stage(cfg, tmp.name)
        os.remove(tmp.name)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=20) as r:
                body = r.read().decode("utf-8", "replace")
            add("public URL serves files", body.strip() == marker, url.rsplit("/", 1)[0] + "/...")
        except Exception as e:
            add("public URL serves files", False, "%s -> %s" % (cfg.get("public_url"), e))
        finally:
            storage.unstage(path)
        add("public URL is https", cfg.get("public_url", "").startswith("https://") or cfg.get("api_base"),
            cfg.get("public_url"))
    except IgpostError as e:
        add("public URL serves files", False, str(e))
    if token:
        try:
            g = publisher.make_graph(cfg)
            r = g.get("/" + str(cfg["ig_user_id"]), {"fields": "username,name"})
            add("Instagram account", True, "@%s (%s)" % (r.get("username"), cfg["ig_user_id"]))
            q = publisher.quota(cfg, g, st)
            add("publishing limit", "used" in q and q["used"] < q["total"],
                "%s of %s in 24 h" % (q.get("used"), q.get("total")) if "used" in q else q.get("error"))
        except IgpostError as e:
            add("Instagram account", False, str(e))
    ok = all(c["ok"] for c in checks if c["check"] not in ("ffmpeg", "ffprobe", "switch"))
    out({"ok": ok, "checks": checks})
    return 0 if ok else 1


def cmd_find_account(cfg, a):
    token = tokens.read_token(cfg)
    api = detect_api(token, cfg.get("api", "auto"))
    g = Graph(token, api=api, version=cfg.get("api_version", "v23.0"), base=cfg.get("api_base", ""),
              timeout=cfg.get("http_timeout", 60))
    found = []
    if api == "instagram":
        r = g.get("/me", {"fields": "user_id,username"})
        found.append({"ig_user_id": str(r.get("user_id") or r.get("id")), "username": r.get("username")})
    else:
        r = g.get("/me/accounts", {"fields": "name,instagram_business_account{id,username}", "limit": 100})
        for p in r.get("data", []):
            iba = p.get("instagram_business_account")
            if iba:
                found.append({"ig_user_id": iba["id"], "username": iba.get("username"), "page": p.get("name")})
    res = {"ok": bool(found), "accounts": found}
    if not found:
        res["hint"] = ("no Instagram professional account reachable: check that the account is linked to a "
                       "Facebook Page and that the token has the Page and the Instagram account assigned")
    if a.save and len(found) == 1:
        config.save_value(cfg, "ig_user_id", found[0]["ig_user_id"])
        res["saved"] = found[0]["ig_user_id"]
    elif a.save and found:
        res["saved"] = None
        res["hint"] = "more than one account: put the right ig_user_id in the config by hand"
    out(res)
    return 0 if found else 1


def cmd_token(cfg, a):
    if a.action == "set":
        api = tokens.prompt_and_save(cfg)
        out({"ok": True, "saved_to": cfg["token_file"], "token_type": api})
        return 0
    res = tokens.refresh_instagram_token(cfg, State(cfg), force=True)
    out(dict(res, ok=res.get("refreshed") or res.get("reason") == "token does not expire"))
    return 0


def cmd_check(cfg, a):
    work = tempfile.mkdtemp(prefix="igpost-check-")
    try:
        kind = publisher.resolve_kind(a.type, [a.file])
        path, notes = media.prepare(a.file, kind, cfg, work)
        res = {"ok": True, "type": kind, "changed": path != a.file, "notes": notes}
        if path != a.file and a.out:
            shutil.copyfile(path, a.out)
            res["saved"] = a.out
        out(res)
        return 0
    except IgpostError as e:
        out({"ok": False, "error": str(e)})
        return e.exit_code
    finally:
        shutil.rmtree(work, ignore_errors=True)


def cmd_init(cfg, a):
    State(cfg)
    os.makedirs(cfg["public_dir"], exist_ok=True)
    watch.ensure_dirs(cfg)
    out({"ok": True, "state_dir": cfg["state_dir"], "public_dir": cfg["public_dir"], "inbox_dir": cfg["inbox_dir"]})
    return 0


def cmd_sweep(cfg, a):
    out({"ok": True, "removed": storage.sweep(cfg, a.hours)})
    return 0


def build_parser():
    ap = argparse.ArgumentParser(prog="igpost", description="Publish to Instagram through the official API.")
    ap.add_argument("--config", help="config JSON (default: IGPOST_CONFIG, ./igpost.json, /etc/igpost/config.json)")
    ap.add_argument("--version", action="version", version="igpost " + __version__)
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("post", aliases=["publish"], help="publish one post / Reel / Story / carousel")
    p.add_argument("files", nargs="+")
    p.add_argument("--type", "-t", default="auto", help="feed | reels | story | carousel | auto")
    p.add_argument("--caption", "-c", default="")
    p.add_argument("--caption-file")
    p.add_argument("--option", "-o", action="append", help="extra field, e.g. share_to_feed=false")
    p.add_argument("--test", "--teste", action="store_true", help="create the container but do NOT publish")
    p.add_argument("--allow-duplicate", action="store_true")
    p.add_argument("--no-notify", action="store_true")
    p.set_defaults(fn=cmd_post)

    p = sub.add_parser("watch", help="publish files dropped in the inbox folders")
    p.add_argument("--once", action="store_true")
    p.set_defaults(fn=cmd_watch)

    p = sub.add_parser("plan", help="publish due rows of a schedule (CSV/JSON file or URL)")
    p.add_argument("--source", required=True)
    p.add_argument("--dry", action="store_true")
    p.add_argument("--retry-failed", action="store_true")
    p.set_defaults(fn=cmd_plan)

    p = sub.add_parser("on", help="turn publishing on")
    p.set_defaults(fn=cmd_switch)
    p = sub.add_parser("off", help="turn publishing off (nothing is published, queues wait)")
    p.add_argument("--reason", default="")
    p.set_defaults(fn=cmd_switch)

    p = sub.add_parser("status")
    p.add_argument("-n", type=int, default=10)
    p.set_defaults(fn=cmd_status)

    sub.add_parser("doctor", help="check setup without publishing").set_defaults(fn=cmd_doctor)

    p = sub.add_parser("find-account", help="list Instagram accounts the token can publish to")
    p.add_argument("--save", action="store_true")
    p.set_defaults(fn=cmd_find_account)

    p = sub.add_parser("token")
    p.add_argument("action", choices=["set", "refresh"])
    p.set_defaults(fn=cmd_token)

    p = sub.add_parser("check", help="validate (and fix) a media file without uploading")
    p.add_argument("file")
    p.add_argument("--type", "-t", default="auto")
    p.add_argument("--out")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("sweep", help="delete forgotten temporary files")
    p.add_argument("--hours", type=float, default=None)
    p.set_defaults(fn=cmd_sweep)

    sub.add_parser("init", help="create the folders named in the config").set_defaults(fn=cmd_init)
    return ap


def main(argv=None):
    ap = build_parser()
    a = ap.parse_args(argv)
    if not getattr(a, "fn", None):
        ap.print_help()
        return 1
    try:
        cfg = config.load(a.config)
        return a.fn(cfg, a)
    except IgpostError as e:
        out({"ok": False, "error": str(e), "error_code": e.code})
        return e.exit_code
    except GraphError as e:
        out({"ok": False, "error": str(e)})
        return 1
    except KeyboardInterrupt:
        return 130
