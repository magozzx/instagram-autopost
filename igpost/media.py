"""Check media against Instagram's rules before uploading, and fix what can be fixed.

Videos: H.264 + AAC, yuv420p, 23-60 fps, moov atom first ("faststart").
  story    : 3-60 s, 1080x1920 (9:16), up to 100 MB
  reels    : 3 s-15 min, 1080x1920 recommended, up to 300 MB
  carousel : 3-60 s, 1080x1350 (4:5)
Images: JPEG only, up to 8 MB. Feed/carousel aspect between 4:5 and 1.91:1, width up to 1440.
  Story images go to 1080x1920.

With ffmpeg installed and media.fix = true, problems are fixed (trim, resize with blurred
background, re-encode). Without it, problems are reported and nothing is uploaded.
"""

import json
import os
import shutil
import struct
import subprocess

from .util import MediaError

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".heic", ".heif"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".flv", ".ts", ".mts", ".m2ts", ".wmv"}

VIDEO_SPECS = {
    "story": {"min_s": 3, "max_mb": 100, "size": (1080, 1920)},
    "reels": {"min_s": 3, "max_mb": 300, "size": (1080, 1920)},
    "carousel": {"min_s": 3, "max_s": 60, "max_mb": 100, "size": (1080, 1350)},
}
IMAGE_MAX_MB = 8
FEED_MIN_RATIO, FEED_MAX_RATIO = 0.8, 1.91


def kind_of(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    return None


def _tool(cfg, name):
    exe = (cfg.get("media") or {}).get(name, name)
    if os.path.isabs(exe):
        return exe if os.path.isfile(exe) else None
    return shutil.which(exe)


def _run(cmd, timeout=1800):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    if r.returncode != 0:
        raise MediaError("ffmpeg failed: " + r.stderr.decode("utf-8", "replace")[-400:])
    return r


# ---------------------------------------------------------------- images (pure Python)
def image_info(path):
    """Return (format, width, height) reading only the file header. Width/height may be None."""
    with open(path, "rb") as f:
        head = f.read(32)
        if head.startswith(b"\x89PNG\r\n\x1a\n"):
            w, h = struct.unpack(">II", head[16:24])
            return "png", w, h
        if head.startswith(b"\xff\xd8"):
            f.seek(2)
            while True:
                b = f.read(1)
                while b and b != b"\xff":
                    b = f.read(1)
                while b == b"\xff":
                    b = f.read(1)
                if not b:
                    return "jpeg", None, None
                marker = b[0]
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                    continue
                seg = f.read(2)
                if len(seg) < 2:
                    return "jpeg", None, None
                length = struct.unpack(">H", seg)[0]
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    data = f.read(5)
                    h, w = struct.unpack(">HH", data[1:5])
                    return "jpeg", w, h
                f.seek(length - 2, 1)
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            return "webp", None, None
        if head[:3] == b"GIF":
            return "gif", None, None
    return "other", None, None


def fit_filter(w, h, mode):
    if mode == "crop":
        return "scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,setsar=1" % (w, h, w, h)
    if mode == "pad":
        return ("scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=black,"
                "setsar=1" % (w, h, w, h))
    return ("split=2[bg][fg];[bg]scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,boxblur=20:2[b];"
            "[fg]scale=%d:%d:force_original_aspect_ratio=decrease[f];[b][f]overlay=(W-w)/2:(H-h)/2,setsar=1"
            % (w, h, w, h, w, h))


def _even(n):
    n = int(round(n))
    return n - (n % 2)


def prepare_image(path, role, cfg, workdir):
    """role: feed | carousel | story. Returns (path_to_upload, notes)."""
    m = cfg.get("media") or {}
    fmt, w, h = image_info(path)
    size_mb = os.path.getsize(path) / 1048576.0
    problems, target = [], None
    if fmt != "jpeg":
        problems.append("not a JPEG (%s)" % fmt)
    if size_mb > IMAGE_MAX_MB:
        problems.append("%.1f MB (max %d MB)" % (size_mb, IMAGE_MAX_MB))
    if w and h:
        ratio = float(w) / h
        if role == "story":
            if abs(ratio - 9 / 16.0) > 0.01:
                problems.append("not 9:16 (%dx%d)" % (w, h))
                target = (1080, 1920)
        else:
            if ratio < FEED_MIN_RATIO:
                problems.append("too tall for the feed (%dx%d, min 4:5)" % (w, h))
                tw = min(w, 1080)
                target = (_even(tw), _even(tw * 5 / 4.0))
            elif ratio > FEED_MAX_RATIO:
                problems.append("too wide for the feed (%dx%d, max 1.91:1)" % (w, h))
                tw = min(w, 1440)
                target = (_even(tw), _even(tw / 1.91))
            elif w > 1440:
                problems.append("wider than 1440 px")
    if not problems:
        return path, []
    ffmpeg = _tool(cfg, "ffmpeg")
    if not m.get("fix", True) or not ffmpeg:
        why = "fixing is turned off" if not m.get("fix", True) else "ffmpeg is not installed"
        raise MediaError("%s: %s (%s)" % (os.path.basename(path), "; ".join(problems), why))
    if target:
        vf = fit_filter(target[0], target[1], m.get("fit", "blur"))
    elif w and w > 1440:
        vf = "scale=1440:-2"
    else:
        vf = "null"
    out = os.path.join(workdir, os.path.splitext(os.path.basename(path))[0] + ".fixed.jpg")
    for q in (2, 4, 7):
        _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", path, "-vf", vf,
              "-frames:v", "1", "-q:v", str(q), out])
        if os.path.getsize(out) <= IMAGE_MAX_MB * 1048576:
            break
    return out, ["image fixed: " + "; ".join(problems)]


