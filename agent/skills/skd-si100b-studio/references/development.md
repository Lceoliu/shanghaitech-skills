# 开发环境与自有数据

先在课程网页完成学生激活、分组和开发环境创建。未分组的账号不能开机或授权。安装 [Skill 并连接](usage.md#首次连接) 后，在学生本机的 Skill 目录运行：

```sh
python -X utf8 scripts/studio.py context
```

确认小组、在线的 `ready` 环境、`datasets`、`admission`、`allow_training`。令牌仅用于课程 API，不是 SSH 密钥。不要把凭据、私钥或本机凭据库复制到开发环境。

## 三种入口

| 入口 | 适合做什么 | 不会做什么 |
|---|---|---|
| 学生 SSH / SFTP / Remote-SSH | 编辑项目、安装用户依赖、传数据、调试脚本 | 直接启动的进程没有 Studio 任务 ID，不会自动回收模型或曲线 |
| 网页「新建训练任务 → 自定义命令」 | 在选定代码文件夹中运行 Python 入口 | 不执行任意 Shell 管道；命令框已有 python 前缀 |
| 本 Skill 的 `train` | 使用同一调度器执行已同步的入口，按 ID 追踪实验 | 不能从本机传代码、配 SSH、开关机器或代交正式评测 |

网页和 Skill 二选一，不要同时提交。学生明确授权后，可在其打开的开发项目内改代码；没有远程文件访问时，给出要复制的文件及目标路径，让学生同步。不要试图用 Agent 令牌获得 Shell。

## 准备数据和代码

1. 学生在环境页「管理公钥」添加自己的公钥，用当次主机、端口和指纹连接。更换环境后重新核对。通过 SFTP 将代码传到 `/workspace/emotion/`，数据放到 `/home/runner/datasets/extra/`。同组共享，请只用获得授权的数据。
2. 代码区最多 256 项、8 MiB。不要放数据包、权重、虚拟环境或 Git 历史。大文件由学生自行保存副本：`/home/runner` 不参与平台备份，销毁环境或换机需要重传和重装依赖。不要将数据、课内凭据或机器地址提交到公共仓库。
3. 官方数据只读，在训练脚本中用 `os.environ["DATASET_DIR"]` 访问。额外数据用脚本自己的 `--data-dir /home/runner/datasets/extra`，不要覆盖公共挂载。`--dataset` 仍须选择 `context.datasets` 中的一项，它不是个人路径。
4. [示例入口](../assets/example_train.py) 用 ImageFolder，要求 `train/`、`test/` 各有 [七个同名类别目录](onnx-submission.md#评测输入)。如果原数据是数字标签、CSV 或其他划分，按来源说明映射标签并改写加载器，不要按数字顺序猜类别。保留固定验证集，避免在训练和验证间重复图片。
5. 训练侧用开发镜像的 PyTorch、NumPy、ONNX；示例还用 torchvision、scikit-learn。需要额外依赖时，在获准的容器用户环境用 `python -m pip install --user 包名`。不要替换课程 GPU 运行时。仅使用 Skill 查询或排队的本机无需安装训练依赖。
6. SSH 修改后等网页文件列表和同步状态更新，确认无备份超限提示再提交。任务取提交时的代码快照，不是实时工作区。不要将输入数据相对路径绑定到当前目录；大型文件用绝对路径。

## 先调试，再托管

只在自己的开发环境里调试，可指定独立的新输出目录。不要与正在使用同一 GPU 的训练抢资源。以下命令在远程项目文件夹执行，不会登记 Studio 任务：

```sh
OUTPUT_DIR="$(mktemp -d /home/runner/test.XXXXXX)" DATASET_DIR=/datasets/devset-v1 python example_train.py --epochs 1 --input-size 48 --channels 1
```

需要网页曲线、自动入库或断点时，改用[托管训练](training-contract.md)。长任务由 Worker 管理，关闭本地 SSH 或 Agent 会话不会主动取消任务。短时失联先查网页和已有 ID，不要重复排队或放弃环境。
