"""End-to-end tests against a fake Graph API (tests/mock_graph.py). Nothing is sent to Instagram.

  python -m unittest discover -s tests -v
"""

import contextlib
import datetime
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from igpost import cli, config, media, plan, publisher, watch  # noqa: E402
from igpost.state import State  # noqa: E402
from mock_graph import MockGraph  # noqa: E402

TOKEN = "EAATESTTOKEN0123456789"
IG = "17840000000000001"
HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def fake_jpeg(path, w=1080, h=1350, pad=2000):
    """Smallest file our pure-Python reader accepts as a JPEG of w x h."""
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, h, w, 3) + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    with open(path, "wb") as f:
        f.write(b"\xff\xd8" + sof + os.urandom(pad).replace(b"\xff", b"\x00") + b"\xff\xd9")
    return path


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def fake_mp4(path, size=4000):
    with open(path, "wb") as f:
        f.write(struct.pack(">I4s", 24, b"ftyp") + b"isom\x00\x00\x02\x00isomiso2")
        f.write(struct.pack(">I4s", 8 + size, b"moov") + os.urandom(size))
    return path


class Base(unittest.TestCase):
    token = TOKEN

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="igpost-test-")
        self.public = os.path.join(self.dir, "public")
        os.makedirs(self.public)
        self.mock = MockGraph(self.public, IG, tokens=(self.token,))
        self.token_file = os.path.join(self.dir, "secret", "token")
        os.makedirs(os.path.dirname(self.token_file))
        with open(self.token_file, "w") as f:
            f.write(self.token + "\n")
        os.chmod(self.token_file, 0o600)
        self.cfg_path = os.path.join(self.dir, "igpost.json")
        self.write_cfg({})
        self.cfg = config.load(self.cfg_path)

    def write_cfg(self, extra):
        data = {
            "ig_user_id": IG, "token_file": "secret/token", "api_base": self.mock.url,
            "public_dir": "public", "public_url": self.mock.public_url, "state_dir": "state",
            "inbox_dir": "inbox", "poll_interval": 0.02, "poll_timeout": 10, "retry_backoff": 0.001,
            "media": {"ffprobe": "no-such-ffprobe", "ffmpeg": "no-such-ffmpeg"},
        }
        data.update(extra)
        with open(self.cfg_path, "w") as f:
            json.dump(data, f)
        self.cfg = config.load(self.cfg_path)

    def tearDown(self):
        self.mock.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def f(self, name):
        return os.path.join(self.dir, name)

    def public_empty(self):
        return [n for n in os.listdir(self.public)] == []

    def log_text(self):
        p = os.path.join(self.cfg["state_dir"], "log.jsonl")
        return read(p) if os.path.exists(p) else ""


