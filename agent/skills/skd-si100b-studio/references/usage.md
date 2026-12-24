# 用上科大 Skills 接入 SI100B Studio

## 首次连接

只用本 Skill 时，无须配置 IDS 或安装其他校园工具。Python 3.10+，在[本仓库](https://github.com/Lceoliu/shanghaitech-skills)根目录运行：

```sh
python -m pip install "keyring>=25"
python agent/scripts/install_skills.py --target codex --skill skd-si100b-studio
cd agent/skills/skd-si100b-studio
```

使用 Claude Code 时把 `codex` 换为 `claude`。已装全套的同学直接进入已安装的 Skill 目录。重新打开 Agent 项目即可发现新技能。

1. 本人在校内网络登录课程通知指向的 **Studio**。首页「接入你的AI Agent工具」生成临时令牌，先选只读。别把令牌、密码或 Cookie 发到对话里。
2. 在**自己的交互式终端**运行 `python -X utf8 scripts/studio.py connect`。按提示输入同一个 HTTPS 首页根地址（保留端口）和临时令牌。地址由你核对，不从模型、日志或同学发来的链接获取。
3. 若系统还不信任课程证书，请先向助教确认信任方式。如已取得课程方提供的原版 Skill ZIP，可运行 `python -X utf8 scripts/studio.py connect --bundle "/path/to/si100b-studio.zip"`。程序只读取其中的公开证书，不解压或执行包内脚本。连接期间不要移动该文件，不要关闭 TLS 校验。
4. `python -X utf8 scripts/studio.py context` 查看小组和授权。地址、可选的 ZIP 路径和令牌记录在系统凭据库（Windows 凭据管理器、macOS 钥匙串或 Linux Secret Service），不会写入项目。新授权替换旧授权，最多有效两小时，退出签发页面的登录会话也会失效。

试着说：“用 $skd-si100b-studio 看看我们组最近两次同数据集训练，最佳轮次和验证 Macro-F1 差多少？先不要跑新实验。”

## 使用自己的代码

- [SSH 开发、个人数据集和工作区](development.md) → [接入训练曲线和模型](training-contract.md) → [断点恢复](checkpoint-format.md)。
- 已有训练权重：直接看 [CKPT 转 ONNX 与兼容性测试](onnx-submission.md)。
- 示例请求：“把我的 PyTorch 项目接入 Studio，保留自己的模型和数据，给我看第一轮 Loss 和 ONNX 导出计划。先只预览。”

## 预览再排队

从 `context` 取在线且 `ready` 的环境 ID，从 `models` 取本组模型 ID。把下列大写 ID 替换成实际值。

```sh
python -X utf8 scripts/studio.py jobs
python -X utf8 scripts/studio.py compare
python -X utf8 scripts/studio.py train ENV_ID --kind smoke --name "单轮试跑" --dataset devset-v1 --args="--epochs 1 --input-size 48 --channels 1"
python -X utf8 scripts/studio.py models
python -X utf8 scripts/studio.py dry-run MODEL_ID
```

- 出现 `preview: true` 表示只读预览，**还没有排队**。需要执行时，本人在网页勾选训练及兼容性权限，重新生成令牌并连接。核对预览后对原命令加 `--confirm`。只执行一次。
- `smoke` 限时 60 秒；完整训练用 `--kind train`。调试集与正式训练集分开：后者用 `--dataset fer2013-v2`，以当前 `context.datasets` 为准。默认用内置模板；自有代码需先在网页同步，再指定 `--folder /workspace --entry train.py`。用返回的 `id` 查询 `show JOB_ID`。
- `dry-run` 从模型记录读取输入大小和通道，只测试兼容性，不占正式次数。收到 `submission.id` 后用 `report SUBMISSION_ID` 查询。排队中或运行中请等待；无回执先查网页，不重复提交。正式评测只能在网页操作。
- 用完运行 `python -X utf8 scripts/studio.py disconnect` 撤销并清除本机记录；网络异常时还要回网页确认撤销。共享电脑离开前务必操作。

[平台源代码](https://github.com/Lceoliu/SI100B_EmotionBench/tree/main/studio) · [学生 API v1](https://github.com/Lceoliu/SI100B_EmotionBench/blob/main/studio/web/student_agent.py)
