"""Integration tests that hit the real ShanghaiTech CAS / EAMS servers.

Run with:
    SKD_USERNAME=xxx SKD_PASSWORD=xxx pytest tests/test_integration.py -v

Or with a local ignored credential file:
    SKD_CREDENTIAL_PATH=user.secret pytest tests/test_integration.py -v

Or via the ``integration`` marker:
    SKD_USERNAME=xxx SKD_PASSWORD=xxx pytest -m integration -v

All tests are skipped when the env vars are absent.
"""

from __future__ import annotations

import pytest

from skd_login import (
    SKDLoginClient,
    check_credentials,
    validate_credentials,
    validate_credentials_batch,
)
from skd_login_components.holiday_registration import (
    fetch_open_holidays,
    fetch_registration_history,
    fetch_registration_history_short,
)
from skd_login_components.blackboard import BlackboardClient
from skd_login_components.course import fetch_course_exams, fetch_course_timetable
from skd_login_components.curriculum import (
    fetch_plan_completion,
    fetch_training_plan,
)
from skd_login_components.legacy_egate import (
    bootstrap_legacy_egate_session,
    fetch_legacy_egate_lecture_count,
    get_legacy_egate_cookie_state,
)
from skd_login_components.student_profile import fetch_student_profile

from conftest import requires_credentials

pytestmark = [pytest.mark.integration, requires_credentials]


# ------------------------------------------------------------------
# CAS / EAMS core
# ------------------------------------------------------------------


class TestCASLogin:
    """CAS login and session validation."""

    def test_login_succeeds(self, real_client: SKDLoginClient) -> None:
        assert real_client.login() is True
        assert real_client.is_logged_in is True

    def test_validate_session_after_login(
        self, real_client: SKDLoginClient
    ) -> None:
        real_client.login()
        assert real_client.validate_session() is True

    def test_get_student_info(self, real_client: SKDLoginClient) -> None:
        real_client.login()
        info = real_client.get_student_info()
        assert info is not None
        assert info["student_name"] != "未知"
        assert info["student_id"] != "未知"
        # student_id should match the username we logged in with
        assert info["student_id"] == real_client.username


# ------------------------------------------------------------------
# Session persistence round-trip
# ------------------------------------------------------------------


class TestSessionPersistence:
    """Save → restore → validate cycle with real cookies."""

    def test_save_and_restore(
        self, real_client: SKDLoginClient, tmp_path
    ) -> None:
        session_path = tmp_path / "session.json"
        real_client.session_state_path = session_path

        real_client.login()
        real_client.save_session_state()
        assert session_path.exists()

        # New client, restore from file
        restored = SKDLoginClient(session_state_path=session_path)
        assert restored.load_session_state() is True
        assert restored.is_logged_in is True

    def test_restore_or_login_prefers_persisted_state(
        self, real_client: SKDLoginClient, tmp_path
    ) -> None:
        session_path = tmp_path / "session.json"
        real_client.session_state_path = session_path
        real_client.restore_or_login()
        assert real_client.is_logged_in is True

        # Second call should restore, not re-login
        second = SKDLoginClient(session_state_path=session_path)
        second.load_credentials_from_env()
        assert second.restore_or_login() is True


# ------------------------------------------------------------------
# Undergraduate course operations
# ------------------------------------------------------------------


class TestCourseOperations:
    """Read-only course surfaces used by the undergraduate agent skills."""

    def test_training_plan_and_completion(
        self, real_client: SKDLoginClient
    ) -> None:
        real_client.login()
        plan = fetch_training_plan(real_client, ensure_session=False)
        completion = fetch_plan_completion(real_client, ensure_session=False)

        assert plan.identity.education_level
        assert plan.course_count > 0
        assert plan.program_document_url
        assert completion.requirement_count > 0
        assert completion.course_count > 0

    def test_timetable_and_exams(
        self, real_client: SKDLoginClient
    ) -> None:
        real_client.login()
        timetable = fetch_course_timetable(real_client, ensure_session=False)
        exams = fetch_course_exams(real_client, ensure_session=False)

        assert timetable.entry_count == len(timetable.entries)
        assert exams.item_count == len(exams.items)
        if exams.exam_batch_id is None:
            assert exams.available_exam_batches == ()
            assert exams.items == ()

    def test_blackboard_courses_sections_and_deadlines(
        self, real_client: SKDLoginClient
    ) -> None:
        real_client.login()
        blackboard = BlackboardClient(real_client)
        courses = blackboard.list_courses()

        assert courses
        assert blackboard.list_course_homepage_sections(courses[0].url)
        assert isinstance(blackboard.fetch_deadlines(), list)


# ------------------------------------------------------------------
# Env-var credentials
# ------------------------------------------------------------------


