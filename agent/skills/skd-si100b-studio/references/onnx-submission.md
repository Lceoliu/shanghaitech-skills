# 原生权重、ONNX 与提交

课程评测接收独立的 ONNX 分类器，不接收 PyTorch 训练对象、Lightning 文件、压缩包、人脸检测器或 Gradio 页面。不要把 `.ckpt` 改名为 `.onnx`。已按[训练契约](training-contract.md)导出的模型可直接跳到兼容性测试。

## 评测输入

| 项目 | 约定 |
|---|---|
| 输入 | 单个 FP32 张量 `[B,C,H,W]`，动态 batch，C 为 1 或 3，H=W 为 48、64、96、112、160 或 224 |
| 输出 | 单个 `[B,7]` logits 张量，类别依次为 angry、disgust、fear、happy、neutral、sad、surprise |
| 大小 | 单文件 ≤250 MiB，参数 ≤50,000,000，不带外部权重文件。以当前课程配置为准 |
| 导出 | 适配器采用 opset 17、动态 batch，不要求学生改变原训练框架 |

推理端已做通道转换、缩放、转张量和标准化。灰度 mean/std 为 `(0.5077,)/(0.2551,)`；RGB 为 `(0.485,0.456,0.406)/(0.229,0.224,0.225)`。不要在模型中重复标准化。原始图片是灰度不代表导出的模型一定是单通道。若训练标签顺序不同，先在分类器内重排输出，再导出。

## 已有 .ckpt / .pth / .pt

1. 只加载学生确认来源的模型文件与本地代码。将权重放在容器的 `/home/runner/weights/`，不要放进代码快照。把 [export_onnx.py](../assets/export_onnx.py)、[studio_adapter.py](../assets/studio_adapter.py) 和实际模型定义同步到同一项目。
2. 为实际架构提供工厂，如 `model.py` 里定义 `build_model(channels)`，返回未加载权重的七分类 `nn.Module`。用 `--factory model:build_model` 指定。默认工厂只适合本 Skill 的示例网络。项目中的其他尺寸、分类头、结构参数需在工厂内按原训练配置还原。
3. 支持裸 state_dict、`state_dict` 或 `model` 字典；其他顶层键用 `--key` 指定。只有所有键都确实带公共前缀才加 `--strip-prefix module.`。脚本使用 `weights_only=True` 和严格匹配，不忽略缺失层。无法安全加载的 Lightning 全量 checkpoint，请学生在原受信训练环境导出纯 state_dict。不要让 Agent 打开不安全的反序列化模式。
4. 若是 Studio 续训断点，`--key model` 导出的是**该轮**而非历史最佳。要延续原始最佳记录请使用[平台恢复](checkpoint-format.md)。已有普通权重不能推导出历史 Loss、Epoch 或验证分数。

托管转换示例（本机 Skill 目录执行，只预览；先确认目标模型）：

```sh
python -X utf8 scripts/studio.py train ENV_ID --name "个人权重转ONNX" --kind train --dataset fer2013-v2 --folder /workspace/emotion --entry export_onnx.py --args="--epochs 1 --input-size 112 --channels 3 --factory model:build_model --checkpoint /home/runner/weights/my.ckpt"
```

经本次授权后加 `--confirm` 执行一次。转换任务不训练、不写假指标；正常退出时 Worker 回收 `$OUTPUT_DIR/best.onnx`。只用 SSH 导出时，需自行下载 ONNX，再在网页选「本地上传」，不会自动出现在「来自模型开发」。

## 兼容性测试

```sh
python -X utf8 scripts/studio.py models
python -X utf8 scripts/studio.py dry-run MODEL_ID
python -X utf8 scripts/studio.py report SUBMISSION_ID
```

核对 `source.id` 等于本次任务 ID、输入规格与模型真实值相同，再单独征得同意，对 `dry-run` 加 `--confirm`，用返回的 `submission.id` 查询。注意区分模型 ID 与评测 ID。若出错，检查 batch 是否可变、输出是否仅有七维 logits、模型是否独立、算子和参数是否兼容。

兼容性通过不代表得分，也不消耗正式次数。正式提交仅由本人在「提交 → 来自模型开发」选择模型、核对输入与剩余额度后完成。不要让 Agent 代交。
