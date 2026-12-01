"""A fake Instagram Graph API for tests. Nothing here talks to Meta.

It behaves like the real flow: containers start IN_PROGRESS for videos and become FINISHED after a
few polls, media_publish only accepts FINISHED containers, content_publishing_limit counts posts,
and the "download" of image_url / video_url only works if the file really is in the public folder.
"""

import json
import os
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn


class _Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True


class MockGraph(object):
    def __init__(self, public_dir, ig_id="17840000000000001", tokens=("EAATESTTOKEN0123456789",),
                 version="v23.0"):
        self.public_dir = public_dir
        self.ig = ig_id
        self.tokens = set(tokens)
        self.version = version
        self.video_polls = 2
        self.quota_used = 0
        self.fail_next_container = False      # next container ends in ERROR
        self.publish_500_once = False          # publish succeeds but answers 500 (lost answer)
        self.refresh_to = "IGAANEWTOKEN0123456789"
        self.containers = {}
        self.media = []
        self.calls = []
        self.hooks = []
        self._n = 0
        self.lock = threading.Lock()
        self.server = _Server(("127.0.0.1", 0), self._handler())
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.public_url = self.url + "/public/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def next_id(self, prefix):
        with self.lock:
            self._n += 1
            return "%s%d" % (prefix, 1000 + self._n)

    def calls_to(self, method, suffix):
        return [c for c in self.calls if c["method"] == method and c["path"].endswith(suffix)]

    # ------------------------------------------------------------------
    def _handler(self):
        mock = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _err(self, code, msg, gcode, sub=None, transient=False):
                self._send(code, {"error": {"message": msg, "type": "OAuthException", "code": gcode,
                                            "error_subcode": sub, "is_transient": transient}})

            def _params(self):
                u = urllib.parse.urlparse(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                if self.command == "POST":
                    n = int(self.headers.get("Content-Length") or 0)
                    raw = self.rfile.read(n).decode()
                    if self.headers.get("Content-Type", "").startswith("application/json"):
                        q["_json"] = json.loads(raw or "{}")
                    else:
                        q.update(dict(urllib.parse.parse_qsl(raw)))
                return u.path, q

            def do_GET(self):
                self.route()

            def do_POST(self):
                self.route()

            def route(self):
                path, p = self._params()
                mock.calls.append({"method": self.command, "path": path, "params": p, "raw_path": self.path,
                                   "auth": self.headers.get("Authorization")})
                if path.startswith("/public/"):
                    f = os.path.join(mock.public_dir, os.path.basename(path))
                    if not os.path.isfile(f):
                        return self._send(404, {})
                    with open(f, "rb") as fh:
                        data = fh.read()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    return self.wfile.write(data)
                if path == "/hook" or path.startswith("/bot"):
                    mock.hooks.append({"path": path, "body": p.get("_json")})
                    return self._send(200, {"ok": True})
                if path == "/refresh_access_token":
                    if p.get("access_token") not in mock.tokens:
                        return self._err(400, "Invalid token", 190)
                    mock.tokens.add(mock.refresh_to)
                    return self._send(200, {"access_token": mock.refresh_to, "expires_in": 5184000})
                auth = (self.headers.get("Authorization") or "").replace("Bearer ", "")
                if auth not in mock.tokens:
                    return self._err(401, "Invalid OAuth access token", 190)
                prefix = "/" + mock.version
                if not path.startswith(prefix):
                    return self._err(400, "Unknown version", 2635)
                parts = path[len(prefix):].strip("/").split("/")
                return self.api(parts, p)

            def api(self, parts, p):
                ig = mock.ig
                if parts == ["me"]:
                    return self._send(200, {"user_id": ig, "username": "testaccount"})
                if parts == ["me", "accounts"]:
                    return self._send(200, {"data": [{"name": "Test Page", "instagram_business_account": {
                        "id": ig, "username": "testaccount"}}, {"name": "Page without IG"}]})
                if parts == [ig] and self.command == "GET":
                    return self._send(200, {"username": "testaccount", "name": "Test"})
                if parts == [ig, "content_publishing_limit"]:
                    return self._send(200, {"data": [{"quota_usage": mock.quota_used,
                                                      "config": {"quota_total": 100, "quota_duration": 86400}}]})
                if parts == [ig, "media"] and self.command == "GET":
                    last = mock.media[-1:] or []
                    return self._send(200, {"data": [{"id": m["id"]} for m in last]})
                if parts == [ig, "media"] and self.command == "POST":
                    return self.create(p)
                if parts == [ig, "media_publish"]:
                    return self.publish(p)
                if len(parts) == 1 and parts[0] in mock.containers:
                    c = mock.containers[parts[0]]
                    if c["status"] == "IN_PROGRESS":
                        c["polls"] -= 1
                        if c["polls"] <= 0:
                            c["status"] = "ERROR" if c["fail"] else "FINISHED"
                    detail = "Error: video format not supported" if c["status"] == "ERROR" else c["status"]
                    return self._send(200, {"id": parts[0], "status_code": c["status"], "status": detail})
                for m in mock.media:
                    if parts == [m["id"]]:
                        return self._send(200, {"id": m["id"], "permalink": m["permalink"]})
                return self._err(400, "Unsupported request", 100)

            def create(self, p):
                url = p.get("image_url") or p.get("video_url")
                if not p.get("children"):
                    if not url or not url.startswith(mock.public_url):
                        return self._err(400, "Media download has failed", 9004, 2207052)
                    f = os.path.join(mock.public_dir, url[len(mock.public_url):])
                    if not os.path.isfile(f):
                        return self._err(400, "Media download has failed", 9004, 2207052)
                else:
                    for cid in p["children"].split(","):
                        if mock.containers.get(cid, {}).get("status") != "FINISHED":
                            return self._err(400, "Child not ready", 9007, 2207027)
                cid = mock.next_id("c")
                is_video = "video_url" in p
                fail, mock.fail_next_container = mock.fail_next_container, False
                mock.containers[cid] = {"params": p, "status": "IN_PROGRESS" if (is_video or fail) else "FINISHED",
                                        "polls": mock.video_polls if is_video else 1, "fail": fail}
                return self._send(200, {"id": cid})

            def publish(self, p):
                c = mock.containers.get(p.get("creation_id"))
                if not c:
                    return self._err(400, "Invalid creation_id", 100)
                if c["status"] != "FINISHED":
                    return self._err(400, "Media not ready", 9007, 2207027)
                mid = mock.next_id("m")
                c["status"] = "PUBLISHED"
                mock.media.append({"id": mid, "permalink": "https://www.instagram.com/p/%s/" % mid,
                                   "container": p["creation_id"]})
                mock.quota_used += 1
                if mock.publish_500_once:
                    mock.publish_500_once = False
                    return self._err(500, "An unexpected error has occurred", 2, transient=True)
                return self._send(200, {"id": mid})

        return H
