"""Use an existing, explicitly configured Email Helper API for the bound campus mailbox."""

import base64
from email.utils import getaddresses
import json
import mimetypes
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

import requests


class EdgeMailError(RuntimeError):
    pass


WRITE_CONFIRM = {"send", "discard-draft", "manage"}
EDGE_ACTIONS = ("read", "unread", "star", "unstar", "move", "trash", "tags")
DRAFT_FIELDS = ("to", "cc", "bcc", "subject", "body_text", "attachments", "reply_to_message_id")


def binding_path():
    if os.environ.get("SKD_MAIL_EDGE_BINDING"):
        return Path(os.environ["SKD_MAIL_EDGE_BINDING"]).expanduser()
    if sys.platform == "win32":
        from .accounts import _windows_local_appdata

        win_local = _windows_local_appdata()
        if win_local is not None:
            return win_local / "ShanghaiTechSkills" / "mail-edge-client.path"
    if os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "ShanghaiTechSkills" / "mail-edge-client.path"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "shanghaitech-skills" / "mail-edge-client.path"


def client_config(path):
    if path is not None:
        return path
    if os.environ.get("EMAIL_HELPER_CLIENT_CONFIG"):
        return Path(os.environ["EMAIL_HELPER_CLIENT_CONFIG"]).expanduser()
    binding = binding_path()
    if binding.is_file():
        return Path(binding.read_text(encoding="utf-8").strip())
    return Path("~/.config/email-helper/client.json").expanduser()


def configured():
    return (bool(os.environ.get("EMAIL_HELPER_CLIENT_CONFIG"))
            or bool(os.environ.get("EMAIL_HELPER_URL") and os.environ.get("EMAIL_HELPER_TOKEN"))
            or binding_path().is_file() or client_config(None).is_file())


def bind_config(path, address=None):
    path = path.expanduser().resolve(strict=True)
    with requests.Session() as session:
        EdgeMail(session, path, address)
    target = binding_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(str(path) + "\n", encoding="utf-8")
    return {"backend": "edge-email", "configured": True}


def _addresses(*values):
    result = {}
    for _, address in getaddresses([value for value in values if value]):
        if "@" in address:
            result.setdefault(address.casefold(), address)
    return list(result.values())


def _header(message, name):
    return next((str(value) for key, value in message.get("headers", {}).items() if key.casefold() == name.casefold()), "")


def reply_all_recipients(message, own_address):
    primary = _addresses(_header(message, "Reply-To") or message.get("sender"))
    original = _addresses(_header(message, "To"), _header(message, "Cc"))
    own = own_address.casefold()
    primary = [addr for addr in primary if addr.casefold() != own]
    exclude = {own, *(addr.casefold() for addr in primary)}
    copies = [addr for addr in original if addr.casefold() not in exclude]
    return (primary, copies) if primary else (copies[:1], copies[1:])


def _safe_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value):
        raise EdgeMailError("邮件助手返回了不可识别的账号或草稿 ID。")
    return value


class EdgeMail:
    def __init__(self, session, path=None, address=None):
        config_path = client_config(path)
        settings = json.loads(config_path.read_text(encoding="utf-8-sig")) if config_path.is_file() else {}
        self.url = (settings.get("url", "") if path is not None else os.environ.get("EMAIL_HELPER_URL", settings.get("url", ""))).rstrip("/")
        token = settings.get("token", "") if path is not None else os.environ.get("EMAIL_HELPER_TOKEN", settings.get("token", ""))
        parsed = urlsplit(self.url)
        if (parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username is not None
                or parsed.query or parsed.fragment or not token):
            raise EdgeMailError("先配置现成邮件助手的 client.json，或设置 EMAIL_HELPER_CLIENT_CONFIG。")
        self.session = session
        self.session.headers.update({"Authorization": f"Bearer {token}"})
        accounts = [row for row in self.request("GET", "accounts")
                    if row["email"].casefold().endswith("@shanghaitech.edu.cn")
                    and (address is None or row["email"].casefold() == address.casefold())]
        if len(accounts) != 1:
            raise EdgeMailError("邮件助手未绑定唯一的上科大邮箱；用 --account 选定已有的校邮。")
        self.email = accounts[0]["email"]
        self.account_id = _safe_id(accounts[0]["id"])

    def request(self, method, resource, *, params=None, payload=None, binary=False):
        response = self.session.request(method, f"{self.url}/api/v1/{resource}",
                                        params=params, json=payload, allow_redirects=False, timeout=30)
        if not 200 <= response.status_code < 300:
            raise EdgeMailError(f"邮件助手 {method} 返回 HTTP {response.status_code}；未重试。")
        return response.content if binary else response.json()

    def message(self, message_id):
        row = self.request("GET", f"messages/{message_id}")
        if row["account_id"] != self.account_id:
            raise EdgeMailError("该邮件不属于选定的校邮账号。")
        return row

    def draft(self, draft_id):
        row = self.request("GET", f"drafts/{_safe_id(draft_id)}")
        if row["account_id"] != self.account_id:
            raise EdgeMailError("该草稿不属于选定的校邮账号。")
        return row

    def attachment(self, row, index):
        meta = next((att for att in row["attachments"] if att["index"] == index), None)
        if meta is None:
            raise EdgeMailError("该邮件没有此附件索引。")
        data = self.request("GET", f"messages/{row['id']}/attachments/{index}", binary=True)
        return meta, data


