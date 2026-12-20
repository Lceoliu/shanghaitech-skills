"""Read the official ShanghaiTech inbox or use a configured Email Helper for full mail workflows."""

from __future__ import annotations

import argparse
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
import imaplib
import json
from pathlib import Path
import re
import ssl
import sys

from bs4 import BeautifulSoup
import requests

from skd_login.accounts import AccountError, get_account
from skd_login.coremail_provision import provision_coremail_imap_password
from skd_login import edge_mail


HOST = "imap.shanghaitech.edu.cn"
PORT = 993
MAILBOX = "INBOX"
SUMMARY = "(UID BODY.PEEK[HEADER.FIELDS (SUBJECT FROM DATE)])"
RECIPIENTS = "(UID BODY.PEEK[HEADER.FIELDS (TO CC)])"
BODY = "(UID BODY.PEEK[])"
BODY_CHAR_LIMIT = 12_000


def fetch_literals(response: tuple[str, list]) -> dict[int, bytes]:
    """Pair each FETCH literal with its UID (which may follow the literal)."""
    status, chunks = response
    if status != "OK":
        raise imaplib.IMAP4.error("FETCH failed")
    messages = {}
    for i, chunk in enumerate(chunks):
        if not isinstance(chunk, tuple):
            continue
        metadata, payload = chunk
        if i + 1 < len(chunks) and isinstance(chunks[i + 1], bytes):
            metadata += chunks[i + 1]
        uid = re.search(rb"(?<=[ (])UID ([0-9]+)(?=[ )])", metadata, re.IGNORECASE)
        if uid:
            messages[int(uid.group(1))] = payload
    return messages


def headers(message: EmailMessage) -> dict[str, str]:
    return {name: str(message.get(name, "")) for name in ("subject", "from", "date")}


def search(connection: imaplib.IMAP4_SSL, count: int, query: str, limit: int) -> dict:
    messages = (
        fetch_literals(connection.fetch(f"{max(1, count - limit + 1)}:{count}", SUMMARY))
        if count
        else {}
    )
    matches = []
    for uid, payload in sorted(messages.items(), reverse=True):
        fields = headers(BytesParser(policy=policy.default).parsebytes(payload, headersonly=True))
        if query.casefold() in fields["subject"].casefold():
            matches.append({"uid": uid, **fields})
    return {"mailbox": MAILBOX, "limit": limit, "scanned": len(messages), "matches": matches}


def attachment_manifest(message: EmailMessage) -> list[dict]:
    filename = message.get_filename()
    if message.is_attachment() or filename:
        return [{
            "filename": filename,
            "content_type": message.get_content_type(),
            "disposition": message.get_content_disposition(),
        }]
    return [item for part in message.iter_parts() for item in attachment_manifest(part)]


def read_message(connection: imaplib.IMAP4_SSL, uid: int, view: str) -> dict:
    result = {"mailbox": MAILBOX, "uid": uid}
    fields = {"headers": SUMMARY, "recipients": RECIPIENTS}.get(view, BODY)
    payload = fetch_literals(connection.uid("FETCH", str(uid), fields)).get(uid)
    if payload is None:
        return {**result, "status": "not_found"}
    message = BytesParser(policy=policy.default).parsebytes(payload, headersonly=(fields != BODY))
    result["status"] = "ok"
    if view == "recipients":
        for name in ("to", "cc"):
            result[name] = [
                {"name": address.display_name, "address": address.addr_spec}
                for header in message.get_all(name, [])
                for address in header.addresses
            ]
        return result
    result["headers"] = headers(message)
    if view == "attachments":
        result["attachments"] = attachment_manifest(message)
    elif view == "body":
        part = message.get_body(preferencelist=("plain", "html"))
        body = ""
        if part is not None:
            try:
                body = part.get_content(errors="replace")
            except LookupError:  # Invalid charset in the message.
                body = part.get_payload(decode=True).decode("utf-8", errors="replace")
            if part.get_content_subtype() == "html":
                html = BeautifulSoup(body, "html.parser")
                for tag in html(["head", "script", "style", "noscript", "template"]):
                    tag.decompose()
                body = html.get_text("\n", strip=True)
        result.update(body=body[:BODY_CHAR_LIMIT], truncated=len(body) > BODY_CHAR_LIMIT)
    return result


