# 给 Agent 的安装说明

目标：把上科大 Skills 装到用户正在使用的 Agent，并用一次**不登录、不联网的路由查询**确认安装结果。

## 1. 找到本地仓库和 Python

优先复用用户提供的本地仓库。不在本机时，克隆 [Lceoliu/shanghaitech-skills](https://github.com/Lceoliu/shanghaitech-skills) 到可长期保留的位置。以下命令都在仓库根目录执行，不要覆盖本地修改。

确认当前 Agent、系统和 Python 3.10+ 环境。按[安装 Python 依赖](agent/docs/install.md#安装-python-依赖)安装缺少的依赖。所有命令使用同一个 Python 解释器；使用虚拟环境时，记下解释器路径，后续调用也使用它。可编辑安装依赖这个仓库，安装后不要删除或移动它。

## 2. 安装 Skills

先列出待安装项。第二条命令以 Codex 为例；其他 Agent 将 `codex` 换成 `claude`、`cursor` 或 `antigravity`，只安装到当前 Agent。目标目录见[安装说明](agent/README.md#安装)。

```sh
python agent/scripts/install_skills.py --list
python agent/scripts/install_skills.py --target codex
```

如果目标目录下有用户改过的同名 Skill，先确认如何保留修改。不要同时再用 npx 安装一遍。

## 3. 验证并交接

运行下面两条命令。第二条使用 Codex 的默认安装目录；若目标不同，换成实际安装目录。

```sh
python agent/scripts/validate_skill_layout.py
python "$HOME/.agents/skills/skd-campus/scripts/route.py" --platform "E 云课堂"
```

核对安装目录中每个列出的 Skill 都有 `SKILL.md`，再确认路由返回 `skd-ecourse`。告诉用户安装数量、目录、解释器和验证结果。若当前会话还未识别，提示用户新开会话试一句「帮我查一下这周的 DDL」。

需要登录时，让用户按[首次配置账号](agent/docs/install.md#首次配置账号)在自己的终端或官网完成。不要在聊天里收集密码、验证码或 Cookie。安装不启动定时任务，也不提交作业或发送邮件。