def _compose_args(parser):
    for field in ("to", "cc", "bcc"):
        parser.add_argument(f"--{field}", action="append", metavar="ADDRESS")
    parser.add_argument("--subject")
    body = parser.add_mutually_exclusive_group()
    body.add_argument("--body", help="Brief text; use --body-file or --stdin for private content")
    body.add_argument("--body-file", type=Path)
    body.add_argument("--stdin", action="store_true")
    files = parser.add_mutually_exclusive_group()
    files.add_argument("--attach", type=Path, action="append")
    files.add_argument("--clear-attachments", action="store_true")


def add_commands(commands):
    bind = commands.add_parser("bind-edge", help="verify and remember a path to an existing Email Helper client.json")
    bind.add_argument("config_path", type=Path)
    folders = commands.add_parser("folders", help="list folders")
    folders.add_argument("--remote", action="store_true", help="check the live IMAP folder list")
    download = commands.add_parser("download", help="download one attachment by its listed index")
    download.add_argument("message_id", type=int)
    download.add_argument("index", type=int)
    download.add_argument("destination", type=Path)
    commands.add_parser("drafts", help="list draft and delivery metadata").add_argument("--limit", type=int, default=50)
    commands.add_parser("show-draft", help="review a draft").add_argument("draft_id")
    for name in ("draft", "edit-draft", "reply", "reply-all", "forward"):
        p = commands.add_parser(name, help="prepare or edit a draft without sending")
        if name == "edit-draft":
            p.add_argument("draft_id")
        elif name != "draft":
            p.add_argument("message_id", type=int)
        if name == "forward":
            p.add_argument("--with-original-attachments", action="store_true")
        _compose_args(p)
    for name in ("send", "discard-draft"):
        p = commands.add_parser(name, help="send a reviewed draft" if name == "send" else "discard an unsent draft")
        p.add_argument("draft_id")
        p.add_argument("--confirm", action="store_true")
    p = commands.add_parser("manage", help="change flags, folder, trash, or local tags")
    p.add_argument("message_id", type=int)
    p.add_argument("action", choices=EDGE_ACTIONS)
    p.add_argument("--folder")
    p.add_argument("--tag", action="append", default=[])
    p.add_argument("--confirm", action="store_true")


def _attachment(filename, kind, data):
    if len(data) > 10 * 1024 * 1024:
        raise EdgeMailError("邮件助手每个发件附件最多 10 MiB。")
    return {"filename": filename, "content_type": kind or "application/octet-stream",
            "data_base64": base64.b64encode(data).decode("ascii")}


def _compose(args, data):
    for field in ("to", "cc", "bcc", "subject"):
        if getattr(args, field) is not None:
            data[field] = getattr(args, field)
    if args.stdin:
        data["body_text"] = sys.stdin.read()
    elif args.body_file is not None:
        data["body_text"] = args.body_file.read_text(encoding="utf-8-sig")
    elif args.body is not None:
        data["body_text"] = args.body
    if args.attach:
        data["attachments"] = [_attachment(p.name, mimetypes.guess_type(p.name)[0], p.read_bytes()) for p in args.attach]
    elif args.clear_attachments:
        data["attachments"] = []
    return data


def _draft_view(row, *, body=True):
    result = {k: row[k] for k in ("id", "status", "error", "created_at", "sent_at") if k in row}
    if isinstance(row.get("content"), dict):
        content = row["content"]
        result.update({k: content[k] for k in ("to", "cc", "bcc", "subject") if k in content})
        if body:
            result["body_text"] = content.get("body_text", "")
        result["attachments"] = [{k: a.get(k) for k in ("filename", "content_type")} for a in content.get("attachments", [])]
    return result


