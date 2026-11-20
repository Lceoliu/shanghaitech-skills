"""Unit tests for the Blackboard attachment download CLI."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from skd_login_components.blackboard import BLACKBOARD_BASE_URL


pytestmark = pytest.mark.extras
SCRIPT_PATH = (
    Path(__file__).parents[1]
    / "agent"
    / "skills"
    / "skd-blackboard-content"
    / "scripts"
    / "download_blackboard_attachments.py"
)


def load_cli() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "download_blackboard_attachments", SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(
        self,
        *,
        text: str = "",
        url: str,
        headers: dict[str, str],
        content: bytes = b"",
        status_code: int = 200,
    ) -> None:
        self.text = text
        self.url = url
        self.headers = headers
        self.content = content
        self.status_code = status_code
        self.closed = False

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def iter_content(self, chunk_size: int):
        assert chunk_size == 1024 * 1024
        yield self.content

    def close(self) -> None:
        self.closed = True


def test_select_sections_requires_an_explicit_match() -> None:
    cli = load_cli()
    assert cli.normalize_extensions([" PDF ", ".PPTX"]) == {".pdf", ".pptx"}
    sections = [
        ("Announcements", f"{BLACKBOARD_BASE_URL}/webapps/blackboard/announce"),
        ("Course Content", f"{BLACKBOARD_BASE_URL}/webapps/blackboard/content"),
    ]

    selected = cli.select_sections(
        sections, query="course content", all_sections=False
    )
    assert selected == [sections[1]]

    with pytest.raises(RuntimeError, match="Available sections"):
        cli.select_sections(sections, query="slides", all_sections=False)


def test_crawl_attachments_respects_depth_and_file_query() -> None:
    cli = load_cli()
    content_url = f"{BLACKBOARD_BASE_URL}/webapps/blackboard/content/listContent.jsp"
    nested_url = f"{BLACKBOARD_BASE_URL}/webapps/blackboard/content/nested.jsp"
    direct_file = f"{BLACKBOARD_BASE_URL}/bbcswebdav/xid-direct"
    nested_file = f"{BLACKBOARD_BASE_URL}/bbcswebdav/xid-nested"
    pages = {
        content_url: FakeResponse(
            text=f"""
            <h1>Course Content</h1>
            <a href="{direct_file}">Lecture 1 PDF</a>
            <a href="{nested_url}">Week 2</a>
            """,
            url=content_url,
            headers={"Content-Type": "text/html; charset=utf-8"},
        ),
        nested_url: FakeResponse(
            text=f'<h1>Week 2</h1><a href="{nested_file}">Lecture 2 PDF</a>',
            url=nested_url,
            headers={"Content-Type": "text/html"},
        ),
    }

    class FakeBlackboard:
        def resolve(self, url: str):
            return pages[url]

    direct, visited = cli.crawl_attachments(
        FakeBlackboard(),
        [("Course Content", content_url)],
        file_query="lecture pdf",
        max_depth=0,
        max_pages=10,
    )
    assert visited == 1
    assert [item["url"] for item in direct] == [direct_file]

    recursive, visited = cli.crawl_attachments(
        FakeBlackboard(),
        [("Course Content", content_url)],
        file_query="lecture pdf",
        max_depth=1,
        max_pages=10,
    )
    assert visited == 2
    assert [item["url"] for item in recursive] == [direct_file, nested_file]


def test_download_attachment_uses_response_filename_and_streams(tmp_path) -> None:
    cli = load_cli()
    response = FakeResponse(
        url=f"{BLACKBOARD_BASE_URL}/bbcswebdav/xid-1",
        headers={
            "Content-Type": "application/pdf",
            "Content-Disposition": "attachment; filename*=UTF-8''Lecture%201.pdf",
        },
        content=b"%PDF-test",
    )

    class FakeSession:
        def get(self, url: str, **kwargs):
            assert url.endswith("xid-1")
            assert kwargs["stream"] is True
            return response

    blackboard = type(
        "FakeBlackboard",
        (),
        {
            "client": type(
                "FakeClient", (), {"session": FakeSession(), "timeout": 20}
            )(),
            "verify_tls": True,
        },
    )()
    attachment = {
        "name": "Lecture 1",
        "url": f"{BLACKBOARD_BASE_URL}/bbcswebdav/xid-1",
        "status": "pending",
    }

    cli.download_attachment(
        blackboard,
        attachment,
        tmp_path,
        allowed_extensions={".pdf"},
    )

    saved_path = Path(attachment["saved_path"])
    assert saved_path.name == "Lecture 1.pdf"
    assert saved_path.read_bytes() == b"%PDF-test"
    assert attachment["status"] == "downloaded"
    assert attachment["size_bytes"] == 9
    assert response.closed is True


def test_download_attachment_skips_non_matching_extension(tmp_path) -> None:
    cli = load_cli()
    response = FakeResponse(
        url=f"{BLACKBOARD_BASE_URL}/bbcswebdav/xid-2",
        headers={"Content-Type": "application/pdf"},
        content=b"%PDF-test",
    )

    class FakeSession:
        def get(self, url: str, **kwargs):
            return response

    blackboard = type(
        "FakeBlackboard",
        (),
        {
            "client": type(
                "FakeClient", (), {"session": FakeSession(), "timeout": 20}
            )(),
            "verify_tls": True,
        },
    )()
    attachment = {
        "name": "Lecture 2",
        "url": f"{BLACKBOARD_BASE_URL}/bbcswebdav/xid-2",
        "status": "pending",
    }

    cli.download_attachment(
        blackboard,
        attachment,
        tmp_path,
        allowed_extensions={".pptx"},
    )

    assert attachment["status"] == "skipped_extension"
    assert list(tmp_path.iterdir()) == []
    assert response.closed is True
