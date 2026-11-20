"""Unit tests for optional Gradescope components."""

from __future__ import annotations

import pytest

from skd_login_components.gradescope import GradescopeClient, Role

pytestmark = pytest.mark.extras


class FakeResponse:
    def __init__(
        self,
        text: str,
        *,
        url: str = "https://www.gradescope.com",
        status_code: int = 200,
    ) -> None:
        self.text = text
        self.url = url
        self.status_code = status_code


class FakeSession:
    def __init__(self) -> None:
        self.posts = []

    def get(self, url, **kwargs):
        if url == "https://www.gradescope.com":
            return FakeResponse(
                """
                <input name="authenticity_token" value="tok">
                <h1>Student Courses</h1>
                <div class="courseList">
                  <div class="courseList--term">Spring 2026</div>
                  <div class="courseList--coursesForTerm">
                    <a class="courseBox" href="/courses/123">
                      <div class="courseBox--shortname">CS101</div>
                      <div class="courseBox--name">Intro CS</div>
                    </a>
                  </div>
                </div>
                """,
                url=url,
            )
        if url == "https://www.gradescope.com/courses/123":
            return FakeResponse(
                """
                <table><tbody>
                  <tr>
                    <th><a href="/courses/123/assignments/456">HW1</a></th>
                    <td>No Submission</td>
                    <td>
                      <time class="submissionTimeChart--dueDate" datetime="2026-06-20 23:59:00 +0800"></time>
                      <span class="submissionTimeChart--timeRemaining">1 day</span>
                    </td>
                  </tr>
                </tbody></table>
                """,
                url=url,
            )
        raise AssertionError(url)

    def post(self, url, data=None, **kwargs):
        self.posts.append((url, data))
        return FakeResponse("", url="https://www.gradescope.com/account")

    def close(self):
        pass


def test_login_and_fetch_deadlines_from_static_pages() -> None:
    session = FakeSession()
    client = GradescopeClient(auto_login=False, session=session)

    assert client.login("user@example.com", "password") is True
    assert session.posts[0][1]["authenticity_token"] == "tok"

    courses = client.list_courses(role=Role.STUDENT)
    assert len(courses) == 1
    assert courses[0].course_id == 123
    assert courses[0].short_name == "CS101"

    assignments = client.list_assignments(courses[0])
    assert len(assignments) == 1
    assert assignments[0].title == "HW1"
    assert assignments[0].due_dates

    deadlines = client.fetch_deadlines()
    assert len(deadlines) == 1
    assert deadlines[0].platform == "gradescope"
    assert deadlines[0].title == "HW1"
    assert deadlines[0].course == "Intro CS"
    assert deadlines[0].submitted is False
