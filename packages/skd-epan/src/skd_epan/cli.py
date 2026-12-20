"""Command-line interface for SKD-Epan (ShanghaiTech EPAN CLI & drive mounter)."""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Sequence

from .client import EpanClient, EpanError, normalize_remote_path
from .mount import (
    collect_doctor_report,
    is_pid_running,
    load_mounts,
    normalize_drive_letter,
    run_mount_session,
    start_webdav_server_thread,
    unmount_all_drives,
    unmount_drive,
)


def _format_bytes(num: int) -> str:
    val = float(max(0, num))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{num} B"


def _build_client(args: argparse.Namespace) -> EpanClient:
    return EpanClient(
        credential_path=args.credential_path,
        session_state_path=args.session_state,
        no_proxy=not args.use_system_proxy,
    )


def _resolved_space(args: argparse.Namespace) -> str:
    return "self" if args.space == "all" else args.space


# ----------------------------------------------------------------------
# Account & Diagnostics
# ----------------------------------------------------------------------

def _cmd_login(args: argparse.Namespace) -> int:
    client = _build_client(args)
    info = client.login(force_sso=args.force)
    print(f"Logged in to EPAN: {info.user_name} ({info.user_slug}) <{info.email}>")
    print(f"Quota: {_format_bytes(info.used)} / {_format_bytes(info.quota)} ({_format_bytes(info.available)} free)")
    print(f"Session state: {client.session_state_path}")
    return 0


