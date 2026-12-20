"""Local WebDAV server, Windows CLI drive mounting, and doctor diagnostics."""

from __future__ import annotations

import json
import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from cheroot import wsgi
from wsgidav.wsgidav_app import WsgiDAVApp

from .client import EpanClient, resolve_default_credential_path
from .dav_provider import EpanDAVProvider

log = logging.getLogger(__name__)

MOUNTS_STATE_PATH = Path.home() / ".skd-epan" / "mounts.json"


def normalize_drive_letter(drive: str) -> str:
    cleaned = drive.strip().rstrip("\\/").rstrip(":").upper()
    if len(cleaned) != 1 or not ("A" <= cleaned <= "Z"):
        raise ValueError(f"Invalid Windows drive letter: {drive!r} (expected e.g. 'P:' or 'P')")
    return f"{cleaned}:"


def is_winfsp_installed() -> bool:
    if sys.platform != "win32":
        return False
    for path in (
        Path(r"C:\Program Files (x86)\WinFsp"),
        Path(r"C:\Program Files\WinFsp"),
    ):
        if path.exists():
            return True
    try:
        import winreg

        for subkey in (r"SOFTWARE\WinFsp", r"SOFTWARE\WOW6432Node\WinFsp"):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey):
                    return True
            except OSError:
                pass
    except ImportError:
        pass
    return False


def get_webclient_info() -> dict[str, Any]:
    """Return Windows WebClient status and registry FileSizeLimitInBytes."""
    info: dict[str, Any] = {"available": False, "file_size_limit_bytes": None, "status": "unknown"}
    if sys.platform != "win32":
        return info
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Services\WebClient\Parameters",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "FileSizeLimitInBytes")
            info["file_size_limit_bytes"] = int(val)
            info["available"] = True
    except OSError:
        pass
    try:
        res = subprocess.run(
            ["sc", "query", "WebClient"],
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="replace",
            timeout=5,
        )
        if "RUNNING" in res.stdout:
            info["status"] = "RUNNING"
        elif "STOPPED" in res.stdout:
            info["status"] = "STOPPED (trigger-starts on demand)"
    except Exception:
        pass
    return info


def detect_mount_backend(preferred: str = "auto") -> str:
    if preferred in ("webclient", "rclone"):
        return preferred
    if preferred != "auto":
        raise ValueError(f"Unsupported mount backend: {preferred!r}")
    if shutil.which("rclone") and is_winfsp_installed():
        return "rclone"
    return "webclient"


def is_port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def pick_port(host: str, preferred_port: int = 18765) -> int:
    if preferred_port > 0 and is_port_free(host, preferred_port):
        return preferred_port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def create_webdav_app(
    client: EpanClient,
    *,
    space: str = "self",
    read_only: bool = False,
    allow_ent_write: bool = False,
    cache_ttl: float = 5.0,
    verbose: int = 1,
) -> WsgiDAVApp:
    provider = EpanDAVProvider(
        client,
        space=space,
        read_only=read_only,
        allow_ent_write=allow_ent_write,
        cache_ttl=cache_ttl,
    )
    config: dict[str, Any] = {
        "provider_mapping": {"/": provider},
        "simple_dc": {"user_mapping": {"*": True}},
        "lock_storage": True,
        "http_authenticator": {
            "accept_basic": True,
            "accept_digest": False,
            "default_to_digest": False,
        },
        "dir_browser": {"enable": True},
        "suppress_version_info": True,
        "verbose": verbose,
        "logging": {"enable": False},
    }
    return WsgiDAVApp(config)


def start_webdav_server_thread(
    client: EpanClient,
    *,
    host: str = "127.0.0.1",
    port: int = 18765,
    space: str = "self",
    read_only: bool = False,
    allow_ent_write: bool = False,
    cache_ttl: float = 5.0,
    verbose: int = 1,
) -> tuple[wsgi.Server, threading.Thread, int]:
    actual_port = pick_port(host, port)
    app = create_webdav_app(
        client,
        space=space,
        read_only=read_only,
        allow_ent_write=allow_ent_write,
        cache_ttl=cache_ttl,
        verbose=verbose,
    )
    server = wsgi.Server(bind_addr=(host, actual_port), wsgi_app=app, numthreads=16)

    def _serve() -> None:
        try:
            server.start()
        except Exception:
            log.exception("WebDAV server stopped unexpectedly")

    thread = threading.Thread(target=_serve, name="skd-epan-webdav", daemon=True)
    thread.start()

    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            req = urllib.request.Request(f"http://{host}:{actual_port}/", method="OPTIONS")
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=2.0) as resp:
                if resp.status < 500:
                    return server, thread, actual_port
        except Exception:
            time.sleep(0.1)

    server.stop()
    raise RuntimeError(f"Local WebDAV server failed to start on http://{host}:{actual_port}/")