def edge_error(exc):
    # Do not print a bearer token, raw server response, or mail body on failure.
    message = str(exc) if isinstance(exc, edge_mail.EdgeMailError) else f"邮件助手操作失败（{type(exc).__name__}）；未重试。"
    print(message, file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("auto", "imap", "edge"), default="auto")
    parser.add_argument("--profile", default="default", help="saved official IMAP profile")
    parser.add_argument("--edge-config", type=Path, help="existing Email Helper client.json")
    parser.add_argument("--account", help="select one of the already bound campus addresses in Email Helper")
    commands = parser.add_subparsers(dest="command", required=True)
    search_parser = commands.add_parser("search", help="search or list messages")
    search_parser.add_argument("query", nargs="?", default="", help="search substring (IMAP searches subjects only)")
    search_parser.add_argument("--limit", type=int, default=50)
    for flag in ("folder", "sender", "after", "before"):
        search_parser.add_argument(f"--{flag}")
    search_parser.add_argument("--before-id", type=int)
    for flag in ("unread", "starred", "has-attachments"):
        search_parser.add_argument(f"--{flag}", action=argparse.BooleanOptionalAction, default=None)
    read_parser = commands.add_parser("read", help="read one message (Edge ID or official IMAP UID)")
    read_parser.add_argument("uid", type=int)
    read_parser.add_argument("--part", choices=("headers", "recipients", "body", "attachments"), default="body")
    setup_imap = commands.add_parser(
        "setup-imap",
        help="assist generating and saving Coremail IMAP client-specific password via visible browser",
    )
    setup_imap.add_argument("--web-profile", default="default", help="saved webmail credential profile")
    setup_imap.add_argument("--label", default="ShanghaiTechSkills", help="name for the generated client password")
    setup_imap.add_argument("--timeout", type=int, default=180, help="seconds to wait for interactive login/2FA")
    edge_mail.add_commands(commands)
    args = parser.parse_args(argv)

    if args.command == "setup-imap":
        try:
            result = provision_coremail_imap_password(
                web_profile=args.web_profile,
                imap_profile=args.profile,
                label=args.label,
                timeout_seconds=args.timeout,
            )
        except AccountError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["imap_verified"] else 1

    if args.command in edge_mail.WRITE_CONFIRM and not args.confirm:
        parser.error("review the requested mail action, then supply --confirm")
    if args.command == "manage" and args.action == "move" and not args.folder:
        parser.error("manage move requires --folder")
    if getattr(args, "message_id", 1) < 1 or getattr(args, "uid", 1) < 1:
        parser.error("use a positive message ID")
    if args.command == "download" and args.index < 0:
        parser.error("use the nonnegative attachment index shown by read --part attachments")
    if args.command == "bind-edge":
        try:
            print(json.dumps(edge_mail.bind_config(args.config_path, args.account), ensure_ascii=False))
        except (edge_mail.EdgeMailError, OSError, ValueError, requests.RequestException) as exc:
            return edge_error(exc)
        return 0

    use_edge = args.backend == "edge" or (args.backend == "auto" and (
        args.edge_config is not None or edge_mail.configured()))
    if args.command == "search":
        args.query = args.query.strip()
        if not 1 <= args.limit <= 200:
            search_parser.error("use a limit between 1 and 200")
    if args.command == "drafts" and not 1 <= args.limit <= 100:
        parser.error("use a draft limit between 1 and 100")
    if use_edge:
        try:
            with requests.Session() as session:
                client = edge_mail.EdgeMail(session, args.edge_config, args.account)
                result = edge_mail.run(args, client)
        except (edge_mail.EdgeMailError, OSError, ValueError, requests.RequestException) as exc:
            return edge_error(exc)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(args.command == "send" and result["status"] != "sent")

    if args.command not in ("search", "read"):
        parser.error("this action needs the configured edge-email backend")
    if args.command == "search":
        if not args.query or any(getattr(args, key) is not None for key in (
            "folder", "sender", "after", "before", "before_id", "unread", "starred", "has_attachments",
        )):
            search_parser.error("IMAP needs a nonempty subject query; use edge-email for filters")
    elif not 1 <= args.uid <= 4_294_967_295:
        read_parser.error("use a positive 32-bit message UID")

    try:
        account = get_account("campus-mail", profile=args.profile)
    except AccountError:
        print("未能读取校邮配置；请在本地用 skd_login.accounts 配置校邮 profile。", file=sys.stderr)
        return 1
    if account.base_url != f"imaps://{HOST}:{PORT}":
        print("校邮配置不是官方 IMAP/TLS 地址；请重新配置该 profile。", file=sys.stderr)
        return 1
    try:
        with imaplib.IMAP4_SSL(HOST, PORT, ssl_context=ssl.create_default_context(), timeout=15) as connection:
            connection.login(account.username, account.password)
            status, counts = connection.select(MAILBOX, readonly=True)
            if status != "OK":
                raise imaplib.IMAP4.error("Opening the inbox failed")
            if args.command == "search":
                result = search(connection, int(counts[0]), args.query, args.limit)
            else:
                result = read_message(connection, args.uid, args.part)
    except (OSError, imaplib.IMAP4.error):
        print("校邮 IMAP 操作失败；请检查网络和客户端专用密码。", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
