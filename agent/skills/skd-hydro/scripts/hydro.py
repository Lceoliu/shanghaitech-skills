"""Read the homework and training lists on a configured Hydro instance."""

import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlsplit

import requests

from skd_login.accounts import AccountError, get_account


class HydroError(Exception):
    pass


def _request_json(session, method: str, url: str, step: str, **kwargs) -> dict:
    try:
        response = session.request(method, url, timeout=(5, 20), allow_redirects=False, **kwargs)
    except requests.RequestException:
        raise HydroError(f"Hydro {step}请求失败；请检查网络和已配置的站点。") from None
    code = response.status_code
    if 300 <= code < 400:
        raise HydroError(f"Hydro {step}返回 HTTP {code} 重定向；未跟随。")
    if code == 404 and method == "GET":
        raise HydroError(f"找不到 Hydro {step}端点（HTTP 404）；请确认站型和档案地址。")
    if code >= 400:
        reason = "；请检查账号，SSO 和双重验证未接入" if method == "POST" and code < 500 else ""
        raise HydroError(f"Hydro {step}失败（HTTP {code}）{reason}。")
    try:
        payload = response.json()
    except requests.exceptions.JSONDecodeError:
        raise HydroError(f"Hydro {step}未返回受支持的 JSON；请确认站型。") from None
    if not isinstance(payload, dict):
        raise HydroError(f"Hydro {step}返回了不支持的数据格式。")
    if payload.get("error"):
        raise HydroError(f"Hydro {step}返回错误。")
    return payload


def _normalize_list(data: dict, target: str, collection: str, page: int) -> dict:
    user = data.get("UserContext")
    uid = user.get("_id") if isinstance(user, dict) else None
    if data.get("url") or uid == 0:
        raise HydroError("Hydro 未建立可用于该域的登录会话，或该域拒绝访问。")
    if type(uid) is not int or uid < 1:
        raise HydroError("Hydro 未返回当前账户标识，无法确认登录；此站型或版本不支持。")

    docs = data.get("tdocs")
    total_pages = data.get("tpcount")
    statuses = data.get("tsdict")
    if (not isinstance(docs, list) or data.get("page") != page
            or type(total_pages) is not int or total_pages < 0
            or (collection == "training" and not isinstance(statuses, dict))):
        raise HydroError("Hydro 列表返回了不支持的数据格式。")

    items = []
    for doc in docs:
        doc_id = doc.get("docId") if isinstance(doc, dict) else None
        if (not isinstance(doc_id, str) or not re.fullmatch(r"[a-fA-F0-9]{24}", doc_id)
                or not isinstance(doc.get("title"), str)):
            raise HydroError("Hydro 列表含有无法识别的条目。")
        item = {
            "id": doc_id,
            "title": doc["title"],
            "url": f"{target}/{doc_id}",
        }
        if collection == "homework":
            # The calendar view changes endAt depending on the current date.
            # Preserve the two actual deadlines from tdocs instead.
            item.update(
                groups=doc.get("assign", []),
                begins_at=doc.get("beginAt"),
                due_at=doc.get("penaltySince"),
                hard_deadline_at=doc.get("endAt"),
                submitted=None,
            )
        else:
            status = statuses.get(doc_id, {})
            if not isinstance(status, dict) or (status and status.get("uid") != uid):
                raise HydroError("Hydro 题单状态无法确认为当前账户的数据。")
            enrolled = status.get("enroll") == 1
            complete = status.get("done")
            item.update(enrolled=enrolled, completed=complete if enrolled and isinstance(complete, bool) else None)
        items.append(item)

    return {"collection": collection, "page": page, "total_pages": total_pages, "items": items}


@contextmanager
def _signed_session(account, destination):
    base = account.base_url
    login_url = f"{base}/login"
    with requests.Session() as session:
        session.headers["Accept"] = "application/json"
        preflight = _request_json(session, "GET", login_url, "登录页")
        if type(preflight.get("builtInLogin")) is not bool or not isinstance(preflight.get("loginMethods"), list):
            raise HydroError("站点未返回可识别的 Hydro 登录配置；未发送账号凭据。")
        if not preflight["builtInLogin"]:
            raise HydroError("该 Hydro 站点未启用内置登录；不支持 SSO 等外部登录。")
        result = _request_json(
            session, "POST", login_url, "登录",
            headers={"Referer": login_url},
            data={"uname": account.username, "password": account.password, "redirect": destination},
        )
        if result.get("url") != destination:
            raise HydroError("Hydro 未确认登录成功，或返回了未预期的重定向；未跟随。")
        yield session