# ----------------------------------------------------------------------
# Mount state registry (~/.skd-epan/mounts.json)
# ----------------------------------------------------------------------

def load_mounts() -> dict[str, dict[str, Any]]:
    if not MOUNTS_STATE_PATH.exists():
        return {}
    try:
        data = json.loads(MOUNTS_STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_mounts(mounts: dict[str, dict[str, Any]]) -> None:
    MOUNTS_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    MOUNTS_STATE_PATH.write_text(json.dumps(mounts, indent=2, ensure_ascii=False), encoding="utf-8")


def record_mount(drive: str, info: dict[str, Any]) -> None:
    mounts = load_mounts()
    mounts[drive] = info
    save_mounts(mounts)


def remove_mount_record(drive: str) -> dict[str, Any] | None:
    mounts = load_mounts()
    removed = mounts.pop(drive, None)
    save_mounts(mounts)
    return removed


def is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            res = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return str(pid) in res.stdout
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def terminate_pid(pid: int) -> None:
    if not is_pid_running(pid):
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=10)
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


# ----------------------------------------------------------------------
# Windows WebClient & rclone mount helpers
# ----------------------------------------------------------------------

def _run_net_use(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["net", "use", *args],
        capture_output=True,
        text=True,
        encoding="gbk",
        errors="replace",
        timeout=30,
    )


def attach_webclient_drive(drive: str, host: str, port: int) -> str:
    """Mount http://host:port/ to Windows drive letter via built-in WebClient."""
    candidates = [
        f"\\\\{host}@{port}\\DavWWWRoot",
        f"http://{host}:{port}/",
    ]
    errors: list[str] = []
    for target in candidates:
        res = _run_net_use([drive, target, "/persistent:no"])
        if res.returncode == 0:
            return target
        err = (res.stderr or res.stdout or "").strip()
        errors.append(f"{target}: {err}")

    joined = "\n  ".join(errors)
    raise RuntimeError(
        f"Failed to mount {drive} via Windows WebClient.\n"
        f"Attempts:\n  {joined}\n"
        f"Tips:\n"
        f"  1) Ensure Windows 'WebClient' service is not Disabled.\n"
        f"  2) Or install WinFsp + rclone (`winget install WinFsp.WinFsp Rclone.Rclone`) and run `skd-epan mount {drive} --backend rclone`."
    )


def detach_webclient_drive(drive: str) -> bool:
    res = _run_net_use([drive, "/delete", "/y"])
    return res.returncode == 0


