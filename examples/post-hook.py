#!/usr/bin/env python3
"""Example webhook receiver: checks the X-Igpost-Signature header and prints each event.
Use it as a starting point to feed a dashboard, a CRM or a team chat.

  IGPOST_SECRET=$(cat /etc/igpost/webhook_secret) python3 post-hook.py 8099
"""

import hashlib
import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

SECRET = os.environ.get("IGPOST_SECRET", "").encode()


class Hook(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if SECRET:
            expected = "sha256=" + hmac.new(SECRET, body, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected, self.headers.get("X-Igpost-Signature", "")):
                self.send_response(401)
                self.end_headers()
                return
        event = json.loads(body)
        print(event["event"], "|", event["text"])
        self.send_response(204)
        self.end_headers()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
    HTTPServer(("127.0.0.1", port), Hook).serve_forever()
