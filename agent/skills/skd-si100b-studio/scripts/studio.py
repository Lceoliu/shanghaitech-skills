"""Student CLI for the SI100B Studio v1 API. No browser login or redirects."""

import argparse
from getpass import getpass
from http.client import HTTPException, HTTPSConnection
import json
from pathlib import Path
import shlex
import ssl
import sys
from urllib.parse import quote, urlsplit
from zipfile import BadZipFile, ZipFile

SERVICE = "ShanghaiTechSkills/si100b-studio"
ACCOUNT = "student-agent-v1"
NATIVE = {
    "win32": "keyring.backends.Windows.WinVaultKeyring",
    "darwin": "keyring.backends.macOS.Keyring",
    "linux": "keyring.backends.SecretService.Keyring",
}


def vault():
    try:
        from keyring.core import load_keyring
    except ImportError:
        raise SystemExit("请先安装系统凭据库支持：python -m pip install keyring")
    if sys.platform not in NATIVE:
        raise SystemExit("此系统没有受支持的凭据库。")
    return load_keyring(NATIVE[sys.platform])


def course_site(value):
    site = urlsplit(value.strip())
    if (site.scheme != "https" or not site.hostname or site.username is not None
            or site.path not in ("", "/") or site.query or site.fragment
            or "\\" in site.netloc or any(c.isspace() for c in site.netloc)):
        raise SystemExit("请输入课程通知里的 HTTPS 站点根地址，不含账号、路径、查询或片段。")
    return site


class Studio:
    def __init__(self, origin, token, bundle=None):
        self.site = course_site(origin)
        self.token = token
        if bundle:
            # Only read the course's public certificate. Never extract or run packaged code.
            with ZipFile(bundle) as z:
                try:
                    pem = z.read("si100b-studio/assets/studio.crt").decode("ascii")
                except KeyError:
                    raise SystemExit("压缩包缺少课程公开证书，请从已信任的 Studio 首页重新下载。")
            self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            self.tls.load_verify_locations(cadata=pem)
        else:
            self.tls = ssl.create_default_context()

    def request(self, path, method="GET", body=None):
        conn = HTTPSConnection(self.site.hostname, self.site.port, context=self.tls, timeout=30)
        headers = {"Authorization": "Bearer " + self.token, "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, "/api/agent/v1/" + path, headers=headers,
                         body=json.dumps(body) if body is not None else None)
            response = conn.getresponse()
            if response.status == 204:
                return None
            if not 200 <= response.status < 300:
                hint = {
                    401: "令牌失效，请本人在课程首页重新授权并 connect。",
                    403: "当前授权或账号不允许此操作。",
                    404: "请核对本组的任务、模型或报告编号。",
                    409: "请核对网页上的环境、入口文件及接收状态。",
                    429: "队列或额度受限，请先查看网页。",
                }.get(response.status, "请检查课程站点和请求参数；不要重复排队。")
                raise SystemExit(f"Studio HTTP {response.status}：{hint}")
            if response.getheader("Content-Type", "").split(";")[0] != "application/json":
                raise SystemExit("未收到 Studio JSON，请核对课程站点。")
            return json.loads(response.read())
        finally:
            conn.close()


def compare(rows):
    # jobs is newest first. Never substitute the last epoch for a missing best.
    completed = [r for r in rows if r["state"] == "succeeded" and r["best"]
                 and r["best"].get("val_macro_f1") is not None]
    if completed:
        latest = completed[0]
        for previous in completed[1:]:
            if previous["dataset"] == latest["dataset"]:
                delta = latest["best"]["val_macro_f1"] - previous["best"]["val_macro_f1"]
                return {"previous": previous, "latest": latest, "delta_val_macro_f1": delta}
    raise SystemExit("最近完成的训练还没有同数据集、带最佳验证 Macro-F1 的对照实验。")


def training_spec(arguments):
    """Match the metadata parser used by Studio jobs, not the student's argparse."""
    try:
        tokens = shlex.split(arguments)
    except ValueError as exc:
        raise SystemExit(f"训练参数的引号不匹配：{exc}") from exc
    spec = {}
    for flag, key, default in (("--epochs", "epochs", 30), ("--input-size", "input_size", 112),
                               ("--channels", "input_channels", 3)):
        if any(token.startswith(flag + "=") for token in tokens) or tokens.count(flag) > 1:
            raise SystemExit(f"{flag} 请只写一次，参数名和值用空格分隔，避免平台记录错误。")
        try:
            spec[key] = int(tokens[tokens.index(flag) + 1]) if flag in tokens else default
        except (IndexError, ValueError) as exc:
            raise SystemExit(f"{flag} 后应为整数。") from exc
    return spec


