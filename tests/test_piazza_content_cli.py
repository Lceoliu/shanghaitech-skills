"""Unit tests for the Piazza content skill script."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType


SCRIPT_PATH = (
    Path(__file__).parents[1]
    / "agent"
    / "skills"
    / "skd-piazza-content"
    / "scripts"
    / "export_piazza_content.py"
)


def load_cli() -> ModuleType:
    spec = importlib.util.spec_from_file_location("export_piazza_content", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_parse_course_id() -> None:
    cli = load_cli()

    assert (
        cli.parse_course_id("https://piazza.com/class/mm0eeh4tgm2x2/post/40")
        == "mm0eeh4tgm2x2"
    )
    assert cli.parse_course_id("https://piazza.com/") is None


def test_latest_history_uses_newest_created_entry() -> None:
    cli = load_cli()
    post = {
        "history": [
            {"created": "2026-06-01T08:00:00Z", "content": "old text"},
            {"created": "2026-06-02T08:00:00Z", "content": "new text"},
        ]
    }

    assert cli.latest_history_text(post) == "new text"


def test_collect_search_accepts_list_and_feed_shapes() -> None:
    cli = load_cli()

    class FakeClient:
        def __init__(self, result):
            self.result = result

        def search(self, course_id: str, query: str):
            assert course_id == "course-id"
            assert query == "final exam"
            return self.result

    list_result = cli.collect_search(
        FakeClient([{"id": "1"}, {"id": "2"}]),
        "course-id",
        "final exam",
        limit=1,
    )
    feed_result = cli.collect_search(
        FakeClient({"feed": [{"id": "3"}]}),
        "course-id",
        "final exam",
        limit=10,
    )

    assert list_result == [{"id": "1"}]
    assert feed_result == [{"id": "3"}]


def test_render_post_uses_public_number_and_instructor_answer() -> None:
    cli = load_cli()
    rendered = cli.render_post(
        {
            "id": "internal-id",
            "nr": 40,
            "type": "note",
            "history": [
                {
                    "created": "2026-06-02T08:00:00Z",
                    "subject": "Final Exam Arrangement",
                    "content": "Latest requirements.",
                }
            ],
            "children": [
                {
                    "type": "i_answer",
                    "history": [{"content": "TA clarification."}],
                }
            ],
        },
        course_id="course-id",
    )

    assert "# Post 40: Final Exam Arrangement" in rendered
    assert "https://piazza.com/class/course-id/post/40" in rendered
    assert "Internal ID: internal-id" in rendered
    assert "## Instructor/TA Answer" in rendered
    assert "TA clarification." in rendered
