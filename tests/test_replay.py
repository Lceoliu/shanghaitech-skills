"""Offline unit tests for skd_login_components.replay (ELRC course replay)."""

from __future__ import annotations

import json
import runpy
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from skd_login_components.replay import (
    ElrcReplayClient,
    ReplaySession,
    ReplayVideo,
    build_ffmpeg_clip_command,
    choose_video,
    parse_duration_seconds,
    parse_time_to_seconds,
    select_session,
    transcribe_audio,
)

pytestmark = pytest.mark.extras


def test_duration_and_time_parsing():
    assert parse_duration_seconds(66000000000) == 6600.0
    assert parse_duration_seconds(120) == 120.0
    assert parse_time_to_seconds("00:05:10") == 310.0
    assert parse_time_to_seconds("02:30") == 150.0
    assert parse_time_to_seconds("45") == 45.0
    with pytest.raises(ValueError):
        parse_time_to_seconds("1:2:3:4")


def test_select_session_latest_date_and_weekday():
    v1 = ReplayVideo("v1", "课程_教师近景画面", "教师近景画面", "s1", None, None)
    v2 = ReplayVideo("v2", "课程_电脑画面", "电脑画面", "s1", None, None)
    sessions = [
        ReplaySession("1", "周一", "2026-09-14", "1-2", "https://elrc/1", (v1, v2)),
        ReplaySession("2", "周三", "2026-09-23", "3-4", "https://elrc/2", (v1,)),
        ReplaySession("3", "周三", "2026-09-30", "3-4", "https://elrc/3", (v1,)),
        ReplaySession("15", "周五", "2026-12-25", "1-2", "https://elrc/4", (v1,)),
    ]
    assert select_session(sessions, latest=True, today="2026-12-21").week_date == "2026-09-30"
    assert select_session(sessions, weekday="星期三", today="2026-12-21").week_date == "2026-09-30"
    assert select_session(sessions, date="2026-09-14").week_date == "2026-09-14"
    assert choose_video(sessions[0], camera="电脑").video_id == "v2"
    assert choose_video(sessions[0]).video_id == "v1"


def test_build_ffmpeg_clip_command_uses_ss_before_input_and_duration():
    cmd = build_ffmpeg_clip_command(
        "ffmpeg",
        "https://elrc.shanghaitech.edu.cn/video.mp4",
        Path("out.mp3"),
        headers={"Cookie": "a=b"},
        start="00:05:00",
        end="00:05:10",
        audio_only=True,
    )
    ss_idx = cmd.index("-ss")
    i_idx = cmd.index("-i")
    t_idx = cmd.index("-t")
    assert ss_idx < i_idx
    assert cmd[ss_idx + 1] == "00:05:00"
    assert cmd[t_idx + 1] == "00:00:10"
    assert "libmp3lame" in cmd


def test_fetch_builtin_transcript_parses_segments():
    cas = MagicMock()
    cas.session = MagicMock()
    sess = MagicMock()
    client = ElrcReplayClient(cas, session=sess)
    client.token = "tok"

    r_base = MagicMock(status_code=200)
    r_base.json.return_value = {"data": {"entityName": "L1", "voice_text_exist": True, "asr_status": "1", "fileGroups": []}}
    r_vt = MagicMock(status_code=200)
    r_vt.json.return_value = {"data": [{"startTime": 0, "endTime": 12, "text": "大家好"}]}
    r_kw = MagicMock(status_code=200)
    r_kw.json.return_value = {"data": {"keyword": "控制", "description": "课程简介"}}
    r_sum = MagicMock(status_code=200)
    r_sum.json.return_value = {"data": [{"title": "小结"}]}
    sess.get.side_effect = [r_base, r_vt, r_kw, r_sum]

    tr = client.fetch_builtin_transcript("vid1")
    assert tr["available"] is True
    assert tr["source"] == "elrc_builtin"
    assert "大家好" in tr["markdown"]
    assert tr["keywords"] == "控制"


