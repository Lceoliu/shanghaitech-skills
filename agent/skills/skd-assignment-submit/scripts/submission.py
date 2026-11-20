"""Prepare and verify a single reviewed assignment submission."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import sys
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

PLATFORMS = ("blackboard", "gradescope", "hydro")
KINDS = {"blackboard": ("files",), "gradescope": ("pdf", "code"), "hydro": ("code",)}
GUIDES = {
    "blackboard": ["上传作业", "浏览我的电脑 / Browse Local Files / Upload Files", "提交 / Submit", "复查提交历史记录"],
    "gradescope": ["Submit PDF / Submit", "Select PDF / Choose Files", "Upload PDF / Upload", "必要时核对题页映射后 Submit"],
    "hydro": ["选已审阅语言", "上传一个源码文件", "Submit（不是 Pretest）", "核对新 record ID"],
}
SCHEMA = "skd-assignment-submit-v1"
HEX24 = r"[0-9a-f]{24}"


def split_https(url):
    u = urlsplit(url)
    if (u.scheme != "https" or not u.hostname or u.username is not None or u.fragment
            or re.search(r"[\s\\\x00-\x1f]", url)):
        raise ValueError("请用已确认的 HTTPS 页面地址，不含账号、片段或空白。")
    _ = u.port
    return u


def query_fields(u, allowed):
    pairs = parse_qsl(u.query, keep_blank_values=True)
    if len({k for k, _ in pairs}) != len(pairs) or any(k not in allowed for k, _ in pairs):
        raise ValueError("页面含有未识别或重复的参数；请从作业列表重新打开目标。")
    return dict(pairs)


def hydro_site(url):
    u = split_https(url)
    prefix = u.path.rstrip("/")
    if u.query or (prefix and not re.fullmatch(r"/d/[A-Za-z0-9_-]+", prefix)):
        raise ValueError("Hydro 站点应为 HTTPS 根地址或 /d/域名。")
    return urlunsplit(("https", u.netloc.lower(), prefix, "", ""))


def canonical(platform, url, site=None):
    u = split_https(url)
    path = u.path.rstrip("/")
    if platform == "blackboard":
        if u.hostname != "elearning.shanghaitech.edu.cn" or u.port not in (None, 443, 8443):
            raise ValueError("不是上科大 Blackboard。")
        q = query_fields(u, ("course_id", "content_id", "mode"))
        if (not re.fullmatch(r"/webapps/assignment/uploadAssignment(?:\.do)?", path, re.I)
                or not all(re.fullmatch(r"[A-Za-z0-9_-]+", q.get(k, "")) for k in ("course_id", "content_id"))
                or q.get("mode", "") not in ("", "student", "view")):
            raise ValueError("请使用本人 Blackboard 上传作业页面（course_id 和 content_id）。")
        return urlunsplit(("https", u.netloc.lower(), path, urlencode(
            [(k, q[k]) for k in ("course_id", "content_id", "mode") if q.get(k)]), ""))
    if platform == "gradescope":
        if u.hostname not in ("www.gradescope.com", "gradescope.com") or u.port not in (None, 443):
            raise ValueError("不是 Gradescope 官网。")
        query_fields(u, ())
        m = re.fullmatch(r"(/courses/\d+/assignments/\d+)(?:/submissions(?:/new|/\d+)?)?", path)
        if not m:
            raise ValueError("请使用本人 Gradescope 作业页面。")
        return "https://www.gradescope.com" + m[1]
    base = hydro_site(site or "")
    b = urlsplit(base)
    if u.netloc.lower() != b.netloc or not path.startswith(b.path + "/"):
        raise ValueError("Hydro 页面不属于指定站点和域。")
    m = re.fullmatch(r"/p/([A-Za-z0-9_-]+)(?:/submit)?", path[len(b.path):])
    q = query_fields(u, ("tid",))
    if not m or ("tid" in q and not re.fullmatch(HEX24, q["tid"], re.I)):
        raise ValueError("请使用 Hydro 题目或该题的正式提交页面，保留原作业 tid。")
    return f"{base}/p/{m[1]}/submit" + ("?" + urlencode(q) if q else "")


def target_key(platform, url, site=None):
    target = canonical(platform, url, site)
    if platform == "blackboard":
        p = urlsplit(target)
        return p.netloc, tuple(sorted((k,v) for k,v in parse_qsl(p.query) if k != "mode"))
    return target


def facts(paths):
    rows = []
    for name in paths:
        path = Path(name).expanduser().resolve(strict=True)
        digest = hashlib.sha256()
        length = 0
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                length += len(chunk)
                digest.update(chunk)
        if not length:
            raise ValueError(f"不能提交空文件：{path.name}")
        rows.append({"path": str(path), "bytes": length, "sha256": digest.hexdigest()})
    if len({row["path"] for row in rows}) != len(rows):
        raise ValueError("同一个文件只选一次。")
    return rows


def write_once(path, value):
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load(path):
    plan = read(path)
    if plan["schema"] != SCHEMA or plan["platform"] not in PLATFORMS:
        raise ValueError("不是受支持的提交计划。")
    actual = facts(row["path"] for row in plan["files"])
    if actual != plan["files"]:
        raise ValueError("提交文件在审阅后发生了变化；重新准备、审阅。")
    return plan


def attempt_path(path):
    return Path(str(path) + ".attempt.json")


def begin(path, plan, previous):
    write_once(attempt_path(path), {"proposal": plan, "previous_reference": previous})


def check_browser_target(plan, url):
    if target_key(plan["platform"], url, plan["site"]) != target_key(plan["platform"], plan["url"], plan["site"]):
        raise ValueError("当前网页不是已审阅的作业。")


def receipt(plan, after, previous, reference, submitted):
    platform = plan["platform"]
    u = split_https(after)
    if platform == "gradescope":
        canonical(platform, after)
        check_browser_target(plan, after)
        match = re.fullmatch(r"/courses/\d+/assignments/\d+/submissions/(\d+)/?", u.path)
        if match:
            if reference and reference != match[1]:
                raise ValueError("Gradescope 的提交 ID 与页面不一致。")
            reference = match[1]
    elif platform == "blackboard":
        dest = urlsplit(plan["url"])
        if u.netloc.lower() != dest.netloc or not u.path.lower().startswith("/webapps/assignment/"):
            raise ValueError("不是原 Blackboard 站点的作业回执。")
        query = dict(parse_qsl(u.query))
        expected = dict(parse_qsl(dest.query))
        if any(k in query and query[k] != expected[k] for k in ("course_id", "content_id")):
            raise ValueError("回执属于另一份 Blackboard 作业。")
    elif platform == "hydro":
        dest = urlsplit(plan["site"])
        match = re.fullmatch(re.escape(dest.path) + rf"/record/({HEX24})/?", u.path, re.I)
        if u.netloc.lower() != dest.netloc:
            raise ValueError("不是原 Hydro 站点的回执。")
        if match:
            if reference and reference.lower() != match[1].lower():
                raise ValueError("Hydro 的记录 ID 与页面不一致。")
            reference = match[1].lower()
        else:
            reference = None
    if reference and not re.fullmatch(r"[\w .:+/-]{1,120}", reference):
        raise ValueError("回执标识格式不受支持。")
    fresh = reference and reference.casefold() not in ("none", previous.casefold())
    if not submitted or not fresh:
        return {"platform": platform, "status": "unconfirmed"}
    return {"platform": platform, "status": "submitted", "reference": reference,
            "page": urlunsplit(("https", u.netloc, u.path, "", ""))}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    q = sub.add_parser("prepare")
    q.add_argument("platform", choices=PLATFORMS)
    q.add_argument("--url", required=True)
    q.add_argument("--course", required=True)
    q.add_argument("--assignment", required=True)
    q.add_argument("--kind", choices=("files", "pdf", "code"), required=True)
    q.add_argument("--site")
    q.add_argument("--language")
    q.add_argument("--file", type=Path, action="append", required=True)
    q.add_argument("--out", type=Path, required=True)
    for name in ("preview", "start", "receipt", "hydro-send"):
        q = sub.add_parser(name)
        q.add_argument("proposal", type=Path)
        if name in ("start", "receipt"):
            q.add_argument("--current-url", required=True, help="verified assignment URL, not the browser login page")
        if name in ("start", "hydro-send"):
            q.add_argument("--previous", required=True, help="previous visible reference or none")
            q.add_argument("--confirm", action="store_true")
        if name == "receipt":
            q.add_argument("--page-url", required=True, help="observed receipt page URL")
            q.add_argument("--reference")
            q.add_argument("--submitted", action="store_true", help="site visibly confirms a new submission")
        if name == "hydro-send":
            q.add_argument("--profile", required=True)
    args = p.parse_args(argv)
    if args.action in ("start", "hydro-send") and not args.confirm:
        p.error("核对作业、附件和之前的回执，得到明确确认后才加 --confirm。")
    try:
        if args.action == "prepare":
            if args.kind not in KINDS[args.platform] or not args.course.strip() or not args.assignment.strip():
                raise ValueError("请填写该平台支持的作业类型、课程和作业名。")
            if args.platform == "hydro":
                if (not args.site or not re.fullmatch(r"[A-Za-z0-9_.+-]{1,40}", args.language or "")
                        or len(args.file) != 1):
                    raise ValueError("Hydro 需要站点、站点语言 ID 和一份源码。")
            elif args.language or args.site:
                raise ValueError("--site 和 --language 只用于 Hydro。")
            if args.kind == "pdf" and (len(args.file) != 1 or args.file[0].suffix.casefold() != ".pdf"):
                raise ValueError("Gradescope PDF 作业只收一个 PDF 文件。")
            plan = {"schema": SCHEMA, "platform": args.platform, "kind": args.kind, "course": args.course.strip(),
                    "assignment": args.assignment.strip(), "url": canonical(args.platform, args.url, args.site),
                    "site": hydro_site(args.site) if args.site else None, "language": args.language,
                    "files": facts(args.file)}
            write_once(args.out, plan)
            result = {"status": "prepared", "proposal": str(args.out.resolve()), **plan}
        elif args.action == "receipt":
            state = read(attempt_path(args.proposal))
            plan = state["proposal"]
            check_browser_target(plan, args.current_url)
            result = receipt(plan, args.page_url, state["previous_reference"], args.reference, args.submitted)
        else:
            plan = load(args.proposal)
            if args.action == "preview":
                result = {"status": "prepared", **plan}
            elif args.action == "start":
                check_browser_target(plan, args.current_url)
                begin(args.proposal, plan, args.previous)
                result = {"status": "ready_for_browser", **plan, "controls": GUIDES[plan["platform"]]}
            else:
                if plan["platform"] != "hydro" or attempt_path(args.proposal).exists():
                    raise ValueError("只可执行尚未尝试过的 Hydro 计划。")
                from skd_login.accounts import AccountError, get_account
                hydro_path = Path(__file__).resolve().parents[2] / "skd-hydro" / "scripts" / "hydro.py"
                hydro = runpy.run_path(str(hydro_path), run_name="skd_hydro_submission")
                try:
                    account = get_account("hydro", args.profile)
                    result = hydro["send_source"](
                        account, plan, args.previous, before_post=lambda: begin(args.proposal, plan, args.previous))
                except (AccountError, hydro["HydroError"]) as exc:
                    result = {"platform": "hydro", "status": "unconfirmed" if attempt_path(args.proposal).exists()
                              else "not_sent", "message": str(exc)}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 3 if result["status"] == "unconfirmed" else 1 if result["status"] == "not_sent" else 0
    except (KeyError, TypeError, ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
