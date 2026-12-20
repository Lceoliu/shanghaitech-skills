"""Offline unit tests for skd_login_components.replay (ELRC course replay)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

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


def test_transcribe_audio_none_and_auto_fallback(tmp_path: Path, monkeypatch):
    audio = tmp_path / "sample.mp3"
    audio.write_bytes(b"fake")
    res_none = transcribe_audio(audio, backend="none")
    assert res_none["available"] is False and res_none["backend"] == "none"

    monkeypatch.delenv("SKD_ASR_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    res_auto = transcribe_audio(audio, backend="auto")
    assert "audio_path" in res_auto
