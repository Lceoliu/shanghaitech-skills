"""ShanghaiTech ELRC (cloud recording / course replay) client and ASR helpers."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import date as date_cls
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from skd_login._persistence import dump_session_state, load_session_state, restore_cookies
from skd_login.core import SKDLoginClient

BASE_URL = "https://elrc.shanghaitech.edu.cn"
DEFAULT_REFERER = f"{BASE_URL}/learn/videoreview"

_WEEKDAY_MAP = {
    "1": "周一",
    "mon": "周一",
    "monday": "周一",
    "一": "周一",
    "周一": "周一",
    "星期一": "周一",
    "礼拜一": "周一",
    "2": "周二",
    "tue": "周二",
    "tuesday": "周二",
    "二": "周二",
    "周二": "周二",
    "星期二": "周二",
    "礼拜二": "周二",
    "3": "周三",
    "wed": "周三",
    "wednesday": "周三",
    "三": "周三",
    "周三": "周三",
    "星期三": "周三",
    "礼拜三": "周三",
    "4": "周四",
    "thu": "周四",
    "thursday": "周四",
    "四": "周四",
    "周四": "周四",
    "星期四": "周四",
    "礼拜四": "周四",
    "5": "周五",
    "fri": "周五",
    "friday": "周五",
    "五": "周五",
    "周五": "周五",
    "星期五": "周五",
    "礼拜五": "周五",
    "6": "周六",
    "sat": "周六",
    "saturday": "周六",
    "六": "周六",
    "周六": "周六",
    "星期六": "周六",
    "礼拜六": "周六",
    "7": "周日",
    "sun": "周日",
    "sunday": "周日",
    "日": "周日",
    "天": "周日",
    "周日": "周日",
    "周天": "周日",
    "星期日": "周日",
    "星期天": "周日",
    "礼拜日": "周日",
    "礼拜天": "周日",
}

_CAMERA_LABELS = ("教师近景画面", "教师全景画面", "电脑画面", "板书画面", "学生全景画面", "ppt画面", "课件画面")


def normalize_weekday(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip().lower().removeprefix("上").removeprefix("这").removeprefix("本")
    return _WEEKDAY_MAP.get(cleaned, value.strip())


def parse_duration_seconds(raw: Any) -> float | None:
    """Convert Sobey duration ticks (100ns units when > 1e6) to seconds."""
    if raw is None or raw == "":
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if val <= 0:
        return 0.0
    if val > 1_000_000:
        return round(val / 10_000_000.0, 3)
    return round(val, 3)


def parse_time_to_seconds(value: str | None) -> float | None:
    """Parse HH:MM:SS, MM:SS, or raw seconds string into float seconds."""
    if value is None or not str(value).strip():
        return None
    text = str(value).strip()
    parts = text.split(":")
    try:
        if len(parts) == 1:
            secs = float(parts[0])
        elif len(parts) == 2:
            secs = int(parts[0]) * 60 + float(parts[1])
        elif len(parts) == 3:
            secs = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        else:
            raise ValueError(f"Unsupported timestamp format: {value!r}")
    except ValueError as exc:
        raise ValueError(f"Unsupported timestamp format: {value!r}") from exc
    if secs < 0:
        raise ValueError(f"Timestamp must be non-negative: {value!r}")
    return secs


def format_seconds(seconds: float) -> str:
    total = max(0.0, float(seconds))
    hours = int(total // 3600)
    minutes = int((total % 3600) // 60)
    secs = total % 60
    if secs.is_integer():
        return f"{hours:02d}:{minutes:02d}:{int(secs):02d}"
    return f"{hours:02d}:{minutes:02d}:{secs:06.3f}"


def _extract_camera(video_name: str, fallback: str = "") -> str:
    if fallback:
        return fallback
    for label in _CAMERA_LABELS:
        if label.lower() in video_name.lower():
            return label
    return ""


@dataclass(frozen=True)
class ReplayCourse:
    record_id: int
    course_id: str
    course_name: str
    course_number: str
    serial_number: str
    school_year: str
    semester: str
    has_video: bool
    watch_url: str
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "course_id": self.course_id,
            "course_name": self.course_name,
            "course_number": self.course_number,
            "serial_number": self.serial_number,
            "school_year": self.school_year,
            "semester": self.semester,
            "has_video": self.has_video,
            "watch_url": self.watch_url,
        }


@dataclass(frozen=True)
class ReplayVideo:
    video_id: str
    video_name: str
    camera: str
    schedule_id: str
    start_time: str | None
    end_time: str | None
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "video_id": self.video_id,
            "video_name": self.video_name,
            "camera": self.camera,
            "schedule_id": self.schedule_id,
            "start_time": self.start_time,
            "end_time": self.end_time,
        }


@dataclass(frozen=True)
class ReplaySession:
    week: str
    week_day: str
    week_date: str
    section: str
    watch_url: str
    videos: tuple[ReplayVideo, ...]
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "week": self.week,
            "week_day": self.week_day,
            "week_date": self.week_date,
            "section": self.section,
            "watch_url": self.watch_url,
            "videos": [v.to_dict() for v in self.videos],
        }


@dataclass(frozen=True)
class ReplayVideoDetail:
    video_id: str
    title: str
    camera: str
    stream_url: str | None
    preview_url: str | None
    file_size: int | None
    duration_seconds: float | None
    voice_text_exist: bool
    asr_status: str
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "video_id": self.video_id,
            "title": self.title,
            "camera": self.camera,
            "stream_url": self.stream_url,
            "preview_url": self.preview_url,
            "file_size": self.file_size,
            "duration_seconds": self.duration_seconds,
            "voice_text_exist": self.voice_text_exist,
            "asr_status": self.asr_status,
        }


def select_session(
    sessions: list[ReplaySession],
    *,
    latest: bool = False,
    date: str | None = None,
    weekday: str | None = None,
    week: str | None = None,
    today: str | None = None,
) -> ReplaySession | None:
    """Filter and pick one replay session matching date, weekday, week, or latest."""
    pool = [s for s in sessions if s.videos] or list(sessions)
    if date:
        pool = [s for s in pool if s.week_date == date.strip()]
    if week:
        pool = [s for s in pool if str(s.week) == str(week).strip()]
    if weekday:
        norm_wd = normalize_weekday(weekday)
        pool = [s for s in pool if normalize_weekday(s.week_day) == norm_wd]
    if not pool:
        return None
    if latest or (weekday and not date) or (not date and not week and not weekday):
        cutoff = today or date_cls.today().isoformat()
        past_or_today = [s for s in pool if s.week_date and s.week_date <= cutoff]
        return past_or_today[-1] if past_or_today else pool[-1]
    return pool[-1]


def choose_video(
    session: ReplaySession,
    *,
    camera: str | None = None,
    video_id: str | None = None,
) -> ReplayVideo | None:
    """Choose a camera stream from a replay session."""
    if not session.videos:
        return None
    if video_id:
        for v in session.videos:
            if v.video_id == video_id:
                return v
        return None
    if camera:
        key = camera.casefold()
        for v in session.videos:
            if key in v.camera.casefold() or key in v.video_name.casefold():
                return v
    for preferred in ("教师近景", "教师全景", "电脑画面", "板书画面"):
        for v in session.videos:
            if preferred in v.camera or preferred in v.video_name:
                return v
    return session.videos[0]


def build_ffmpeg_clip_command(
    ffmpeg_bin: str,
    stream_url: str,
    output_path: Path,
    *,
    headers: dict[str, str] | None = None,
    start: str | None = None,
    end: str | None = None,
    audio_only: bool = False,
) -> list[str]:
    """Build ffmpeg command placing -ss before -i for HTTP Range seeking."""
    start_s = parse_time_to_seconds(start)
    end_s = parse_time_to_seconds(end)
    if start_s is not None and end_s is not None and end_s <= start_s:
        raise ValueError(f"end ({end}) must be greater than start ({start})")

    cmd = [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y"]
    if headers:
        header_blob = "".join(f"{k}: {v}\r\n" for k, v in headers.items())
        cmd.extend(["-headers", header_blob])
    if start_s is not None:
        cmd.extend(["-ss", format_seconds(start_s)])
    cmd.extend(["-i", stream_url])
    if end_s is not None:
        if start_s is not None:
            cmd.extend(["-t", format_seconds(end_s - start_s)])
        else:
            cmd.extend(["-t", format_seconds(end_s)])

    if audio_only:
        cmd.extend(["-vn", "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "32k"])
    else:
        cmd.extend(["-c", "copy", "-movflags", "+faststart"])
    cmd.append(str(output_path))
    return cmd


def _format_transcript_markdown(segments: list[dict[str, Any]], fallback_text: str = "") -> str:
    if segments:
        lines = []
        for seg in segments:
            start = format_seconds(float(seg.get("start") or 0.0))
            end = format_seconds(float(seg.get("end") or seg.get("start") or 0.0))
            text = str(seg.get("text") or "").strip()
            if text:
                lines.append(f"- **[{start} - {end}]** {text}")
        if lines:
            return "\n".join(lines)
    return fallback_text.strip()


def transcribe_audio(
    audio_path: str | Path,
    *,
    backend: str = "auto",
    language: str = "zh",
    model: str | None = None,
) -> dict[str, Any]:
    """Run local or OpenAI-compatible ASR on a downloaded audio clip."""
    path = Path(audio_path)
    if not path.is_file():
        raise FileNotFoundError(f"Audio file not found: {path}")
    if backend == "none":
        return {
            "available": False,
            "backend": "none",
            "audio_path": str(path.resolve()),
            "text": "",
            "segments": [],
            "markdown": "",
            "hint": "已跳过 ASR；如需转写可传 --asr-backend faster-whisper、whisper 或 openai-api。",
        }

    chosen = backend
    if chosen == "auto":
        try:
            import faster_whisper  # noqa: F401
            chosen = "faster-whisper"
        except ImportError:
            try:
                import whisper  # noqa: F401
                chosen = "whisper"
            except ImportError:
                return {
                    "available": False,
                    "backend": "none",
                    "audio_path": str(path.resolve()),
                    "text": "",
                    "segments": [],
                    "markdown": "",
                    "hint": (
                        "未检测到本地 Whisper，已保留音频。可安装 faster-whisper 或 openai-whisper。"
                        "仅在获准上传音频后，配置 SKD_ASR_API_KEY 并显式使用 --asr-backend openai-api。"
                    ),
                }

    if chosen == "faster-whisper":
        from faster_whisper import WhisperModel

        wm = WhisperModel(model or "base", device="auto", compute_type="int8")
        seg_iter, _ = wm.transcribe(str(path), language=language)
        segments = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()} for s in seg_iter]
        text = " ".join(s["text"] for s in segments if s["text"])
        return {
            "available": True,
            "backend": "faster-whisper",
            "audio_path": str(path.resolve()),
            "text": text,
            "segments": segments,
            "markdown": _format_transcript_markdown(segments, text),
        }

    if chosen == "whisper":
        import whisper

        wm = whisper.load_model(model or "base")
        res = wm.transcribe(str(path), language=language)
        segments = [
            {"start": round(float(s["start"]), 2), "end": round(float(s["end"]), 2), "text": str(s["text"]).strip()}
            for s in (res.get("segments") or [])
        ]
        text = str(res.get("text") or "").strip()
        return {
            "available": True,
            "backend": "whisper",
            "audio_path": str(path.resolve()),
            "text": text,
            "segments": segments,
            "markdown": _format_transcript_markdown(segments, text),
        }

    if chosen == "openai-api":
        # A GenAI child process has a loopback-only OpenAI key; keep key and URL together.
        prefix = "SKD_ASR" if os.getenv("SKD_ASR_API_KEY") or os.getenv("SKD_ASR_BASE_URL") else "OPENAI"
        api_key = os.getenv(f"{prefix}_API_KEY")
        if not api_key:
            raise RuntimeError(f"Missing {prefix}_API_KEY for openai-api ASR backend.")
        base_url = (os.getenv(f"{prefix}_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        model_name = model or os.environ.get("SKD_ASR_MODEL") or "whisper-1"
        endpoint = f"{base_url}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {api_key}"}

        size_limit = 20 * 1024 * 1024
        if path.stat().st_size <= size_limit:
            chunks = [(0.0, path)]
            temp_dir = None
        else:
            ffmpeg_bin = shutil.which("ffmpeg")
            if not ffmpeg_bin:
                raise RuntimeError("Audio > 20 MB requires ffmpeg to split into 10-minute chunks.")
            temp_dir = tempfile.TemporaryDirectory(prefix="skd_asr_")
            pattern = Path(temp_dir.name) / "chunk_%03d.mp3"
            subprocess.run(
                [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-i", str(path),
                 "-f", "segment", "-segment_time", "600", "-c", "copy", str(pattern)],
                check=True,
            )
            chunks = [(idx * 600.0, p) for idx, p in enumerate(sorted(Path(temp_dir.name).glob("chunk_*.mp3")))]

        try:
            all_segments: list[dict[str, Any]] = []
            text_parts: list[str] = []
            for offset, chunk_path in chunks:
                with chunk_path.open("rb") as fh:
                    resp = requests.post(
                        endpoint,
                        headers=headers,
                        files={"file": (chunk_path.name, fh, "audio/mpeg")},
                        data={"model": model_name, "language": language, "response_format": "verbose_json"},
                        timeout=180,
                    )
                resp.raise_for_status()
                payload = resp.json()
                t = str(payload.get("text") or "").strip()
                if t:
                    text_parts.append(t)
                for seg in payload.get("segments") or []:
                    all_segments.append(
                        {
                            "start": round(offset + float(seg.get("start") or 0.0), 2),
                            "end": round(offset + float(seg.get("end") or 0.0), 2),
                            "text": str(seg.get("text") or "").strip(),
                        }
                    )
            full_text = " ".join(text_parts)
            return {
                "available": True,
                "backend": "openai-api",
                "audio_path": str(path.resolve()),
                "text": full_text,
                "segments": all_segments,
                "markdown": _format_transcript_markdown(all_segments, full_text),
            }
        finally:
            if temp_dir is not None:
                temp_dir.cleanup()

    raise ValueError(f"Unsupported ASR backend: {backend!r}")


class ElrcReplayClient:
    """Read-only client for ShanghaiTech ELRC course replays."""

    def __init__(
        self,
        cas_client: SKDLoginClient,
        *,
        session_state_path: str | Path | None = None,
        session: requests.Session | None = None,
        no_proxy: bool = True,
        timeout: float = 20.0,
    ) -> None:
        self.cas_client = cas_client
        self.no_proxy = no_proxy
        self.timeout = timeout
        self.session_state_path = Path(session_state_path) if session_state_path else None
        self.session = session if session is not None else requests.Session()
        self.session.trust_env = not no_proxy
        self.cas_client.session.trust_env = not no_proxy
        self.token: str | None = None

    def _auth_headers(self) -> dict[str, str]:
        headers = {"Referer": DEFAULT_REFERER}
        if self.token:
            headers["sobeyhive-http-token"] = self.token
            headers["token"] = self.token
        return headers

    def _check_user(self) -> bool:
        try:
            resp = self.session.get(
                f"{BASE_URL}/unifiedplatform/v1/user/current",
                timeout=self.timeout,
            )
            if resp.status_code != 200 or "json" not in resp.headers.get("Content-Type", ""):
                return False
            data = resp.json()
            return bool((data.get("extendMessage") or {}).get("userCode"))
        except (requests.RequestException, ValueError):
            return False

    def authenticate(self) -> None:
        if self.session_state_path and self.session_state_path.exists():
            self.session.cookies.update(restore_cookies(load_session_state(self.session_state_path)))
        if not self._check_user():
            self.cas_client.session.cookies.update(self.session.cookies)
            if not self.cas_client.restore_or_login():
                raise RuntimeError("ShanghaiTech CAS login failed; run 'python -m skd_login.accounts setup'.")
            self.session.cookies.update(self.cas_client.session.cookies)
            self.session.get(
                f"{BASE_URL}/unifiedlogin/v1/loginmanage/login/direction",
                allow_redirects=True,
                timeout=self.timeout,
            )
            if not self._check_user():
                raise RuntimeError("ELRC CAS SSO failed to establish an authenticated session.")
        tok_resp = self.session.get(f"{BASE_URL}/unifiedplatform/v1/user/token", timeout=self.timeout)
        tok_resp.raise_for_status()
        tok_payload = tok_resp.json()
        token = (tok_payload.get("data") or {}).get("data")
        if not token:
            raise RuntimeError("ELRC did not return a user token.")
        self.token = str(token)
        if self.session_state_path:
            dump_session_state(self.session_state_path, self.session.cookies)

    def list_courses(self, *, query: str | None = None, semester: str | None = None) -> list[ReplayCourse]:
        results: list[ReplayCourse] = []
        page = 1
        while True:
            resp = self.session.get(
                f"{BASE_URL}/learn/v1/course/video/review/have/role",
                params={"page": page, "size": 50},
                headers=self._auth_headers(),
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json().get("data") or {}
            rows = data.get("results") or []
            for row in rows:
                sy = str(row.get("schoolYear") or "")
                sem = str(row.get("semester") or "")
                cid = str(row.get("courseId") or "")
                rid = int(row.get("id") or 0)
                watch_url = (
                    f"{BASE_URL}/learn/videoreview/{quote(cid, safe='')}"
                    f"?id={rid}&schoolYear={quote(sy, safe='')}&semester={quote(sem, safe='')}"
                )
                results.append(
                    ReplayCourse(
                        record_id=rid,
                        course_id=cid,
                        course_name=str(row.get("courseName") or ""),
                        course_number=str(row.get("courseNumber") or ""),
                        serial_number=str(row.get("serialNumber") or ""),
                        school_year=sy,
                        semester=sem,
                        has_video=bool(row.get("hasVideo")),
                        watch_url=watch_url,
                        raw=row,
                    )
                )
            total = int(data.get("total") or 0)
            if not rows or page * 50 >= total:
                break
            page += 1

        if query:
            q = query.casefold()
            results = [
                c for c in results
                if q in f"{c.course_name} {c.course_number} {c.serial_number}".casefold()
            ]
        if semester:
            s = semester.casefold()
            results = [
                c for c in results
                if s in f"{c.school_year} {c.semester} {c.school_year}-{c.semester}".casefold()
            ]
        return results

    def list_sessions(
        self,
        course_id: str,
        record_id: int,
        *,
        watch_url: str | None = None,
    ) -> list[ReplaySession]:
        resp = self.session.get(
            f"{BASE_URL}/learn/v1/course/recording/video/info",
            params={"courseId": course_id, "id": record_id},
            headers=self._auth_headers(),
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json().get("data") or {}
        base_watch = watch_url or f"{BASE_URL}/learn/videoreview/{quote(course_id, safe='')}?id={record_id}"
        sessions: list[ReplaySession] = []
        for week_block in data.get("recordingVideoInfoShows") or []:
            week = str(week_block.get("week") or "")
            for item in week_block.get("recordInfoDetailList") or []:
                videos: list[ReplayVideo] = []
                for v in item.get("videoInfoList") or []:
                    vname = str(v.get("videoName") or "")
                    videos.append(
                        ReplayVideo(
                            video_id=str(v.get("videoId") or ""),
                            video_name=vname,
                            camera=_extract_camera(vname, str(v.get("seat") or "")),
                            schedule_id=str(v.get("scheduleId") or ""),
                            start_time=v.get("startTime"),
                            end_time=v.get("endTime"),
                            raw=v,
                        )
                    )
                sessions.append(
                    ReplaySession(
                        week=week,
                        week_day=str(item.get("weekDay") or ""),
                        week_date=str(item.get("weekDate") or ""),
                        section=str(item.get("section") or item.get("realSection") or ""),
                        watch_url=base_watch,
                        videos=tuple(videos),
                        raw=item,
                    )
                )
        sessions.sort(key=lambda s: (s.week_date or "", s.section or ""))
        return sessions

    def get_video_detail(self, video_id: str) -> ReplayVideoDetail:
        resp = self.session.get(
            f"{BASE_URL}/rman/v1/entity/base/{quote(video_id, safe='')}",
            params={"isSysAuth": "true"},
            headers=self._auth_headers(),
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json().get("data") or {}
        stream_url = None
        preview_url = None
        file_size = None
        duration_seconds = None
        for group in data.get("fileGroups") or []:
            items = group.get("fileItems") or []
            if not items:
                continue
            item = items[0]
            fp = str(item.get("filePath") or item.get("displayPath") or "")
            if fp and not fp.startswith(("http://", "https://")):
                fp = f"{BASE_URL}{fp}"
            if group.get("typeCode") == "sourcefile":
                stream_url = fp or stream_url
                file_size = int(item["fileSize"]) if item.get("fileSize") is not None else file_size
                duration_seconds = parse_duration_seconds(item.get("duration")) or duration_seconds
            elif group.get("typeCode") == "previewfile":
                preview_url = fp or preview_url
                if stream_url is None and fp:
                    stream_url = fp
                if file_size is None and item.get("fileSize") is not None:
                    file_size = int(item["fileSize"])
                if duration_seconds is None:
                    duration_seconds = parse_duration_seconds(item.get("duration"))

        return ReplayVideoDetail(
            video_id=video_id,
            title=str(data.get("entityName") or ""),
            camera=str(data.get("seat") or ""),
            stream_url=stream_url,
            preview_url=preview_url,
            file_size=file_size,
            duration_seconds=duration_seconds,
            voice_text_exist=bool(data.get("voice_text_exist")),
            asr_status=str(data.get("asr_status") or "0"),
            raw=data,
        )

    def fetch_builtin_transcript(self, video_id: str, *, detail: ReplayVideoDetail | None = None) -> dict[str, Any]:
        if detail is None:
            detail = self.get_video_detail(video_id)
        vt_data: Any = []
        try:
            r_vt = self.session.get(
                f"{BASE_URL}/learn/v1/homepage/video/text",
                params={"videoId": video_id},
                headers=self._auth_headers(),
                timeout=self.timeout,
            )
            if r_vt.status_code == 200:
                vt_data = r_vt.json().get("data") or []
        except (requests.RequestException, ValueError):
            pass

        kw_data: dict[str, Any] = {}
        try:
            r_kw = self.session.get(
                f"{BASE_URL}/learn/v1/homepage/course/keywordAndAbstract",
                params={"videoId": video_id},
                headers=self._auth_headers(),
                timeout=self.timeout,
            )
            if r_kw.status_code == 200:
                kw_data = r_kw.json().get("data") or {}
        except (requests.RequestException, ValueError):
            pass

        summary_data: Any = []
        try:
            r_sum = self.session.get(
                f"{BASE_URL}/rman/v1/intelligent/select/knowledge/summary",
                params={"contentId": video_id},
                headers=self._auth_headers(),
                timeout=self.timeout,
            )
            if r_sum.status_code == 200:
                summary_data = r_sum.json().get("data") or []
        except (requests.RequestException, ValueError):
            pass

        segments: list[dict[str, Any]] = []
        text_parts: list[str] = []
        if isinstance(vt_data, list):
            for entry in vt_data:
                if not isinstance(entry, dict):
                    continue
                t = str(entry.get("text") or entry.get("content") or "").strip()
                if not t:
                    continue
                st = float(entry.get("startTime") or entry.get("start") or 0.0)
                ed = float(entry.get("endTime") or entry.get("end") or st)
                segments.append({"start": st, "end": ed, "text": t})
                text_parts.append(t)

        available = bool(segments or detail.voice_text_exist or kw_data.get("description") or summary_data)
        return {
            "available": available,
            "source": "elrc_builtin" if available else "none",
            "video_id": video_id,
            "voice_text_exist": detail.voice_text_exist,
            "asr_status": detail.asr_status,
            "text": " ".join(text_parts),
            "segments": segments,
            "markdown": _format_transcript_markdown(segments, " ".join(text_parts)),
            "keywords": kw_data.get("keyword"),
            "abstract": kw_data.get("description"),
            "summary": summary_data,
        }

    def ffmpeg_headers(self, stream_url: str) -> dict[str, str]:
        headers = {"Referer": DEFAULT_REFERER}
        if not stream_url.startswith(BASE_URL + "/"):
            return headers
        request = requests.Request("GET", stream_url).prepare()
        cookie_str = requests.cookies.get_cookie_header(self.session.cookies, request)
        if cookie_str:
            headers["Cookie"] = cookie_str
        if self.token:
            headers["sobeyhive-http-token"] = self.token
        return headers

    def download_clip(
        self,
        stream_url: str,
        output_path: str | Path,
        *,
        start: str | None = None,
        end: str | None = None,
        audio_only: bool = False,
    ) -> Path:
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise RuntimeError("ffmpeg is required for replay clipping/audio extraction.")
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        cmd = build_ffmpeg_clip_command(
            ffmpeg_bin,
            stream_url,
            out,
            headers=self.ffmpeg_headers(stream_url),
            start=start,
            end=end,
            audio_only=audio_only,
        )
        try:
            subprocess.run(cmd, check=True)
        except subprocess.CalledProcessError as error:
            # CalledProcessError would expose the entire authenticated command line.
            raise RuntimeError(f"ffmpeg exited with status {error.returncode}") from None
        return out

    def close(self) -> None:
        self.session.close()
