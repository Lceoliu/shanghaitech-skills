"""CLI for ShanghaiTech ELRC course replays, interval clipping, and ASR transcripts."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from skd_login.core import SKDLoginClient
from skd_login_components.replay import (
    ElrcReplayClient,
    ReplayCourse,
    choose_video,
    select_session,
    transcribe_audio,
)


def _resolve_course(client: ElrcReplayClient, args: argparse.Namespace) -> ReplayCourse | dict[str, Any]:
    if args.course_id and args.record_id is not None:
        return ReplayCourse(
            record_id=args.record_id,
            course_id=args.course_id,
            course_name="",
            course_number="",
            serial_number="",
            school_year="",
            semester="",
            has_video=True,
            watch_url=f"https://elrc.shanghaitech.edu.cn/learn/videoreview/{args.course_id}?id={args.record_id}",
        )
    if not args.course_query:
        raise ValueError("Provide --course-query or both --course-id and --record-id.")
    matches = client.list_courses(query=args.course_query, semester=args.semester)
    if not matches:
        raise ValueError(f"No replay course matched query: {args.course_query!r}")
    if len(matches) > 1:
        # Prefer exact serial/code/name match when unambiguous
        exact = [
            c for c in matches
            if args.course_query.casefold() in {c.course_name.casefold(), c.course_number.casefold(), c.serial_number.casefold()}
        ]
        if len(exact) == 1:
            return exact[0]
        return {"status": "ambiguous", "courses": [c.to_dict() for c in matches]}
    return matches[0]


def _add_course_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--course-query", help="Course name, course code, or serial number")
    parser.add_argument("--course-id", help="ELRC courseId")
    parser.add_argument("--record-id", type=int, help="ELRC replay record id")
    parser.add_argument("--semester", help="Filter by school year or semester (e.g. 2026-2027 or 秋季)")


def _add_session_select_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--latest", action="store_true", help="Select the most recent replay session")
    parser.add_argument("--date", help="Select session by date (YYYY-MM-DD)")
    parser.add_argument("--weekday", help="Select session by weekday (e.g. 周三, Wednesday)")
    parser.add_argument("--week", help="Select session by teaching week number")


def _emit(payload: dict[str, Any], output_file: str | None = None) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if output_file:
        path = Path(output_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
        print(json.dumps({"output": str(path.resolve())}, ensure_ascii=False))
    else:
        print(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session-state", help="Optional path to reuse CAS/ELRC cookies")
    parser.add_argument("--use-system-proxy", action="store_true", help="Use HTTP proxy env vars instead of direct connect")
    sub = parser.add_subparsers(dest="command", required=True)

    p_courses = sub.add_parser("courses", help="List accessible replay courses")
    p_courses.add_argument("--query")
    p_courses.add_argument("--semester")

    p_sessions = sub.add_parser("sessions", help="List or select replay sessions and watch URLs")
    _add_course_args(p_sessions)
    _add_session_select_args(p_sessions)

    p_dl = sub.add_parser("download", help="Download a replay clip or compact audio track via ffmpeg Range seek")
    _add_course_args(p_dl)
    _add_session_select_args(p_dl)
    p_dl.add_argument("--video-id", help="Explicit camera videoId")
    p_dl.add_argument("--camera", help="Preferred camera angle substring (e.g. 教师近景, 电脑画面)")
    p_dl.add_argument("--start", help="Start timestamp (HH:MM:SS or MM:SS)")
    p_dl.add_argument("--end", help="End timestamp (HH:MM:SS or MM:SS)")
    p_dl.add_argument("--audio-only", action="store_true", help="Extract compact 16kHz mono MP3 audio")
    p_dl.add_argument("--output", required=True, help="Output .mp4 or .mp3 path")

    p_tr = sub.add_parser("transcript", help="Fetch built-in ELRC transcript/summary, or download audio + run ASR")
    _add_course_args(p_tr)
    _add_session_select_args(p_tr)
    p_tr.add_argument("--video-id", help="Explicit camera videoId")
    p_tr.add_argument("--camera", help="Preferred camera angle substring")
    p_tr.add_argument("--start", help="Start timestamp (HH:MM:SS or MM:SS)")
    p_tr.add_argument("--end", help="End timestamp (HH:MM:SS or MM:SS)")
    p_tr.add_argument(
        "--asr-backend",
        choices=("auto", "none", "faster-whisper", "whisper", "openai-api"),
        default="auto",
    )
    p_tr.add_argument("--language", default="zh")
    p_tr.add_argument("--model", help="Whisper or API model name")
    p_tr.add_argument("--force-asr", action="store_true", help="Run ASR even if ELRC reports built-in text")
    p_tr.add_argument("--audio-output", help="Where to save extracted audio clip when ASR runs")
    p_tr.add_argument("--output", help="Optional JSON output path")

    args = parser.parse_args(argv)
    cas = SKDLoginClient(timeout=20)
    client = ElrcReplayClient(
        cas,
        session_state_path=args.session_state,
        no_proxy=not args.use_system_proxy,
        timeout=20,
    )
    try:
        client.authenticate()
        if args.command == "courses":
            courses = client.list_courses(query=args.query, semester=args.semester)
            _emit({"count": len(courses), "courses": [c.to_dict() for c in courses]})
            return 0

        resolved = _resolve_course(client, args)
        if isinstance(resolved, dict):
            _emit(resolved)
            return 0

        sessions = client.list_sessions(resolved.course_id, resolved.record_id, watch_url=resolved.watch_url)
        if args.command == "sessions":
            if args.latest or args.date or args.weekday or args.week:
                picked = select_session(
                    sessions,
                    latest=args.latest,
                    date=args.date,
                    weekday=args.weekday,
                    week=args.week,
                )
                _emit({
                    "status": "ok" if picked else "not_found",
                    "course": resolved.to_dict(),
                    "session": picked.to_dict() if picked else None,
                })
                return 0 if picked else 3
            _emit({
                "status": "ok",
                "course": resolved.to_dict(),
                "count": len(sessions),
                "sessions": [s.to_dict() for s in sessions],
            })
            return 0

        picked = select_session(
            sessions,
            latest=args.latest,
            date=args.date,
            weekday=args.weekday,
            week=args.week,
        )
        if picked is None:
            _emit({"status": "not_found", "message": "No replay session matched the requested filter."})
            return 3
        video = choose_video(picked, camera=args.camera, video_id=args.video_id)
        if video is None:
            _emit({"status": "not_found", "message": "Selected replay session has no published video streams."})
            return 3
        detail = client.get_video_detail(video.video_id)
        builtin = None
        if args.command == "transcript" and not args.force_asr:
            builtin = client.fetch_builtin_transcript(video.video_id, detail=detail)
        if builtin and builtin.get("available"):
            _emit(
                {
                    "status": "ok",
                    "course": resolved.to_dict(),
                    "session_date": picked.week_date,
                    "section": picked.section,
                    "watch_url": picked.watch_url,
                    "video": detail.to_dict(),
                    "transcript": builtin,
                },
                args.output,
            )
            return 0

        if not detail.stream_url:
            raise RuntimeError(f"ELRC did not return a playable stream URL for video {video.video_id}.")

        if args.command == "download":
            out = client.download_clip(
                detail.stream_url,
                args.output,
                start=args.start,
                end=args.end,
                audio_only=args.audio_only,
            )
            _emit({
                "status": "ok",
                "course": resolved.to_dict(),
                "session_date": picked.week_date,
                "section": picked.section,
                "watch_url": picked.watch_url,
                "video": detail.to_dict(),
                "output": str(out.resolve()),
                "bytes": out.stat().st_size,
                "audio_only": args.audio_only,
            })
            return 0

        audio_target = Path(args.audio_output) if args.audio_output else Path(f"{video.video_id}.mp3")
        out_audio = client.download_clip(
            detail.stream_url,
            audio_target,
            start=args.start,
            end=args.end,
            audio_only=True,
        )
        asr = transcribe_audio(
            out_audio,
            backend=args.asr_backend,
            language=args.language,
            model=args.model,
        )
        _emit(
            {
                "status": "ok",
                "course": resolved.to_dict(),
                "session_date": picked.week_date,
                "section": picked.section,
                "watch_url": picked.watch_url,
                "video": detail.to_dict(),
                "builtin_checked": builtin is not None,
                "builtin_available": False,
                "transcript": asr,
            },
            args.output,
        )
        return 0
    finally:
        client.close()
        cas.close()


if __name__ == "__main__":
    raise SystemExit(main())
