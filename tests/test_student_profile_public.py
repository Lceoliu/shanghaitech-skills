"""Synthetic public fixture for the student-profile mapping."""

from skd_login_components.student_profile import StudentProfile


def test_synthetic_profile_identity_mapping():
    fixture = {
        "XM": "示例同学",
        "XMPY": "EXAMPLE-STUDENT",
        "XSBH": "TEST-STUDENT",
        "DZXX": "student@example.test",
    }
    profile = StudentProfile.from_payloads(fixture)
    assert (profile.name, profile.name_pinyin, profile.student_id, profile.email) == (
        "示例同学", "EXAMPLE-STUDENT", "TEST-STUDENT", "student@example.test",
    )