class PublishTests(Base):
    def test_feed_image(self):
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))], "Hello #world")
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["permalink"].startswith("https://www.instagram.com/p/"))
        create = self.mock.calls_to("POST", "/media")[0]["params"]
        self.assertEqual(create["caption"], "Hello #world")
        self.assertIn("image_url", create)
        self.assertNotIn("media_type", create)
        self.assertEqual(len(self.mock.calls_to("POST", "/media_publish")), 1)
        self.assertTrue(self.public_empty(), "temporary public file must be deleted")
        self.assertIn('"event": "published"', self.log_text())

    def test_reels_waits_for_finished(self):
        self.mock.video_polls = 4
        r = publisher.publish(self.cfg, "reels", [fake_mp4(self.f("v.mp4"))], "clip")
        self.assertTrue(r["ok"], r)
        p = self.mock.calls_to("POST", "/media")[0]["params"]
        self.assertEqual(p["media_type"], "REELS")
        self.assertEqual(p["share_to_feed"], "true")
        polls = [c for c in self.mock.calls if c["method"] == "GET" and c["params"].get("fields") == "status_code,status"]
        self.assertGreaterEqual(len(polls), 4)

    def test_video_in_feed_becomes_reels(self):
        r = publisher.publish(self.cfg, "feed", [fake_mp4(self.f("v.mp4"))])
        self.assertEqual(r["kind"], "reels")

    def test_story_test_mode_publishes_nothing(self):
        r = publisher.publish(self.cfg, "story", [fake_mp4(self.f("s.mp4"))], "ignored", test=True)
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["test"])
        self.assertEqual(self.mock.calls_to("POST", "/media")[0]["params"]["media_type"], "STORIES")
        self.assertEqual(self.mock.calls_to("POST", "/media_publish"), [])
        self.assertEqual(self.mock.media, [])
        self.assertTrue(self.public_empty())
        self.assertIn("caption ignored", " ".join(r["notes"]))

    def test_story_image(self):
        r = publisher.publish(self.cfg, "story", [fake_jpeg(self.f("s.jpg"), 1080, 1920)])
        self.assertTrue(r["ok"], r)
        p = self.mock.calls_to("POST", "/media")[0]["params"]
        self.assertEqual(p["media_type"], "STORIES")
        self.assertIn("image_url", p)

    def test_carousel(self):
        files = [fake_jpeg(self.f("%d.jpg" % i)) for i in range(3)] + [fake_mp4(self.f("3.mp4"))]
        r = publisher.publish(self.cfg, "carousel", files, "album")
        self.assertTrue(r["ok"], r)
        creates = [c["params"] for c in self.mock.calls_to("POST", "/media")]
        self.assertEqual(len(creates), 5)
        self.assertTrue(all(c.get("is_carousel_item") == "true" for c in creates[:4]))
        self.assertEqual(creates[3]["media_type"], "VIDEO")
        self.assertEqual(creates[4]["media_type"], "CAROUSEL")
        self.assertEqual(len(creates[4]["children"].split(",")), 4)

    def test_auto_kind(self):
        self.assertEqual(publisher.resolve_kind("auto", ["x.jpg"]), "feed")
        self.assertEqual(publisher.resolve_kind("auto", ["x.mp4"]), "reels")
        self.assertEqual(publisher.resolve_kind("auto", ["x.jpg", "y.jpg"]), "carousel")

    def test_quota_full_blocks(self):
        self.mock.quota_used = 100
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))])
        self.assertFalse(r["ok"])
        self.assertEqual(r["error_code"], "quota")
        self.assertTrue(r["retryable"])
        self.assertEqual(self.mock.calls_to("POST", "/media"), [])

    def test_own_daily_cap(self):
        self.write_cfg({"daily_cap": 1})
        self.assertTrue(publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))])["ok"])
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("b.jpg"))])
        self.assertEqual(r["error_code"], "quota")

    def test_switch_off_blocks_but_test_mode_runs(self):
        State(self.cfg).set_paused(True, "maintenance")
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))])
        self.assertEqual(r["error_code"], "paused")
        self.assertEqual(self.mock.calls_to("POST", "/media"), [])
        self.assertTrue(publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("b.jpg"))], test=True)["ok"])
        State(self.cfg).set_paused(False)
        self.assertTrue(publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("c.jpg"))])["ok"])

    def test_duplicate_refused(self):
        a = fake_jpeg(self.f("a.jpg"))
        self.assertTrue(publisher.publish(self.cfg, "feed", [a])["ok"])
        r = publisher.publish(self.cfg, "feed", [a])
        self.assertEqual(r["error_code"], "duplicate")
        self.assertTrue(publisher.publish(self.cfg, "feed", [a], allow_duplicate=True)["ok"])

    def test_rejected_container_cleans_up(self):
        self.mock.fail_next_container = True
        r = publisher.publish(self.cfg, "reels", [fake_mp4(self.f("v.mp4"))])
        self.assertFalse(r["ok"])
        self.assertIn("rejected", r["error"])
        self.assertTrue(self.public_empty())
        self.assertEqual(self.mock.calls_to("POST", "/media_publish"), [])

    def test_lost_publish_answer_does_not_double_post(self):
        self.mock.publish_500_once = True
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))])
        self.assertTrue(r["ok"], r)
        self.assertEqual(len(self.mock.media), 1)
        self.assertEqual(r["media_id"], self.mock.media[0]["id"])

    def test_caption_limits(self):
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))], " ".join("#t%d" % i for i in range(31)))
        self.assertEqual(r["error_code"], "media")
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("b.jpg"))], "x" * 2201)
        self.assertEqual(r["error_code"], "media")

    def test_unknown_option_refused_and_extras_passed(self):
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))], options={"bogus": 1})
        self.assertEqual(r["error_code"], "config")
        r = publisher.publish(self.cfg, "reels", [fake_mp4(self.f("v.mp4"))],
                              options={"share_to_feed": False, "user_tags": [{"username": "x"}]})
        p = self.mock.calls_to("POST", "/media")[-1]["params"]
        self.assertEqual(p["share_to_feed"], "false")
        self.assertEqual(json.loads(p["user_tags"]), [{"username": "x"}])

    def test_bad_image_without_ffmpeg_is_refused(self):
        with open(self.f("a.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", 1080, 1350) + b"\x00" * 50)
        r = publisher.publish(self.cfg, "feed", [self.f("a.png")])
        self.assertEqual(r["error_code"], "media")
        self.assertIn("not a JPEG", r["error"])
        self.assertEqual(self.mock.calls_to("POST", "/media"), [])


