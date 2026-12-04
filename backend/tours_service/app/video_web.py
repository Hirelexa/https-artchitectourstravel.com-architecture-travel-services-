"""Uploaded videos that every browser can play (client feedback 04/12/2026).

The Tours homepage's third hero video never played: it had been uploaded
straight from an iPhone — a QuickTime .mov with 10-bit HDR HEVC (H.265) video.
Safari plays that; Chrome/Edge only with a hardware HEVC decoder and Firefox
never, so most visitors saw the still poster.

``store_video()`` saves an uploaded video so that it plays everywhere:

* HEVC, ProRes, VP8, 10-bit H.264, … (any container) → H.264 + AAC MP4, at
  most 1920 px wide and 1280 px high (hero panels never need more), rotation
  applied, HDR (HLG/PQ) tone-mapped to SDR so the colours are not washed out;
* 8-bit H.264 in a .mov, or an MP4 whose index (moov) sits at the end →
  remuxed only (no quality loss, a second or two);
* an H.264 MP4 with the index first, and WebM (VP9/AV1) → stored as uploaded.

Converted files always get "+faststart" so playback starts before the whole
file has downloaded, and lose the global metadata (iPhones store the GPS
position of the recording there).

The URL works at once: the original bytes are served under the final name
until the converted file atomically replaces them. Short clips are converted
within the request (``VIDEO_SYNC_SECONDS``, default 40 s); a longer conversion
finishes in a background thread and the response says ``processing``.

ffmpeg comes from PATH or from the imageio-ffmpeg wheel (a static binary, no
system packages). Without ffmpeg, or when the conversion fails, the original
file is kept — an upload never fails because of this step.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import struct
import subprocess
import threading
import uuid
from dataclasses import dataclass
from typing import Optional

log = logging.getLogger(__name__)

VIDEO_EXTENSIONS = {".mp4", ".m4v", ".mov", ".qt", ".webm", ".mkv", ".avi", ".3gp", ".mpeg", ".mpg", ".ogv"}
MP4_EXTENSIONS = {".mp4", ".m4v"}
REMUXABLE_EXTENSIONS = {".mp4", ".m4v", ".mov", ".qt"}

SYNC_SECONDS = float(os.getenv("VIDEO_SYNC_SECONDS", "40"))
MAX_SECONDS = float(os.getenv("VIDEO_CONVERT_TIMEOUT", "1200"))
FFMPEG_THREADS = os.getenv("VIDEO_FFMPEG_THREADS", "2")

# Fit inside 1920×1280 (never upscale), even dimensions for H.264 4:2:0.
_SCALE = "scale='trunc(min(1,min(1920/iw,1280/ih))*iw/2)*2':-2"
_TONEMAP = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
    "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv"
)


@dataclass
class StoredVideo:
    filename: str  # name inside the upload directory the URL must point to
    processing: bool = False  # conversion still running in the background
    action: Optional[str] = None  # None (kept) | "remux" | "transcode"


@dataclass
class Plan:
    action: Optional[str]  # None | "remux" | "transcode"
    hdr: bool = False
    codec: str = ""


def is_video_name(filename: str, content_type: Optional[str] = None) -> bool:
    ext = os.path.splitext(filename or "")[1].lower()
    return ext in VIDEO_EXTENSIONS or (content_type or "").lower().startswith("video/")


def ffmpeg_exe() -> Optional[str]:
    exe = os.getenv("FFMPEG_BINARY") or shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - not installed / no binary for this platform
        return None


def moov_first(path: str) -> bool:
    """True when the MP4/QuickTime index (moov) comes before the media (mdat)."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            offset = 0
            while offset + 8 <= size:
                f.seek(offset)
                head = f.read(16)
                box_size, box_type = struct.unpack(">I4s", head[:8])
                if box_size == 1:
                    box_size = struct.unpack(">Q", head[8:16])[0]
                elif box_size == 0:
                    box_size = size - offset
                if box_type == b"moov":
                    return True
                if box_type == b"mdat":
                    return False
                if box_size < 8:
                    return False
                offset += box_size
    except (OSError, struct.error):
        return False
    return False


