"""Optional team notifications. Each channel is one entry in the config "notify" list.

  {"type": "webhook",  "url": "https://...", "secret_file": "/etc/igpost/webhook_secret"}
  {"type": "discord",  "url_file": "/etc/igpost/discord_url"}
  {"type": "slack",    "url_file": "/etc/igpost/slack_url"}
  {"type": "telegram", "bot_token_file": "/etc/igpost/telegram_token", "chat_id": "-100123..."}
  {"type": "whatsapp_cloud", "phone_number_id": "123", "token_file": "/etc/igpost/wa_token",
   "to": ["5511999999999"], "template": {"name": "post_alert", "language": "en"}}
  {"type": "command",  "argv": ["/usr/local/bin/my-sender", "--group", "Team"]}

Every channel accepts "on": ["published", "failed", "test", "deferred"] (default: published, failed).
A failing channel never fails the publication; its error goes to the result and the log.
"""

import hashlib
import hmac
import json
import os
import subprocess
import urllib.request

from .graph import USER_AGENT
from .util import redact, register_secret

DEFAULT_ON = ("published", "failed")

KIND_PT = {"feed": "post no feed", "reels": "Reels", "story": "Story", "carousel": "carrossel"}
KIND_EN = {"feed": "feed post", "reels": "Reels", "story": "Story", "carousel": "carousel"}


def build_text(event, result, lang="en"):
    pt = lang.lower().startswith("pt")
    kinds = KIND_PT if pt else KIND_EN
    kind = kinds.get(result.get("kind") or "", result.get("kind") or "post")
    files = ", ".join(result.get("files") or [])
    cap = (result.get("caption") or "").strip().replace("\n", " ")
    cap = (cap[:120] + "...") if len(cap) > 120 else cap
    if event == "published":
        link = result.get("permalink") or ("media " + str(result.get("media_id")))
        head = ("Publicado no Instagram (%s): %s" if pt else "Published on Instagram (%s): %s") % (kind, link)
        return head + ("\n" + cap if cap else "")
    if event == "test":
        return ("Teste ok (%s, %s): o Instagram aceitou a mídia. Nada foi publicado." if pt
                else "Test ok (%s, %s): Instagram accepted the media. Nothing was published.") % (kind, files)
    if event == "deferred":
        return ("Adiado (%s, %s): %s" if pt else "Deferred (%s, %s): %s") % (kind, files, result.get("error"))
    return ("Falha ao publicar (%s, %s): %s" if pt else "Failed to publish (%s, %s): %s") % (
        kind, files, result.get("error"))


def _read_secret(path):
    with open(path, encoding="utf-8") as f:
        value = f.read().strip()
    register_secret(value)
    return value


def _post_json(url, payload, headers=None, timeout=20):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    h = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
    h.update(headers or {})
    req = urllib.request.Request(url, data=body, headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status


def _url(ch):
    if ch.get("url_file"):
        return _read_secret(ch["url_file"])
    return ch["url"]


def send_webhook(ch, event, text, result):
    payload = {"event": event, "text": text, "result": result}
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = dict(ch.get("headers") or {})
    if ch.get("secret_file"):
        sig = hmac.new(_read_secret(ch["secret_file"]).encode(), body, hashlib.sha256).hexdigest()
        headers["X-Igpost-Signature"] = "sha256=" + sig
    return _post_json(_url(ch), payload, headers)


def send_discord(ch, event, text, result):
    return _post_json(_url(ch), {"content": text[:1900]})


def send_slack(ch, event, text, result):
    return _post_json(_url(ch), {"text": text})


def send_telegram(ch, event, text, result):
    token = _read_secret(ch["bot_token_file"])
    base = ch.get("api_base", "https://api.telegram.org").rstrip("/")
    return _post_json("%s/bot%s/sendMessage" % (base, token), {"chat_id": ch["chat_id"], "text": text})


def send_whatsapp_cloud(ch, event, text, result):
    """Official WhatsApp Cloud API. Free text only reaches people who wrote to the number in the
    last 24 h; outside that window use an approved template with one body variable."""
    token = _read_secret(ch["token_file"])
    base = ch.get("api_base", "https://graph.facebook.com").rstrip("/")
    url = "%s/%s/%s/messages" % (base, ch.get("api_version", "v23.0"), ch["phone_number_id"])
    targets = ch["to"] if isinstance(ch["to"], list) else [ch["to"]]
    status = None
    for to in targets:
        if ch.get("template"):
            t = ch["template"]
            msg = {"messaging_product": "whatsapp", "to": to, "type": "template", "template": {
                "name": t["name"], "language": {"code": t.get("language", "en")},
                "components": [{"type": "body", "parameters": [{"type": "text", "text": text[:1000]}]}]}}
        else:
            msg = {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}}
        status = _post_json(url, msg, {"Authorization": "Bearer " + token})
    return status


def send_command(ch, event, text, result):
    """Runs a program of yours (no shell). The message arrives on stdin and in IGPOST_TEXT.
    Use it to plug any WhatsApp/SMS/e-mail bridge you already have."""
    env = dict(os.environ, IGPOST_EVENT=event, IGPOST_TEXT=text,
               IGPOST_PERMALINK=str(result.get("permalink") or ""), IGPOST_KIND=str(result.get("kind") or ""))
    r = subprocess.run(ch["argv"], input=text.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       env=env, timeout=int(ch.get("timeout", 120)))
    if r.returncode != 0:
        raise RuntimeError("exit %d: %s" % (r.returncode, r.stderr.decode("utf-8", "replace")[-200:]))
    return 0


HANDLERS = {
    "webhook": send_webhook, "discord": send_discord, "slack": send_slack, "telegram": send_telegram,
    "whatsapp_cloud": send_whatsapp_cloud, "command": send_command,
}


def send_all(cfg, event, result):
    out = {}
    text = build_text(event, result, cfg.get("language", "en"))
    for i, ch in enumerate(cfg.get("notify") or []):
        if ch.get("enabled") is False or event not in (ch.get("on") or DEFAULT_ON):
            continue
        name = ch.get("name") or "%s#%d" % (ch.get("type"), i)
        fn = HANDLERS.get(ch.get("type"))
        if not fn:
            out[name] = "unknown channel type"
            continue
        try:
            fn(ch, event, text, result)
            out[name] = "sent"
        except Exception as e:
            out[name] = redact("failed: %s" % e)[:300]
    return out