def execute(request, command, args):
    if command == "compare":
        return compare(request("jobs")["rows"])
    if command in ("show", "metrics", "logs"):
        job = quote(args["job_id"], safe="")
        suffix = {"show": "", "metrics": "/metrics", "logs": f"/logs?after={args.get('after', 0)}"}
        result = request(f"jobs/{job}{suffix[command]}")
        if command == "show":
            result.pop("node", None)
        return result
    if command == "report":
        return request(f"reports/{args['submission_id']}")
    if command in ("context", "jobs", "models"):
        return request(command)

    confirm = args.pop("confirm")
    context = request("context")
    if confirm and not context["allow_training"]:
        raise SystemExit("只读授权，未排队。请本人在首页开启训练和兼容性测试权限并重新连接。")
    if not context["admission"]:
        raise SystemExit("平台暂停接收新任务，未排队。")
    if command == "train":
        if args["dataset"] not in context["datasets"]:
            raise SystemExit("该数据集未开放。")
        if not any(e["id"] == args["environment_id"] and e["state"] == "ready" and e["online"]
                   for e in context["environments"]):
            raise SystemExit("请先在网页准备本组在线且 ready 的环境。")
        spec = training_spec(args["args"])
        if not args["folder"] and args["entry"] != "train.py":
            raise SystemExit("自定义入口须指定 --folder /workspace 或其子目录。")
        path, payload = "jobs", args
    elif command == "dry-run":
        model = next((m for m in request("models")["rows"] if m["id"] == args["model_id"]), None)
        if not model:
            raise SystemExit("找不到本组训练模型，请用 models 核对编号。")
        path = "dry-run"
        payload = {"model_id": model["id"], "input_size": model["input_size"],
                   "input_channels": model["input_channels"]}
    else:
        raise SystemExit("不支持的操作。")
    if not confirm:
        preview = {"preview": True, "group": context["group"], "allow_training": context["allow_training"],
                   "action": command, "payload": payload}
        if command == "train":
            preview["studio"] = spec
        return preview
    return request(path, "POST", payload)


def main():
    parser = argparse.ArgumentParser(description="上科大 SI100B Studio · 学生实验助手")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("connect", help="本人在交互终端绑定临时令牌")
    p.add_argument("--bundle", type=Path, help="可选：课程方提供的 ZIP，仅使用其中的公开证书")
    for name, help_text in (
        ("disconnect", "撤销并清除本机授权"), ("context", "权限、环境、数据集与额度"),
        ("jobs", "本组实验"), ("models", "本组模型"), ("compare", "比较同一数据集最近两次成功实验"),
    ):
        sub.add_parser(name, help=help_text)
    for name in ("show", "metrics", "logs"):
        p = sub.add_parser(name)
        p.add_argument("job_id")
        if name == "logs":
            p.add_argument("--after", type=int, default=0)
    sub.add_parser("report").add_argument("submission_id", type=int)
    train = sub.add_parser("train", allow_abbrev=False, help="预览训练计划；明确确认后排队")
    train.add_argument("environment_id")
    train.add_argument("--name", required=True)
    train.add_argument("--kind", choices=("smoke", "train"), default="train")
    train.add_argument("--dataset", required=True)
    train.add_argument("--folder", default="", help="留空用内置模板；自备代码填已同步的工作区目录")
    train.add_argument("--entry", default="train.py")
    train.add_argument("--args", required=True, help='例如 --args="--epochs 1 --input-size 48 --channels 1"')
    dry = sub.add_parser("dry-run", allow_abbrev=False, help="从模型读取输入规格，预览兼容性测试")
    dry.add_argument("model_id")
    for p in (train, dry):
        p.add_argument("--confirm", action="store_true", help="确认以上参数并实际排队一次")
    args = vars(parser.parse_args())
    command = args.pop("command")
    if command == "connect" and not sys.stdin.isatty():
        raise SystemExit("请本人在本地交互式终端运行 connect，不通过管道传令牌。")
    store = vault()
    if command == "connect":
        origin = course_site(input("课程首页 HTTPS 根地址：")).geturl()
        token = getpass("Studio 临时令牌（输入不回显）：").strip()
        if not token.startswith("si100b_") or not token.isascii() or not token.isprintable():
            raise SystemExit("不是 Studio 临时令牌，请勿输入课程密码。")
        profile = {"origin": origin, "token": token,
                   "bundle": str(args["bundle"].resolve()) if args["bundle"] else None}
        result = Studio(**profile).request("context")
        store.set_password(SERVICE, ACCOUNT, json.dumps(profile))
    else:
        value = store.get_password(SERVICE, ACCOUNT)
        if not value:
            raise SystemExit("未连接，请本人在本地终端运行 connect。")
        if command == "disconnect":
            try:
                Studio(**json.loads(value)).request("token", "DELETE")
            finally:
                store.delete_password(SERVICE, ACCOUNT)
                print("本机授权已清除；如未收到撤销回执，请在课程首页撤销。", file=sys.stderr)
            result = {"revoked": True}
        else:
            result = execute(Studio(**json.loads(value)).request, command, args)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except ssl.SSLCertVerificationError:
        raise SystemExit("证书验证失败，请核对课程站点与课程包，不要关闭 TLS 校验。")
    except (OSError, HTTPException, BadZipFile, ValueError) as exc:
        raise SystemExit(f"无法完成请求（{type(exc).__name__}）。请核对网络、地址与课程包；提交结果不明时先查状态。")
