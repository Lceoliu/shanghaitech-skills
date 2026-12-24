# 自定义 PyTorch 训练契约

**开发环境运行训练脚本，学生本机运行 Skill CLI。** 两端不共享本机路径。已有项目只需复制 [studio_adapter.py](../assets/studio_adapter.py) 到入口旁。没有入口时一并复制 [example_train.py](../assets/example_train.py)。默认示例只用公开训练数据，不从网络获取权重。

## 从一轮试跑开始

按[开发与数据](development.md)将两个文件同步到 `/workspace/emotion`。以下命令均在本机 Skill 目录执行。先运行 `context`，把 ENV_ID 替换成返回的本组在线环境 ID。

```sh
python -X utf8 scripts/studio.py train ENV_ID --kind smoke --name "灰度试跑" --dataset devset-v1 --folder /workspace/emotion --entry example_train.py --args="--epochs 1 --input-size 48 --channels 1"
```

默认只预览。核对 `studio` 中的轮次、尺寸、通道，以及 `payload` 中的入口、数据和参数。学生明确同意这一次操作、具备写权限且开放接收时，原命令末尾加 `--confirm` 执行一次。试跑最多 60 秒；训练集大小与限时是两件事。

确认试跑成功后，以下是自有数据的完整训练**预览**，需另行授权。仅用 FER2013 时去掉 `--data-dir`。

```sh
python -X utf8 scripts/studio.py train ENV_ID --kind train --name "个人数据实验" --dataset fer2013-v2 --folder /workspace/emotion --entry example_train.py --args="--epochs 30 --input-size 112 --channels 3 --data-dir /home/runner/datasets/extra --batch-size 32 --lr 0.0003 --select-by macro_f1"
```

- 入口是相对代码目录的 Python 文件，不写 python 前缀；不指定目录时使用内置模板。任务不经 Shell 展开环境变量、管道或重定向。
- `--args="..."` 是外层 CLI 的写法。内层 `--epochs 30`、`--input-size 112`、`--channels 3` 必须用空格，各一次。省略时平台记为 30、112、3；脚本的真实值也应一致。模型尺寸和通道以实际导出为准，见[评测输入](onnx-submission.md#评测输入)。
- 自定义入口可以增加其他参数。不要把密码或访问密钥作为训练参数，参数会保存在快照和断点里。

## 接入已有训练循环

保留学生原来的数据加载、损失、优化器和模型。args 是 argparse.Namespace 或简单字典，含 `epochs`、`input_size`、`channels`，可选 `select_by`。已有参数名不同时，显式做映射。以下展示接入点，完整可运行实现见 [example_train.py](../assets/example_train.py)。

```python
from studio_adapter import StudioAdapter

studio = StudioAdapter(args)
start = studio.resume(model, optimizer, schedule)
step = studio.step
for epoch in range(start, args.epochs + 1):
    lr = optimizer.param_groups[0]["lr"]
    loss, acc, steps = train_one_epoch(model, optimizer, train_loader)
    step += steps
    val_loss, val_acc, f1 = validate(model, val_loader)
    studio.log_metrics(epoch, model=model, loss=loss, acc=acc,
                       val_loss=val_loss, val_acc=val_acc, val_macro_f1=f1, lr=lr)
    schedule.step()
    studio.save_checkpoint(model, optimizer, schedule, step=step)
```

无调度器传 `None` 并省略 `schedule.step()`。若使用 AMP，两处断点调用均传 `scaler=scaler`。验证使用 eval 模式；只让主进程写文件，传入未包裹、接受 FP32 图像并直接输出 logits 的分类器。训练依旧使用原有模型；如需单独的推理包装器，仅在 `log_metrics` 时传入它。

## Worker 读取什么

| 路径 | 约定 |
|---|---|
| `$OUTPUT_DIR/metrics.jsonl` | 每个完整 Epoch 追加一行 UTF-8 JSON 并关闭或刷新，单行小于 4096 字节 |
| `$OUTPUT_DIR/best.onnx` | 最佳分类器；正常退出后回收，见[模型提交](onnx-submission.md) |
| `$OUTPUT_DIR/checkpoints/epoch-N.pt` | 可恢复的完整断点，见[断点格式](checkpoint-format.md) |
| stdout / stderr | 人类可读日志；不能代替指标。TensorBoard 可另用 `TB_LOGDIR` |

```json
{"epoch":3,"loss":0.83,"acc":0.72,"val_loss":0.91,"val_acc":0.68,"val_macro_f1":0.66,"lr":0.0003,"elapsed_sec":42.6,"best_epoch":2}
```

前八项都要有且是有限数。轮次从 1 递增，进度为已完成轮次 / 总轮次；Loss 为各自数据集的均值，准确率和验证 Macro-F1 为 0 到 1 的小数。lr 是本轮学习率，elapsed_sec 是这次进程启动后的累计秒数。禁止编造指标、只打印日志或覆盖历史行。

`log_metrics` 默认按验证 Macro-F1，另支持 `acc`（最大验证准确率）、`loss`（最小验证损失）。严格改善才调用 `save_best`，平分保留先前轮次。成功导出后才记录相应 best_epoch；每轮都写真实最佳轮次。不要结束时再用最后一轮覆盖它。

## 验收每次实验

```sh
python -X utf8 scripts/studio.py show JOB_ID
python -X utf8 scripts/studio.py metrics JOB_ID
python -X utf8 scripts/studio.py logs JOB_ID --after 0
python -X utf8 scripts/studio.py models
```

1. 记录 ID。首轮完成后检查进度、训练及验证 Loss、Acc、F1、最佳轮次。没有点时检查输出目录、换行、缺失字段和非有限值。
2. 结束后核对 `models` 中的 `source.id`、输入规格和最佳轮次，不凭同名实验猜模型。成功但无模型，检查是否生成独立的 `best.onnx`。
3. 报告训练数据来源和验证划分。`compare` 只知道公共挂载 ID，两个自有数据实验不一定可比。验证指标不是正式成绩。