class SecurityTests(Base):
    def test_token_never_in_url_log_or_output(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["--config", self.cfg_path, "post", fake_jpeg(self.f("a.jpg")), "-c", "hi"])
        self.assertEqual(code, 0, buf.getvalue())
        self.assertNotIn(TOKEN, buf.getvalue())
        self.assertNotIn(TOKEN, self.log_text())
        for c in self.mock.calls:
            self.assertNotIn(TOKEN, c["raw_path"])
            self.assertNotIn("access_token", c["params"])
        self.assertTrue(all(c["auth"] == "Bearer " + TOKEN for c in self.mock.calls if c["path"].startswith("/v")))

    def test_errors_are_redacted(self):
        self.mock.tokens = {"OTHER"}
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))])
        self.assertFalse(r["ok"])
        self.assertNotIn(TOKEN, json.dumps(r))

    def test_token_in_config_refused(self):
        with open(self.cfg_path, "w") as f:
            json.dump({"token": "abc"}, f)
        with self.assertRaises(Exception):
            config.load(self.cfg_path)

    @unittest.skipUnless(os.name == "posix", "Unix permissions only")
    def test_world_readable_token_refused(self):
        os.chmod(self.token_file, 0o644)
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))])
        self.assertEqual(r["error_code"], "config")
        self.assertIn("chmod 600", r["error"])

    def test_leftover_sweep(self):
        old = os.path.join(self.public, "igp_old.jpg")
        mine = os.path.join(self.public, "keep-me.jpg")
        for p in (old, mine):
            open(p, "w").close()
            os.utime(p, (time.time() - 99999, time.time() - 99999))
        publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))])
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(mine), "only our own igp_ files may be deleted")


class InstagramLoginTokenTests(Base):
    token = "IGAAOLDTOKEN0123456789"

    def test_refresh_and_keep_publishing(self):
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))])
        self.assertTrue(r["ok"], r)
        self.assertIn("token refreshed", r["notes"])
        self.assertEqual(read(self.token_file).strip(), self.mock.refresh_to)
        self.assertEqual(self.mock.calls_to("POST", "/media_publish")[0]["auth"], "Bearer " + self.mock.refresh_to)
        r2 = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("b.jpg"))])
        self.assertNotIn("token refreshed", r2["notes"])