def run(args, client):
    op = args.command
    if op == "folders":
        return client.request("GET", f"accounts/{client.account_id}/folders", params={"remote": str(args.remote).lower()})
    if op == "search":
        params = {"account_id": client.account_id, "limit": args.limit, "q": args.query or None,
                  "folder": args.folder, "sender": args.sender, "before_id": args.before_id, "after": args.after,
                  "before": args.before, "unread": args.unread, "starred": args.starred,
                  "has_attachments": args.has_attachments}
        page = client.request("GET", "messages", params={k: v for k, v in params.items() if v is not None})
        fields = ("id", "subject", "sender", "received_at", "folder", "flags", "tags", "attachment_count")
        return {"backend": "edge-email", "matches": [{k: item.get(k) for k in fields} for item in page["items"]],
                "next_cursor": page["next_cursor"]}
    if op == "read":
        message = client.message(args.uid)
        result = {"id": args.uid, "backend": "edge-email"}
        if args.part == "recipients":
            return dict(result, to=_addresses(_header(message, "To")), cc=_addresses(_header(message, "Cc")))
        result["headers"] = {"subject": message["subject"], "from": message["sender"], "date": message["received_at"]}
        if args.part == "attachments":
            result["attachments"] = message["attachments"]
        if args.part == "body":
            text = message["body_text"]
            result.update(body=text[:12000], truncated=len(text) > 12000)
        return result
    if op == "download":
        meta, content = client.attachment(client.message(args.message_id), args.index)
        with args.destination.open("xb") as f:
            f.write(content)
        return {"path": str(args.destination.resolve()), "filename": meta["filename"], "bytes": len(content)}
    if op == "drafts":
        rows = client.request("GET", "drafts", params={"limit": args.limit})
        return [row for row in rows if row["account_id"] == client.account_id]
    if op == "show-draft":
        return _draft_view(client.draft(args.draft_id))
    if op in ("send", "discard-draft"):
        row = client.draft(args.draft_id)
        route = f"drafts/{row['id']}"
        if op == "discard-draft":
            return client.request("DELETE", route)
        result = client.request("POST", f"{route}/send")
        return _draft_view(result, body=False)
    if op == "manage":
        client.message(args.message_id)
        payload = {"action": args.action}
        if args.action == "move":
            payload["folder"] = args.folder
        if args.action == "tags":
            payload["tags"] = args.tag
        result = client.request("POST", f"messages/{args.message_id}/actions", payload=payload)
        return {k: result[k] for k in ("id", "folder", "flags", "tags", "remote_present") if k in result}

    prior = client.draft(args.draft_id) if op == "edit-draft" else None
    data = {k: v for k, v in (prior["content"] if prior else {}).items() if k in DRAFT_FIELDS}
    data["account_id"] = client.account_id
    _compose(args, data)
    if op in ("reply", "reply-all", "forward"):
        msg = client.message(args.message_id)
        if op != "forward":
            data["reply_to_message_id"] = args.message_id
            if op == "reply-all":
                primary, copies = reply_all_recipients(msg, client.email)
                if not data.get("to"):
                    data["to"] = primary
                excluded = {client.email.casefold(), *(addr.casefold() for addr in data["to"])}
                data["cc"] = [addr for addr in _addresses(*data.get("cc", []), *copies)
                              if addr.casefold() not in excluded]
                if not data["to"]:
                    raise EdgeMailError("回复全部没有其他收件人；请指定 To。")
        else:
            if not data.get("to"):
                raise EdgeMailError("转发请指定新收件人 --to。")
            if not data.get("subject"):
                subject = msg["subject"]
                data["subject"] = subject if subject.casefold().startswith("fwd:") else f"Fwd: {subject}"
            date = _header(msg, "Date") or msg["received_at"]
            data["body_text"] = (data.get("body_text", "") + "\n\n---------- Forwarded message ----------\n"
                f"From: {msg['sender']}\nDate: {date}\nSubject: {msg['subject']}\n"
                f"To: {_header(msg, 'To')}\n\n{msg['body_text']}")
            if args.with_original_attachments:
                attachments = data.setdefault("attachments", [])
                if len(attachments) + len(msg["attachments"]) > 10:
                    raise EdgeMailError("转发附件超过邮件助手的十件上限。")
                for listed in msg["attachments"]:
                    meta, content = client.attachment(msg, listed["index"])
                    attachments.append(_attachment(meta["filename"], meta.get("content_type"), content))
    route, method = (f"drafts/{prior['id']}", "PUT") if prior else ("drafts", "POST")
    return _draft_view(client.request(method, route, payload=data))
