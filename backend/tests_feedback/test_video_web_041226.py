"""Client feedback 04/12 — the homepage's third hero video did not play: it was
an iPhone .mov (10-bit HDR HEVC). CMS video uploads are now stored as a format
every browser plays (backend/tours_service/app/video_web.py).

From the repo root:
    python -m pytest backend/tests_feedback/test_video_web_041226.py -q
The conversion tests need ffmpeg (imageio-ffmpeg from requirements.txt) and
are skipped without it.
"""
import os
import struct
import subprocess
import sys

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402

from backend.tours_service.app import video_web as vw  # noqa: E402

IPHONE_HDR = (
    "  Stream #0:0(und): Video: hevc (Main 10) (hvc1 / 0x31637668), yuv420p10le(tv, bt2020nc/bt2020/arib-std-b67), "
    "1920x1080, 8784 kb/s, 30 fps (default)\n"
    "  Stream #0:1(und): Audio: aac (LC) (mp4a / 0x6134706D), 48000 Hz, stereo, fltp, 177 kb/s (default)\n"
)
H264 = "  Stream #0:0(und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(tv, bt709), 1024x576, 25 fps\n"
H264_10BIT = "  Stream #0:0: Video: h264 (High 10) (avc1 / 0x31637661), yuv420p10le(tv, bt709), 1920x1080\n"
VP9 = "  Stream #0:0: Video: vp9 (Profile 0), yuv420p(tv), 1280x720\n"


def _boxes(path, *types):
    with open(path, "wb") as f:
        f.write(struct.pack(">I4s", 16, b"ftyp") + b"isom\x00\x00\x02\x00")
        for t in types:
            f.write(struct.pack(">I4s", 12, t) + b"\x00" * 4)


def test_moov_first(tmp_path):
    fast, slow = tmp_path / "fast.mp4", tmp_path / "slow.mp4"
    _boxes(fast, b"moov", b"mdat")
    _boxes(slow, b"mdat", b"moov")
    assert vw.moov_first(str(fast)) is True
    assert vw.moov_first(str(slow)) is False
    assert vw.moov_first(str(tmp_path / "missing.mp4")) is False


def test_plan(tmp_path):
    fast = tmp_path / "fast.mp4"
    _boxes(fast, b"moov", b"mdat")
    slow = tmp_path / "slow.mp4"
    _boxes(slow, b"mdat", b"moov")
    p = vw.plan_for(IPHONE_HDR, ".mov", "x")
    assert (p.action, p.hdr, p.codec) == ("transcode", True, "hevc")
    assert vw.plan_for(IPHONE_HDR.replace("arib-std-b67", "bt709"), ".mp4", str(fast)).action == "transcode"
    assert vw.plan_for(H264, ".mp4", str(fast)).action is None  # already web-ready
    assert vw.plan_for(H264, ".mp4", str(slow)).action == "remux"  # index at the end
    assert vw.plan_for(H264, ".mov", str(fast)).action == "remux"  # H.264 in QuickTime
    assert vw.plan_for(H264_10BIT, ".mp4", str(fast)).action == "transcode"
    assert vw.plan_for(H264, ".avi", "x").action == "transcode"
    assert vw.plan_for(VP9, ".webm", "x").action is None
    assert vw.plan_for("garbage", ".mov", "x").action is None  # unreadable: keep


def test_ffmpeg_args_hdr_and_fallback():
    plan = vw.Plan("transcode", hdr=True, codec="hevc")
    args = vw.ffmpeg_args("ffmpeg", "in.mov", "out.part", plan)
    vf = args[args.index("-vf") + 1]
    assert "tonemap=hable" in vf and vf.startswith("scale=") and vf.endswith("format=yuv420p")
    assert "+faststart" in args and args[-3:] == ["-f", "mp4", "out.part"]
    assert ["-map_metadata", "-1"] == args[args.index("-map_metadata"):args.index("-map_metadata") + 2]
    plain = vw.ffmpeg_args("ffmpeg", "in.mov", "out.part", plan, tonemap=False)
    assert "tonemap" not in plain[plain.index("-vf") + 1]
    remux = vw.ffmpeg_args("ffmpeg", "in.mov", "out.part", vw.Plan("remux", codec="h264"))
    assert "-vf" not in remux and remux[remux.index("-c:v") + 1] == "copy"


def test_without_ffmpeg_the_upload_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(vw, "ffmpeg_exe", lambda: None)
    stored = vw.store_video(str(tmp_path), b"not really a video", "clip.MOV")
    assert stored.filename.endswith(".mov") and not stored.processing
    assert (tmp_path / stored.filename).read_bytes() == b"not really a video"
    assert len(os.listdir(tmp_path)) == 1


def test_is_video_name():
    assert vw.is_video_name("IMG_0001.MOV")
    assert vw.is_video_name("blob", "video/quicktime")
    assert not vw.is_video_name("photo.jpg", "image/jpeg")


# ---------------------------------------------------------------------------
# Real conversions (ffmpeg)
# ---------------------------------------------------------------------------
FFMPEG = vw.ffmpeg_exe()
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg not available")


def _make(path, *codec_args):
    subprocess.run(
        [FFMPEG, "-hide_banner", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10",
         "-t", "1", *codec_args, str(path)],
        check=True, capture_output=True,
    )
    return path.read_bytes()


def _video_line(path):
    return vw.probe(FFMPEG, str(path))


@needs_ffmpeg
def test_mpeg4_mov_becomes_h264_faststart_mp4(tmp_path):
    data = _make(tmp_path / "src.mov", "-c:v", "mpeg4")
    up = tmp_path / "uploads"
    stored = vw.store_video(str(up), data, "IMG_1234.MOV", sync_seconds=120)
    assert stored.filename.endswith(".mp4") and stored.action == "transcode" and not stored.processing
    out = up / stored.filename
    assert "Video: h264" in _video_line(out) and vw.moov_first(str(out))
    assert os.listdir(up) == [stored.filename]  # source and .part removed


@needs_ffmpeg
def test_h264_mp4_with_index_at_end_is_remuxed(tmp_path):
    data = _make(tmp_path / "src.mp4", "-c:v", "libx264", "-pix_fmt", "yuv420p")
    assert not vw.moov_first(str(tmp_path / "src.mp4"))
    up = tmp_path / "uploads"
    stored = vw.store_video(str(up), data, "clip.mp4", sync_seconds=120)
    assert stored.action == "remux" and vw.moov_first(str(up / stored.filename))


@needs_ffmpeg
def test_web_ready_mp4_is_stored_as_uploaded(tmp_path):
    data = _make(tmp_path / "src.mp4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart")
    up = tmp_path / "uploads"
    stored = vw.store_video(str(up), data, "clip.mp4")
    assert stored.action is None and (up / stored.filename).read_bytes() == data


@needs_ffmpeg
def test_slow_conversion_finishes_in_the_background(tmp_path):
    data = _make(tmp_path / "src.mov", "-c:v", "mpeg4")
    up = tmp_path / "uploads"
    stored = vw.store_video(str(up), data, "clip.mov", sync_seconds=0)
    # The URL works at once (original bytes), then the converted file replaces them.
    assert stored.processing and (up / stored.filename).exists()
    for t in __import__("threading").enumerate():
        if t.name == f"video-web-{stored.filename}":
            t.join(120)
    assert "Video: h264" in _video_line(up / stored.filename)
    assert os.listdir(up) == [stored.filename]