class NotifyTests(Base):
    def test_webhook_on_publish_and_failure(self):
        self.write_cfg({"language": "pt", "notify": [
            {"type": "webhook", "url": self.mock.url + "/hook", "on": ["published", "failed", "test"]}]})
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))], "legenda")
        self.assertEqual(r["notify"], {"webhook#0": "sent"})
        body = self.mock.hooks[-1]["body"]
        self.assertEqual(body["event"], "published")
        self.assertIn(r["permalink"], body["text"])
        self.assertIn("Publicado", body["text"])
        self.mock.quota_used = 100
        publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("b.jpg"))])
        self.assertEqual(len(self.mock.hooks), 1, "deferred (quota) is not in 'on'")
        self.mock.fail_next_container = True
        self.mock.quota_used = 0
        publisher.publish(self.cfg, "reels", [fake_mp4(self.f("c.mp4"))])
        self.assertEqual(self.mock.hooks[-1]["body"]["event"], "failed")

    def test_broken_channel_does_not_break_publish(self):
        self.write_cfg({"notify": [{"type": "webhook", "url": "http://127.0.0.1:9/nothing"}]})
        r = publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))])
        self.assertTrue(r["ok"])
        self.assertTrue(r["notify"]["webhook#0"].startswith("failed"))

    def test_command_channel(self):
        out = self.f("msg.txt")
        script = "import sys; open(%r, 'w', encoding='utf-8').write(sys.stdin.read())" % out
        self.write_cfg({"notify": [{"type": "command", "argv": [sys.executable, "-c", script]}]})
        publisher.publish(self.cfg, "feed", [fake_jpeg(self.f("a.jpg"))])
        self.assertIn("Published on Instagram", read(out))