def run_mount_session(
    client: EpanClient,
    drive: str,
    *,
    host: str = "127.0.0.1",
    port: int = 18765,
    space: str = "self",
    backend: str = "auto",
    read_only: bool = False,
    allow_ent_write: bool = False,
    cache_ttl: float = 5.0,
    verbose: int = 1,
    ready_file: Path | None = None,
) -> None:
    """Authenticate, start local WebDAV server, mount drive, and block until interrupted."""
    drive = normalize_drive_letter(drive)
    resolved_backend = detect_mount_backend(backend)

    user = client.login()
    log.info("Authenticated EPAN as %s (%s)", user.user_name, user.user_slug)

    server, _thread, actual_port = start_webdav_server_thread(
        client,
        host=host,
        port=port,
        space=space,
        read_only=read_only,
        allow_ent_write=allow_ent_write,
        cache_ttl=cache_ttl,
        verbose=verbose,
    )
    url = f"http://{host}:{actual_port}/"
    rclone_proc: subprocess.Popen[str] | None = None

    try:
        if resolved_backend == "webclient":
            mounted_target = attach_webclient_drive(drive, host, actual_port)
            record_mount(
                drive,
                {
                    "drive": drive,
                    "backend": "webclient",
                    "host": host,
                    "port": actual_port,
                    "url": url,
                    "target": mounted_target,
                    "space": space,
                    "read_only": read_only,
                    "pid": os.getpid(),
                    "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                },
            )
            if ready_file:
                ready_file.write_text(
                    json.dumps(
                        {
                            "ok": True,
                            "drive": drive,
                            "port": actual_port,
                            "backend": "webclient",
                            "target": mounted_target,
                        }
                    ),
                    encoding="utf-8",
                )
            print(f"Mounted EPAN ({space}) on {drive}\\ via Windows WebClient ({mounted_target})")
            print("Press Ctrl+C to unmount and stop the local bridge.")
            while True:
                time.sleep(1.0)

        elif resolved_backend == "rclone":
            rclone_bin = shutil.which("rclone")
            if not rclone_bin:
                raise RuntimeError("rclone not found in PATH. Install via: winget install Rclone.Rclone WinFsp.WinFsp")
            cmd = [
                rclone_bin,
                "mount",
                ":webdav:",
                drive,
                "--webdav-url",
                url,
                "--vfs-cache-mode",
                "writes",
                "--dir-cache-time",
                f"{max(1, int(cache_ttl))}s",
                "--volname",
                f"SKD EPAN ({space})",
            ]
            if read_only:
                cmd.append("--read-only")
            rclone_proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                if rclone_proc.poll() is not None:
                    err = (rclone_proc.stderr.read() if rclone_proc.stderr else "").strip()
                    raise RuntimeError(f"rclone mount exited early ({rclone_proc.returncode}): {err}")
                if Path(f"{drive}\\").exists():
                    break
                time.sleep(0.25)

            record_mount(
                drive,
                {
                    "drive": drive,
                    "backend": "rclone",
                    "host": host,
                    "port": actual_port,
                    "url": url,
                    "target": url,
                    "space": space,
                    "read_only": read_only,
                    "pid": os.getpid(),
                    "rclone_pid": rclone_proc.pid,
                    "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                },
            )
            if ready_file:
                ready_file.write_text(
                    json.dumps({"ok": True, "drive": drive, "port": actual_port, "backend": "rclone", "target": url}),
                    encoding="utf-8",
                )
            print(f"Mounted EPAN ({space}) on {drive}\\ via rclone ({url})")
            print("Press Ctrl+C to unmount and stop the local bridge.")
            rclone_proc.wait()

    except KeyboardInterrupt:
        print(f"\nUnmounting {drive} ...")
    except Exception as exc:
        if ready_file and not ready_file.exists():
            ready_file.write_text(json.dumps({"ok": False, "error": str(exc)}), encoding="utf-8")
        raise
    finally:
        if rclone_proc is not None and rclone_proc.poll() is None:
            rclone_proc.terminate()
            try:
                rclone_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                rclone_proc.kill()
        if resolved_backend == "webclient":
            detach_webclient_drive(drive)
        remove_mount_record(drive)
        server.stop()


def unmount_drive(drive: str) -> str:
    """Unmount a mounted EPAN drive and terminate its background bridge if any."""
    drive = normalize_drive_letter(drive)
    rec = remove_mount_record(drive)
    messages: list[str] = []

    if rec:
        if rec.get("backend") == "webclient":
            if detach_webclient_drive(drive):
                messages.append(f"Disconnected WebClient drive {drive}")
        rclone_pid = rec.get("rclone_pid")
        if isinstance(rclone_pid, int) and rclone_pid != os.getpid():
            terminate_pid(rclone_pid)
            messages.append(f"Stopped rclone process (PID {rclone_pid})")
        pid = rec.get("pid")
        if isinstance(pid, int) and pid != os.getpid():
            terminate_pid(pid)
            messages.append(f"Stopped EPAN bridge process (PID {pid})")
    else:
        if detach_webclient_drive(drive):
            messages.append(f"Disconnected drive {drive} via net use")
        else:
            messages.append(f"No recorded EPAN mount found for {drive}")

    return "; ".join(messages)


def unmount_all_drives() -> list[str]:
    mounts = load_mounts()
    if not mounts:
        return ["No recorded EPAN mounts to unmount."]
    return [f"{d}: {unmount_drive(d)}" for d in sorted(mounts.keys())]


def collect_doctor_report(client: EpanClient) -> dict[str, Any]:
    """Run local environment & connectivity checks for `skd-epan doctor`."""
    from skd_login.accounts import is_configured

    proxies = urllib.request.getproxies()
    ids_profile = os.environ.get("SKD_IDS_PROFILE") or "default"
    ids_profile_ok = is_configured("ids", ids_profile)
    cred_path = client.credential_path or resolve_default_credential_path()
    has_env_cred = bool(os.environ.get("SKD_USERNAME") and os.environ.get("SKD_PASSWORD"))
    webclient = get_webclient_info()
    rclone_bin = shutil.which("rclone")
    winfsp_ok = is_winfsp_installed()

    auth_ok = False
    auth_detail = ""
    try:
        info = client.login()
        auth_ok = True
        auth_detail = f"{info.user_name} ({info.user_slug}), {info.used}/{info.quota} bytes"
    except Exception as exc:
        auth_detail = str(exc)

    return {
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "ids_profile": ids_profile,
        "ids_profile_configured": ids_profile_ok,
        "credential_path": str(cred_path) if cred_path else None,
        "credential_env": has_env_cred,
        "session_state_path": str(client.session_state_path),
        "session_exists": client.session_state_path.exists(),
        "system_proxies": proxies,
        "no_proxy_enabled": client.no_proxy,
        "auth_ok": auth_ok,
        "auth_detail": auth_detail,
        "webclient": webclient,
        "rclone_path": rclone_bin,
        "winfsp_installed": winfsp_ok,
        "recommended_backend": detect_mount_backend("auto"),
    }
