"""Minimal client for the Instagram Graph API (official). The token travels only in the
Authorization header, never in a URL we build, and is scrubbed from every error message."""

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__
from .util import ConfigError, IgpostError, redact, register_secret

FACEBOOK_HOST = "https://graph.facebook.com"
INSTAGRAM_HOST = "https://graph.instagram.com"
# Graph error codes that are worth retrying (temporary / throttling).
TRANSIENT_CODES = {1, 2, 4, 17, 32, 341, 613, 80001, 80002}
USER_AGENT = "igpost/" + __version__


class GraphError(IgpostError):
    code = "graph"

    def __init__(self, message, status=None, gcode=None, subcode=None, transient=False):
        super(GraphError, self).__init__(message)
        self.status, self.gcode, self.subcode = status, gcode, subcode
        self.retryable = bool(transient)


def detect_api(token, configured="auto"):
    if configured in ("facebook", "instagram"):
        return configured
    if token.startswith("EAA"):
        return "facebook"
    if token.startswith("IG"):
        return "instagram"
    raise ConfigError('cannot tell the token type; set "api" to "facebook" or "instagram" in the config')


def _encode(params):
    out = {}
    for k, v in (params or {}).items():
        if v is None:
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        elif isinstance(v, (list, dict)):
            v = json.dumps(v, ensure_ascii=False)
        out[k] = str(v)
    return out


class Graph(object):
    def __init__(self, token, api="facebook", version="v23.0", base="", timeout=60, backoff=1.0):
        if not token:
            raise ConfigError("empty token")
        register_secret(token)
        self.token = token
        self.api = api
        host = base.rstrip("/") if base else (FACEBOOK_HOST if api == "facebook" else INSTAGRAM_HOST)
        self.root = host + "/" + version.strip("/")
        self.timeout = timeout
        self.backoff = backoff

    def _error(self, http_error):
        status = http_error.code
        try:
            body = http_error.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        finally:
            http_error.close()
        try:
            err = json.loads(body).get("error", {})
        except ValueError:
            err = {}
        gcode = err.get("code")
        sub = err.get("error_subcode")
        msg = err.get("error_user_msg") or err.get("message") or body[:300] or "HTTP %s" % status
        if err.get("message") and err.get("error_user_msg") and err["message"] not in msg:
            msg = "%s (%s)" % (msg, err["message"])
        transient = bool(err.get("is_transient")) or gcode in TRANSIENT_CODES or status >= 500
        return GraphError("Graph API %s: %s [code %s/%s]" % (status, msg, gcode, sub),
                          status=status, gcode=gcode, subcode=sub, transient=transient)

    def request(self, method, path, params=None, retries=2):
        params = _encode(params)
        url = self.root + path
        data = None
        headers = {"Authorization": "Bearer " + self.token, "User-Agent": USER_AGENT}
        if method == "GET":
            if params:
                url += "?" + urllib.parse.urlencode(params)
        else:
            data = urllib.parse.urlencode(params).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        attempt = 0
        while True:
            try:
                req = urllib.request.Request(url, data=data, method=method, headers=headers)
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    raw = r.read().decode("utf-8") or "{}"
                return json.loads(raw)
            except urllib.error.HTTPError as e:
                err = self._error(e)
            except (urllib.error.URLError, socket.timeout, ConnectionError, OSError) as e:
                err = GraphError("network error talking to Instagram: %s" % redact(e), transient=True)
            except ValueError:
                err = GraphError("Instagram answered with invalid JSON", transient=True)
            if err.retryable and attempt < retries:
                attempt += 1
                time.sleep(min(90, 5 * 3 ** (attempt - 1)) * self.backoff)
                continue
            raise err

    def get(self, path, params=None, retries=2):
        return self.request("GET", path, params, retries)

    def post(self, path, params=None, retries=2):
        return self.request("POST", path, params, retries)
