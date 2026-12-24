"""Offline tests for the installed SI100B skill. No real vault, account or course host."""

import importlib.util
import json
from pathlib import Path
import secrets
import ssl
import sys
from unittest.mock import Mock, call
from zipfile import ZipFile

import pytest


@pytest.fixture
def cli():
    script = Path(__file__).parents[1] / "agent/skills/skd-si100b-studio/scripts/studio.py"
    spec = importlib.util.spec_from_file_location("si100b_cli", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def context():
    return {"group": "demo", "allow_training": True, "admission": True, "datasets": ["devset-v1"],
            "environments": [{"id": "env", "online": True, "state": "ready"}]}


def test_compare_uses_cached_best_and_skips_incomparable_rows(cli):
    rows = [
        {"state": "running", "best": None},
        {"id": "new", "dataset": "a", "state": "succeeded", "epoch": 30,
         "best": {"epoch": 19, "val_macro_f1": 0.57}},
        {"id": "other", "dataset": "b", "state": "succeeded", "best": {"val_macro_f1": 0.91}},
        {"id": "old", "dataset": "a", "state": "succeeded", "best": {"val_macro_f1": 0.54}},
    ]
    result = cli.execute(Mock(return_value={"rows": rows}), "compare", {})
    assert result["previous"]["id"] == "old"
    assert result["latest"]["best"]["epoch"] == 19
    assert result["delta_val_macro_f1"] == pytest.approx(0.03)
    with pytest.raises(SystemExit):
        cli.compare(rows[:3])


def test_connect_validates_before_saving_and_never_prints_token(cli, monkeypatch, capsys, context):
    token = "si100b_" + secrets.token_urlsafe(32)
    store, request = Mock(), Mock(side_effect=[SystemExit("401"), context])
    monkeypatch.setattr(cli, "vault", lambda: store)
    monkeypatch.setattr(cli.Studio, "request", request)
    monkeypatch.setattr(sys, "argv", ["studio.py", "connect"])
    monkeypatch.setattr(sys, "stdin", Mock(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda _: "https://course.example:8443/")
    monkeypatch.setattr(cli, "getpass", lambda _: token)
    with pytest.raises(SystemExit, match="401"):
        cli.main()
    store.set_password.assert_not_called()
    cli.main()
    assert request.call_args_list == [call("context"), call("context")]
    assert json.loads(store.set_password.call_args.args[2])["token"] == token
    captured = capsys.readouterr()
    assert json.loads(captured.out)["group"] == "demo"
    assert token not in captured.out + captured.err


def test_no_pipes_or_credentials_in_urls(cli, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["studio.py", "connect"])
    monkeypatch.setattr(sys, "stdin", Mock(isatty=lambda: False))
    with pytest.raises(SystemExit, match="终端"):
        cli.main()
    for invalid in ("http://course.example", "https://user@course.example",
                    "https://course.example/path", "https://course.example/?redirect=other"):
        with pytest.raises(SystemExit):
            cli.course_site(invalid)


def test_https_bearer_scoped_path_no_redirect(cli, monkeypatch):
    connection = Mock()
    monkeypatch.setattr(cli, "HTTPSConnection", connection)
    conn = connection.return_value
    conn.getresponse.return_value.status = 307
    client = cli.Studio("https://course.example:8443", secrets.token_urlsafe())
    with pytest.raises(SystemExit, match="307"):
        cli.execute(client.request, "logs", {"job_id": "a/b", "after": 500})
    connection.assert_called_once_with("course.example", 8443, context=client.tls, timeout=30)
    assert client.tls.check_hostname and client.tls.verify_mode == ssl.CERT_REQUIRED
    conn.request.assert_called_once()
    assert conn.request.call_args.args == ("GET", "/api/agent/v1/jobs/a%2Fb/logs?after=500")
    assert conn.request.call_args.kwargs["headers"]["Authorization"] == "Bearer " + client.token
    conn.close.assert_called_once()


def test_bundle_is_certificate_only(cli, tmp_path, monkeypatch):
    bundle = tmp_path / "course.zip"
    with ZipFile(bundle, "w") as z:
        z.writestr("si100b-studio/scripts/studio.py", "raise AssertionError")
        z.writestr("si100b-studio/assets/studio.crt", "test certificate")
    tls = Mock()
    monkeypatch.setattr(cli.ssl, "SSLContext", tls)
    client = cli.Studio("https://course.example", secrets.token_urlsafe(), bundle)
    tls.assert_called_once_with(ssl.PROTOCOL_TLS_CLIENT)
    client.tls.load_verify_locations.assert_called_once_with(cadata="test certificate")
    assert list(tmp_path.iterdir()) == [bundle]


def test_train_preview_then_single_post(cli, context):
    body = {"environment_id": "env", "name": "one", "kind": "smoke", "dataset": "devset-v1",
            "entry": "train.py", "folder": "", "args": "--epochs 1"}
    request = Mock(side_effect=[context, context, {"id": "queued"}])
    plan = cli.execute(request, "train", dict(body, confirm=False))
    assert plan["preview"] and plan["payload"] == body
    request.assert_called_once_with("context")
    assert cli.execute(request, "train", dict(body, confirm=True))["id"] == "queued"
    assert request.call_args_list == [call("context"), call("context"), call("jobs", "POST", body)]


def test_custom_preview_matches_worker_without_sending_extra_fields(cli, context):
    body = dict(environment_id="env", name="custom", kind="train", dataset="devset-v1",
                folder="/workspace/emotion", entry="example_train.py",
                args='--epochs 4 --input-size 48 --channels 1 --data-dir "/home/runner/my data"')
    request = Mock(side_effect=[context, context, {"id": "queued"}])
    preview = cli.execute(request, "train", dict(body, confirm=False))
    assert preview["studio"] == {"epochs": 4, "input_size": 48, "input_channels": 1}
    request.assert_called_once_with("context")
    cli.execute(request, "train", dict(body, confirm=True))
    assert request.call_args_list[-1] == call("jobs", "POST", body)


@pytest.mark.parametrize("args", ["--channels=1", "--epochs 20 --epochs 50", "--input-size", "--epochs x"])
def test_ambiguous_metadata_never_posts(cli, context, args):
    request = Mock(return_value=context)
    with pytest.raises(SystemExit):
        cli.execute(request, "train", dict(environment_id="env", dataset="devset-v1",
                                           folder="/workspace", entry="a.py", args=args, confirm=True))
    request.assert_called_once_with("context")


@pytest.mark.parametrize("problem", ["readonly", "paused", "offline", "not_ready", "different_group", "dataset"])
def test_blocked_training_does_not_post(cli, context, problem):
    env = context["environments"][0]
    if problem == "readonly":
        context["allow_training"] = False
    elif problem == "paused":
        context["admission"] = False
    elif problem == "offline":
        env["online"] = False
    elif problem == "not_ready":
        env["state"] = "building"
    elif problem == "different_group":
        context["environments"] = []
    else:
        context["datasets"] = []
    request = Mock(return_value=context)
    with pytest.raises(SystemExit):
        cli.execute(request, "train", {"environment_id": "env", "dataset": "devset-v1", "confirm": True})
    request.assert_called_once_with("context")


def test_shortened_confirmation_is_never_a_write(cli, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["studio.py", "dry-run", "m", "--c"])
    store = Mock()
    monkeypatch.setattr(cli, "vault", store)
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    store.assert_not_called()


def test_dry_run_uses_group_model_shape_and_does_not_retry(cli, context):
    models = {"rows": [{"id": "m", "input_size": 48, "input_channels": 1, "name": "test"}]}
    payload = {"model_id": "m", "input_size": 48, "input_channels": 1}
    request = Mock(side_effect=[context, models, context, models, TimeoutError])
    result = cli.execute(request, "dry-run", {"model_id": "m", "confirm": False})
    assert result["payload"] == payload
    with pytest.raises(TimeoutError):
        cli.execute(request, "dry-run", {"model_id": "m", "confirm": True})
    assert request.call_args_list == [call("context"), call("models")] * 2 + [call("dry-run", "POST", payload)]
    with pytest.raises(SystemExit):
        cli.execute(Mock(side_effect=[context, models]), "dry-run", {"model_id": "other", "confirm": True})


def test_disconnect_clears_local_even_if_offline(cli, monkeypatch):
    store, request = Mock(), Mock(side_effect=TimeoutError)
    store.get_password.return_value = json.dumps({"origin": "https://course.example", "token": secrets.token_urlsafe()})
    monkeypatch.setattr(cli, "vault", lambda: store)
    monkeypatch.setattr(cli.Studio, "request", request)
    monkeypatch.setattr(sys, "argv", ["studio.py", "disconnect"])
    with pytest.raises(TimeoutError):
        cli.main()
    request.assert_called_once_with("token", "DELETE")
    store.delete_password.assert_called_once_with(cli.SERVICE, cli.ACCOUNT)