# ---------------------------------------------------------------- video
def probe(path, cfg):
    ffprobe = _tool(cfg, "ffprobe")
    if not ffprobe:
        return None
    r = subprocess.run([ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    if r.returncode != 0:
        raise MediaError("cannot read %s: %s" % (os.path.basename(path), r.stderr.decode("utf-8", "replace")[-200:]))
    data = json.loads(r.stdout.decode("utf-8") or "{}")
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v:
        raise MediaError("%s has no video stream" % os.path.basename(path))
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    rot = 0
    for sd in v.get("side_data_list") or []:
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    rot = int(float((v.get("tags") or {}).get("rotate", rot)))
    if abs(rot) % 180 == 90:
        w, h = h, w

    def rate(s):
        try:
            n, d = s.split("/")
            return float(n) / float(d) if float(d) else 0.0
        except Exception:
            return 0.0
    fps = rate(v.get("avg_frame_rate") or "") or rate(v.get("r_frame_rate") or "")
    dur = float((data.get("format") or {}).get("duration") or v.get("duration") or 0)
    return {
        "vcodec": v.get("codec_name"), "pix_fmt": v.get("pix_fmt"), "width": w, "height": h, "fps": fps,
        "duration": dur, "acodec": a.get("codec_name") if a else None,
        "sample_rate": int(a.get("sample_rate") or 0) if a else 0,
    }


def moov_first(path):
    """True if the MP4 'moov' atom comes before 'mdat' (needed for streaming). None if unknown."""
    try:
        with open(path, "rb") as f:
            for _ in range(64):
                head = f.read(8)
                if len(head) < 8:
                    return None
                size, typ = struct.unpack(">I4s", head)
                if size == 1:
                    size = struct.unpack(">Q", f.read(8))[0]
                    skip = size - 16
                elif size == 0:
                    return None
                else:
                    skip = size - 8
                if typ == b"moov":
                    return True
                if typ == b"mdat":
                    return False
                f.seek(skip, 1)
    except (OSError, struct.error):
        return None
    return None


def video_limits(role, cfg):
    m = cfg.get("media") or {}
    spec = dict(VIDEO_SPECS[role])
    if role == "story":
        spec["max_s"] = float(m.get("story_max_seconds", 60))
    elif role == "reels":
        spec["max_s"] = float(m.get("reels_max_seconds", 900))
    return spec


def prepare_video(path, role, cfg, workdir):
    """role: story | reels | carousel. Returns (path_to_upload, notes)."""
    m = cfg.get("media") or {}
    spec = video_limits(role, cfg)
    name = os.path.basename(path)
    size_mb = os.path.getsize(path) / 1048576.0
    info = probe(path, cfg)
    if info is None:
        if m.get("require_probe"):
            raise MediaError("ffprobe not found: install ffmpeg to validate videos")
        if size_mb > spec["max_mb"]:
            raise MediaError("%s is %.0f MB (max %d MB)" % (name, size_mb, spec["max_mb"]))
        return path, ["video NOT validated (ffprobe missing)"]

    problems, reencode, trim = [], False, None
    W, H = spec["size"]
    if role == "reels" and not m.get("reels_vertical", True):
        W, H = info["width"], info["height"]
    if info["duration"] and info["duration"] < spec["min_s"]:
        raise MediaError("%s lasts %.1f s (minimum %d s)" % (name, info["duration"], spec["min_s"]))
    if info["duration"] > spec["max_s"]:
        problems.append("%.1f s, longer than %d s: will be cut" % (info["duration"], spec["max_s"]))
        trim = spec["max_s"] - 0.05
        reencode = True
    if info["vcodec"] != "h264":
        problems.append("video codec %s (needs H.264)" % info["vcodec"])
        reencode = True
    if info["pix_fmt"] not in ("yuv420p", "yuvj420p"):
        problems.append("pixel format %s" % info["pix_fmt"])
        reencode = True
    if info["acodec"] is None:
        problems.append("no audio track (a silent one will be added)")
        reencode = True
    elif info["acodec"] != "aac" or info["sample_rate"] > 48000:
        problems.append("audio %s %d Hz (needs AAC up to 48 kHz)" % (info["acodec"], info["sample_rate"]))
        reencode = True
    if (info["width"], info["height"]) != (W, H):
        problems.append("%dx%d (target %dx%d)" % (info["width"], info["height"], W, H))
        reencode = True
    fps = info["fps"]
    new_fps = None
    if fps and (fps < 23 or fps > 60.5):
        problems.append("%.2f fps (needs 23-60)" % fps)
        new_fps = 30
        reencode = True
    if size_mb > spec["max_mb"]:
        problems.append("%.0f MB (max %d MB)" % (size_mb, spec["max_mb"]))
        reencode = True

    ffmpeg = _tool(cfg, "ffmpeg")
    if not reencode:
        if moov_first(path) is False and ffmpeg:
            out = os.path.join(workdir, os.path.splitext(name)[0] + ".faststart.mp4")
            _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", path, "-map", "0:v:0", "-map", "0:a:0",
                  "-c", "copy", "-movflags", "+faststart", out])
            return out, ["moved index to the start (faststart)"]
        return path, []
    if not m.get("fix", True) or not ffmpeg:
        why = "fixing is turned off" if not m.get("fix", True) else "ffmpeg is not installed"
        raise MediaError("%s: %s (%s)" % (name, "; ".join(problems), why))

    duration = min(info["duration"] or spec["max_s"], spec["max_s"])
    budget_kbps = int(spec["max_mb"] * 8192 * 0.9 / max(duration, 1)) - 160
    vkbps = max(800, min(8000, budget_kbps))
    if (info["width"], info["height"]) == (W, H):
        vf = "setsar=1"
    elif abs(float(info["width"]) / max(info["height"], 1) - float(W) / H) < 0.01:
        vf = "scale=%d:%d,setsar=1" % (W, H)
    else:
        vf = fit_filter(W, H, m.get("fit", "blur"))
    if new_fps:
        vf += ",fps=%d" % new_fps
    vf += ",format=yuv420p"
    out = os.path.join(workdir, os.path.splitext(name)[0] + ".fixed.mp4")
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", path]
    if info["acodec"] is None:
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        amap = ["-map", "0:v:0", "-map", "1:a:0", "-shortest"]
    else:
        amap = ["-map", "0:v:0", "-map", "0:a:0"]
    if trim:
        cmd += ["-t", "%.2f" % trim]
    cmd += ["-vf", vf] + amap + [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-maxrate", "%dk" % vkbps,
        "-bufsize", "%dk" % (vkbps * 2), "-profile:v", "high", "-level:v", "4.2",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", out]
    _run(cmd)
    check = probe(out, cfg)
    if check and check["duration"] > spec["max_s"] + 0.2:
        raise MediaError("could not cut %s below %d s" % (name, spec["max_s"]))
    return out, ["video fixed: " + "; ".join(problems)]


def prepare(path, role, cfg, workdir):
    """role is the Instagram target: feed, story, reels or carousel."""
    k = kind_of(path)
    if k == "image":
        return prepare_image(path, "story" if role == "story" else ("carousel" if role == "carousel" else "feed"),
                             cfg, workdir)
    if k == "video":
        return prepare_video(path, "reels" if role in ("reels", "feed") else role, cfg, workdir)
    raise MediaError("unsupported file type: " + os.path.basename(path))