def _cmd_whoami(args: argparse.Namespace) -> int:
    client = _build_client(args)
    info = client.login()
    if args.json:
        print(
            json.dumps(
                {
                    "uid": info.uid,
                    "account_id": info.account_id,
                    "user_name": info.user_name,
                    "user_slug": info.user_slug,
                    "email": info.email,
                    "quota": info.quota,
                    "used": info.used,
                    "available": info.available,
                    "region": info.region,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"User:    {info.user_name} ({info.user_slug})")
        print(f"Email:   {info.email}")
        print(f"UID:     {info.uid}")
        print(f"Region:  {info.region}")
        print(f"Storage: {_format_bytes(info.used)} / {_format_bytes(info.quota)} ({_format_bytes(info.available)} free)")
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    client = _build_client(args)
    report = collect_doctor_report(client)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["auth_ok"] else 1

    print("=== SKD-Epan Doctor ===")
    print(f"Python:            {report['python']} ({report['platform']})")
    print(f"IDS profile:       {report['ids_profile']} (configured: {report['ids_profile_configured']})")
    print(f"Credential file:   {report['credential_path'] or 'none'} (env vars: {report['credential_env']})")
    print(f"Session file:      {report['session_state_path']} (exists: {report['session_exists']})")
    print(f"Direct connect:    no_proxy={report['no_proxy_enabled']} (system proxies: {bool(report['system_proxies'])})")
    print(f"EPAN Auth:         {'OK' if report['auth_ok'] else 'FAILED'} — {report['auth_detail']}")
    wc = report["webclient"]
    limit = wc.get("file_size_limit_bytes")
    limit_str = _format_bytes(limit) if isinstance(limit, int) else "unknown"
    print(f"Windows WebClient: {wc.get('status')} (single-file read limit: {limit_str})")
    print(f"rclone / WinFsp:   rclone={report['rclone_path'] or 'not installed'}, WinFsp={report['winfsp_installed']}")
    print(f"Selected backend:  {report['recommended_backend']}")
    if report["recommended_backend"] == "webclient" and isinstance(limit, int) and limit <= 60_000_000:
        print(
            "Tip: Windows WebClient defaults to a ~50 MB single-file read limit. "
            "For large files (>50 MB) on a mounted drive, install WinFsp + rclone "
            "(`winget install WinFsp.WinFsp Rclone.Rclone`), or use `skd-epan get/put/sync` directly."
        )
    return 0 if report["auth_ok"] else 1


# ----------------------------------------------------------------------
# Browse, Tree, Stat, DU, Search, Revisions
# ----------------------------------------------------------------------

def _cmd_ls(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)

    if args.recursive:
        walked = client.walk(args.path, space=space)
        entries = [e for _, batch in walked for e in batch]
    else:
        entries = client.list_dir(args.path, space=space)

    key_map = {
        "name": lambda x: (not x.is_dir, x.name.lower()),
        "size": lambda x: (not x.is_dir, -x.size, x.name.lower()),
        "mtime": lambda x: (not x.is_dir, -x.modified_ts, x.name.lower()),
    }
    entries.sort(key=key_map[args.sort])

    if args.json:
        print(
            json.dumps(
                [
                    {
                        "path": e.path,
                        "name": e.name,
                        "is_dir": e.is_dir,
                        "size": e.size,
                        "modified": e.modified_str,
                        "neid": e.neid,
                        "nsid": e.nsid,
                        "path_type": e.path_type,
                        "from_name": e.from_name,
                    }
                    for e in entries
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    for e in entries:
        kind = "DIR " if e.is_dir else "FILE"
        size_str = "-" if e.is_dir else _format_bytes(e.size)
        mtime = e.modified_str[:19].replace("T", " ") if e.modified_str else ""
        label = e.path if args.recursive else e.name
        extra = f"  (from: {e.from_name})" if e.from_name and space == "share_in" else ""
        print(f"{kind}  {size_str:>10s}  {mtime:19s}  {label}{extra}")
    return 0


def _cmd_tree(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    root = normalize_remote_path(args.path)
    walked = dict(client.walk(root, space=space, max_depth=args.depth))

    print(f"[{space}] {root}")

    def _render(dir_path: str, prefix: str, depth: int) -> None:
        children = sorted(walked.get(dir_path, []), key=lambda x: (not x.is_dir, x.name.lower()))
        for idx, item in enumerate(children):
            is_last = idx == len(children) - 1
            branch = "└── " if is_last else "├── "
            suffix = "/" if item.is_dir else f"  ({_format_bytes(item.size)})"
            print(f"{prefix}{branch}{item.name}{suffix}")
            if item.is_dir and (args.depth is None or depth < args.depth) and item.path in walked:
                child_prefix = prefix + ("    " if is_last else "│   ")
                _render(item.path, child_prefix, depth + 1)

    _render(root, "", 0)
    return 0


def _cmd_stat(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    entry = client.stat(args.path, space=space)
    if entry is None:
        print(f"Not found: {args.path}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "path": entry.path,
                "name": entry.name,
                "is_dir": entry.is_dir,
                "size": entry.size,
                "modified": entry.modified_str,
                "neid": entry.neid,
                "nsid": entry.nsid,
                "rev": entry.rev,
                "hash": entry.hash,
                "path_type": entry.path_type,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def _cmd_du(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    root = normalize_remote_path(args.path)
    walked = client.walk(root, space=space, max_depth=None if args.recursive else 0)
    file_count = 0
    dir_count = 0
    total_bytes = 0
    for _, entries in walked:
        for e in entries:
            if e.is_dir:
                dir_count += 1
            else:
                file_count += 1
                total_bytes += e.size
    print(f"[{space}] {root}: {_format_bytes(total_bytes)} ({file_count} files, {dir_count} dirs)")
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    hits = client.search(
        args.query,
        mode=args.mode,
        space=space,
        path=args.path,
        limit=args.limit,
        content_type=args.type,
    )
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "path": h.path,
                        "name": h.name,
                        "is_dir": h.is_dir,
                        "size": h.size,
                        "modified": h.modified_str,
                        "path_type": h.path_type,
                        "neid": h.neid,
                        "nsid": h.nsid,
                        "creator": h.creator,
                    }
                    for h in hits
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if not hits:
        print("No matches found.")
        return 0
    for h in hits:
        kind = "DIR " if h.is_dir else "FILE"
        size_str = "-" if h.is_dir else _format_bytes(h.size)
        print(f"[{h.path_type:8s}] {kind}  {size_str:>10s}  {h.path}")
    return 0


def _cmd_revisions(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    revs = client.revisions(args.path, space=space, limit=args.limit)
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "version": r.version,
                        "rev": r.rev,
                        "op": r.op,
                        "size": r.size,
                        "modified": r.modified_str,
                        "user": r.user,
                        "hash": r.hash,
                    }
                    for r in revs
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    for r in revs:
        mtime = r.modified_str[:19].replace("T", " ") if r.modified_str else ""
        print(f"{r.version:4s}  {r.op:8s}  {_format_bytes(r.size):>10s}  {mtime:19s}  {r.rev}  ({r.user})")
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    client.restore_revision(args.path, args.rev, space=space)
    print(f"Restored {normalize_remote_path(args.path)} to revision {args.rev}")
    return 0


# ----------------------------------------------------------------------
# Read, Transfer, Sync & Mutations
# ----------------------------------------------------------------------

def _cmd_cat(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    data = client.read_bytes(args.path, space=space, max_bytes=args.max_bytes)
    sys.stdout.write(data.decode(args.encoding, errors="replace"))
    return 0


def _cmd_get(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    remote = normalize_remote_path(args.remote)

    if args.recursive:
        local_dir = Path(args.local) if args.local else Path(remote.rsplit("/", 1)[-1] or "epan_download")
        downloaded, skipped = client.download_dir(
            remote,
            local_dir,
            space=space,
            skip_existing=args.skip_existing,
            on_item=lambda op, p: print(f"  [{op}] {p}"),
        )
        print(f"Done: {downloaded} downloaded, {skipped} skipped -> {local_dir}")
        return 0

    local = Path(args.local) if args.local else Path(remote.rsplit("/", 1)[-1])
    if args.skip_existing and local.exists():
        st = client.stat(remote, space=space)
        if st and not st.is_dir and local.stat().st_size == st.size:
            print(f"Skipped (same size): {remote} -> {local}")
            return 0
    written = client.download_file(remote, local, space=space)
    print(f"Downloaded {remote} -> {local} ({_format_bytes(written)})")
    return 0


def _cmd_put(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    local = Path(args.local)
    if not local.exists():
        raise FileNotFoundError(f"Local path not found: {local}")

    if local.is_dir():
        if not args.recursive:
            raise ValueError(f"{local} is a directory; pass -r/--recursive to upload a folder.")
        remote = normalize_remote_path(args.remote)
        uploaded, skipped = client.upload_dir(
            local,
            remote,
            space=space,
            skip_existing=args.skip_existing,
            on_item=lambda op, p: print(f"  [{op}] {p}"),
        )
        print(f"Done: {uploaded} uploaded, {skipped} skipped -> {remote}")
        return 0

    remote = normalize_remote_path(args.remote)
    if remote == "/" or args.remote.endswith("/"):
        remote = normalize_remote_path(f"{remote}/{local.name}")
    client.upload_file(local, remote, space=space)
    print(f"Uploaded {local} -> {remote}")
    return 0


def _cmd_sync(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)

    src_is_remote = args.src.startswith("epan:")
    dst_is_remote = args.dst.startswith("epan:")
    if src_is_remote == dst_is_remote:
        raise ValueError(
            "Exactly one of SRC or DST must start with 'epan:' (e.g. `skd-epan sync ./notes epan:/notes` "
            "or `skd-epan sync epan:/notes ./notes`)."
        )

    if dst_is_remote:
        direction = "push"
        local_dir = Path(args.src)
        remote_dir = normalize_remote_path(args.dst[len("epan:") :])
    else:
        direction = "pull"
        remote_dir = normalize_remote_path(args.src[len("epan:") :])
        local_dir = Path(args.dst)

    actions = client.plan_sync(
        local_dir,
        remote_dir,
        direction=direction,
        space=space,
        delete_extra=args.delete,
    )

    if args.dry_run:
        print(f"[DRY RUN] Sync ({direction}) {local_dir} <-> [{space}] {remote_dir}")
        for act in actions:
            if act.kind == "skip" and not args.verbose:
                continue
            print(f"  {act.kind:13s}  {_format_bytes(act.size):>10s}  {act.rel_path}  ({act.reason})")
        pending = sum(1 for a in actions if a.kind != "skip")
        skipped = sum(1 for a in actions if a.kind == "skip")
        print(f"Summary: {pending} pending changes, {skipped} unchanged.")
        return 0

    counts = client.execute_sync(
        actions,
        space=space,
        on_action=lambda a: None if (a.kind == "skip" and not args.verbose) else print(f"  [{a.kind}] {a.rel_path}"),
    )
    print(
        f"Sync complete ({direction}): uploaded={counts['upload']}, downloaded={counts['download']}, "
        f"deleted_remote={counts['delete_remote']}, deleted_local={counts['delete_local']}, skipped={counts['skip']}"
    )
    return 0


def _cmd_mkdir(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    client.mkdir(args.path, space=space, parents=args.parents, exist_ok=args.parents)
    print(f"Created folder: {normalize_remote_path(args.path)}")
    return 0


def _cmd_mv(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    client.move(args.src, args.dst, space=space)
    print(f"Moved {normalize_remote_path(args.src)} -> {normalize_remote_path(args.dst)}")
    return 0


def _cmd_cp(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    client.copy(args.src, args.dst, space=space)
    print(f"Copied {normalize_remote_path(args.src)} -> {normalize_remote_path(args.dst)}")
    return 0


def _cmd_rm(args: argparse.Namespace) -> int:
    client = _build_client(args)
    client.login()
    space = _resolved_space(args)
    client.delete(args.path, space=space)
    print(f"Deleted (moved to EPAN recycle bin): {normalize_remote_path(args.path)}")
    return 0


# ----------------------------------------------------------------------
# WebDAV Server & Windows Drive Mount
# ----------------------------------------------------------------------

def _cmd_serve(args: argparse.Namespace) -> int:
    client = _build_client(args)
    info = client.login()
    server, _thread, actual_port = start_webdav_server_thread(
        client,
        host=args.host,
        port=args.port,
        space=args.space,
        read_only=args.read_only,
        allow_ent_write=args.allow_ent_write,
        cache_ttl=args.cache_ttl,
        verbose=3 if args.verbose else 1,
    )
    print(f"SKD-Epan WebDAV server running for {info.user_name} ({info.user_slug}) [space={args.space}]")
    print(f"  HTTP URL: http://{args.host}:{actual_port}/")
    print(f"  UNC path: \\\\{args.host}@{actual_port}\\DavWWWRoot")
    print("Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nStopping WebDAV server...")
    finally:
        server.stop()
    return 0


def _cmd_mount(args: argparse.Namespace) -> int:
    drive = normalize_drive_letter(args.drive)
    if args.daemon:
        return _spawn_mount_daemon(args, drive)

    client = _build_client(args)
    ready_file = Path(args.ready_file) if getattr(args, "ready_file", None) else None
    run_mount_session(
        client,
        drive,
        host=args.host,
        port=args.port,
        space=args.space,
        backend=args.backend,
        read_only=args.read_only,
        allow_ent_write=args.allow_ent_write,
        cache_ttl=args.cache_ttl,
        verbose=3 if args.verbose else 1,
        ready_file=ready_file,
    )
    return 0


def _spawn_mount_daemon(args: argparse.Namespace, drive: str) -> int:
    client = _build_client(args)
    client.login()

    ready_path = Path(tempfile.gettempdir()) / f"skd-epan-mount-ready-{drive[0]}-{int(time.time() * 1000)}.json"
    log_dir = Path.home() / ".skd-epan"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"mount-{drive[0]}.log"

    cmd = [sys.executable, "-m", "skd_epan"]
    if args.credential_path:
        cmd.extend(["--credential-path", str(args.credential_path)])
    if args.session_state:
        cmd.extend(["--session-state", str(args.session_state)])
    if args.space:
        cmd.extend(["--space", args.space])
    if args.use_system_proxy:
        cmd.append("--use-system-proxy")
    cmd.extend(
        [
            "mount",
            drive,
            "--host",
            args.host,
            "--port",
            str(args.port),
            "--backend",
            args.backend,
            "--cache-ttl",
            str(args.cache_ttl),
            "--ready-file",
            str(ready_path),
        ]
    )
    if args.read_only:
        cmd.append("--read-only")
    if args.allow_ent_write:
        cmd.append("--allow-ent-write")
    if args.verbose:
        cmd.append("--verbose")

    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

    with log_path.open("wb") as log_fh:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=log_fh,
            creationflags=creationflags,
            close_fds=True,
        )

    deadline = time.monotonic() + 25.0
    while time.monotonic() < deadline:
        if ready_path.exists():
            try:
                status = json.loads(ready_path.read_text(encoding="utf-8"))
            finally:
                ready_path.unlink(missing_ok=True)
            if status.get("ok"):
                print(
                    f"Mounted EPAN ({args.space}) on {drive}\\ in background "
                    f"(PID {proc.pid}, backend={status.get('backend')}, port={status.get('port')})"
                )
                print(f"Log file: {log_path}")
                print(f"To unmount: skd-epan unmount {drive}")
                return 0
            print(f"Mount failed: {status.get('error')}", file=sys.stderr)
            return 1
        if proc.poll() is not None:
            err_tail = log_path.read_text(encoding="utf-8", errors="replace")[-1000:]
            print(f"Background mount process exited early (code {proc.returncode}):\n{err_tail}", file=sys.stderr)
            return 1
        time.sleep(0.25)

    print(f"Timed out waiting for mount {drive}. Check log: {log_path}", file=sys.stderr)
    return 1


def _cmd_unmount(args: argparse.Namespace) -> int:
    if args.all:
        for line in unmount_all_drives():
            print(line)
        return 0
    if not args.drive:
        raise ValueError("Specify a drive letter (e.g. P:) or pass --all.")
    print(unmount_drive(args.drive))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    mounts = load_mounts()
    if not mounts:
        print("No active EPAN mounts recorded.")
        return 0
    for drive, rec in sorted(mounts.items()):
        pid = int(rec.get("pid") or 0)
        alive = is_pid_running(pid)
        drive_exists = Path(f"{drive}\\").exists()
        state = "ACTIVE" if (alive and drive_exists) else ("STALE" if not alive else "DISCONNECTED")
        print(
            f"{drive}\\  [{state}]  backend={rec.get('backend')}  space={rec.get('space')}  "
            f"port={rec.get('port')}  pid={pid}  started={rec.get('started_at')}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="skd-epan",
        description="ShanghaiTech EPAN (Lenovo Filez) CLI, sync tool, and Windows WebDAV drive mounter.",
    )
    parser.add_argument(
        "--credential-path",
        default=None,
        help="Path to skd-login credential file (e.g. user.secret). Falls back to SKD_USERNAME/SKD_PASSWORD.",
    )
    parser.add_argument(
        "--session-state",
        default=None,
        help="Path to persisted CAS+EPAN session JSON (default: ~/.skd-epan/session.json).",
    )
    parser.add_argument(
        "--space",
        choices=("self", "ent", "share_in", "share_out", "all"),
        default="self",
        help="EPAN space: self (personal), ent (public), share_in (shared with me), share_out (my shares), or all (for mount/serve).",
    )
    parser.add_argument(
        "--use-system-proxy",
        action="store_true",
        help="Use OS/environment HTTP proxy (disabled by default to avoid TLS issues on campus hosts).",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable verbose logging.")

    sub = parser.add_subparsers(dest="command", required=True)

    p_login = sub.add_parser("login", help="Authenticate to EPAN via ShanghaiTech CAS SSO.")
    p_login.add_argument("--force", action="store_true", help="Force fresh CAS -> EPAN SSO.")
    p_login.set_defaults(func=_cmd_login)

    p_who = sub.add_parser("whoami", help="Show current EPAN account and storage quota.")
    p_who.add_argument("--json", action="store_true", help="Output as JSON.")
    p_who.set_defaults(func=_cmd_whoami)

    p_doc = sub.add_parser("doctor", help="Check credentials, network/proxy, WebClient, and rclone/WinFsp status.")
    p_doc.add_argument("--json", action="store_true", help="Output as JSON.")
    p_doc.set_defaults(func=_cmd_doctor)

    p_ls = sub.add_parser("ls", help="List files and folders in an EPAN directory.")
    p_ls.add_argument("path", nargs="?", default="/", help="Remote directory path (default: /).")
    p_ls.add_argument("-r", "--recursive", action="store_true", help="List subdirectories recursively.")
    p_ls.add_argument("--sort", choices=("name", "size", "mtime"), default="name", help="Sort order.")
    p_ls.add_argument("--json", action="store_true", help="Output as JSON.")
    p_ls.set_defaults(func=_cmd_ls)

    p_tree = sub.add_parser("tree", help="Display EPAN folder hierarchy as a tree.")
    p_tree.add_argument("path", nargs="?", default="/", help="Remote directory path (default: /).")
    p_tree.add_argument("--depth", type=int, default=2, help="Max recursion depth (default: 2).")
    p_tree.set_defaults(func=_cmd_tree)

    p_stat = sub.add_parser("stat", help="Show JSON metadata for a remote file or folder.")
    p_stat.add_argument("path", help="Remote path.")
    p_stat.set_defaults(func=_cmd_stat)

    p_du = sub.add_parser("du", help="Calculate total file count and size in an EPAN folder.")
    p_du.add_argument("path", nargs="?", default="/", help="Remote directory path.")
    p_du.add_argument("-r", "--recursive", action="store_true", help="Include subdirectories.")
    p_du.set_defaults(func=_cmd_du)

    p_search = sub.add_parser("search", help="Search EPAN files and folders (fulltext or path).")
    p_search.add_argument("query", help="Search keyword.")
    p_search.add_argument("--mode", choices=("fulltext", "path"), default="fulltext", help="Search mode.")
    p_search.add_argument("--path", default="/", help="Subtree path for --mode path.")
    p_search.add_argument("--type", choices=("file", "dir"), default=None, help="Filter by file or dir.")
    p_search.add_argument("--limit", type=int, default=50, help="Max results (default: 50).")
    p_search.add_argument("--json", action="store_true", help="Output as JSON.")
    p_search.set_defaults(func=_cmd_search)

    p_rev = sub.add_parser("revisions", help="List 30-day revision history for a remote file.")
    p_rev.add_argument("path", help="Remote file path.")
    p_rev.add_argument("--limit", type=int, default=50, help="Max revisions.")
    p_rev.add_argument("--json", action="store_true", help="Output as JSON.")
    p_rev.set_defaults(func=_cmd_revisions)

    p_rest = sub.add_parser("restore", help="Restore a remote file to a specific revision.")
    p_rest.add_argument("path", help="Remote file path.")
    p_rest.add_argument("rev", help="Revision ID (from `revisions`).")
    p_rest.set_defaults(func=_cmd_restore)

    p_cat = sub.add_parser("cat", help="Print a remote text file to stdout.")
    p_cat.add_argument("path", help="Remote file path.")
    p_cat.add_argument("--max-bytes", type=int, default=1024 * 1024, help="Max bytes to read (default: 1 MB).")
    p_cat.add_argument("--encoding", default="utf-8", help="Text encoding (default: utf-8).")
    p_cat.set_defaults(func=_cmd_cat)

    p_get = sub.add_parser("get", help="Download a file or folder (-r) from EPAN.")
    p_get.add_argument("remote", help="Remote file or folder path.")
    p_get.add_argument("local", nargs="?", default=None, help="Local destination path.")
    p_get.add_argument("-r", "--recursive", action="store_true", help="Download directory recursively.")
    p_get.add_argument("--skip-existing", action="store_true", help="Skip files with matching local size.")
    p_get.set_defaults(func=_cmd_get)

    p_put = sub.add_parser("put", help="Upload a local file or folder (-r) to EPAN.")
    p_put.add_argument("local", help="Local file or folder path.")
    p_put.add_argument("remote", help="Remote file or folder path.")
    p_put.add_argument("-r", "--recursive", action="store_true", help="Upload directory recursively.")
    p_put.add_argument("--skip-existing", action="store_true", help="Skip files with matching remote size.")
    p_put.set_defaults(func=_cmd_put)

    p_sync = sub.add_parser("sync", help="One-way sync between local folder and `epan:/remote`.")
    p_sync.add_argument("src", help="Source path (local path or `epan:/remote`).")
    p_sync.add_argument("dst", help="Destination path (`epan:/remote` or local path).")
    p_sync.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files.")
    p_sync.add_argument("--delete", action="store_true", help="Delete extra files at destination.")
    p_sync.set_defaults(func=_cmd_sync)

    p_mkdir = sub.add_parser("mkdir", help="Create a folder on EPAN.")
    p_mkdir.add_argument("path", help="Remote folder path.")
    p_mkdir.add_argument("-p", "--parents", action="store_true", help="Create parent directories as needed.")
    p_mkdir.set_defaults(func=_cmd_mkdir)

    p_mv = sub.add_parser("mv", help="Move or rename a file/folder on EPAN.")
    p_mv.add_argument("src", help="Source remote path.")
    p_mv.add_argument("dst", help="Destination remote path.")
    p_mv.set_defaults(func=_cmd_mv)

    p_cp = sub.add_parser("cp", help="Copy a file/folder on EPAN.")
    p_cp.add_argument("src", help="Source remote path.")
    p_cp.add_argument("dst", help="Destination remote path.")
    p_cp.set_defaults(func=_cmd_cp)

    p_rm = sub.add_parser("rm", help="Delete a file or folder (moves to EPAN recycle bin).")
    p_rm.add_argument("path", help="Remote path.")
    p_rm.set_defaults(func=_cmd_rm)

    p_serve = sub.add_parser("serve", help="Run local WebDAV bridge server without mapping a drive letter.")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1).")
    p_serve.add_argument("--port", type=int, default=18765, help="TCP port (default: 18765; 0 for auto).")
    p_serve.add_argument("--read-only", action="store_true", help="Expose mount as read-only.")
    p_serve.add_argument("--allow-ent-write", action="store_true", help="Allow writes to public /ent space.")
    p_serve.add_argument("--cache-ttl", type=float, default=5.0, help="Metadata cache TTL in seconds.")
    p_serve.set_defaults(func=_cmd_serve)

    p_mount = sub.add_parser("mount", help="Start local WebDAV bridge and mount EPAN as a Windows drive.")
    p_mount.add_argument("drive", help="Drive letter to mount (e.g. P: or P).")
    p_mount.add_argument("--host", default="127.0.0.1", help="Local WebDAV bind host (default: 127.0.0.1).")
    p_mount.add_argument("--port", type=int, default=18765, help="Local WebDAV port (default: 18765).")
    p_mount.add_argument(
        "--backend",
        choices=("auto", "webclient", "rclone"),
        default="auto",
        help="Mount backend: 'auto' (rclone+WinFsp if installed, else built-in Windows WebClient).",
    )
    p_mount.add_argument("--read-only", action="store_true", help="Mount read-only.")
    p_mount.add_argument("--allow-ent-write", action="store_true", help="Allow writes to public /ent space.")
    p_mount.add_argument("--cache-ttl", type=float, default=5.0, help="Metadata cache TTL in seconds.")
    p_mount.add_argument("--daemon", action="store_true", help="Run WebDAV bridge detached in the background.")
    p_mount.add_argument("--ready-file", default=None, help=argparse.SUPPRESS)
    p_mount.set_defaults(func=_cmd_mount)

    p_unmount = sub.add_parser("unmount", help="Unmount an EPAN drive and stop its background bridge.")
    p_unmount.add_argument("drive", nargs="?", default=None, help="Drive letter to unmount (e.g. P: or P).")
    p_unmount.add_argument("--all", action="store_true", help="Unmount all recorded EPAN drives.")
    p_unmount.set_defaults(func=_cmd_unmount)

    p_status = sub.add_parser("status", help="Show active EPAN mounts.")
    p_status.set_defaults(func=_cmd_status)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        return int(args.func(args))
    except (EpanError, FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
