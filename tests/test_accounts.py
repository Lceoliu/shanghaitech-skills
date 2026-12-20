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


def test_run_setup_saves_both_and_can_skip_mail(store):
    inputs = iter(["2023000001", "2023000001@shanghaitech.edu.cn"])
    secrets = iter(["ids-secret-fake", "mail-secret-fake"])
    messages = []
    saved = accounts.run_setup(
        input_fn=lambda _: next(inputs),
        secret_fn=lambda _: next(secrets),
        print_fn=messages.append,
    )
    assert saved == ["ids/default", "campus-mail/default"]
    assert accounts.get_account("ids", "default").username == "2023000001"
    assert accounts.get_account("ids", "default").password == "ids-secret-fake"
    assert accounts.get_account("campus-mail", "default").username == "2023000001@shanghaitech.edu.cn"
    assert accounts.get_account("campus-mail", "default").password == "mail-secret-fake"

    # Second run with empty inputs preserves existing IDS and skips mail cleanly
    empty_inputs = iter(["", ""])
    saved_second = accounts.run_setup(
        input_fn=lambda _: next(empty_inputs),
        secret_fn=lambda _: pytest.fail("secret prompt should not run when username is empty"),
        print_fn=messages.append,
    )
    assert saved_second == []
    assert accounts.get_account("ids", "default").password == "ids-secret-fake"
    assert accounts.get_account("campus-mail", "default").password == "mail-secret-fake"


def test_list_configured_accounts_and_status_cli_never_leak_secrets(store, monkeypatch, capsys):
    accounts.save_account("ids", "default", "2023000001", "super-secret-ids")
    accounts.save_account("campus-mail", "default", "user@shanghaitech.edu.cn", "super-secret-mail")
    rows = accounts.list_configured_accounts()
    assert len(rows) == 2
    assert rows[0]["provider"] == "campus-mail"
    assert rows[0]["has_secret"] is True
    assert rows[1]["provider"] == "ids"
    assert rows[1]["has_secret"] is True

    monkeypatch.setattr("sys.argv", ["accounts", "status", "--json"])
    assert accounts.main() == 0
    out = capsys.readouterr().out
    assert "super-secret-ids" not in out
    assert "super-secret-mail" not in out
    parsed = json.loads(out)
    assert {item["provider"] for item in parsed} == {"ids", "campus-mail"}
    assert all("password" not in item for item in parsed)


def test_list_configured_accounts_resilient_when_vault_unavailable(store, monkeypatch):
    accounts.save_account("ids", "default", "2023000001", "ids-secret-fake")

    def _unavailable():
        raise accounts.AccountError("unavailable")

    monkeypatch.setattr(accounts, "_backend", _unavailable)
    rows = accounts.list_configured_accounts()
    assert len(rows) == 1
    assert rows[0]["provider"] == "ids"
    assert rows[0]["has_secret"] is False


def test_accounts_root_prefers_windows_shell_folder_over_redirected_localappdata(monkeypatch, tmp_path):
    monkeypatch.delenv("SKD_ACCOUNTS_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "redirected"))
    real_local = tmp_path / "real_local"
    monkeypatch.setattr(accounts, "_windows_local_appdata", lambda: real_local)
    assert accounts._accounts_root() == real_local / "ShanghaiTechSkills" / "accounts"
