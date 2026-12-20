"""E云课堂 student APIs, with separate read, start and submission operations."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
import mimetypes
from pathlib import Path
import re
from typing import Any, Mapping
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from skd_login.core import SKDLoginClient
from skd_login._persistence import dump_session_state, load_session_state, restore_cookies

BASE_URL = "https://ecourse.shanghaitech.edu.cn"
SHANGHAI = timezone(timedelta(hours=8), "Asia/Shanghai")
PROPOSAL_SCHEMA = "skd-ecourse-submission-v1"


class ConfirmationRequired(ValueError):
    """The caller has not received approval for this particular write action."""


def require_confirmation(confirmed: bool) -> None:
    if not confirmed:
        raise ConfirmationRequired("User confirmation is required before this action.")


def homework_proposal(
    activity_id: int, *, comment: str, upload_ids: list[int] | None = None,
    draft: bool = False, submission_id: int | None = None,
    mode: str = "normal", multiple_choice_title: str | None = None,
) -> dict[str, Any]:
    """Build a local review artifact; does not authenticate or submit anything."""
    payload: dict[str, Any] = {
        "comment": comment, "uploads": upload_ids or [], "slides": [],
        "is_draft": draft, "mode": mode, "other_resources": [],
        "uploads_in_rich_text": [],
    }
    if mode == "multiple":
        if multiple_choice_title is None:
            raise ValueError("multiple_choice_title is required for multiple mode.")
        payload["multiple_choice_title"] = multiple_choice_title
    elif mode != "normal":
        raise ValueError("mode must be normal or multiple.")
    if submission_id is not None:
        payload["submission_id"] = submission_id
    return {
        "schema": PROPOSAL_SCHEMA, "kind": "homework", "target_id": activity_id,
        "method": "PUT" if submission_id is not None else "POST", "payload": payload,
    }


def _subject_answers(
    subjects: list[dict[str, Any]], answers: Mapping[str, Any], parent_id: int | None = None,
) -> list[dict[str, Any]]:
    result = []
    for subject in subjects:
        kind = subject["type"]
        sid = subject["id"]
        if kind in {"matching", "cloze", "analysis", "media"}:
            result.extend(_subject_answers(subject["sub_subjects"], answers, sid))
            continue
        if kind == "text":
            continue
        answer = answers.get(str(sid))
        item: dict[str, Any] = {"subject_id": sid}
        if parent_id is not None or subject.get("parent_id"):
            item["parent_id"] = parent_id if parent_id is not None else subject["parent_id"]
        if kind in {"single_selection", "true_or_false", "multiple_selection"}:
            ids = [] if answer is None else (answer if isinstance(answer, list) else [answer])
            ids = [int(value) for value in ids]
            if kind != "multiple_selection" and len(ids) > 1:
                raise ValueError(f"Subject {sid} accepts only one option.")
            option_ids = {int(option["id"]) for option in subject["options"]}
            if not set(ids) <= option_ids:
                raise ValueError(f"Unknown option id for subject {sid}.")
            item["answer_option_ids"] = ids
            if kind != "multiple_selection":
                item["subject_updated_at"] = subject.get("last_updated_at")
        elif kind == "short_answer":
            if isinstance(answer, dict):
                item.update(answer=answer["answer"], attachments=answer.get("attachments", []))
            else:
                item.update(answer=answer or "", attachments=[])
        elif kind == "fill_in_blank":
            item["answers"] = answer if answer is not None else []
        elif kind == "paragraph_desc":
            item["answer"] = ""
        else:
            raise NotImplementedError(f"Unsupported question type: {kind}")
        result.append(item)
    return result


def quiz_proposal(
    attempt: dict[str, Any], answers: Mapping[str, Any], *, explanation: str = "",
) -> dict[str, Any]:
    """Turn agent-generated answers into the site's literal submission format."""
    subjects = _subject_answers(attempt["paper"]["subjects"], answers)
    ids = {str(item["subject_id"]) for item in subjects}
    if set(answers) - ids:
        raise ValueError("Answers contain question ids not present in this paper.")
    answered = sum(
        bool(item.get("answer_option_ids") or item.get("answer") or item.get("answers")
             or item.get("attachments")) for item in subjects
    )
    storage = attempt["submission"]
    return {
        "schema": PROPOSAL_SCHEMA, "kind": "quiz", "target_id": attempt["exam_id"],
        "method": "POST", "review": {"answers": dict(answers), "explanation": explanation},
        "payload": {
            "exam_paper_instance_id": attempt["paper"]["exam_paper_instance_id"],
            "exam_submission_id": storage["id"], "subjects": subjects,
            "progress": {"answered_num": answered, "total_subjects": len(subjects)},
            "reason": "user",
        },
    }


