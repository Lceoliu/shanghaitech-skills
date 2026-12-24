"""Small seven-class example. The dataset and every reported metric are real."""

import argparse
import os
from pathlib import Path

import torch
from torch import nn
from torch.utils.data import DataLoader

from studio_adapter import CLASSES, SIZES, StudioAdapter


def build_model(channels):
    return nn.Sequential(
        nn.Conv2d(channels, 16, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
        nn.Conv2d(16, 32, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
        nn.AdaptiveAvgPool2d(1), nn.Flatten(), nn.Linear(32, len(CLASSES)),
    )


def loaders(args):
    from torchvision import datasets, transforms as T

    root = Path(args.data_dir or os.environ["DATASET_DIR"])
    gray = args.channels == 1
    norm = ((0.5077,), (0.2551,)) if gray else (
        (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)
    )
    steps = [T.Grayscale()] if gray else []
    steps.extend([T.Resize((args.input_size, args.input_size)), T.ToTensor(), T.Normalize(*norm)])
    for split in ("train", "test"):
        data = datasets.ImageFolder(root / split, transform=T.Compose(steps))
        if tuple(data.classes) != CLASSES:
            raise ValueError(f"{split} classes must be {CLASSES}, got {data.classes}")
        yield DataLoader(data, batch_size=args.batch_size, shuffle=split == "train")


def run_epoch(model, loader, device, optimizer=None):
    from sklearn.metrics import f1_score

    training = optimizer is not None
    model.train(training)
    total, truth, pred = 0.0, [], []
    with torch.set_grad_enabled(training):
        for images, labels in loader:
            images, labels = images.to(device), labels.to(device)
            logits = model(images)
            loss = nn.functional.cross_entropy(logits, labels)
            if training:
                optimizer.zero_grad(set_to_none=True)
                loss.backward()
                optimizer.step()
            total += loss.item() * labels.numel()
            truth.extend(labels.tolist())
            pred.extend(logits.argmax(1).tolist())
    accuracy = sum(a == b for a, b in zip(pred, truth)) / len(truth)
    f1 = f1_score(truth, pred, labels=range(len(CLASSES)), average="macro", zero_division=0)
    return total / len(truth), accuracy, f1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--input-size", type=int, choices=SIZES, default=112)
    parser.add_argument("--channels", type=int, choices=(1, 3), default=3)
    parser.add_argument("--data-dir", help="ImageFolder root with train/ and test/")
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--lr", type=float, default=0.001)
    parser.add_argument("--select-by", choices=("macro_f1", "acc", "loss"), default="macro_f1")
    args = parser.parse_args()

    studio = StudioAdapter(args)
    train, val = loaders(args)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = build_model(args.channels).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs)
    start = studio.resume(model, optimizer, schedule)
    step = studio.step
    for epoch in range(start, args.epochs + 1):
        lr = optimizer.param_groups[0]["lr"]
        loss, acc, _ = run_epoch(model, train, device, optimizer)
        step += len(train)
        val_loss, val_acc, f1 = run_epoch(model, val, device)
        studio.log_metrics(epoch, model=model, loss=loss, acc=acc, val_loss=val_loss,
                           val_acc=val_acc, val_macro_f1=f1, lr=lr)
        print(f"epoch {epoch}/{args.epochs} loss={loss:.4f} val_f1={f1:.4f} best={studio.best_epoch}",
              flush=True)
        schedule.step()
        studio.save_checkpoint(model, optimizer, schedule, step=step)


if __name__ == "__main__":
    main()
