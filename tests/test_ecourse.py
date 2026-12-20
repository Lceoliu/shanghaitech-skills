"""Student contract tests. No real start, upload or submission is performed."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import requests

from skd_login.core import SKDLoginClient
from skd_login_components.ecourse import (
    BASE_URL, ConfirmationRequired, EcourseClient, homework_proposal,
    quiz_proposal, snapshot_changes, summarize_watch_changes,
)
from skd_login_components.ecourse_cli import main

pytestmark = pytest.mark.extras


def response(data, status=200, *, url=BASE_URL + "/api/test"):
    result = requests.Response()
    result.status_code = status
    result.url = url
    result.headers["Content-Type"] = "application/json"
    result._content = json.dumps(data).encode()
    return result


@pytest.fixture
def client():
    core = SKDLoginClient(max_retries=1)
    session = Mock(spec=requests.Session)
    session.cookies = requests.cookies.RequestsCookieJar()
    result = EcourseClient(core, session=session)
    result.user_id = 7
    yield result
    result.close()
    core.close()


COURSE = {"id": 1, "name": "Example", "course_code": "EX101", "semester": {
    "id": 16, "code": "2026-1", "name": "2026-2027-1",
}}
SUBJECTS = [
    {"id": 101, "type": "single_selection", "last_updated_at": "2026-10-09T00:00:00Z", "options": [{"id": 501}, {"id": 502}]},
    {"id": 102, "type": "multiple_selection", "options": [{"id": 601}, {"id": 602}]},
    {"id": 103, "type": "true_or_false", "options": [{"id": 701}, {"id": 702}]},
    {"id": 104, "type": "short_answer"}, {"id": 105, "type": "fill_in_blank"},
    {"id": 106, "type": "analysis", "sub_subjects": [{"id": 107, "type": "short_answer"}]},
    {"id": 108, "type": "text"}, {"id": 109, "type": "paragraph_desc"},
]
ATTEMPT = {"exam_id": 10, "paper": {"exam_paper_instance_id": 20, "subjects": SUBJECTS}, "submission": {"id": 30}}


def test_authentication_reuses_ecourse_cookie_without_core_login(client, tmp_path):
    html = requests.Response()
    html.status_code = 200
    html.url = BASE_URL + "/user/index"
    html._content = b'<script>var globalData = {user: {id: 7, name: "fixture"}};</script>'
    client.session.get.return_value = html
    client.session_state_path = tmp_path / "ecourse.session.json"
    with patch.object(client.client, "restore_or_login") as login:
        client.authenticate()
    login.assert_not_called()
    assert client.user_id == 7
    payload = json.loads(client.session_state_path.read_text(encoding="utf-8"))
    assert "password" not in payload and "username" not in payload


def test_authentication_broker_redirect_reuses_core_once(client):
    login_page = requests.Response()
    login_page.status_code = 200
    login_page.url = "https://ids.shanghaitech.edu.cn/authserver/login"
    app = requests.Response()
    app.status_code = 200
    app.url = BASE_URL + "/user/index"
    app._content = b'<script>var globalData = {user: {id: 7}};</script>'
    client.session.get.side_effect = [login_page, app]
    with patch.object(client.client, "restore_or_login", return_value=True) as login:
        client.authenticate()
    login.assert_called_once_with()


def test_default_session_does_not_inherit_origin_null():
    core = SKDLoginClient()
    client = EcourseClient(core)
    assert core.session.headers["Origin"] == "null"
    assert "Origin" not in client.session.headers
    client.close(); core.close()


def test_course_pagination_and_filters(client):
    second = dict(COURSE, id=2, name="Different", course_code="DI100")
    client.session.request.side_effect = [response({"courses": [COURSE], "pages": 2}), response({"courses": [second], "pages": 2})]
    assert client.courses(query="EX101", semester="2026-1") == [COURSE]
    calls = client.session.request.call_args_list
    assert [c.kwargs["json"]["page"] for c in calls] == [1, 2]
    assert all(c.args == ("POST", BASE_URL + "/api/my-courses") for c in calls)


@pytest.mark.parametrize(("method", "argument", "path", "key", "extra"), [
    ("modules", 1, "/api/courses/1/modules", "modules", {}),
    ("activities", 1, "/api/courses/1/activities", "activities", {}),
    ("bulletins", 1, "/api/courses/1/bulletins", "bulletins", {}),
    ("homework", 1, "/api/courses/1/homework-activities", "homework_activities", {"pages": 1}),
    ("quizzes", 1, "/api/courses/1/exams", "exams", {}),
    ("homework_submissions", 2, "/api/activities/2/students/7/submission_list", "list", {}),
])
def test_read_collections(client, method, argument, path, key, extra):
    client.session.request.return_value = response({key: [{"id": 9}], **extra})
    assert getattr(client, method)(argument) == [{"id": 9}]
    assert client.session.request.call_args.args == ("GET", BASE_URL + path)


def test_group_records_are_explicit(client):
    client.session.request.return_value = response({"list": []})
    assert client.homework_submissions(2, group_id=8) == []
    assert client.session.request.call_args.args[1].endswith("/groups/8/submission_list")


def test_missing_storage_is_not_a_new_attempt(client):
    client.session.request.return_value = response({"message": "No existing submission"}, 404)
    assert client.quiz_storage(10) is None
    assert client.session.request.call_count == 1
    assert client.session.request.call_args.args[0] == "GET"


def test_storage_permission_error_is_not_swallowed(client):
    client.session.request.return_value = response({"message": "Forbidden"}, 403)
    with pytest.raises(requests.HTTPError):
        client.quiz_storage(10)


def test_no_final_quiz_record_has_a_specific_observed_404_contract(client):
    client.session.request.return_value = response({"message": "You have not taken this exam and submitted yet."}, 404)
    assert client.quiz_submissions(10)["submissions"] == []
    client.session.request.return_value = response({"message": "Exam not found"}, 404)
    with pytest.raises(requests.HTTPError): client.quiz_submissions(999)


def test_scan_uses_real_exam_submission_lists(client):
    client.session.request.side_effect = [
        response({"courses": [COURSE], "pages": 1}), response({"homework_activities": [], "pages": 1}),
        response({"exams": [{"id": 10, "title": "New", "exam_submissions": []},
                            {"id": 11, "title": "Finished", "exam_submissions": [{"id": 30}]}]}),
    ]
    snapshot = client.scan()
    assert len(snapshot["items"]) == 1
    assert snapshot["items"][0]["submitted"] is False
    assert snapshot["items"][0]["submitted_times"] == 0


def test_scan_never_starts_attempt_and_preserves_unknowns(client):
    client.session.request.side_effect = [
        response({"courses": [COURSE], "pages": 1}),
        response({"homework_activities": [
            {"id": 2, "title": "Pending", "submitted": False, "is_in_progress": True, "deadline": "2026-10-09T15:59:00Z"},
            {"id": 3, "title": "Done", "submitted": True},
        ], "pages": 1}),
        response({"exams": [{"id": 10, "title": "Practice", "is_started": True, "is_practice_mode": True}]}),
    ]
    data = client.scan()
    assert len(data["items"]) == 2
    assert data["items"][0]["due"] == "2026-10-09T23:59:00+08:00"
    assert data["items"][1]["due"] is None and data["items"][1]["submitted"] is None
    paths = [c.args[1] for c in client.session.request.call_args_list]
    assert not any("distribute" in p or "storage" in p or "activities-read" in p for p in paths)
    assert all(c.args[0] == "GET" or c.args[1].endswith("my-courses") for c in client.session.request.call_args_list)


def test_scan_failure_is_not_reported_as_empty_success(client):
    client.session.request.side_effect = [response({"courses": [COURSE], "pages": 1}), response({}, 500)]
    with pytest.raises(requests.HTTPError):
        client.scan()


def test_semantic_changes_ignore_export_time():
    before = {"generated_at": "before", "items": [{"key": "quiz:1", "availability": "not_open"}]}
    same = dict(before, generated_at="after")
    assert snapshot_changes(before, same) == {"new": [], "changed": [], "removed": []}
    after = {"items": [{"key": "quiz:1", "availability": "open"}, {"key": "homework:2"}]}
    changes = snapshot_changes(before, after)
    assert len(changes["changed"]) == len(changes["new"]) == 1


@pytest.mark.parametrize("operation", ["begin", "submit", "upload"])
def test_no_confirmation_means_no_network_or_file_access(client, operation):
    with pytest.raises(ConfirmationRequired):
        if operation == "begin": client.begin_quiz(10)
        elif operation == "submit": client.submit({})
        else: client.upload_file("does-not-exist", parent_type="fixture", parent_id=1)
    client.session.request.assert_not_called()


def test_homework_offline_proposal_and_exact_submit(client):
    proposal = homework_proposal(2, comment="<p>Reviewed answer</p>", upload_ids=[50])
    assert proposal["payload"]["is_draft"] is False
    client.session.request.return_value = response({"submission": {"id": 3}})
    assert client.submit(proposal, confirmed=True) == {"submission": {"id": 3}}
    client.session.request.assert_called_once_with("POST", BASE_URL + "/api/course/activities/2/submissions", timeout=client.timeout, json=proposal["payload"])


def test_update_existing_homework_draft_uses_put(client):
    proposal = homework_proposal(2, comment="draft", draft=True, submission_id=3)
    client.session.request.return_value = response({"submission": {"id": 3}})
    client.submit(proposal, confirmed=True)
    assert client.session.request.call_args.args[0] == "PUT"
    assert proposal["payload"]["is_draft"] is True


def test_multiple_homework_mode_requires_its_literal_title():
    with pytest.raises(ValueError): homework_proposal(2, comment="", mode="multiple")
    assert homework_proposal(2, comment="", mode="multiple", multiple_choice_title="Option")['payload']['multiple_choice_title'] == "Option"


def test_start_creates_storage_only_after_confirmation(client):
    client.session.request.side_effect = [response({}, 404), response(ATTEMPT["paper"]), response({"id": 30})]
    attempt = client.begin_quiz(10, confirmed=True)
    assert attempt == ATTEMPT
    calls = client.session.request.call_args_list
    assert calls[1].args == ("GET", BASE_URL + "/api/exams/10/distribute")
    assert calls[2].args == ("POST", BASE_URL + "/api/exams/10/submissions/storage")
    assert calls[2].kwargs["json"]["progress"]["answered_num"] == 0


def test_existing_storage_is_not_created_again(client):
    client.session.request.side_effect = [response({"id": 30}), response(ATTEMPT["paper"])]
    assert client.begin_quiz(10, confirmed=True)["submission"]["id"] == 30
    assert client.session.request.call_count == 2


def test_answer_types_composite_and_exact_final_payload(client):
    proposal = quiz_proposal(ATTEMPT, {"101": 501, "102": [601, 602], "103": 701, "104": "Reason", "105": ["a", "b"], "107": "Subanswer"}, explanation="Reviewed reasoning")
    payload = proposal["payload"]
    assert payload["exam_paper_instance_id"] == 20 and payload["exam_submission_id"] == 30
    assert payload["subjects"][0]["answer_option_ids"] == [501]
    assert payload["subjects"][5] == {"subject_id": 107, "parent_id": 106, "answer": "Subanswer", "attachments": []}
    assert payload["progress"]["answered_num"] == 6
    assert payload["reason"] == "user"
    client.session.request.return_value = response({"id": 30})
    client.submit(proposal, confirmed=True)
    client.session.request.assert_called_once_with("POST", BASE_URL + "/api/exams/10/submissions", timeout=client.timeout, json=payload)


@pytest.mark.parametrize("answers", [{"101": 999}, {"101": [501, 502]}, {"999": "wrong paper"}])
def test_answer_ids_are_bound_to_the_actual_paper(answers):
    with pytest.raises(ValueError): quiz_proposal(ATTEMPT, answers)


def test_unknown_type_fails_instead_of_making_up_answer_shape():
    attempt = {**ATTEMPT, "paper": {"exam_paper_instance_id": 20, "subjects": [{"id": 1, "type": "unknown"}]}}
    with pytest.raises(NotImplementedError): quiz_proposal(attempt, {"1": "answer"})


def test_final_submit_failure_is_not_retried(client):
    client.session.request.return_value = response({}, 500)
    with pytest.raises(requests.HTTPError): client.submit(homework_proposal(2, comment="answer"), confirmed=True)
    assert client.session.request.call_count == 1


@pytest.mark.parametrize("storage,transcoder", [("LOCAL", None), ("S3", "WRPC")])
def test_file_upload_storage_paths(client, tmp_path, storage, transcoder):
    file = tmp_path / "answer.txt"; file.write_text("answer", encoding="utf-8")
    metadata = {"id": 50, "upload_url": "/upload/50", "storage_type": storage, "transcoder": transcoder}
    client.session.request.return_value = response(metadata)
    client.session.put.return_value = response({})
    with patch("skd_login_components.ecourse.requests.put", return_value=response({})) as put:
        result = client.upload_file(file, parent_type="fixture", parent_id=2, confirmed=True)
    assert result == {"id": 50, "name": "answer.txt", "size": 6, "storage_type": storage}
    if storage == "S3":
        put.assert_called_once()
        assert client.session.request.call_count == 2  # pre-upload + callback
    else:
        client.session.put.assert_called_once()


def test_qiniu_upload_uses_storage_token_and_blocks(client, tmp_path):
    file = tmp_path / "answer.txt"; file.write_bytes(b"answer")
    client.session.request.side_effect = [response({"id": 50, "upload_url": "https://storage.example.test", "storage_type": "QINIU"}), response({"uptoken": "fixture-token"})]
    with patch("skd_login_components.ecourse.requests.post", side_effect=[response({"ctx": "fixture-ctx"}), response({})]) as post:
        client.upload_file(file, parent_type="fixture", parent_id=2, confirmed=True)
    assert post.call_args_list[0].args[0] == "https://storage.example.test/mkblk/6"
    assert post.call_args_list[1].args[0] == "https://storage.example.test/mkfile/6"
    assert post.call_args_list[1].kwargs["data"] == "fixture-ctx"


def test_download_policy_prevents_request(client, tmp_path):
    with pytest.raises(ValueError): client.download_upload({"id": 50, "allow_download": False}, tmp_path / "file")
    client.session.get.assert_not_called()


def test_download_writes_literal_bytes(client, tmp_path):
    streamed = Mock()
    streamed.iter_content.return_value = [b"%PDF-", b"fixture"]
    client.session.get.return_value = streamed
    destination = client.download_upload({"id": 50, "allow_download": True}, tmp_path / "a.pdf")
    assert destination.read_bytes() == b"%PDF-fixture"


def test_cli_prepares_offline_without_creating_login_client(tmp_path, capsys):
    text = tmp_path / "answer.txt"; text.write_text("Review me", encoding="utf-8")
    with patch("skd_login_components.ecourse_cli.SKDLoginClient") as core:
        assert main(["prepare-homework", "--activity-id", "2", "--comment-file", str(text)]) == 0
    core.assert_not_called()
    assert json.loads(capsys.readouterr().out)["payload"]["comment"] == "Review me"


def test_cli_does_not_accept_proposal_text_as_confirmation(tmp_path):
    proposal = tmp_path / "proposal.json"; proposal.write_text('{"confirmed":true}', encoding="utf-8")
    with patch("skd_login_components.ecourse_cli.SKDLoginClient") as core:
        with pytest.raises(ConfirmationRequired): main(["submit", "--proposal", str(proposal)])
    core.assert_not_called()


def test_cli_scan_does_not_overwrite_its_previous_snapshot():
    with pytest.raises(ValueError): main(["--output", "same.json", "scan", "--previous", "same.json"])


def test_ecourse_skill_layout():
    root = Path(__file__).resolve().parents[1] / "agent/skills/skd-ecourse"
    assert (root / "SKILL.md").read_text(encoding="utf-8").startswith("---\nname: skd-ecourse\n")
    assert "$skd-ecourse" in (root / "agents/openai.yaml").read_text(encoding="utf-8")
    assert (root / "scripts/ecourse.py").exists()


def test_enrollments_and_role_filter(client):
    client.session.request.return_value = response({
        "enrollments": [
            {"id": 1, "user_id": 10, "roles": ["student"], "user": {"id": 10, "name": "Alice", "user_no": "20230001", "email": "alice@shanghaitech.edu.cn", "comment": ""}},
            {"id": 2, "user_id": 20, "roles": ["instructor"], "user": {"id": 20, "name": "Prof", "user_no": "100001", "email": "prof@shanghaitech.edu.cn", "comment": ""}},
        ]
    })
    all_members = client.enrollments(99)
    assert len(all_members) == 2
    assert all_members[0]["email"] == "alice@shanghaitech.edu.cn"
    students = client.enrollments(99, role="student")
    assert [m["name"] for m in students] == ["Alice"]


def test_cli_members_by_query_and_ambiguous(capsys):
    fake_ec = Mock()
    fake_ec.courses.return_value = [
        {"id": 1, "name": "Course A", "course_code": "CA101", "semester": {"name": "2026-1"}},
        {"id": 2, "name": "Course B", "course_code": "CA102", "semester": {"name": "2026-1"}},
    ]
    with patch("skd_login_components.ecourse_cli.SKDLoginClient"), patch(
        "skd_login_components.ecourse_cli.EcourseClient", return_value=fake_ec
    ):
        assert main(["members", "--course-query", "CA"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ambiguous"

    fake_ec.courses.return_value = [
        {"id": 1, "name": "Course A", "course_code": "CA101", "semester": {"name": "2026-1"}}
    ]
    fake_ec.enrollments.return_value = [{"name": "Alice", "email": "alice@shanghaitech.edu.cn", "roles": ["student"]}]
    with patch("skd_login_components.ecourse_cli.SKDLoginClient"), patch(
        "skd_login_components.ecourse_cli.EcourseClient", return_value=fake_ec
    ):
        assert main(["members", "--course-query", "CA101", "--role", "student"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok" and out["members"][0]["name"] == "Alice"


def test_watch_homework_only_does_not_report_open_quizzes():
    snapshot = {"items": [{"kind": "quiz", "availability": "open"}]}
    result = summarize_watch_changes(None, snapshot, kinds={"homework"})
    assert result["current_open_quizzes"] == []
    assert "小测" not in result["summary"]


def test_cli_watch_initializes_then_detects_new_quiz_without_mutating(tmp_path, capsys):
    state = tmp_path / "watch_state.json"
    snap1 = {"schema": "skd-ecourse-snapshot-v1", "course_ids": [1], "items": [
        {"key": "quiz:10", "kind": "quiz", "id": 10, "title": "Quiz 1", "availability": "not_open"}
    ]}
    snap2 = {"schema": "skd-ecourse-snapshot-v1", "course_ids": [1], "items": [
        {"key": "quiz:10", "kind": "quiz", "id": 10, "title": "Quiz 1", "availability": "open"},
        {"key": "quiz:11", "kind": "quiz", "id": 11, "title": "Quiz 2", "availability": "open"},
    ]}
    fake_ec = Mock()
    fake_ec.watch_snapshot.side_effect = [snap1, snap2]
    with patch("skd_login_components.ecourse_cli.SKDLoginClient"), patch(
        "skd_login_components.ecourse_cli.EcourseClient", return_value=fake_ec
    ):
        assert main(["watch", "--state-file", str(state), "--kinds", "quiz"]) == 0
        first = json.loads(capsys.readouterr().out)
        assert first["initialized"] is True and first["has_changes"] is False

        assert main(["watch", "--state-file", str(state), "--kinds", "quiz"]) == 0
        second = json.loads(capsys.readouterr().out)
        assert second["initialized"] is False and second["has_changes"] is True
        assert [q["id"] for q in second["new_quizzes"]] == [11]
        assert [q["id"] for q in second["newly_opened_quizzes"]] == [10]
    fake_ec.begin_quiz.assert_not_called()
    fake_ec.submit.assert_not_called()