def test_builtin_transcript_requires_no_playable_stream(monkeypatch, capsys):
    client = MagicMock()
    video = ReplayVideo("v1", "camera", "camera", "s1", None, None)
    client.list_sessions.return_value = [ReplaySession("1", "周一", "2020-09-14", "1", "url", (video,))]
    client.get_video_detail.return_value.stream_url = None
    client.get_video_detail.return_value.to_dict.return_value = {}
    client.fetch_builtin_transcript.return_value = {"available": True, "markdown": "fixture"}
    monkeypatch.setattr("skd_login_components.replay.ElrcReplayClient", MagicMock(return_value=client))
    monkeypatch.setattr("skd_login.core.SKDLoginClient", MagicMock())
    cli = runpy.run_path(str(Path(__file__).parents[1] / "agent/skills/skd-replay/scripts/replay.py"))
    assert cli["main"](["transcript", "--course-id", "1", "--record-id", "1", "--latest"]) == 0
    assert json.loads(capsys.readouterr().out)["transcript"]["markdown"] == "fixture"
    client.download_clip.assert_not_called()


def test_transcribe_audio_none_and_auto_fallback(tmp_path: Path, monkeypatch):
    audio = tmp_path / "sample.mp3"
    audio.write_bytes(b"fake")
    res_none = transcribe_audio(audio, backend="none")
    assert res_none["available"] is False and res_none["backend"] == "none"

    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    monkeypatch.setitem(sys.modules, "whisper", None)
    monkeypatch.setenv("OPENAI_API_KEY", "local-only")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:8080/v1")
    post = MagicMock()
    post.return_value.json.return_value = {"text": "fixture"}
    monkeypatch.setattr(requests, "post", post)
    res_auto = transcribe_audio(audio, backend="auto")
    post.assert_not_called()
    assert res_auto["backend"] == "none" and Path(res_auto["audio_path"]) == audio


def test_explicit_asr_keeps_endpoint_paired_with_key(tmp_path, monkeypatch):
    audio = tmp_path / "sample.mp3"
    audio.write_bytes(b"fake")
    monkeypatch.delenv("SKD_ASR_API_KEY", raising=False)
    monkeypatch.delenv("SKD_ASR_BASE_URL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "local-only")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:8080/v1")
    post = MagicMock()
    post.return_value.json.return_value = {"text": "fixture"}
    monkeypatch.setattr(requests, "post", post)
    transcribe_audio(audio, backend="openai-api")
    assert post.call_args.args[0] == "http://127.0.0.1:8080/v1/audio/transcriptions"
    monkeypatch.setenv("SKD_ASR_BASE_URL", "https://speech.example/v1")
    with pytest.raises(RuntimeError, match="SKD_ASR_API_KEY"):
        transcribe_audio(audio, backend="openai-api")
    monkeypatch.setenv("SKD_ASR_API_KEY", "speech-only")
    assert transcribe_audio(audio, backend="openai-api")["text"] == "fixture"
    assert post.call_args.args[0] == "https://speech.example/v1/audio/transcriptions"
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer speech-only"


def test_download_clip_scopes_credentials_and_hides_command(tmp_path, monkeypatch):
    session = requests.Session()
    session.cookies.set("ids", "private", domain="ids.shanghaitech.edu.cn")
    session.cookies.set("video", "fixture", domain="elrc.shanghaitech.edu.cn", path="/media")
    client = ElrcReplayClient(MagicMock(), session=session)
    client.token = "replay-token"
    monkeypatch.setattr("shutil.which", lambda _: "ffmpeg")
    run = MagicMock()
    monkeypatch.setattr(subprocess, "run", run)
    out = tmp_path / "clip.mp4"
    client.download_clip("https://elrc.shanghaitech.edu.cn/media/one.mp4", out)
    cmd = run.call_args.args[0]
    headers = cmd[cmd.index("-headers") + 1]
    assert "video=fixture" in headers and "replay-token" in headers and "ids=" not in headers
    client.download_clip("https://cdn.example/one.mp4", out)
    cmd = run.call_args.args[0]
    assert "replay-token" not in str(cmd) and "Cookie:" not in str(cmd)
    run.side_effect = subprocess.CalledProcessError(1, ["ffmpeg", "replay-token"])
    with pytest.raises(RuntimeError, match="ffmpeg") as error:
        client.download_clip("https://elrc.shanghaitech.edu.cn/media/one.mp4", out)
    assert "replay-token" not in str(error.value)
