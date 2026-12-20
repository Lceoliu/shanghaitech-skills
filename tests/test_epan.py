"""Mocked unit tests for skd_epan (no real credentials or network required)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from wsgidav.dav_error import DAVError

from skd_epan.client import (
    DEFAULT_CREDENTIAL_CANDIDATES,
    EpanClient,
    EpanEntry,
    EpanRevision,
    EpanSearchHit,
    EpanUserInfo,
    encode_remote_path,
    normalize_remote_path,
)
from skd_epan.dav_provider import EpanDAVProvider, EpanRangeStream
from skd_epan.mount import normalize_drive_letter
from skd_login import SKDLoginClient, accounts

pytestmark = pytest.mark.extras


class _MemoryStore:
    def __init__(self) -> None:
        self.secrets: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.secrets.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.secrets[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        del self.secrets[(service, username)]


def test_normalize_and_encode_paths():
    assert normalize_remote_path("") == "/"
    assert normalize_remote_path("/") == "/"
    assert normalize_remote_path("foo/bar/") == "/foo/bar"
    assert normalize_remote_path(r"\a\b\c") == "/a/b/c"
    assert encode_remote_path("/课程 资料/8_final.pdf") == "/%E8%AF%BE%E7%A8%8B%20%E8%B5%84%E6%96%99/8_final.pdf"
    assert encode_remote_path("/") == "/"


def test_normalize_drive_letter():
    assert normalize_drive_letter("p") == "P:"
    assert normalize_drive_letter("P:\\") == "P:"
    with pytest.raises(ValueError):
        normalize_drive_letter("PP:")


def test_extract_sso_tokens():
    resp = MagicMock()
    resp.url = (
        "https://epan.shanghaitech.edu.cn/user/third_page"
        "?X-LENOVO-SESS-ID=abc123&S=DEAD9999&status=true"
    )
    sess_id, s_tok = EpanClient._extract_tokens_from_sso_response(resp)
    assert sess_id == "abc123"
    assert s_tok == "DEAD9999"


def test_search_hit_and_revision_parsing():
    hit = EpanSearchHit.from_fulltext(
        {
            "title": "<em>FINAL</em> PROJECT",
            "path": "/CS160/FINAL PROJECT",
            "is_dir": True,
            "path_type": "share_in",
            "neid": "123",
            "nsid": "24048",
            "creator": "Alice",
        }
    )
    assert hit.name == "FINAL PROJECT"
    assert hit.path == "/CS160/FINAL PROJECT"
    assert hit.path_type == "share_in"
    assert hit.nsid == 24048

    rev = EpanRevision.from_payload(
        {
            "version": "v2",
            "rev": "deadbeef",
            "op": "update",
            "bytes": 4096,
            "modified": "2025-05-27T00:57:43+0800",
            "user": "Bob",
            "hash": "abc",
            "is_deleted": False,
        }
    )
    assert rev.version == "v2"
    assert rev.rev == "deadbeef"
    assert rev.size == 4096


def test_plan_sync_push_and_pull(tmp_path: Path):
    (tmp_path / "same.txt").write_bytes(b"12345")
    (tmp_path / "new.txt").write_bytes(b"hello world")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "changed.txt").write_bytes(b"updated content")

    client = EpanClient(session_state_path=tmp_path / "sess.json")
    remote_entries = [
        EpanEntry(
            path="/sync_test/same.txt",
            name="same.txt",
            is_dir=False,
            size=5,
            modified_ts=1700000000.0,
            modified_str="",
            neid="1",
            nsid=41022,
            rev="r1",
            hash="h1",
            path_type="self",
            mime_type="text/plain",
            access_mode=4095,
        ),
        EpanEntry(
            path="/sync_test/sub/changed.txt",
            name="changed.txt",
            is_dir=False,
            size=3,
            modified_ts=1700000000.0,
            modified_str="",
            neid="2",
            nsid=41022,
            rev="r2",
            hash="h2",
            path_type="self",
            mime_type="text/plain",
            access_mode=4095,
        ),
        EpanEntry(
            path="/sync_test/only_remote.txt",
            name="only_remote.txt",
            is_dir=False,
            size=9,
            modified_ts=1700000000.0,
            modified_str="",
            neid="3",
            nsid=41022,
            rev="r3",
            hash="h3",
            path_type="self",
            mime_type="text/plain",
            access_mode=4095,
        ),
    ]
    client.stat = MagicMock(return_value=remote_entries[0])
    client.walk = MagicMock(return_value=[("/sync_test", remote_entries)])

    push_actions = client.plan_sync(tmp_path, "/sync_test", direction="push", delete_extra=True)
    by_rel = {a.rel_path: a.kind for a in push_actions}
    assert by_rel["same.txt"] == "skip"
    assert by_rel["new.txt"] == "upload"
    assert by_rel["sub/changed.txt"] == "upload"
    assert by_rel["only_remote.txt"] == "delete_remote"

    pull_actions = client.plan_sync(tmp_path, "/sync_test", direction="pull", delete_extra=True)
    by_rel_pull = {a.rel_path: a.kind for a in pull_actions}
    assert by_rel_pull["same.txt"] == "skip"
    assert by_rel_pull["sub/changed.txt"] == "download"
    assert by_rel_pull["only_remote.txt"] == "download"
    assert by_rel_pull["new.txt"] == "delete_local"


def test_dav_provider_space_all_and_readonly():
    mock_client = MagicMock(spec=EpanClient)
    mock_client.get_user_info.return_value = EpanUserInfo(
        uid=1,
        account_id=1,
        user_name="Test",
        user_slug="2023000001",
        email="test@shanghaitech.edu.cn",
        quota=1000,
        used=200,
        region="https://epan.shanghaitech.edu.cn:10081",
    )
    mock_client.stat.return_value = EpanEntry(
        path="/",
        name="",
        is_dir=True,
        size=0,
        modified_ts=1700000000.0,
        modified_str="2025-01-01T00:00:00+0800",
        neid="1",
        nsid=41022,
        rev="",
        hash="",
        path_type="self",
        mime_type="directory",
        access_mode=4095,
    )

    provider = EpanDAVProvider(mock_client, space="all", read_only=False)
    environ = {"wsgidav.provider": provider}
    root = provider.get_resource_inst("/", environ)
    assert root is not None
    assert root.get_member_names() == ["self", "ent", "share_in"]
    assert root.get_used_bytes() == 200
    assert root.get_available_bytes() == 800

    with pytest.raises(DAVError):
        provider.require_writable("ent")
    with pytest.raises(DAVError):
        provider.require_writable("share_in")
    provider.require_writable("self")


def test_range_stream_seek_and_read():
    data = b"0123456789abcdefghij"

    def fake_open_download(path, *, space="self", start_byte=0, end_byte=None, **kwargs):
        resp = MagicMock()
        chunk = data[start_byte:]
        resp.iter_content.return_value = iter([chunk[:4], chunk[4:]])
        return resp

    mock_client = MagicMock(spec=EpanClient)
    mock_client.open_download.side_effect = fake_open_download

    stream = EpanRangeStream(mock_client, "/test.bin", "self", len(data))
    assert stream.read(5) == b"01234"
    assert stream.tell() == 5
    stream.seek(10)
    assert stream.read(6) == b"abcdef"
    assert stream.tell() == 16
    stream.close()


def test_no_hardcoded_personal_credential_candidates(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("SKD_CREDENTIAL_PATH", raising=False)
    assert DEFAULT_CREDENTIAL_CANDIDATES == ()
    client = EpanClient(session_state_path=tmp_path / "sess.json")
    assert client.credential_path is None


def test_epan_uses_unified_ids_account_profile(monkeypatch, tmp_path: Path):
    store = _MemoryStore()
    monkeypatch.setenv("SKD_ACCOUNTS_DIR", str(tmp_path / "accounts"))
    monkeypatch.delenv("SKD_CREDENTIAL_PATH", raising=False)
    monkeypatch.delenv("SKD_IDS_PROFILE", raising=False)
    monkeypatch.setattr(accounts, "_backend", lambda: store)
    accounts.save_account("ids", "default", "2023000001", "ids-fake-pw")

    captured: dict[str, object] = {}

    class _FakeCAS(SKDLoginClient):
        def restore_or_login(self) -> bool:
            captured["credential_path"] = self.credential_path
            self._ensure_credentials()
            captured["username"] = self.username
            captured["password"] = self.password
            return False

    monkeypatch.setattr("skd_epan.client.SKDLoginClient", _FakeCAS)
    client = EpanClient(session_state_path=tmp_path / "sess.json")
    with pytest.raises(Exception, match="ShanghaiTech CAS login failed"):
        client._sso_login_unlocked()

    assert captured["credential_path"] is None
    assert captured["username"] == "2023000001"
    assert captured["password"] == "ids-fake-pw"
