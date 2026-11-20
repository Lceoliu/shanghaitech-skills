import json
from contextlib import closing

import pytest

from skd_login import SKDLoginClient
from skd_login import accounts


class MemoryStore:
    def __init__(self):
        self.secrets = {}

    def get_password(self, service, username):
        return self.secrets.get((service, username))

    def set_password(self, service, username, password):
        self.secrets[(service, username)] = password

    def delete_password(self, service, username):
        del self.secrets[(service, username)]


@pytest.fixture
def store(monkeypatch, tmp_path):
    backend = MemoryStore()
    monkeypatch.setenv("SKD_ACCOUNTS_DIR", str(tmp_path))
    monkeypatch.delenv("SKD_IDS_PROFILE", raising=False)
    monkeypatch.setattr(accounts, "_backend", lambda: backend)
    return backend


def test_provider_and_instance_boundaries_and_no_plaintext(store, tmp_path):
    accounts.save_account("ids", "default", "fixture", "campus-fake")
    accounts.save_account("campus-mail", "default", "fixture", "mail-fake")
    accounts.save_account("hydro", "Fall", "fixture", "oj-fake", url="https://Test.Example/d/cs/")
    assert accounts.get_account("ids").password == "campus-fake"
    assert accounts.get_account("campus-mail").base_url == "imaps://imap.shanghaitech.edu.cn:993"
    assert accounts.get_account("hydro", "fall").base_url == "https://test.example/d/cs"
    assert len(store.secrets) == 3
    for path in tmp_path.rglob("*.json"):
        metadata = json.loads(path.read_text(encoding="utf-8"))
        assert set(metadata) == {"username", "base_url"}
        assert "-fake" not in path.read_text(encoding="utf-8")
    with pytest.raises(accounts.AccountError, match="Configure hydro/other"):
        accounts.get_account("hydro", "other")


def test_changed_hydro_origin_cannot_reuse_an_old_secret(store, tmp_path):
    accounts.save_account("hydro", "cs", "fixture", "oj-fake", url="https://first.example/d/cs")
    path = tmp_path / "hydro/cs.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["base_url"] = "https://second.example/d/cs"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(accounts.AccountError, match="No credential"):
        accounts.get_account("hydro", "cs")


@pytest.mark.parametrize("url", ["http://example.org", "https://user@example.org", "https://example.org/#x", "https://example.org\\@host"])
def test_hydro_rejects_unsafe_urls(store, url):
    with pytest.raises(accounts.AccountError):
        accounts.save_account("hydro", "cs", "fixture", "oj-fake", url=url)
    assert not store.secrets


def test_ids_client_uses_selected_binding_not_mail_or_legacy_environment(store, monkeypatch):
    accounts.save_account("ids", "campus", "fixture-id", "campus-fake")
    accounts.save_account("campus-mail", "campus", "fixture-mail", "mail-fake")
    monkeypatch.setenv("SKD_IDS_PROFILE", "campus")
    monkeypatch.setenv("SKD_USERNAME", "legacy-fixture")
    monkeypatch.setenv("SKD_PASSWORD", "legacy-fake")
    with closing(SKDLoginClient()) as client:
        client._ensure_credentials()
        assert (client.username, client.password) == ("fixture-id", "campus-fake")
    monkeypatch.setenv("SKD_IDS_PROFILE", "missing")
    with closing(SKDLoginClient()) as client:
        with pytest.raises(accounts.AccountError, match="Configure ids"):
            client._ensure_credentials()


def test_forget_only_removes_requested_binding(store):
    accounts.save_account("ids", "default", "fixture", "campus-fake")
    accounts.save_account("campus-mail", "default", "fixture", "mail-fake")
    accounts.forget_account("campus-mail")
    assert accounts.is_configured("ids")
    assert not accounts.is_configured("campus-mail")
    assert len(store.secrets) == 1
