# 断点格式与恢复

训练断点用于**接着训练**，不能直接提交评测。提交需要[独立 ONNX](onnx-submission.md)。[StudioAdapter](../assets/studio_adapter.py) 已实现下列课程协议；除非接入其他框架，不要另写一份序列化逻辑。

## 保存

1. 完整训练任务由平台设置 `STUDIO_CHECKPOINTS=1`。在每个完整 Epoch 边界，先写本轮指标和最佳模型，再更新调度器，最后调用 `studio.save_checkpoint(model, optimizer, schedule, step=step)`。step 是累计优化器更新数。未启用时、最后一轮已完成时跳过。
2. 在 `$OUTPUT_DIR/checkpoints` 内先写 `pending.tmp`，完成后原子替换为 `epoch-N.pt`，N 是不补零的轮次。适配器只轮换自己生成的最近两份文件。不要在输出区堆放数据集或额外模型。
3. 用 PyTorch 标准 ZIP 格式；单文件和解压内容均不超过 512 MiB。过大时先检查优化器状态、重复权重和外部缓存；不要删除恢复必需的字段或改后缀蒙混过关。
4. Worker 约每 5–6 分钟选取最近完整断点上传，中断时也会尝试回收。刚写到本机不等于服务器已保存。以任务详情的 `checkpoints`、`resumable` 和 `checkpoint_notice` 为准，不能保证短任务总有远端断点。成功后平台回收不再需要的续训断点；需要单独留存原生权重请另行备份。

## studio-epoch-v1

| 字段 | 内容 |
|---|---|
| `format`, `args` | 固定 `studio-epoch-v1`，与恢复时一致的基础类型参数字典 |
| `model`, `optimizer`, `schedule`, `scaler` | 各自 state_dict；无调度器或无 AMP 的对应项为 None |
| `epoch`, `step`, `sampler_next_batch` | 完整轮次、累计步数、下一轮从 batch 0 开始 |
| `best`, `best_epoch`, `best_onnx` | 最佳比较值（loss 用负值）、对应轮次、历史最佳 ONNX 的 CPU uint8 张量 |
| `python_rng`, `numpy_rng`, `cpu_rng`, `cuda_rng` | Python、NumPy 全局、Torch CPU 和各 CUDA 设备的 RNG 状态；NumPy 状态数组转列表存储 |

## 恢复

- 只在中断的完整训练有可恢复断点时，由学生在网页选择继续训练。Agent API 不代为恢复或停止任务。新任务沿用原代码快照、命令参数和数据挂载；修改项目文件不会改变原快照。
- 换机时先确认镜像兼容、依赖已装、额外数据在相同绝对路径且内容及划分不变。适配器不保存数据集、独立生成器、外部采样器或自定义 EMA；有额外状态时需在学生代码中同步保存、加载。
- 初始化模型、优化器、调度器和可选 scaler 后，在首次迭代 DataLoader 前调用 `start = studio.resume(model, optimizer, schedule, scaler=scaler)`。没有 `RESUME_CHECKPOINT` 时返回 1，否则从可信断点用 `weights_only=True` 加载，恢复 `studio.step`、随机状态、最佳模型和最佳轮次，返回上一轮加一。**不要在恢复后重新设种子或清空 best.onnx。**
- 恢复后的第一条指标应为原轮次加一。若后续没有更好模型，最终提交的仍是历史最佳 ONNX，不能将它标成最后一轮成绩。