class TestEnvCredentials:
    """Verify env-var credential loading path."""

    def test_login_via_env_only(self) -> None:
        # No username/password/credential_path — relies solely on env
        client = SKDLoginClient()
        assert client.login() is True
        assert client.is_logged_in is True
        client.close()


# ------------------------------------------------------------------
# Legacy egate
# ------------------------------------------------------------------


class TestLegacyEgate:
    """Legacy egate service-ticket exchange."""

    def test_bootstrap_legacy_session(
        self, real_client: SKDLoginClient
    ) -> None:
        real_client.login()
        state = bootstrap_legacy_egate_session(real_client)
        assert state.authenticated is True
        assert state.mod_auth_cas is not None

    def test_cookie_state_after_bootstrap(
        self, real_client: SKDLoginClient
    ) -> None:
        real_client.login()
        bootstrap_legacy_egate_session(real_client)
        state = get_legacy_egate_cookie_state(real_client)
        assert state.authenticated is True

    def test_fetch_lecture_count(
        self, real_client: SKDLoginClient
    ) -> None:
        real_client.login()
        count = fetch_legacy_egate_lecture_count(real_client)
        assert count.summary_text
        assert count.current_semester_count is not None
        assert count.cumulative_count is not None


# ------------------------------------------------------------------
# Student profile (jbxxapp)
# ------------------------------------------------------------------


class TestStudentProfile:
    """Backend-only fetch of student basic info, family, and photo."""

    def test_fetch_full_profile(self, real_client: SKDLoginClient) -> None:
        real_client.login()
        profile = fetch_student_profile(real_client)

        # Identity
        assert profile.name
        assert profile.student_id == real_client.username
        assert profile.gender in ("男", "女")
        assert profile.id_card

        # Academic
        assert profile.college
        assert profile.major
        assert profile.student_type

        # Photo
        assert profile.photo_id
        assert profile.photo_bytes
        # JPEG magic bytes
        assert profile.photo_bytes[:3] == b"\xff\xd8\xff"
        assert len(profile.photo_bytes) > 1000

        # Family
        assert len(profile.family_members) >= 1
        for fm in profile.family_members:
            assert fm.name
            assert fm.relation

    def test_fetch_profile_without_photo(
        self, real_client: SKDLoginClient
    ) -> None:
        real_client.login()
        profile = fetch_student_profile(real_client, include_photo=False)
        assert profile.photo_bytes is None
        assert profile.name
        assert profile.student_id == real_client.username


# ------------------------------------------------------------------
# Credential validation
# ------------------------------------------------------------------


class TestValidateCredentials:
    """Single-pair and batch credential check against live CAS."""

    def test_valid_credentials_return_true(
        self, real_client: SKDLoginClient
    ) -> None:
        assert validate_credentials(
            real_client.username, real_client.password
        ) is True

    def test_invalid_credentials_return_false(
        self, real_client: SKDLoginClient
    ) -> None:
        assert validate_credentials(
            real_client.username, "definitely-not-the-real-password"
        ) is False

    def test_check_credentials_returns_structured_valid(
        self, real_client: SKDLoginClient
    ) -> None:
        r = check_credentials(real_client.username, real_client.password)
        assert r.status == "valid"
        assert r.is_valid

    def test_check_credentials_returns_invalid_for_wrong_password(
        self, real_client: SKDLoginClient
    ) -> None:
        r = check_credentials(real_client.username, "wrong-password-x")
        assert r.status == "invalid"
        assert not r.is_valid

    def test_validate_credentials_batch(
        self, real_client: SKDLoginClient
    ) -> None:
        results = validate_credentials_batch(
            [
                (real_client.username, real_client.password),
                (real_client.username, "wrong-password-x"),
            ],
            delay_seconds=2.0,
        )
        assert [r.status for r in results] == ["valid", "invalid"]


# ------------------------------------------------------------------
# Holiday registration (jjrlfxapp)
# ------------------------------------------------------------------


class TestHolidayRegistration:
    """jjrlfxapp read paths against live server."""

    def test_fetch_open_holidays_returns_list(
        self, real_client: SKDLoginClient
    ) -> None:
        real_client.login()
        holidays = fetch_open_holidays(real_client)
        # Whether anything is open depends on the calendar — just assert type.
        assert isinstance(holidays, list)
        for h in holidays:
            assert h.code
            assert h.name

    def test_fetch_registration_history_short(
        self, real_client: SKDLoginClient
    ) -> None:
        real_client.login()
        rows = fetch_registration_history_short(real_client)
        assert isinstance(rows, list)
        for row in rows:
            assert "WID" in row
            assert "DJRQ" in row
            assert "JJRMC" in row

    def test_fetch_registration_history_detail(
        self, real_client: SKDLoginClient
    ) -> None:
        real_client.login()
        rows = fetch_registration_history(real_client, page_size=20)
        assert isinstance(rows, list)
        for r in rows:
            assert r.wid
            assert r.holiday_code