class TriggerTests(Base):
    def test_watch_folder(self):
        self.write_cfg({"watch": {"settle_seconds": 0}})
        watch.ensure_dirs(self.cfg)
        inbox = self.cfg["inbox_dir"]
        fake_jpeg(os.path.join(inbox, "feed", "photo.jpg"))
        with open(os.path.join(inbox, "feed", "photo.txt"), "w", encoding="utf-8") as f:
            f.write("Caption from sidecar")
        fake_mp4(os.path.join(inbox, "story", "clip.mp4"))
        with open(os.path.join(inbox, "story", "clip.json"), "w") as f:
            json.dump({"test": True}, f)
        album = os.path.join(inbox, "carousel", "album")
        os.makedirs(album)
        fake_jpeg(os.path.join(album, "1.jpg"))
        fake_jpeg(os.path.join(album, "2.jpg"))
        fake_jpeg(os.path.join(inbox, "reels", ".partial.jpg"))
        res = watch.run_once(self.cfg, log=lambda m: None)
        self.assertEqual(len(res), 2, "carousel without READY must wait")
        self.assertTrue(all(r["ok"] for r in res), res)
        self.assertEqual(self.mock.calls_to("POST", "/media")[0]["params"]["caption"], "Caption from sidecar")
        self.assertEqual(len(self.mock.media), 1, "the story was a test")
        self.assertEqual(os.listdir(os.path.join(inbox, "feed")), [])
        open(os.path.join(album, "READY"), "w").close()
        res = watch.run_once(self.cfg, log=lambda m: None)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["kind"], "carousel")
        self.assertFalse(os.path.exists(album))

    def test_watch_waits_when_paused_and_on_quota(self):
        self.write_cfg({"watch": {"settle_seconds": 0}})
        watch.ensure_dirs(self.cfg)
        p = fake_jpeg(os.path.join(self.cfg["inbox_dir"], "feed", "a.jpg"))
        State(self.cfg).set_paused(True)
        self.assertEqual(watch.run_once(self.cfg, log=lambda m: None), [])
        State(self.cfg).set_paused(False)
        self.mock.quota_used = 100
        watch.run_once(self.cfg, log=lambda m: None)
        self.assertTrue(os.path.exists(p), "file must stay in the queue")
        self.mock.quota_used = 0
        watch.run_once(self.cfg, log=lambda m: None)
        self.assertFalse(os.path.exists(p))

    def test_watch_failed_goes_to_failed_folder(self):
        self.write_cfg({"watch": {"settle_seconds": 0}})
        watch.ensure_dirs(self.cfg)
        fake_mp4(os.path.join(self.cfg["inbox_dir"], "reels", "bad.mp4"))
        self.mock.fail_next_container = True
        watch.run_once(self.cfg, log=lambda m: None)
        failed = []
        for root, _, names in os.walk(os.path.join(self.cfg["inbox_dir"], "_failed")):
            failed += names
        self.assertTrue(any(n.endswith("bad.mp4") for n in failed), failed)
        self.assertTrue(any(n.endswith(".error.json") for n in failed), failed)

    def test_plan_csv(self):
        self.write_cfg({"timezone": "UTC"})
        fake_jpeg(self.f("due.jpg"))
        fake_jpeg(self.f("future.jpg"))
        fake_jpeg(self.f("old.jpg"))
        now = datetime.datetime(2026, 12, 24, 18, 5, tzinfo=datetime.timezone.utc)
        with open(self.f("plan.csv"), "w", encoding="utf-8", newline="") as f:
            f.write("when,type,media,caption,options,status\n"
                    "2026-12-24 18:00,feed,due.jpg,Due now,,\n"
                    "2026-12-24 19:00,feed,future.jpg,Later,,\n"
                    "2026-12-20 10:00,feed,old.jpg,Too old,,\n"
                    "2026-12-24 17:00,feed,old.jpg,Skipped,,skip\n")
        res = plan.run(self.cfg, self.f("plan.csv"), now=now, log=lambda m: None)
        ok = [r for r in res if r.get("ok")]
        self.assertEqual(len(ok), 1)
        self.assertEqual(self.mock.calls_to("POST", "/media")[0]["params"]["caption"], "Due now")
        self.assertTrue(any("missed" in (r.get("error") or "") for r in res))
        self.assertEqual(plan.run(self.cfg, self.f("plan.csv"), now=now, log=lambda m: None), [])
        later = now + datetime.timedelta(hours=1, minutes=1)
        res = plan.run(self.cfg, self.f("plan.csv"), now=later, log=lambda m: None)
        self.assertEqual([r.get("ok") for r in res], [True])

    def test_plan_from_url_with_remote_media(self):
        fake_jpeg(os.path.join(self.public, "remote.jpg"))
        csv_path = os.path.join(self.public, "sheet.csv")
        with open(csv_path, "w", encoding="utf-8") as f:
            f.write("when,type,media,caption\n2000-01-01 00:00,feed,%sremote.jpg,From sheet\n" % self.mock.public_url)
        self.write_cfg({"plan": {"max_late_minutes": 99999999}})
        res = plan.run(self.cfg, self.mock.public_url + "sheet.csv", log=lambda m: None)
        self.assertTrue(res[0]["ok"], res)


