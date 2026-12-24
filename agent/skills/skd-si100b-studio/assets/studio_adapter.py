"""SI100B Studio training I/O. Copy alongside your entry point; no API token needed."""

import json
import math
import os
from pathlib import Path
import random
import time
import warnings


CLASSES = ("angry", "disgust", "fear", "happy", "neutral", "sad", "surprise")
SIZES = (48, 64, 96, 112, 160, 224)
MIB = 1024 ** 2


class StudioAdapter:
    """Single writer for one Studio run. Use a fresh directory for local runs."""

    def __init__(self, args, *, output_dir=None):
        config = args if isinstance(args, dict) else vars(args)
        self.args = {key: str(v) if isinstance(v, Path) else v for key, v in config.items()}
        self.epochs = self.args["epochs"]
        self.size = self.args["input_size"]
        self.channels = self.args["channels"]
        self.rule = self.args.get("select_by", "macro_f1")
        if self.size not in SIZES or self.channels not in (1, 3):
            raise ValueError("Unsupported Studio input size or channels")
        if self.rule not in ("macro_f1", "acc", "loss"):
            raise ValueError("select_by must be macro_f1, acc or loss")
        self.out = Path(output_dir if output_dir is not None else os.environ["OUTPUT_DIR"])
        self.out.mkdir(parents=True, exist_ok=True)
        self.best = -math.inf
        self.best_epoch = self.epoch = self.step = 0
        self._points = []
        self.started = time.monotonic()

    def save_best(self, model):
        """Export a standalone classifier. log_metrics calls this on improvement."""
        import torch

        if sum(p.numel() for p in model.parameters()) > 50_000_000:
            raise ValueError("Model exceeds 50M parameters")
        device = next(model.parameters()).device
        sample = torch.zeros(2, self.channels, self.size, self.size, device=device)
        tmp = self.out / "pending.onnx"
        training = model.training
        try:
            model.eval()
            with torch.no_grad():
                logits = model(sample)
                if not isinstance(logits, torch.Tensor) or logits.shape != (2, len(CLASSES)):
                    raise ValueError("Expected a single [batch, 7] logits tensor")
                if not torch.isfinite(logits).all():
                    raise ValueError("Non-finite logits")
                torch.onnx.export(
                    model, sample, tmp, opset_version=17, dynamo=False,
                    input_names=["images"], output_names=["logits"],
                    dynamic_axes={"images": {0: "batch"}, "logits": {0: "batch"}},
                )
            if tmp.stat().st_size > 250 * MIB:
                raise ValueError("ONNX exceeds 250 MiB")
            tmp.replace(self.out / "best.onnx")
        finally:
            model.train(training)
            tmp.unlink(missing_ok=True)

    def log_metrics(self, epoch, *, model, loss, acc, val_loss, val_acc, val_macro_f1, lr):
        """Call once per completed epoch. Return whether this became the best model."""
        if type(epoch) is not int or not self.epoch < epoch <= self.epochs:
            raise ValueError("Epoch must increase and must not exceed --epochs")
        row = dict(epoch=epoch, loss=float(loss), acc=float(acc), val_loss=float(val_loss),
                   val_acc=float(val_acc), val_macro_f1=float(val_macro_f1), lr=float(lr))
        if not all(math.isfinite(x) for x in row.values()):
            raise ValueError("Non-finite metric")
        if not all(0 <= row[k] <= 1 for k in ("acc", "val_acc", "val_macro_f1")):
            raise ValueError("Accuracy and Macro-F1 must be fractions in [0, 1]")
        score = {"macro_f1": row["val_macro_f1"], "acc": row["val_acc"],
                 "loss": -row["val_loss"]}[self.rule]
        improved = score > self.best
        if improved:
            self.save_best(model)
            self.best, self.best_epoch = score, epoch
        row.update(best_epoch=self.best_epoch, elapsed_sec=time.monotonic() - self.started)
        with (self.out / "metrics.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, allow_nan=False) + "\n")
        self.epoch = epoch
        return improved

    def save_checkpoint(self, model, optimizer, schedule, *, step, scaler=None):
        """Commit a full epoch for the Worker. Upload policy stays with Studio."""
        self.step = int(step)
        if os.environ.get("STUDIO_CHECKPOINTS") != "1" or self.epoch == self.epochs:
            return
        if not self.epoch:
            raise ValueError("Call log_metrics before save_checkpoint")
        import numpy as np
        import torch

        folder = self.out / "checkpoints"
        folder.mkdir(exist_ok=True)
        pending = folder / "pending.tmp"
        # Keep the last complete point during the write; never stage three copies.
        if len(self._points) == 2:
            self._points.pop(0).unlink(missing_ok=True)
        ns = np.random.get_state()
        point = {
            "format": "studio-epoch-v1", "args": self.args,
            "model": model.state_dict(), "optimizer": optimizer.state_dict(),
            "schedule": schedule.state_dict() if schedule is not None else None,
            "scaler": scaler.state_dict() if scaler is not None else None,
            "epoch": self.epoch, "step": self.step, "sampler_next_batch": 0,
            "best": self.best, "best_epoch": self.best_epoch,
            "best_onnx": torch.frombuffer(
                bytearray((self.out / "best.onnx").read_bytes()), dtype=torch.uint8
            ),
            "python_rng": random.getstate(),
            "numpy_rng": (ns[0], ns[1].tolist(), *ns[2:]),
            "cpu_rng": torch.get_rng_state(), "cuda_rng": torch.cuda.get_rng_state_all(),
        }
        try:
            torch.save(point, pending)
            if pending.stat().st_size > 512 * MIB:
                warnings.warn("Checkpoint exceeds 512 MiB; not published. Reduce optimizer state.")
                return
            published = pending.replace(folder / f"epoch-{self.epoch}.pt")
            self._points.append(published)
        finally:
            pending.unlink(missing_ok=True)

    def resume(self, model, optimizer, schedule, *, scaler=None):
        """Restore the last complete epoch, returning the next 1-based epoch."""
        path = os.environ.get("RESUME_CHECKPOINT")
        if not path:
            return 1
        import numpy as np
        import torch

        point = torch.load(path, map_location="cpu", weights_only=True)
        if point["format"] != "studio-epoch-v1" or point["args"] != self.args:
            raise ValueError("Checkpoint format or training arguments changed")
        model.load_state_dict(point["model"])
        optimizer.load_state_dict(point["optimizer"])
        for key, component in (("schedule", schedule), ("scaler", scaler)):
            if (component is None) != (point[key] is None):
                raise ValueError(f"Checkpoint and training disagree about {key}")
            if component is not None:
                component.load_state_dict(point[key])
        self.epoch, self.step = point["epoch"], point["step"]
        self.best, self.best_epoch = point["best"], point["best_epoch"]
        payload = point["best_onnx"]
        (self.out / "best.onnx").write_bytes(
            payload if isinstance(payload, bytes) else payload.numpy().tobytes()
        )
        random.setstate(point["python_rng"])
        ns = point["numpy_rng"]
        np.random.set_state((ns[0], np.array(ns[1], dtype=np.uint32), *ns[2:]))
        torch.set_rng_state(point["cpu_rng"])
        torch.cuda.set_rng_state_all(point["cuda_rng"])
        return self.epoch + 1
