"""No course account or data. Tensor tests use the optional training dependencies."""

import json
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest


ASSETS = Path(__file__).parents[1] / "agent/skills/skd-si100b-studio/assets"
CONFIG = dict(epochs=5, input_size=48, channels=1)
METRICS = dict(loss=0.9, acc=0.6, val_loss=0.7, val_acc=0.65, val_macro_f1=0.61, lr=0.001)


@pytest.fixture
def adapter(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ASSETS))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path))
    monkeypatch.delenv("RESUME_CHECKPOINT", raising=False)
    monkeypatch.delenv("STUDIO_CHECKPOINTS", raising=False)
    from studio_adapter import StudioAdapter

    return StudioAdapter


@pytest.mark.parametrize("rule,best", [("macro_f1", 1), ("acc", 2), ("loss", 2)])
def test_metrics_are_live_and_follow_the_export(adapter, tmp_path, rule, best):
    studio = adapter(dict(CONFIG, select_by=rule))
    studio.save_best = Mock()
    assert studio.log_metrics(1, model="first", **METRICS)
    file = tmp_path / "metrics.jsonl"
    assert json.loads(file.read_text())["epoch"] == 1
    values = dict(METRICS, val_acc=0.7, val_loss=0.6)
    studio.log_metrics(2, model="second", **values)
    assert not studio.log_metrics(3, model="third", **values)
    rows = [json.loads(line) for line in file.read_text().splitlines()]
    assert [m["best_epoch"] for m in rows] == [1, best, best]
    assert rows[-1]["elapsed_sec"] >= rows[0]["elapsed_sec"] >= 0
    assert rows[-1].keys() == set(METRICS) | {"epoch", "elapsed_sec", "best_epoch"}
    assert studio.save_best.call_count == best
    studio.save_best.assert_called_with("first" if best == 1 else "second")
    with pytest.raises(ValueError, match="Epoch"):
        studio.log_metrics(3, model="repeat", **METRICS)


@pytest.mark.parametrize("bad", [{"loss": float("nan")}, {"val_acc": 80}, {"val_macro_f1": -1}])
def test_bad_metric_never_publishes_a_best(adapter, tmp_path, bad):
    studio = adapter(CONFIG)
    with pytest.raises(ValueError):
        studio.log_metrics(1, model=None, **{**METRICS, **bad})
    assert not list(tmp_path.iterdir())


def test_export_failure_does_not_publish_a_new_epoch(adapter, tmp_path):
    studio = adapter(CONFIG)
    studio.save_best = Mock(side_effect=RuntimeError("bad export"))
    with pytest.raises(RuntimeError, match="bad export"):
        studio.log_metrics(1, model=None, **METRICS)
    assert studio.best_epoch == 0
    assert not list(tmp_path.iterdir())


def test_rotation_and_resume_keep_historical_best(adapter, tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    np = pytest.importorskip("numpy")
    import random

    model = torch.nn.Linear(2, 7)
    opt = torch.optim.AdamW(model.parameters())
    scheduler = torch.optim.lr_scheduler.StepLR(opt, 1)
    studio = adapter(CONFIG)
    studio.save_best = Mock()
    (tmp_path / "best.onnx").write_bytes(b"historical best")
    assert studio.resume(model, opt, scheduler) == 1
    monkeypatch.setenv("STUDIO_CHECKPOINTS", "1")
    for epoch in range(1, 4):
        opt.zero_grad()
        model(torch.ones(1, 2)).sum().backward()
        opt.step()
        scheduler.step()
        studio.log_metrics(epoch, model=model, **METRICS)
        studio.save_checkpoint(model, opt, scheduler, step=epoch * 8)
    expected = (random.random(), np.random.rand(), torch.rand(1).item())
    files = sorted((tmp_path / "checkpoints").iterdir())
    assert [p.name for p in files] == ["epoch-2.pt", "epoch-3.pt"]
    monkeypatch.setenv("RESUME_CHECKPOINT", str(files[-1]))
    restored = torch.nn.Linear(2, 7)
    opt2 = torch.optim.AdamW(restored.parameters())
    schedule2 = torch.optim.lr_scheduler.StepLR(opt2, 1)
    resumed = adapter(CONFIG, output_dir=tmp_path / "next")
    assert resumed.resume(restored, opt2, schedule2) == 4
    assert (random.random(), np.random.rand(), torch.rand(1).item()) == expected
    assert resumed.step == 24 and resumed.best_epoch == 1
    assert torch.equal(model.weight, restored.weight)
    assert opt2.param_groups[0]["lr"] == opt.param_groups[0]["lr"]
    assert schedule2.last_epoch == scheduler.last_epoch
    assert not resumed.log_metrics(4, model=restored, **METRICS)
    assert (resumed.out / "best.onnx").read_bytes() == b"historical best"
    with pytest.raises(ValueError, match="arguments"):
        adapter(dict(CONFIG, epochs=9)).resume(restored, opt2, schedule2)


@pytest.mark.parametrize("channels", [1, 3])
def test_ckpt_to_dynamic_onnx_without_fake_metrics(adapter, tmp_path, monkeypatch, channels):
    torch = pytest.importorskip("torch")
    onnx = pytest.importorskip("onnx")
    from onnx.reference import ReferenceEvaluator
    from example_train import build_model
    import export_onnx

    model = build_model(channels).eval()
    weights = {"module." + k: v for k, v in model.state_dict().items()}
    path = tmp_path / "my.ckpt"
    torch.save({"state_dict": weights}, path)
    monkeypatch.setattr(sys, "argv", ["export_onnx.py", "--checkpoint", str(path),
                                     "--strip-prefix", "module.", "--input-size", "48",
                                     "--channels", str(channels)])
    export_onnx.main()
    assert not (tmp_path / "metrics.jsonl").exists()
    graph = onnx.load(str(tmp_path / "best.onnx"))
    onnx.checker.check_model(graph)
    runtime = ReferenceEvaluator(graph)
    for batch in (1, 3):
        x = torch.randn(batch, channels, 48, 48)
        logits, = runtime.run(None, {"images": x.numpy()})
        torch.testing.assert_close(torch.from_numpy(logits), model(x), rtol=1e-4, atol=1e-5)


def test_wrong_classes_preserves_previous_model(adapter, tmp_path):
    torch = pytest.importorskip("torch")
    out = tmp_path / "best.onnx"
    out.write_bytes(b"best")
    bad = torch.nn.Sequential(torch.nn.Flatten(), torch.nn.Linear(48 * 48, 8))
    with pytest.raises(ValueError, match="logits"):
        adapter(CONFIG).save_best(bad)
    assert bad.training and out.read_bytes() == b"best"