def _local_time(value: str | None) -> str | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(f"Platform timestamp has no timezone: {value}")
    return parsed.astimezone(SHANGHAI).isoformat()


def _availability(item: dict[str, Any]) -> str:
    if item.get("is_closed") is True:
        return "closed"
    state = item.get("is_in_progress", item.get("is_started"))
    return "open" if state is True else "not_open" if state is False else "unknown"


def snapshot_changes(previous: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """Compare semantic state, not export times or hashes."""
    old = {item["key"]: item for item in previous["items"]}
    new = {item["key"]: item for item in current["items"]}
    return {
        "new": [item for key, item in new.items() if key not in old],
        "changed": [
            {"before": old[key], "after": item} for key, item in new.items()
            if key in old and item != old[key]
        ],
        "removed": [item for key, item in old.items() if key not in new],
    }


def _strip_html_preview(value: str | None, limit: int = 200) -> str:
    if not value:
        return ""
    text = BeautifulSoup(str(value), "html.parser").get_text(" ", strip=True)
    return text[:limit]


def summarize_watch_changes(
    previous: dict[str, Any] | None,
    current: dict[str, Any],
    *,
    kinds: set[str] | None = None,
) -> dict[str, Any]:
    """Summarize semantic ecourse changes for read-only scheduled monitoring."""
    allowed = kinds or {"quiz", "homework", "bulletin"}
    monitored = [item for item in current["items"] if item["kind"] in allowed]
    current_open_quizzes = [
        item for item in monitored
        if item.get("kind") == "quiz" and item.get("availability") == "open"
    ]
    if previous is None:
        quiz_summary = f"，当前开放小测 {len(current_open_quizzes)} 项" if "quiz" in allowed else ""
        return {
            "initialized": True,
            "has_changes": False,
            "kinds": sorted(allowed),
            "new_quizzes": [],
            "newly_opened_quizzes": [],
            "new_homework": [],
            "new_bulletins": [],
            "current_open_quizzes": current_open_quizzes,
            "summary": f"已初始化监测基线（共 {len(monitored)} 项{quiz_summary}）。",
        }

    diff = snapshot_changes(previous, current)
    new_items = [item for item in diff["new"] if item.get("kind") in allowed]
    changed_items = [entry for entry in diff["changed"] if entry["after"].get("kind") in allowed]
    new_quizzes = [item for item in new_items if item.get("kind") == "quiz"]
    newly_opened_quizzes = [
        entry["after"] for entry in changed_items
        if entry["after"].get("kind") == "quiz"
        and entry["before"].get("availability") != "open"
        and entry["after"].get("availability") == "open"
    ]
    new_homework = [item for item in new_items if item.get("kind") == "homework"]
    new_bulletins = [item for item in new_items if item.get("kind") == "bulletin"]

    parts = []
    if new_quizzes:
        parts.append(f"新发布小测 {len(new_quizzes)} 项")
    if newly_opened_quizzes:
        parts.append(f"新开放小测 {len(newly_opened_quizzes)} 项")
    if new_homework:
        parts.append(f"新发布作业 {len(new_homework)} 项")
    if new_bulletins:
        parts.append(f"新公告 {len(new_bulletins)} 条")
    has_changes = bool(parts)
    return {
        "initialized": False,
        "has_changes": has_changes,
        "kinds": sorted(allowed),
        "new_quizzes": new_quizzes,
        "newly_opened_quizzes": newly_opened_quizzes,
        "new_homework": new_homework,
        "new_bulletins": new_bulletins,
        "current_open_quizzes": current_open_quizzes,
        "summary": "发现变化：" + "、".join(parts) + "。" if has_changes else "无新变化。",
    }


class EcourseClient:
    """Reuse CAS credentials/cookies without the core's ecourse-rejected Origin header."""

    def __init__(
        self, client: SKDLoginClient, *, session_state_path: str | Path | None = None,
        session: requests.Session | None = None,
    ) -> None:
        self.client = client
        self.session = session if session is not None else requests.Session()
        self.session.cookies.update(client.session.cookies)
        self.session_state_path = Path(session_state_path) if session_state_path else None
        self.timeout = client.timeout
        self.user_id: int | None = None

    def authenticate(self) -> None:
        if self.session_state_path and self.session_state_path.exists():
            self.session.cookies.update(restore_cookies(load_session_state(self.session_state_path)))
        page = self.session.get(f"{BASE_URL}/user/index#/", timeout=self.timeout)
        if urlsplit(page.url).hostname != urlsplit(BASE_URL).hostname:
            self.client.session.cookies.update(self.session.cookies)
            if not self.client.restore_or_login():
                raise RuntimeError("ShanghaiTech CAS login failed; stop instead of retrying.")
            self.session.cookies.update(self.client.session.cookies)
            page = self.session.get(f"{BASE_URL}/user/index#/", timeout=self.timeout)
        page.raise_for_status()
        soup = BeautifulSoup(page.text, "html.parser")
        scripts = "\n".join(tag.get_text() for tag in soup.find_all("script", src=False))
        match = re.search(r"\bglobalData\s*=\s*\{\s*user\s*:\s*\{\s*id\s*:\s*(\d+)", scripts)
        if not match:
            raise RuntimeError("ecourse did not return an authenticated student page.")
        self.user_id = int(match.group(1))
        if self.session_state_path:
            dump_session_state(self.session_state_path, self.session.cookies)

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self.session.request(method, f"{BASE_URL}{path}", timeout=self.timeout, **kwargs)
        response.raise_for_status()
        if "json" not in response.headers.get("Content-Type", ""):
            raise RuntimeError("Expected API JSON; the ecourse session may have expired.")
        return response.json()

    def _paged(self, method: str, path: str, key: str, **kwargs: Any) -> list[dict[str, Any]]:
        result = []
        page = 1
        while True:
            argument = "json" if method == "POST" else "params"
            values = dict(kwargs, page=page, page_size=100)
            data = self._request(method, path, **{argument: values})
            result.extend(data[key])
            if page >= data["pages"]:
                return result
            page += 1

    def courses(self, *, query: str | None = None, semester: str | None = None) -> list[dict[str, Any]]:
        courses = self._paged("POST", "/api/my-courses", "courses", fields="", conditions={})
        if query:
            courses = [c for c in courses if query.casefold() in f"{c['name']} {c['course_code']}".casefold()]
        if semester:
            courses = [c for c in courses if semester in {str(c["semester"]["id"]), c["semester"]["code"], c["semester"]["name"]}]
        return courses

    def modules(self, course_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/api/courses/{course_id}/modules")["modules"]

    def activities(self, course_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/api/courses/{course_id}/activities")["activities"]

    def bulletins(self, course_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/api/courses/{course_id}/bulletins")["bulletins"]

    def enrollments(self, course_id: int, *, role: str | None = None) -> list[dict[str, Any]]:
        raw_list = self._request("GET", f"/api/course/{course_id}/enrollments")["enrollments"]
        members: list[dict[str, Any]] = []
        for entry in raw_list:
            user = entry.get("user") or {}
            roles = list(entry.get("roles") or [])
            if role and role != "all" and role not in roles:
                continue
            members.append(
                {
                    "enrollment_id": entry.get("id"),
                    "user_id": entry.get("user_id") or user.get("id"),
                    "name": user.get("name"),
                    "user_no": user.get("user_no"),
                    "email": user.get("email"),
                    "roles": roles,
                    "comment": user.get("comment"),
                }
            )
        return members

    def watch_snapshot(
        self,
        *,
        course_ids: list[int] | None = None,
        query: str | None = None,
        semester: str | None = None,
        include_submitted: bool = False,
        include_bulletins: bool = True,
    ) -> dict[str, Any]:
        snapshot = self.scan(
            course_ids=course_ids,
            query=query,
            semester=semester,
            include_submitted=include_submitted,
        )
        if include_bulletins and snapshot["course_ids"]:
            courses_by_id = {c["id"]: c for c in self.courses(query=query, semester=semester)}
            for cid in snapshot["course_ids"]:
                course_name = (courses_by_id.get(cid) or {}).get("name", "")
                for b in self.bulletins(cid):
                    bid = b.get("id")
                    snapshot["items"].append(
                        {
                            "key": f"bulletin:{cid}:{bid}",
                            "kind": "bulletin",
                            "id": bid,
                            "course_id": cid,
                            "course_name": course_name,
                            "title": b.get("title"),
                            "due": None,
                            "created_at": _local_time(b.get("created_at")),
                            "content_preview": _strip_html_preview(b.get("content")),
                            "url": f"{BASE_URL}/course/{cid}/bulletin",
                        }
                    )
        return snapshot

    def homework(self, course_id: int) -> list[dict[str, Any]]:
        return self._paged("GET", f"/api/courses/{course_id}/homework-activities", "homework_activities")

    def activity(self, activity_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/activities/{activity_id}")

    def homework_submissions(self, activity_id: int, *, group_id: int | None = None) -> list[dict[str, Any]]:
        owner = f"groups/{group_id}" if group_id is not None else f"students/{self.user_id}"
        return self._request("GET", f"/api/activities/{activity_id}/{owner}/submission_list")["list"]

    def quizzes(self, course_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/api/courses/{course_id}/exams")["exams"]

    def quiz(self, exam_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/exams/{exam_id}")

    def quiz_submissions(self, exam_id: int) -> dict[str, Any]:
        response = self.session.request("GET", f"{BASE_URL}/api/exams/{exam_id}/submissions", timeout=self.timeout)
        if response.status_code == 404 and response.json().get("message") == "You have not taken this exam and submitted yet.":
            return {"submissions": [], "status": "not_submitted", "message": response.json()["message"]}
        response.raise_for_status()
        return response.json()

    def quiz_storage(self, exam_id: int) -> dict[str, Any] | None:
        response = self.session.request("GET", f"{BASE_URL}/api/exams/{exam_id}/submissions/storage", timeout=self.timeout)
        if response.status_code == 404:
            return None  # Observed platform contract: no existing attempt.
        response.raise_for_status()
        return response.json()

    def scan(
        self, *, course_ids: list[int] | None = None, query: str | None = None,
        semester: str | None = None, include_submitted: bool = False,
    ) -> dict[str, Any]:
        courses = self.courses(query=query, semester=semester)
        if course_ids is not None:
            courses = [c for c in courses if c["id"] in course_ids]
        items = []
        for course in courses:
            for kind, collection in [("homework", self.homework(course["id"])), ("quiz", self.quizzes(course["id"]))]:
                for raw in collection:
                    submitted = raw.get("submitted")
                    submitted_count = raw.get("submitted_times", raw.get("user_submit_count"))
                    if kind == "quiz" and "exam_submissions" in raw:
                        submitted_count = len(raw["exam_submissions"])
                        submitted = submitted_count > 0
                    if not include_submitted and submitted is True:
                        continue
                    items.append({
                        "key": f"{kind}:{raw['id']}", "kind": kind, "id": raw["id"],
                        "course_id": course["id"], "course_name": course["name"],
                        "title": raw.get("title", raw.get("name")),
                        "due": _local_time(raw.get("deadline") or raw.get("end_time")),
                        "start": _local_time(raw.get("start_time")),
                        "availability": _availability(raw), "submitted": submitted,
                        "status": raw.get("submitted_status"),
                        "is_practice_mode": raw.get("is_practice_mode") if kind == "quiz" else None,
                        "submit_times": raw.get("submit_times"),
                        "submitted_times": submitted_count,
                        "url": f"{BASE_URL}/course/{course['id']}/learning-activity#/{'exam' if kind == 'quiz' else 'homework'}/{raw['id']}",
                    })
        items.sort(key=lambda item: (item["due"] is None, item["due"] or "", item["key"]))
        return {"schema": "skd-ecourse-snapshot-v1", "generated_at": datetime.now(SHANGHAI).isoformat(),
                "timezone": "Asia/Shanghai", "course_ids": [c["id"] for c in courses], "items": items}

    def begin_quiz(self, exam_id: int, *, confirmed: bool = False) -> dict[str, Any]:
        require_confirmation(confirmed)
        storage = self.quiz_storage(exam_id)
        paper = self._request("GET", f"/api/exams/{exam_id}/distribute")
        if storage is None:
            subjects = _subject_answers(paper["subjects"], {})
            storage = self._request("POST", f"/api/exams/{exam_id}/submissions/storage", json={
                "exam_paper_instance_id": paper["exam_paper_instance_id"],
                "exam_submission_id": None, "subjects": subjects,
                "progress": {"answered_num": 0, "total_subjects": len(subjects)},
            })
        return {"exam_id": exam_id, "paper": paper, "submission": storage}

    def submit(self, proposal: dict[str, Any], *, confirmed: bool = False) -> dict[str, Any]:
        require_confirmation(confirmed)
        if proposal["schema"] != PROPOSAL_SCHEMA:
            raise ValueError("Unsupported proposal schema.")
        target = int(proposal["target_id"])
        if proposal["kind"] == "homework":
            expected = "PUT" if "submission_id" in proposal["payload"] else "POST"
            path = f"/api/course/activities/{target}/submissions"
        elif proposal["kind"] == "quiz":
            expected = "POST"
            path = f"/api/exams/{target}/submissions"
        else:
            raise ValueError("Proposal kind must be homework or quiz.")
        if proposal["method"] != expected:
            raise ValueError("Proposal method does not match its operation.")
        return self._request(expected, path, json=proposal["payload"])

    def upload_file(
        self, path: str | Path, *, parent_type: str, parent_id: int, source: str | None = None,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        require_confirmation(confirmed)
        file = Path(path)
        size = file.stat().st_size
        request_data = {
            "name": file.name, "size": size, "parent_type": parent_type, "parent_id": parent_id,
            "is_scorm": False, "is_wmpkg": False,
            "is_marked_attachment": False, "embed_material_type": None,
        }
        if source is not None:
            request_data["source"] = source
        metadata = self._request("POST", "/api/uploads", json=request_data)
        upload_url = urljoin(BASE_URL, metadata["upload_url"])
        mime = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        with file.open("rb") as stream:
            if metadata["storage_type"] == "QINIU":
                token = self._request("GET", "/api/uptoken", params={"id": metadata["id"]})["uptoken"]
                contexts = []
                while block := stream.read(4 * 1024 * 1024):
                    response = requests.post(f"{upload_url}/mkblk/{len(block)}", data=block,
                        headers={"Authorization": f"UpToken {token}", "Content-Type": "application/octet-stream"}, timeout=self.timeout)
                    response.raise_for_status()
                    contexts.append(response.json()["ctx"])
                response = requests.post(f"{upload_url}/mkfile/{size}", data=",".join(contexts),
                    headers={"Authorization": f"UpToken {token}", "Content-Type": "text/plain;charset=UTF-8"}, timeout=self.timeout)
            elif metadata["storage_type"] == "S3" and metadata.get("transcoder") == "WRPC":
                response = requests.put(upload_url, data=stream, headers={"Content-Type": mime}, timeout=self.timeout)
            else:
                response = self.session.put(upload_url, files={"file": (file.name, stream, mime)}, timeout=self.timeout)
            response.raise_for_status()
        if metadata["storage_type"] == "S3" and metadata.get("transcoder") == "WRPC":
            self._request("POST", f"/internal-api/upload/callback/{metadata['id']}", json={"file_key": metadata["id"]})
        return {"id": metadata["id"], "name": file.name, "size": size, "storage_type": metadata["storage_type"]}

    def download_upload(self, upload: dict[str, Any], destination: str | Path) -> Path:
        if upload.get("allow_download") is False:
            raise ValueError("The platform disallows downloading this attachment.")
        destination = Path(destination)
        response = self.session.get(f"{BASE_URL}/api/uploads/{int(upload['id'])}/blob", stream=True, timeout=self.timeout)
        response.raise_for_status()
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("wb") as output:
            for block in response.iter_content(64 * 1024):
                output.write(block)
        return destination

    def close(self) -> None:
        self.session.close()
