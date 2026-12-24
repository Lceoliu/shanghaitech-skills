"""Convert trusted local weights to a Studio model. No invented training history."""

import argparse
from importlib import import_module

import torch

from studio_adapter import SIZES, StudioAdapter


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--factory", default="example_train:build_model",
                        help="Local module:function building the classifier from channels")
    parser.add_argument("--key", help="Explicit state_dict key, e.g. model or state_dict")
    parser.add_argument("--strip-prefix", default="", help="Shared key prefix, e.g. module.")
    parser.add_argument("--epochs", type=int, choices=(1,), default=1)
    parser.add_argument("--input-size", type=int, required=True, choices=SIZES)
    parser.add_argument("--channels", type=int, required=True, choices=(1, 3))
    args = parser.parse_args()

    module, function = args.factory.split(":", 1)
    model = getattr(import_module(module), function)(args.channels)
    weights = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
    if args.key:
        weights = weights[args.key]
    elif weights.get("format") == "studio-epoch-v1":
        parser.error("Studio epoch checkpoints contain latest weights; use --key model to export those, not historical best.")
    elif "state_dict" in weights:
        weights = weights["state_dict"]
    elif "model" in weights and isinstance(weights["model"], dict):
        weights = weights["model"]
    if args.strip_prefix:
        if not all(key.startswith(args.strip_prefix) for key in weights):
            parser.error("Not all weight names have --strip-prefix")
        weights = {k.removeprefix(args.strip_prefix): v for k, v in weights.items()}
    model.load_state_dict(weights, strict=True)
    studio = StudioAdapter(args)
    studio.save_best(model)
    print("Exported best.onnx; run Studio compatibility testing before submitting.")


if __name__ == "__main__":
    main()
