---
name: skd-replay
description: 查询上海科技大学云录播（ELRC，elrc.shanghaitech.edu.cn）的课程回放链接，支持按最新一节、星期几或日期定位；按时间区间下载视频或紧凑音频；优先读取网站内置语音转写/摘要，缺失时调用本地 Whisper 或 OpenAI 兼容 ASR 生成带时间戳文稿。
---

# 上科大课程回放（ELRC）

适用站点：`https://elrc.shanghaitech.edu.cn/learn/videoreview`。使用本 Skill 的 `scripts/replay.py`，默认复用已配置的 `ids/default` 统一身份认证（直连，不走系统代理；如需代理加全局参数 `--use-system-proxy`）。

## 运行方式

全局参数放在子命令之前：`--session-state PATH`（可选，复用 CAS/ELRC Cookie）、`--use-system-proxy`。

```powershell
# 1. 列出有权限观看回放的课程
python agent/skills/skd-replay/scripts/replay.py courses --query "课程名" --semester "2026-2027"

# 2. 按最新一节 / 星期几 / 日期 / 周次定位某一节课的回放链接和机位
python agent/skills/skd-replay/scripts/replay.py sessions --course-query "课程名" --latest
python agent/skills/skd-replay/scripts/replay.py sessions --course-query "课程名" --weekday 周三
python agent/skills/skd-replay/scripts/replay.py sessions --course-query "课程名" --date 2026-10-14
python agent/skills/skd-replay/scripts/replay.py sessions --course-query "课程名" --week 6

# 3. 按时间区间下载视频片段或紧凑音频（16kHz 单声道 32k MP3）
python agent/skills/skd-replay/scripts/replay.py download --course-query "课程名" --latest --camera "教师近景" --start 00:10:00 --end 00:25:00 --output clip.mp4
python agent/skills/skd-replay/scripts/replay.py download --course-query "课程名" --date 2026-10-14 --start 10:00 --end 30:00 --audio-only --output clip.mp3

# 4. 获取文字稿：优先查网站内置转写/摘要，缺失时再下音频并跑 ASR
python agent/skills/skd-replay/scripts/replay.py transcript --course-query "课程名" --latest --output transcript.json
python agent/skills/skd-replay/scripts/replay.py transcript --course-query "课程名" --weekday 周三 --start 00:10:00 --end 00:25:00 --asr-backend faster-whisper --language zh --output transcript.json
```

## 常用参数说明

- **定位课程**：传 `--course-query`（课程名、课号或课程序号，可配合 `--semester`），或者同时传 `--course-id` 和 `--record-id`。匹配到多门课时返回 `status: "ambiguous"` 及候选列表，让用户选定后再继续。
- **定位节次**：`--latest`（最新一节）、`--weekday`（如 `周三`、`Wednesday`）、`--date`（`YYYY-MM-DD`）、`--week`（教学周次）。未找到匹配节次或无已发布视频流时返回 `status: "not_found"`（退出码 `3`）。
- **选择机位**：默认按 `教师近景 -> 教师全景 -> 电脑画面 -> 板书画面` 优先级选流，也可以用 `--camera` 子串或 `--video-id` 指定。
- **时间区间**：`--start` 和 `--end` 支持 `HH:MM:SS`、`MM:SS` 或秒数。底层调用 `ffmpeg` 并把 `-ss` 放在 `-i` 前走 HTTP Range 定位，避免拉取整节大视频。
- **转写策略（`transcript`）**：
  - 默认先查 ELRC 内置的语音转写（`video/text`）、关键词/摘要（`keywordAndAbstract`）和知识总结（`knowledge/summary`）。命中后直接返回，不下载音视频，也不跑 ASR。
  - 想跳过内置结果直接重转时加 `--force-asr`；可用 `--audio-output` 指定提取音频的保存路径（默认保存为 `<video_id>.mp3`）。
  - `--asr-backend` 可选 `auto`（默认）、`none`、`faster-whisper`、`whisper`、`openai-api`；`--language` 默认 `zh`，`--model` 可指定模型名。

## 无 ASR 依赖时的降级行为

- `auto` 模式按 `faster-whisper` → `whisper` → `openai-api`（检测 `SKD_ASR_API_KEY` 或 `OPENAI_API_KEY`）顺序探测。
- 如果本机既没有安装 Whisper 也没有配置 ASR API Key，**不会报错中断**：脚本会保留下载好的音频文件，在结果 JSON 中返回 `available: false`、`backend: "none"` 和安装提示。
- 使用 `openai-api` 时，可选配置 `SKD_ASR_BASE_URL`（默认 `https://api.openai.com/v1`）和 `SKD_ASR_MODEL`（默认 `whisper-1`）；音频超过 20 MB 时会用 `ffmpeg` 自动按 10 分钟切片分段转写并合并时间戳。
- 下载和音频截取依赖系统可调用的 `ffmpeg`；如果只是查回放链接（`courses` / `sessions`）不需要 `ffmpeg`。

## 只读边界与隐私

- 本 Skill 全程**只读**，不会修改课程状态、签到或伪造观看进度。
- 仅查询当前 IDS 账号有权限观看的课程回放。
- 导出的音视频、Cookie 和转写文稿属于个人学习资料及含师生影像的内容，不要提交进 Git，也不要擅自转发或公开。