class CliTests(Base):
    def run_cli(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["--config", self.cfg_path] + list(args))
        return code, buf.getvalue()

    def test_find_account_save(self):
        self.write_cfg({"ig_user_id": ""})
        code, txt = self.run_cli("find-account", "--save")
        self.assertEqual(code, 0, txt)
        self.assertEqual(config.load(self.cfg_path)["ig_user_id"], IG)

    def test_doctor(self):
        code, txt = self.run_cli("doctor")
        data = json.loads(txt)
        names = {c["check"]: c["ok"] for c in data["checks"]}
        self.assertTrue(names["public URL serves files"], txt)
        self.assertTrue(names["Instagram account"], txt)
        self.assertTrue(self.public_empty())

    def test_switch_and_status(self):
        self.assertEqual(self.run_cli("off", "--reason", "holiday")[0], 0)
        code, txt = self.run_cli("post", fake_jpeg(self.f("a.jpg")))
        self.assertEqual(code, 3)
        code, txt = self.run_cli("status")
        self.assertIn("OFF (holiday)", txt)
        self.run_cli("on")
        self.assertEqual(self.run_cli("post", fake_jpeg(self.f("b.jpg")))[0], 0)

    def test_test_flag_alias(self):
        code, txt = self.run_cli("post", fake_jpeg(self.f("a.jpg")), "--teste")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(txt)["test"])
        self.assertEqual(self.mock.media, [])


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
class MediaFixTests(Base):
    def setUp(self):
        super(MediaFixTests, self).setUp()
        self.write_cfg({"media": {"story_max_seconds": 5}})
        self.work = tempfile.mkdtemp(dir=self.dir)

    def make_video(self, name, seconds, size="640x360", audio=False, codec="libx264"):
        p = self.f(name)
        cmd = ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
               "testsrc=size=%s:rate=25:duration=%s" % (size, seconds)]
        if audio:
            cmd += ["-f", "lavfi", "-i", "sine=frequency=440:duration=%s" % seconds, "-c:a", "libmp3lame"]
        cmd += ["-c:v", codec, "-pix_fmt", "yuv420p", p]
        subprocess.run(cmd, check=True)
        return p

    def test_default_limits(self):
        defaults = config.DEFAULTS
        self.assertEqual(media.video_limits("story", defaults)["max_s"], 60)
        self.assertEqual(media.video_limits("reels", defaults)["max_s"], 900)
        self.assertEqual(media.VIDEO_SPECS["story"]["size"], (1080, 1920))

    def test_story_video_cut_resized_and_reencoded(self):
        src = self.make_video("long.mp4", 8, audio=True)
        out, notes = media.prepare(src, "story", self.cfg, self.work)
        info = media.probe(out, self.cfg)
        self.assertEqual((info["width"], info["height"]), (1080, 1920))
        self.assertLessEqual(info["duration"], 5.05)
        self.assertEqual((info["vcodec"], info["acodec"]), ("h264", "aac"))
        self.assertTrue(media.moov_first(out))
        self.assertIn("will be cut", notes[0])

    def test_silent_video_gets_audio(self):
        src = self.make_video("silent.mp4", 4, size="1080x1920")
        out, notes = media.prepare(src, "reels", self.cfg, self.work)
        self.assertEqual(media.probe(out, self.cfg)["acodec"], "aac")

    def test_good_video_untouched(self):
        src = self.make_video("ok.mp4", 4, size="1080x1920")
        fixed, _ = media.prepare(src, "reels", self.cfg, self.work)
        good, notes = media.prepare(fixed, "reels", self.cfg, self.work)
        self.assertEqual(good, fixed)
        self.assertEqual(notes, [])

    def test_fix_off_only_warns(self):
        self.write_cfg({"media": {"fix": False}})
        src = self.make_video("long.mp4", 8)
        with self.assertRaises(Exception) as ctx:
            media.prepare(src, "story", self.cfg, self.work)
        self.assertIn("fixing is turned off", str(ctx.exception))

    def test_too_short(self):
        src = self.make_video("short.mp4", 1, size="1080x1920")
        with self.assertRaises(Exception):
            media.prepare(src, "reels", self.cfg, self.work)

    def test_png_too_tall_becomes_jpeg_4x5(self):
        p = self.f("tall.png")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=1080x1920",
                        "-frames:v", "1", p], check=True)
        out, notes = media.prepare(p, "feed", self.cfg, self.work)
        fmt, w, h = media.image_info(out)
        self.assertEqual((fmt, w, h), ("jpeg", 1080, 1350))

    def test_full_publish_with_real_video(self):
        src = self.make_video("v.mov", 8, audio=True, codec="mpeg4")
        r = publisher.publish(self.cfg, "story", [src])
        self.assertTrue(r["ok"], r)
        self.assertTrue(any("video fixed" in n for n in r["notes"]))
        self.assertTrue(self.public_empty())


if __name__ == "__main__":
    unittest.main()