def probe(exe: str, path: str) -> str:
    """ffmpeg's description of the input (stream lines on stderr)."""
    try:
        run = subprocess.run(
            [exe, "-hide_banner", "-nostdin", "-i", path],
            capture_output=True, text=True, errors="replace", timeout=60,
        )
        return run.stderr or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def plan_for(info: str, ext: str, path: str) -> Plan:
    video = re.search(r"Stream #\d+:\d+.*?: Video: (\w+)([^\n]*)", info)
    if not video:
        return Plan(None)  # not something ffmpeg can read as video: keep it
    codec, rest = video.group(1).lower(), video.group(2)
    hdr = bool(re.search(r"arib-std-b67|smpte2084", rest))
    eight_bit = bool(re.search(r"\byuvj?420p\b", rest))
    if ext == ".webm" and codec in ("vp9", "av1") and not hdr:
        return Plan(None, hdr, codec)
    if codec == "h264" and eight_bit and not hdr and ext in REMUXABLE_EXTENSIONS:
        if ext in MP4_EXTENSIONS and moov_first(path):
            return Plan(None, hdr, codec)
        return Plan("remux", hdr, codec)
    return Plan("transcode", hdr, codec)


def ffmpeg_args(exe: str, src: str, dst: str, plan: Plan, tonemap: bool = True) -> list[str]:
    args = [
        exe, "-hide_banner", "-nostdin", "-v", "error", "-y", "-i", src,
        "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1",
    ]
    if plan.action == "remux":
        args += ["-c:v", "copy"]
    else:
        vf = _SCALE + ("," + _TONEMAP if plan.hdr and tonemap else "") + ",format=yuv420p"
        args += [
            "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-profile:v", "high", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-colorspace", "bt709", "-threads", FFMPEG_THREADS,
        ]
    args += ["-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", "-f", "mp4", dst]
    return args


class _Conversion(threading.Thread):
    def __init__(self, exe: str, src: str, final: str, plan: Plan):
        super().__init__(daemon=True, name=f"video-web-{os.path.basename(final)}")
        self.exe, self.src, self.final, self.plan = exe, src, final, plan
        self.ok = False

    def _attempt(self, tonemap: bool) -> bool:
        part = self.final + ".part"
        try:
            subprocess.run(
                ffmpeg_args(self.exe, self.src, part, self.plan, tonemap),
                capture_output=True, text=True, errors="replace", timeout=MAX_SECONDS, check=True,
            )
            if os.path.getsize(part) == 0:
                return False
            os.replace(part, self.final)
            return True
        except subprocess.CalledProcessError as exc:
            log.warning("video conversion failed (%s): %s", os.path.basename(self.final), (exc.stderr or "")[-500:])
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("video conversion failed (%s): %s", os.path.basename(self.final), exc)
        finally:
            if os.path.exists(part):
                try:
                    os.remove(part)
                except OSError:
                    pass
        return False

    def run(self) -> None:
        try:
            self.ok = self._attempt(tonemap=True)
            # Builds without zscale can't tone-map: plain conversion instead.
            if not self.ok and self.plan.action == "transcode" and self.plan.hdr:
                self.ok = self._attempt(tonemap=False)
            if self.ok:
                log.info("video %s: %s (%s%s)", os.path.basename(self.final), self.plan.action,
                         self.plan.codec, ", HDR" if self.plan.hdr else "")
        finally:
            try:
                os.remove(self.src)
            except OSError:
                pass


def store_video(upload_dir: str, data: bytes, original_name: str, sync_seconds: Optional[float] = None) -> StoredVideo:
    ext = os.path.splitext(original_name or "")[1].lower() or ".mp4"
    stem = uuid.uuid4().hex
    os.makedirs(upload_dir, exist_ok=True)

    def keep() -> StoredVideo:
        name = f"{stem}{ext}"
        os.replace(src, os.path.join(upload_dir, name))
        return StoredVideo(name)

    src = os.path.join(upload_dir, f"{stem}.upload{ext}")
    with open(src, "wb") as f:
        f.write(data)

    exe = ffmpeg_exe()
    if not exe:
        log.warning("ffmpeg not available: video %s stored as uploaded", original_name)
        return keep()
    plan = plan_for(probe(exe, src), ext, src)
    if plan.action is None:
        return keep()

    final_name = f"{stem}.mp4"
    final = os.path.join(upload_dir, final_name)
    shutil.copyfile(src, final)  # the URL works before the conversion ends
    job = _Conversion(exe, src, final, plan)
    job.start()
    job.join(SYNC_SECONDS if sync_seconds is None else sync_seconds)
    return StoredVideo(final_name, processing=job.is_alive(), action=plan.action)
