"""Unit tests for optional Blackboard components."""

from __future__ import annotations

import pytest

from skd_login import SKDLoginClient
from skd_login_components.blackboard import BlackboardClient, BLACKBOARD_BASE_URL

pytestmark = pytest.mark.extras


class FakeResponse:
    def __init__(
        self,
        text: str = "",
        *,
        url: str = "https://example.test/start",
        status_code: int = 200,
        json_data=None,
        headers: dict[str, str] | None = None,
        content: bytes = b"",
    ) -> None:
        self.text = text
        self.url = url
        self.status_code = status_code
        self._json_data = json_data
        self.headers = headers or {"Content-Type": "text/html"}
        self.content = content
        self.history = []
        self.request = type("Req", (), {"url": url})()

    def json(self):
        return self._json_data

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def test_resolve_posts_blackboard_auto_form() -> None:
    client = SKDLoginClient(username="u", password="p")
    calls: list[tuple[str, str, dict | None]] = []

    def fake_get(url, **kwargs):
        calls.append(("GET", url, None))
        return FakeResponse(
            """
            <form id="autoForm" action="/customLogin">
              <input name="token" value="abc">
            </form>
            """,
            url="https://elearning.shanghaitech.edu.cn:8443/sso",
        )

    def fake_post(url, data=None, **kwargs):
        calls.append(("POST", url, data))
        return FakeResponse("<html>ok</html>", url=url)

    client.session.get = fake_get  # type: ignore[method-assign]
    client.session.post = fake_post  # type: ignore[method-assign]

    response = BlackboardClient(client).resolve("https://example.test/start")

    assert response.text == "<html>ok</html>"
    assert calls == [
        ("GET", "https://example.test/start", None),
        (
            "POST",
            "https://elearning.shanghaitech.edu.cn:8443/customLogin",
            {"token": "abc"},
        ),
    ]


def test_list_courses_and_content_files() -> None:
    client = SKDLoginClient(username="u", password="p")
    page_by_url = {
        BlackboardClient.portal_url: """
        <ul class="courseListing">
          <li><a href="/webapps/blackboard/execute/courseMain?course_id=_1_1&id=_101_1">CS 101</a></li>
          <li><a href="/webapps/blackboard/execute/courseMain?course_id=_1_1&id=_101_1">CS 101 duplicate</a></li>
          <li><a href="/webapps/blackboard/execute/courseMain?id=_202_1">Math 202</a></li>
        </ul>
        """,
        "https://example.test/content": """
        <a href="/bbcswebdav/pid-1-dt-content-rid-1_1/xid-1_1">slides.pdf</a>
        <a href="/webapps/blackboard/execute/displayLearningUnit?course_id=_101_1&content_id=_9_1">Unit 1</a>
        """,
    }

    def fake_get(url, **kwargs):
        return FakeResponse(page_by_url[url], url=url)

    client.session.get = fake_get  # type: ignore[method-assign]
    bb = BlackboardClient(client)

    courses = bb.list_courses()
    assert [course.id for course in courses] == ["_101_1", "_202_1"]
    assert courses[0].name == "CS 101"

    files = bb.list_content_files("https://example.test/content")
    assert len(files) == 1
    assert files[0].name == "slides.pdf"
    assert files[0].url.startswith("https://example.test/bbcswebdav/")

    links = bb.list_content_links(
        "https://example.test/content",
        href_keywords=["displayLearningUnit"],
    )
    assert len(links) == 1
    assert links[0].kind == "learning_unit"


def test_fetch_blackboard_deadlines() -> None:
    client = SKDLoginClient(username="u", password="p")

    def fake_get(url, params=None, **kwargs):
        if url.endswith("/allCourseEvents"):
            assert params and "start" in params
            return FakeResponse(
                json_data=[
                    {
                        "title": "HW 1",
                        "calendarName": "CS 101",
                        "itemSourceId": "item1",
                        "end": "2026-06-20T23:59:00",
                        "attemptable": True,
                    }
                ],
                url=url,
                headers={"Content-Type": "application/json"},
            )
        if url.endswith("/pastDueEvents"):
            return FakeResponse(
                json_data=[
                    {
                        "title": "Old HW",
                        "calendarName": "Math 202",
                        "itemSourceId": "item2",
                        "end": "2026-06-01T12:00:00",
                        "attemptable": False,
                    }
                ],
                url=url,
                headers={"Content-Type": "application/json"},
            )
        raise AssertionError(url)

    client.session.get = fake_get  # type: ignore[method-assign]
    items = BlackboardClient(client).fetch_deadlines()

    assert [item.title for item in items] == ["Old HW", "HW 1"]
    assert items[0].platform == "blackboard"
    assert items[0].url == (
        f"{BLACKBOARD_BASE_URL}/webapps/calendar/launch/attempt/"
        "_blackboard.platform.gradebook2.GradableItem-item2"
    )


def test_fetch_page_text_extracts_main_content() -> None:
    client = SKDLoginClient(username="u", password="p")

    def fake_get(url, **kwargs):
        return FakeResponse(
            """
            <html>
              <div id="pageTitleDiv">Project Assignment 6</div>
              <div class="vtbegenerated">
                <p>Machine Learning project description.</p>
                <p>Submit your report.</p>
              </div>
            </html>
            """,
            url=url,
        )

    client.session.get = fake_get  # type: ignore[method-assign]
    page = BlackboardClient(client).fetch_page_text("https://example.test/page")

    assert page.title == "Project Assignment 6"
    assert "Machine Learning project description." in page.text
    assert "Submit your report." in page.text


def test_export_learning_unit_as_text_falls_back_to_page(tmp_path) -> None:
    client = SKDLoginClient(username="u", password="p")

    def fake_get(url, **kwargs):
        return FakeResponse(
            """
            <html>
              <h1>Project Assignment 6</h1>
              <div id="contentPanel">Machine Learning fallback page.</div>
            </html>
            """,
            url=url,
        )

    def fake_post(url, data=None, **kwargs):
        return FakeResponse('{"children": []}', url=url)

    client.session.get = fake_get  # type: ignore[method-assign]
    client.session.post = fake_post  # type: ignore[method-assign]

    out = tmp_path / "content.txt"
    path = BlackboardClient(client).export_learning_unit_as_text(
        "https://elearning.shanghaitech.edu.cn:8443/webapps/blackboard/execute/displayLearningUnit?course_id=_101_1&content_id=_9_1",
        out,
    )

    assert path == out
    text = out.read_text(encoding="utf-8")
    assert "# 1. Project Assignment 6" in text
    assert "Machine Learning fallback page." in text