def read_list(account, collection: str, page: int, *, all_pages: bool = False) -> dict:
    target = f"{account.base_url}/{collection}"
    with _signed_session(account, urlsplit(target).path) as session:
        def read_page(number):
            listing = _request_json(session, "GET", target, "列表",
                                    params={"page": number}, headers={"X-Hydro-Inject": "usercontext"})
            return _normalize_list(listing, target, collection, number)

        first = read_page(page)
        if all_pages:
            for number in range(2, first["total_pages"] + 1):
                first["items"].extend(read_page(number)["items"])
            first["pages_read"] = max(first["total_pages"], 1)
    return first



def send_source(account, proposal, previous, *, before_post):
    """Execute one normal Hydro problem submission after a verified local review."""
    target = proposal["url"]
    if account.base_url != proposal["site"] or not target.startswith(account.base_url + "/p/"):
        raise HydroError("Hydro 计划与账号档案绑定的站点或域不一致。")
    url = urlsplit(target)
    path = url.path[len(urlsplit(account.base_url).path):]
    problem = re.fullmatch(r"/p/([A-Za-z0-9_-]+)/submit", path)
    query = parse_qs(url.query, keep_blank_values=True)
    tid = query.get("tid", [None])[0]
    if (problem is None or url.fragment or set(query) - {"tid"}
            or (query and (len(query["tid"]) != 1 or not re.fullmatch(r"[a-f0-9]{24}", tid, re.I)))):
        raise HydroError("不支持的 Hydro 正式提交页面。")
    language = proposal["language"]
    if not re.fullmatch(r"[A-Za-z0-9_.+-]{1,40}", language or ""):
        raise HydroError("不支持的 Hydro 语言 ID。")
    source = proposal["files"][0]
    raw = Path(source["path"]).read_bytes()
    if len(raw) != source["bytes"] or hashlib.sha256(raw).hexdigest() != source["sha256"]:
        raise HydroError("源码在审阅后发生变化。")
    try:
        code = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HydroError("Hydro 脚本只接受 UTF-8 源码。") from None
    destination = url.path + ("?" + url.query if url.query else "")
    with _signed_session(account, destination) as session:
        form = _request_json(session, "GET", target, "提交预检", headers={"X-Hydro-Inject": "usercontext"})
        user = form.get("UserContext")
        doc = form.get("pdoc")
        languages = form.get("langRange")
        context = form.get("tdoc")
        if (not isinstance(user, dict) or type(user.get("_id")) is not int or user["_id"] < 1
                or not isinstance(doc, dict) or problem[1] not in {str(doc.get("docId")), str(doc.get("pid"))}
                or not isinstance(languages, dict) or language not in languages
                or (tid and (not isinstance(context, dict) or str(context.get("docId", context.get("_id"))).lower() != tid.lower()))
                or (not tid and context)):
            raise HydroError("站点未确认本人、题号、语言或作业上下文；没有发送。")
        config = doc.get("config")
        if isinstance(config, dict) and config.get("type") in ("submit_answer", "objective"):
            raise HydroError("此入口只提交普通源码题；没有发送。")
        # At this point a request may be accepted even if the response is lost.
        before_post()
        response = _request_json(session, "POST", target, "正式提交",
                                 headers={"Referer": target}, data={"lang": language, "code": code})
    rid = response.get("rid")
    if isinstance(rid, str) and re.fullmatch(r"[a-f0-9]{24}", rid, re.I) and rid.casefold() != previous.casefold():
        return {"platform": "hydro", "status": "submitted", "reference": rid.lower(),
                "page": f"{account.base_url}/record/{rid.lower()}"}
    return {"platform": "hydro", "status": "unconfirmed",
            "message": "没有可核对的新记录 ID；请到作业或本人提交记录核对，不要重发。"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("collection", choices=("homework", "training"))
    parser.add_argument("--profile", required=True, help="已绑定的 Hydro 档案名")
    pages = parser.add_mutually_exclusive_group()
    pages.add_argument("--page", type=int, default=1, help="要读取的页码（从 1 开始）")
    pages.add_argument("--all-pages", action="store_true", help="同一次登录读完列表全部页")
    args = parser.parse_args(argv)
    if args.page < 1:
        parser.error("--page 必须为正整数")
    try:
        account = get_account("hydro", args.profile)
        result = read_list(account, args.collection, args.page, all_pages=True) if args.all_pages else read_list(account, args.collection, args.page)
    except (AccountError, HydroError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
