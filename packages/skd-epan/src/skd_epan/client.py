"""ShanghaiTech EPAN (Lenovo Filez) client backed by skd-login CAS SSO."""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO, Callable
from urllib.parse import parse_qs, quote, urlparse

import requests
from skd_login.core import SKDLoginClient

log = logging.getLogger(__name__)

EPAN_BASE_URL = "https://epan.shanghaitech.edu.cn"
DEFAULT_CAS_SSO_URL = "https://epanapi.shanghaitech.edu.cn:5555/v2/agent/sso_callback/cas/1"
DEFAULT_SESSION_PATH = Path.home() / ".skd-epan" / "session.json"
LEGACY_SESSION_PATHS = (
    Path.home() / ".epan-cli" / "session.json",
)
DEFAULT_CREDENTIAL_CANDIDATES: tuple[Path, ...] = ()
VALID_SPACES = ("self", "ent", "share_in", "share_out")


class EpanError(RuntimeError):
    """Raised when an EPAN API request fails."""

    def __init__(self, message: str, status_code: int | None = None, payload: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


@dataclass(frozen=True)
class EpanUserInfo:
    uid: int
    account_id: int
    user_name: str
    user_slug: str
    email: str
    quota: int
    used: int
    region: str
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def available(self) -> int:
        return max(0, self.quota - self.used)

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> "EpanUserInfo":
        return cls(
            uid=int(data.get("uid") or data.get("user_id") or 0),
            account_id=int(data.get("account_id") or 1),
            user_name=str(data.get("user_name") or ""),
            user_slug=str(data.get("user_slug") or ""),
            email=str(data.get("email") or ""),
            quota=int(data.get("quota") or 0),
            used=int(data.get("used") or 0),
            region=str(data.get("region") or f"{EPAN_BASE_URL}:10081").rstrip("/"),
            raw=data,
        )


@dataclass(frozen=True)
class EpanEntry:
    path: str
    name: str
    is_dir: bool
    size: int
    modified_ts: float
    modified_str: str
    neid: str
    nsid: int
    rev: str
    hash: str
    path_type: str
    mime_type: str
    access_mode: int
    prefix_neid: str = ""
    from_uid: str = ""
    from_name: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(
        cls,
        data: dict[str, Any],
        *,
        default_space: str = "self",
        default_nsid: int = 0,
    ) -> "EpanEntry":
        raw_path = str(data.get("path") or "/")
        norm_path = normalize_remote_path(raw_path)
        name = norm_path.rsplit("/", 1)[-1] if norm_path != "/" else ""
        modified_str = str(data.get("modified") or data.get("localModifyTime") or "")
        modified_ts = _parse_timestamp(modified_str, data.get("utime"))
        return cls(
            path=norm_path,
            name=name,
            is_dir=bool(data.get("is_dir", False)),
            size=int(data.get("bytes") or 0),
            modified_ts=modified_ts,
            modified_str=modified_str,
            neid=str(data.get("neid") or ""),
            nsid=int(data.get("nsid") or default_nsid or 0),
            rev=str(data.get("rev") or ""),
            hash=str(data.get("hash") or ""),
            path_type=str(data.get("path_type") or default_space),
            mime_type=str(data.get("mime_type") or ""),
            access_mode=int(data.get("access_mode") or 0),
            prefix_neid=str(data.get("prefix_neid") or ""),
            from_uid=str(data.get("from") or ""),
            from_name=str(data.get("from_name") or ""),
            raw=data,
        )


@dataclass(frozen=True)
class EpanSearchHit:
    path: str
    name: str
    is_dir: bool
    size: int
    modified_str: str
    path_type: str
    neid: str
    nsid: int
    creator: str
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_fulltext(cls, data: dict[str, Any]) -> "EpanSearchHit":
        raw_path = str(data.get("path") or "/")
        norm = normalize_remote_path(raw_path)
        title = re.sub(r"</?em>", "", str(data.get("title") or ""))
        name = title or (norm.rsplit("/", 1)[-1] if norm != "/" else "")
        return cls(
            path=norm,
            name=name,
            is_dir=bool(data.get("is_dir", False)),
            size=int(data.get("bytes") or 0),
            modified_str=str(data.get("modified") or data.get("localModifyTime") or ""),
            path_type=str(data.get("path_type") or "self"),
            neid=str(data.get("neid") or ""),
            nsid=int(data.get("nsid") or 0),
            creator=str(data.get("creator") or data.get("updator") or ""),
            raw=data,
        )

    @classmethod
    def from_entry(cls, entry: EpanEntry) -> "EpanSearchHit":
        return cls(
            path=entry.path,
            name=entry.name,
            is_dir=entry.is_dir,
            size=entry.size,
            modified_str=entry.modified_str,
            path_type=entry.path_type,
            neid=entry.neid,
            nsid=entry.nsid,
            creator=str(entry.raw.get("creator") or ""),
            raw=entry.raw,
        )


@dataclass(frozen=True)
class EpanRevision:
    version: str
    rev: str
    op: str
    size: int
    modified_str: str
    user: str
    hash: str
    is_deleted: bool
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> "EpanRevision":
        return cls(
            version=str(data.get("version") or ""),
            rev=str(data.get("rev") or ""),
            op=str(data.get("op") or ""),
            size=int(data.get("bytes") or 0),
            modified_str=str(data.get("modified") or ""),
            user=str(data.get("user") or data.get("creator") or ""),
            hash=str(data.get("hash") or ""),
            is_deleted=bool(data.get("is_deleted", False)),
            raw=data,
        )


@dataclass(frozen=True)
class SyncAction:
    kind: str  # "upload" | "download" | "mkdir_remote" | "mkdir_local" | "delete_remote" | "delete_local" | "skip"
    rel_path: str
    local_path: Path
    remote_path: str
    size: int = 0
    reason: str = ""


def normalize_remote_path(path: str | None) -> str:
    """Normalize an EPAN path to start with '/' with no trailing '/' (except root)."""
    if not path:
        return "/"
    cleaned = path.replace("\\", "/").strip()
    while "//" in cleaned:
        cleaned = cleaned.replace("//", "/")
    if not cleaned.startswith("/"):
        cleaned = "/" + cleaned
    if len(cleaned) > 1 and cleaned.endswith("/"):
        cleaned = cleaned.rstrip("/")
    return cleaned


def encode_remote_path(path: str) -> str:
    """URL-encode an EPAN path preserving '/' separators."""
    norm = normalize_remote_path(path)
    if norm == "/":
        return "/"
    return quote(norm, safe="/")


def _parse_timestamp(modified_str: str, utime: Any) -> float:
    if modified_str:
        for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(modified_str, fmt).timestamp()
            except ValueError:
                pass
    if utime is not None:
        try:
            val = float(utime)
            return val / 1000.0 if val > 1e11 else val
        except (TypeError, ValueError):
            pass
    return time.time()


def resolve_default_credential_path() -> Path | None:
    env_path = os.environ.get("SKD_CREDENTIAL_PATH")
    if env_path:
        p = Path(env_path)
        if p.exists():
            return p
    for candidate in DEFAULT_CREDENTIAL_CANDIDATES:
        if candidate.exists():
            return candidate
    return None


def resolve_default_session_path() -> Path:
    env_path = os.environ.get("SKD_EPAN_SESSION")
    if env_path:
        return Path(env_path)
    if not DEFAULT_SESSION_PATH.exists():
        for legacy in LEGACY_SESSION_PATHS:
            if legacy.exists():
                DEFAULT_SESSION_PATH.parent.mkdir(parents=True, exist_ok=True)
                try:
                    DEFAULT_SESSION_PATH.write_bytes(legacy.read_bytes())
                except OSError:
                    return legacy
                break
    return DEFAULT_SESSION_PATH


class EpanClient:
    """Thread-safe ShanghaiTech EPAN (Lenovo Filez) client using skd-login CAS SSO."""

    def __init__(
        self,
        *,
        credential_path: str | Path | None = None,
        session_state_path: str | Path | None = None,
        base_url: str = EPAN_BASE_URL,
        timeout: float = 30.0,
        no_proxy: bool = True,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.no_proxy = no_proxy

        if credential_path is not None:
            self.credential_path: Path | None = Path(credential_path)
        else:
            self.credential_path = resolve_default_credential_path()

        self.session_state_path = (
            Path(session_state_path) if session_state_path else resolve_default_session_path()
        )
        self.session_state_path.parent.mkdir(parents=True, exist_ok=True)

        self._auth_lock = threading.RLock()
        self._tls = threading.local()
        self._sess_id: str | None = None
        self._s_token: str | None = None
        self._auth_generation: int = 0
        self._user_info: EpanUserInfo | None = None
        self._nsid_cache: dict[str, int] = {"ent": 1}

    # ------------------------------------------------------------------
    # Thread-local HTTP session management
    # ------------------------------------------------------------------

    def _get_http_session(self) -> requests.Session:
        sess: requests.Session | None = getattr(self._tls, "session", None)
        gen: int = getattr(self._tls, "generation", -1)
        if sess is None:
            sess = requests.Session()
            sess.trust_env = not self.no_proxy
            sess.headers.update(
                {
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/131.0.0.0 Safari/537.36"
                    ),
                    "Accept": "application/json, text/plain, */*",
                }
            )
            self._tls.session = sess
        if gen != self._auth_generation:
            self._sync_session_auth(sess)
            self._tls.generation = self._auth_generation
        return sess

    def _sync_session_auth(self, sess: requests.Session) -> None:
        host = urlparse(self.base_url).hostname or "epan.shanghaitech.edu.cn"
        if self._sess_id:
            sess.cookies.set("X-LENOVO-SESS-ID", self._sess_id, domain=host, path="/")
            sess.headers["X-LENOVO-SESS-ID"] = self._sess_id
        if self._s_token:
            sess.cookies.set("S", self._s_token, domain=host, path="/")
            sess.cookies.set("LOGIN-USER-SOURCE", "cas", domain=host, path="/")

    def _auth_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self._sess_id:
            headers["X-LENOVO-SESS-ID"] = self._sess_id
        return headers

    def _base_params(
        self,
        extra: dict[str, Any] | None = None,
        *,
        include_sess_param: bool = False,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if self._s_token:
            params["S"] = self._s_token
        if include_sess_param and self._sess_id:
            params["X-LENOVO-SESS-ID"] = self._sess_id
        if extra:
            for k, v in extra.items():
                if v is not None and v != "":
                    params[k] = v
        return params

    # ------------------------------------------------------------------
    # Authentication (skd-login CAS -> EPAN SSO)
    # ------------------------------------------------------------------

    def login(self, *, force_sso: bool = False) -> EpanUserInfo:
        """Ensure authenticated EPAN session; reuses persisted cookies when still valid."""
        with self._auth_lock:
            if not force_sso:
                if self._try_restore_epan_tokens():
                    try:
                        info = self._fetch_user_info_unlocked()
                        self._user_info = info
                        return info
                    except EpanError as exc:
                        log.info("Persisted EPAN token invalid (%s), refreshing via CAS SSO.", exc)

            return self._sso_login_unlocked()

    def _try_restore_epan_tokens(self) -> bool:
        if self._sess_id and self._s_token:
            return True
        if not self.session_state_path.exists():
            return False
        try:
            payload = json.loads(self.session_state_path.read_text(encoding="utf-8"))
        except Exception:
            return False
        sess_id = None
        s_tok = None
        for c in payload.get("cookies") or []:
            domain = (c.get("domain") or "").lower()
            if "epan" in domain:
                if c.get("name") == "X-LENOVO-SESS-ID" and c.get("value"):
                    sess_id = c["value"]
                elif c.get("name") == "S" and c.get("value"):
                    s_tok = c["value"]
        if sess_id and s_tok:
            self._sess_id = sess_id
            self._s_token = s_tok
            self._auth_generation += 1
            return True
        return False

    def _discover_cas_sso_url(self, sess: requests.Session) -> str:
        try:
            resp = sess.get(
                f"{self.base_url}/v2/config/get",
                params={
                    "name": "marne_sso_configs",
                    "terminal": "web",
                    "config_type": 0,
                    "config_id": 0,
                },
                timeout=self.timeout,
            )
            if resp.status_code == 200:
                for item in resp.json():
                    raw_b64 = item.get("binaryValue")
                    if not raw_b64:
                        continue
                    configs = json.loads(base64.b64decode(raw_b64).decode("utf-8"))
                    for cfg in configs:
                        if cfg.get("serviceType") == "cas" and cfg.get("url"):
                            url = str(cfg["url"])
                            if url.startswith("/"):
                                url = f"{self.base_url}{url}"
                            return url
        except Exception as exc:
            log.debug("Failed to discover CAS SSO URL dynamically: %s", exc)
        return DEFAULT_CAS_SSO_URL

    def _sso_login_unlocked(self) -> EpanUserInfo:
        cas_client = SKDLoginClient(
            credential_path=self.credential_path,
            session_state_path=self.session_state_path,
            timeout=self.timeout,
        )
        cas_client.session.trust_env = not self.no_proxy
        try:
            if not cas_client.restore_or_login():
                raise EpanError(
                    "ShanghaiTech CAS login failed. Run 'python -m skd_login.accounts setup' "
                    "(or check SKD_USERNAME/SKD_PASSWORD / --credential-path)."
                )

            sso_url = self._discover_cas_sso_url(cas_client.session)
            resp = cas_client.session.get(sso_url, allow_redirects=True, timeout=self.timeout)
            sess_id, s_tok = self._extract_tokens_from_sso_response(resp)

            if not (sess_id and s_tok):
                log.info("CAS SSO did not return EPAN tokens; performing fresh CAS login.")
                if not cas_client.login():
                    raise EpanError("Fresh ShanghaiTech CAS login failed.")
                resp = cas_client.session.get(sso_url, allow_redirects=True, timeout=self.timeout)
                sess_id, s_tok = self._extract_tokens_from_sso_response(resp)

            if not (sess_id and s_tok):
                raise EpanError(
                    f"EPAN CAS SSO failed to yield X-LENOVO-SESS-ID/S (final_url={resp.url}, status={resp.status_code})."
                )

            host = urlparse(self.base_url).hostname or "epan.shanghaitech.edu.cn"
            cas_client.session.cookies.set("X-LENOVO-SESS-ID", sess_id, domain=host, path="/")
            cas_client.session.cookies.set("S", s_tok, domain=host, path="/")
            cas_client.session.cookies.set("LOGIN-USER-SOURCE", "cas", domain=host, path="/")
            cas_client.save_session_state()

            self._sess_id = sess_id
            self._s_token = s_tok
            self._auth_generation += 1
            self._user_info = self._fetch_user_info_unlocked()
            return self._user_info
        finally:
            cas_client.close()

    @staticmethod
    def _extract_tokens_from_sso_response(resp: requests.Response) -> tuple[str | None, str | None]:
        qs = parse_qs(urlparse(resp.url).query)
        sess_id = (qs.get("X-LENOVO-SESS-ID") or qs.get("x-lenovo-sess-id") or [None])[0]
        s_tok = (qs.get("S") or qs.get("s") or [None])[0]
        return sess_id, s_tok

    def _fetch_user_info_unlocked(self) -> EpanUserInfo:
        sess = self._get_http_session()
        resp = sess.get(
            f"{self.base_url}/v2/user/info/get",
            params=self._base_params(),
            headers=self._auth_headers(),
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            raise EpanError(
                f"Failed to fetch EPAN user info (HTTP {resp.status_code}): {resp.text[:300]}",
                status_code=resp.status_code,
            )
        return EpanUserInfo.from_payload(resp.json())

    # ------------------------------------------------------------------
    # Low-level authenticated request with automatic 401 refresh
    # ------------------------------------------------------------------

    def _ensure_authed(self) -> None:
        if not (self._sess_id and self._s_token and self._user_info):
            self.login()

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        data: Any = None,
        files: Any = None,
        headers: dict[str, str] | None = None,
        stream: bool = False,
        include_sess_param: bool = False,
        timeout: float | None = None,
    ) -> requests.Response:
        self._ensure_authed()
        req_timeout = timeout or self.timeout

        for attempt in range(2):
            gen_before = self._auth_generation
            sess = self._get_http_session()
            merged_headers = self._auth_headers()
            if headers:
                merged_headers.update(headers)
            merged_params = self._base_params(params, include_sess_param=include_sess_param)

            resp = sess.request(
                method.upper(),
                url,
                params=merged_params,
                data=data,
                files=files,
                headers=merged_headers,
                stream=stream,
                timeout=req_timeout,
            )

            if resp.status_code == 401 and attempt == 0 and files is None:
                resp.close()
                with self._auth_lock:
                    if self._auth_generation == gen_before:
                        log.info("EPAN returned 401; refreshing SSO token.")
                        self._sso_login_unlocked()
                continue
            return resp

        return resp  # pragma: no cover

    # ------------------------------------------------------------------
    # Account & Space helpers
    # ------------------------------------------------------------------

    def get_user_info(self, *, refresh: bool = False) -> EpanUserInfo:
        if refresh or self._user_info is None:
            self._ensure_authed()
            resp = self._request("GET", f"{self.base_url}/v2/user/info/get")
            self._raise_for_api_error(resp, "get_user_info")
            self._user_info = EpanUserInfo.from_payload(resp.json())
        return self._user_info

    def get_nsid(self, space: str = "self") -> int:
        if space in self._nsid_cache:
            return self._nsid_cache[space]
        if space == "ent":
            self._nsid_cache["ent"] = 1
            return 1
        if space == "share_in":
            # share_in items carry per-share nsid
            return 0
        resp = self._request(
            "GET",
            f"{self.base_url}/v2/metadata_page/databox/",
            params={"path_type": space, "offset": 0, "page_size": 1, "page_num": 0},
        )
        if resp.status_code == 200:
            payload = resp.json()
            nsid = payload.get("nsid")
            if not nsid:
                for item in payload.get("content") or []:
                    if item.get("nsid"):
                        nsid = item["nsid"]
                        break
            if nsid:
                self._nsid_cache[space] = int(nsid)
                return self._nsid_cache[space]
        return 0

    # ------------------------------------------------------------------
    # Listing, Stat, Walk, Search, Revisions
    # ------------------------------------------------------------------

    def list_dir(
        self,
        path: str = "/",
        *,
        space: str = "self",
        page_size: int = 200,
        nsid: int | None = None,
        prefix_neid: str | None = None,
        from_uid: str | None = None,
    ) -> list[EpanEntry]:
        """List all entries inside a remote directory (with full pagination)."""
        norm = normalize_remote_path(path)
        enc = encode_remote_path(norm)
        resolved_nsid = nsid
        if resolved_nsid is None and norm != "/":
            resolved_nsid = self.get_nsid(space)
        elif resolved_nsid is None and space == "ent":
            resolved_nsid = 1

        entries: list[EpanEntry] = []
        seen: set[tuple[str, str]] = set()
        offset = 0
        page_num = 0
        max_pages = 500

        while page_num < max_pages:
            params: dict[str, Any] = {
                "path_type": space,
                "include_deleted": "false",
                "offset": offset,
                "page_size": page_size,
                "page_num": page_num,
                "limit": page_size,
            }
            if resolved_nsid:
                params["nsid"] = resolved_nsid
            if prefix_neid:
                params["prefix_neid"] = prefix_neid
            if from_uid:
                params["from"] = from_uid

            resp = self._request("GET", f"{self.base_url}/v2/metadata_page/databox{enc}", params=params)
            if resp.status_code == 404:
                raise FileNotFoundError(f"EPAN directory not found: {norm}")
            self._raise_for_api_error(resp, f"list_dir({norm})")
            payload = resp.json()
            items = payload.get("content") or []

            if not items:
                break

            added = 0
            for raw_item in items:
                if raw_item.get("is_deleted"):
                    continue
                if space in ("self", "share_out") and raw_item.get("nsid") and space not in self._nsid_cache:
                    self._nsid_cache[space] = int(raw_item["nsid"])
                entry = EpanEntry.from_payload(
                    raw_item,
                    default_space=space,
                    default_nsid=resolved_nsid or 0,
                )
                key = (entry.path, entry.neid)
                if key not in seen:
                    seen.add(key)
                    entries.append(entry)
                    added += 1

            total_size = payload.get("total_size")
            if total_size is not None and len(entries) >= int(total_size):
                break
            if len(items) < page_size or added == 0:
                break

            offset += len(items)
            page_num += 1

        return entries

    def stat(
        self,
        path: str,
        *,
        space: str = "self",
        nsid: int | None = None,
        prefix_neid: str | None = None,
        from_uid: str | None = None,
    ) -> EpanEntry | None:
        """Return metadata for a single file or directory, or None if not found."""
        norm = normalize_remote_path(path)
        if norm == "/":
            resolved = nsid if nsid is not None else self.get_nsid(space)
            return EpanEntry(
                path="/",
                name="",
                is_dir=True,
                size=0,
                modified_ts=time.time(),
                modified_str="",
                neid="",
                nsid=resolved,
                rev="",
                hash="",
                path_type=space,
                mime_type="directory",
                access_mode=4095,
            )

        enc = encode_remote_path(norm)
        resolved = nsid if nsid is not None else self.get_nsid(space)
        params: dict[str, Any] = {
            "path_type": space,
            "include_deleted": "false",
            "list": "false",
        }
        if resolved:
            params["nsid"] = resolved
        if prefix_neid:
            params["prefix_neid"] = prefix_neid
        if from_uid:
            params["from"] = from_uid

        resp = self._request("GET", f"{self.base_url}/v2/metadata/databox{enc}", params=params)
        if resp.status_code == 404:
            return None
        if resp.status_code == 400:
            text = resp.text.lower()
            if "not exist" in text or "not found" in text or "不存在" in resp.text:
                return None
        self._raise_for_api_error(resp, f"stat({norm})")
        data = resp.json()
        if data.get("is_deleted"):
            return None
        return EpanEntry.from_payload(data, default_space=space, default_nsid=resolved)

    def walk(
        self,
        path: str = "/",
        *,
        space: str = "self",
        max_depth: int | None = None,
        nsid: int | None = None,
        prefix_neid: str | None = None,
        from_uid: str | None = None,
    ) -> list[tuple[str, list[EpanEntry]]]:
        """Recursively walk remote directories, returning [(dir_path, entries), ...]."""
        results: list[tuple[str, list[EpanEntry]]] = []

        def _visit(
            cur_path: str,
            depth: int,
            cur_nsid: int | None,
            cur_prefix: str | None,
            cur_from: str | None,
        ) -> None:
            entries = self.list_dir(
                cur_path,
                space=space,
                nsid=cur_nsid,
                prefix_neid=cur_prefix,
                from_uid=cur_from,
            )
            results.append((cur_path, entries))
            if max_depth is not None and depth >= max_depth:
                return
            for e in sorted(entries, key=lambda x: x.name.lower()):
                if e.is_dir:
                    _visit(
                        e.path,
                        depth + 1,
                        e.nsid or cur_nsid,
                        e.prefix_neid or cur_prefix,
                        e.from_uid or cur_from,
                    )

        _visit(normalize_remote_path(path), 0, nsid, prefix_neid, from_uid)
        return results

    def search(
        self,
        query: str,
        *,
        mode: str = "fulltext",
        space: str = "self",
        path: str = "/",
        limit: int = 50,
        content_type: str | None = None,
    ) -> list[EpanSearchHit]:
        """Search files/folders on EPAN.

        ``mode="fulltext"`` searches across all accessible spaces (including shared courses).
        ``mode="path"`` searches filenames under ``path`` within ``space``.
        """
        q = query.strip()
        if not q:
            raise ValueError("Search query cannot be empty.")

        if mode == "fulltext":
            hits: list[EpanSearchHit] = []
            next_index = 0
            while len(hits) < limit:
                params: dict[str, Any] = {
                    "query": q,
                    "path_type": space,
                    "include_deleted": "false",
                    "is_full_box": "true",
                    "next_index": next_index,
                    "limit": min(50, limit - len(hits)),
                }
                if content_type in ("file", "dir"):
                    params["content_type"] = content_type
                resp = self._request("GET", f"{self.base_url}/v2/search_fulltext/databox", params=params)
                self._raise_for_api_error(resp, f"search_fulltext({q})")
                payload = resp.json()
                batch = payload.get("entrys") or payload.get("content") or []
                if not batch:
                    break
                for item in batch:
                    hit = EpanSearchHit.from_fulltext(item)
                    if content_type == "file" and hit.is_dir:
                        continue
                    if content_type == "dir" and not hit.is_dir:
                        continue
                    hits.append(hit)
                has_more = str(payload.get("has_more", "false")).lower() == "true"
                next_val = payload.get("next_index")
                if not has_more or next_val is None or int(next_val) == next_index:
                    break
                next_index = int(next_val)
            return hits[:limit]

        if mode == "path":
            enc = encode_remote_path(path)
            params = {
                "query": q,
                "path_type": space,
                "include_deleted": "false",
                "display_group": "false",
                "limit": limit,
            }
            if content_type in ("file", "dir"):
                params["content_type"] = content_type
            nsid = self.get_nsid(space)
            if nsid:
                params["nsid"] = nsid
            resp = self._request("GET", f"{self.base_url}/v2/search_hide_group/databox{enc}", params=params)
            self._raise_for_api_error(resp, f"search({q})")
            payload = resp.json()
            return [
                EpanSearchHit.from_entry(EpanEntry.from_payload(item, default_space=space, default_nsid=nsid))
                for item in (payload.get("content") or [])
            ][:limit]

        raise ValueError(f"Unsupported search mode: {mode!r} (expected 'fulltext' or 'path')")

    def revisions(self, remote_path: str, *, space: str = "self", limit: int = 50) -> list[EpanRevision]:
        """List 30-day revision history of a remote file."""
        norm = normalize_remote_path(remote_path)
        enc = encode_remote_path(norm)
        nsid = self.get_nsid(space)
        params: dict[str, Any] = {
            "path_type": space,
            "rev_limit": limit,
        }
        if nsid:
            params["nsid"] = nsid
        resp = self._request("GET", f"{self.base_url}/v2/revisions/databox{enc}", params=params)
        if resp.status_code == 404:
            raise FileNotFoundError(f"EPAN file not found: {norm}")
        self._raise_for_api_error(resp, f"revisions({norm})")
        payload = resp.json()
        items = payload if isinstance(payload, list) else (payload.get("content") or [])
        return [EpanRevision.from_payload(row) for row in items]

    def restore_revision(self, remote_path: str, rev: str, *, space: str = "self") -> dict[str, Any]:
        """Restore a remote file to a specific revision ID."""
        norm = normalize_remote_path(remote_path)
        enc = encode_remote_path(norm)
        entry = self.stat(norm, space=space)
        nsid = (entry.nsid if entry else 0) or self.get_nsid(space)
        data: dict[str, Any] = {
            "path_type": space,
            "rev": rev,
            "target_path": norm,
        }
        if entry and entry.neid:
            data["neid"] = entry.neid
        if nsid:
            data["nsid"] = str(nsid)
        resp = self._request("POST", f"{self.base_url}/v2/restore/databox{enc}", data=data)
        self._raise_for_api_error(resp, f"restore({norm}, {rev})")
        return resp.json()

    # ------------------------------------------------------------------
    # Download & Read
    # ------------------------------------------------------------------

    def open_download(
        self,
        path: str,
        *,
        space: str = "self",
        start_byte: int = 0,
        end_byte: int | None = None,
        nsid: int | None = None,
        prefix_neid: str | None = None,
        from_uid: str | None = None,
    ) -> requests.Response:
        """Open a streaming download response from EPAN's content region server."""
        info = self.get_user_info()
        norm = normalize_remote_path(path)
        enc = encode_remote_path(norm)
        resolved_nsid = nsid if nsid is not None else self.get_nsid(space)

        headers: dict[str, str] = {}
        if start_byte > 0 or end_byte is not None:
            if end_byte is not None:
                headers["Range"] = f"bytes={start_byte}-{end_byte}"
            else:
                headers["Range"] = f"bytes={start_byte}-"

        params: dict[str, Any] = {"path_type": space}
        if resolved_nsid:
            params["nsid"] = resolved_nsid
        if prefix_neid:
            params["prefix_neid"] = prefix_neid
        if from_uid:
            params["from"] = from_uid

        resp = self._request(
            "GET",
            f"{info.region}/v2/files/databox{enc}",
            params=params,
            headers=headers,
            stream=True,
            include_sess_param=True,
            timeout=120.0,
        )
        if resp.status_code not in (200, 206):
            body = resp.text[:300]
            resp.close()
            if resp.status_code == 404:
                raise FileNotFoundError(f"EPAN file not found: {norm}")
            raise EpanError(f"Download failed for {norm} (HTTP {resp.status_code}): {body}", resp.status_code)
        return resp

    def read_bytes(
        self,
        remote_path: str,
        *,
        space: str = "self",
        max_bytes: int = 2 * 1024 * 1024,
        nsid: int | None = None,
    ) -> bytes:
        """Read up to ``max_bytes`` from a remote file."""
        end_byte = max_bytes - 1 if max_bytes > 0 else None
        with self.open_download(remote_path, space=space, start_byte=0, end_byte=end_byte, nsid=nsid) as resp:
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                if max_bytes > 0 and total + len(chunk) > max_bytes:
                    chunks.append(chunk[: max_bytes - total])
                    break
                chunks.append(chunk)
                total += len(chunk)
            return b"".join(chunks)

    def download_file(
        self,
        remote_path: str,
        local_path: str | Path,
        *,
        space: str = "self",
        nsid: int | None = None,
        prefix_neid: str | None = None,
        from_uid: str | None = None,
        progress_cb: Callable[[int, int | None], None] | None = None,
    ) -> int:
        """Download a single remote file to ``local_path``. Returns bytes written."""
        dest = Path(local_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        with self.open_download(
            remote_path,
            space=space,
            nsid=nsid,
            prefix_neid=prefix_neid,
            from_uid=from_uid,
        ) as resp:
            total_hdr = resp.headers.get("Content-Length")
            total_bytes = int(total_hdr) if total_hdr and total_hdr.isdigit() else None
            with dest.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        fh.write(chunk)
                        written += len(chunk)
                        if progress_cb:
                            progress_cb(written, total_bytes)
        return written

    def download_dir(
        self,
        remote_dir: str,
        local_dir: str | Path,
        *,
        space: str = "self",
        skip_existing: bool = False,
        on_item: Callable[[str, str], None] | None = None,
    ) -> tuple[int, int]:
        """Recursively download a remote folder. Returns (files_downloaded, files_skipped)."""
        root_remote = normalize_remote_path(remote_dir)
        root_local = Path(local_dir)
        root_local.mkdir(parents=True, exist_ok=True)
        downloaded = 0
        skipped = 0

        for cur_dir, entries in self.walk(root_remote, space=space):
            rel_dir = cur_dir[len(root_remote) :].lstrip("/") if root_remote != "/" else cur_dir.lstrip("/")
            local_cur = root_local / rel_dir if rel_dir else root_local
            local_cur.mkdir(parents=True, exist_ok=True)

            for e in entries:
                if e.is_dir:
                    (local_cur / e.name).mkdir(parents=True, exist_ok=True)
                    continue
                target = local_cur / e.name
                if skip_existing and target.exists() and target.stat().st_size == e.size:
                    skipped += 1
                    if on_item:
                        on_item("skip", e.path)
                    continue
                if on_item:
                    on_item("download", e.path)
                self.download_file(
                    e.path,
                    target,
                    space=space,
                    nsid=e.nsid or None,
                    prefix_neid=e.prefix_neid or None,
                    from_uid=e.from_uid or None,
                )
                downloaded += 1

        return downloaded, skipped

    # ------------------------------------------------------------------
    # Upload & Folder / File Mutations
    # ------------------------------------------------------------------

    def upload_stream(
        self,
        remote_path: str,
        file_obj: BinaryIO,
        *,
        size: int,
        space: str = "self",
        mtime_ms: int | None = None,
    ) -> dict[str, Any]:
        """Upload a binary stream to EPAN at ``remote_path``."""
        info = self.get_user_info()
        norm = normalize_remote_path(remote_path)
        if norm == "/":
            raise ValueError("Cannot upload to root directory '/'")
        parent = normalize_remote_path(norm.rsplit("/", 1)[0] or "/")
        filename = norm.rsplit("/", 1)[-1]
        nsid = self.get_nsid(space)

        parent_enc = encode_remote_path(parent)
        auth_params: dict[str, Any] = {
            "path_type": space,
            "bytes": max(0, int(size)),
            "file_type": Path(filename).suffix,
        }
        if nsid:
            auth_params["nsid"] = nsid

        auth_resp = self._request(
            "GET",
            f"{self.base_url}/v2/fileops/auth_upload/databox{parent_enc}",
            params=auth_params,
        )
        upload_host = info.region
        if auth_resp.status_code == 200:
            try:
                auth_data = auth_resp.json()
                if auth_data.get("region"):
                    upload_host = str(auth_data["region"]).rstrip("/")
            except ValueError:
                pass
        elif auth_resp.status_code in (403, 404, 409):
            self._raise_for_api_error(auth_resp, f"auth_upload({norm})")

        full_enc = encode_remote_path(norm)
        utime = int(mtime_ms if mtime_ms is not None else time.time() * 1000)
        up_params: dict[str, Any] = {
            "path_type": space,
            "uid": info.uid,
            "account_id": info.account_id,
            "utime": utime,
            "overwrite": "true",
        }
        if nsid:
            up_params["nsid"] = nsid

        if hasattr(file_obj, "seek"):
            file_obj.seek(0)

        resp = self._request(
            "POST",
            f"{upload_host}/v2/files/databox{full_enc}",
            params=up_params,
            files={"file": (filename, file_obj, "application/octet-stream")},
            include_sess_param=True,
            timeout=300.0,
        )
        self._raise_for_api_error(resp, f"upload({norm})")
        return resp.json()

    def upload_file(self, local_path: str | Path, remote_path: str, *, space: str = "self") -> dict[str, Any]:
        """Upload a local file to EPAN."""
        src = Path(local_path)
        st = src.stat()
        with src.open("rb") as fh:
            return self.upload_stream(
                remote_path,
                fh,
                size=st.st_size,
                space=space,
                mtime_ms=int(st.st_mtime * 1000),
            )

    def upload_dir(
        self,
        local_dir: str | Path,
        remote_dir: str,
        *,
        space: str = "self",
        skip_existing: bool = False,
        on_item: Callable[[str, str], None] | None = None,
    ) -> tuple[int, int]:
        """Recursively upload a local directory to EPAN. Returns (uploaded, skipped)."""
        root_local = Path(local_dir)
        root_remote = normalize_remote_path(remote_dir)
        self.mkdir(root_remote, space=space, parents=True, exist_ok=True)

        existing_map: dict[str, int] = {}
        if skip_existing:
            try:
                for _, entries in self.walk(root_remote, space=space):
                    for e in entries:
                        if not e.is_dir:
                            existing_map[e.path] = e.size
            except FileNotFoundError:
                pass

        uploaded = 0
        skipped = 0
        for dirpath, dirnames, filenames in os.walk(root_local):
            cur_local = Path(dirpath)
            rel = cur_local.relative_to(root_local).as_posix()
            cur_remote = root_remote if rel == "." else normalize_remote_path(f"{root_remote}/{rel}")
            if rel != ".":
                self.mkdir(cur_remote, space=space, parents=True, exist_ok=True)
            for fname in sorted(filenames):
                if fname.startswith("."):
                    continue
                local_file = cur_local / fname
                target_remote = normalize_remote_path(f"{cur_remote}/{fname}")
                fsize = local_file.stat().st_size
                if skip_existing and existing_map.get(target_remote) == fsize:
                    skipped += 1
                    if on_item:
                        on_item("skip", target_remote)
                    continue
                if on_item:
                    on_item("upload", target_remote)
                self.upload_file(local_file, target_remote, space=space)
                uploaded += 1
        return uploaded, skipped

    def mkdir(
        self,
        remote_path: str,
        *,
        space: str = "self",
        parents: bool = False,
        exist_ok: bool = False,
    ) -> dict[str, Any]:
        """Create a directory on EPAN (optionally creating parent folders)."""
        norm = normalize_remote_path(remote_path)
        if norm == "/":
            if exist_ok:
                return {"path": "/"}
            raise ValueError("Cannot create root directory '/'")

        if parents:
            parts = norm.strip("/").split("/")
            cur = ""
            last_res: dict[str, Any] = {"path": norm}
            for part in parts:
                cur = f"{cur}/{part}"
                if self.stat(cur, space=space) is not None:
                    continue
                last_res = self._mkdir_single(cur, space=space, exist_ok=True)
            return last_res

        return self._mkdir_single(norm, space=space, exist_ok=exist_ok)

    def _mkdir_single(self, norm: str, *, space: str, exist_ok: bool) -> dict[str, Any]:
        enc = encode_remote_path(norm)
        nsid = self.get_nsid(space)
        data: dict[str, Any] = {
            "is_update": "false",
            "path_type": space,
        }
        if nsid:
            data["nsid"] = str(nsid)
        resp = self._request("POST", f"{self.base_url}/v2/fileops/create_folder/databox{enc}", data=data)
        if resp.status_code == 409 and exist_ok:
            return {"path": norm, "existed": True}
        self._raise_for_api_error(resp, f"mkdir({norm})")
        return resp.json()

    def delete(self, remote_path: str, *, space: str = "self") -> dict[str, Any]:
        """Delete a file or directory (moves it to EPAN recycle bin)."""
        norm = normalize_remote_path(remote_path)
        entry = self.stat(norm, space=space)
        if entry is None:
            raise FileNotFoundError(f"EPAN path not found: {norm}")
        nsid = entry.nsid or self.get_nsid(space)
        item: dict[str, Any] = {
            "root": "databox",
            "neid": entry.neid,
            "path": entry.path,
            "path_type": space,
        }
        if nsid:
            item["nsid"] = nsid
        resp = self._request(
            "POST",
            f"{self.base_url}/v2/fileops/batch_delete",
            data={"json": json.dumps({"pathes": [item]}, ensure_ascii=False)},
        )
        self._raise_for_api_error(resp, f"delete({norm})")
        return resp.json()

    def move(self, src_path: str, dst_path: str, *, space: str = "self") -> dict[str, Any]:
        """Move or rename a file or directory within the same EPAN space."""
        src = normalize_remote_path(src_path)
        dst = normalize_remote_path(dst_path)
        entry = self.stat(src, space=space)
        if entry is None:
            raise FileNotFoundError(f"EPAN source path not found: {src}")
        nsid = entry.nsid or self.get_nsid(space)
        data: dict[str, Any] = {
            "root": "databox",
            "from_path": src,
            "from_path_type": space,
            "from_neid": entry.neid,
            "to_path": dst,
            "to_path_type": space,
        }
        if nsid:
            data["from_nsid"] = str(nsid)
            data["to_nsid"] = str(nsid)
        resp = self._request("POST", f"{self.base_url}/v2/fileops/move", data=data)
        self._raise_for_api_error(resp, f"move({src} -> {dst})")
        return resp.json()

    def copy(self, src_path: str, dst_path: str, *, space: str = "self") -> dict[str, Any]:
        """Copy a file or directory to a destination folder/path within the same EPAN space."""
        src = normalize_remote_path(src_path)
        dst = normalize_remote_path(dst_path)
        entry = self.stat(src, space=space)
        if entry is None:
            raise FileNotFoundError(f"EPAN source path not found: {src}")
        nsid = entry.nsid or self.get_nsid(space)
        dst_parent = normalize_remote_path(dst.rsplit("/", 1)[0] or "/")
        payload = {
            "from": [
                {
                    "root": "databox",
                    "neid": entry.neid,
                    "path": src,
                    "path_type": space,
                    "nsid": nsid,
                }
            ],
            "to": {
                "root": "databox",
                "path": dst_parent,
                "path_type": space,
                "nsid": nsid,
            },
        }
        resp = self._request(
            "POST",
            f"{self.base_url}/v2/fileops/batch_copy",
            data={"json": json.dumps(payload, ensure_ascii=False)},
        )
        self._raise_for_api_error(resp, f"copy({src} -> {dst})")
        return resp.json()

    # ------------------------------------------------------------------
    # Directory Sync (local <-> remote)
    # ------------------------------------------------------------------

    def plan_sync(
        self,
        local_dir: str | Path,
        remote_dir: str,
        *,
        direction: str,
        space: str = "self",
        delete_extra: bool = False,
    ) -> list[SyncAction]:
        """Build a deterministic sync plan between ``local_dir`` and ``remote_dir``.

        ``direction`` is ``"push"`` (local -> remote) or ``"pull"`` (remote -> local).
        """
        if direction not in ("push", "pull"):
            raise ValueError(f"direction must be 'push' or 'pull', got {direction!r}")

        local_root = Path(local_dir)
        remote_root = normalize_remote_path(remote_dir)

        local_files: dict[str, tuple[Path, int]] = {}
        if local_root.exists():
            for dp, _, fns in os.walk(local_root):
                cur = Path(dp)
                for fn in fns:
                    if fn.startswith("."):
                        continue
                    fp = cur / fn
                    rel = fp.relative_to(local_root).as_posix()
                    local_files[rel] = (fp, fp.stat().st_size)

        remote_files: dict[str, EpanEntry] = {}
        remote_exists = self.stat(remote_root, space=space) is not None
        if remote_exists:
            for _, entries in self.walk(remote_root, space=space):
                for e in entries:
                    if e.is_dir:
                        continue
                    rel = (
                        e.path[len(remote_root) :].lstrip("/")
                        if remote_root != "/"
                        else e.path.lstrip("/")
                    )
                    remote_files[rel] = e

        actions: list[SyncAction] = []
        if direction == "push":
            for rel, (lpath, lsize) in sorted(local_files.items()):
                rpath = normalize_remote_path(f"{remote_root}/{rel}")
                rentry = remote_files.get(rel)
                if rentry is not None and rentry.size == lsize:
                    actions.append(SyncAction("skip", rel, lpath, rpath, lsize, "same size"))
                else:
                    reason = "new" if rentry is None else f"size {rentry.size} -> {lsize}"
                    actions.append(SyncAction("upload", rel, lpath, rpath, lsize, reason))
            if delete_extra:
                for rel, rentry in sorted(remote_files.items()):
                    if rel not in local_files:
                        actions.append(
                            SyncAction("delete_remote", rel, local_root / rel, rentry.path, rentry.size, "extra remote")
                        )
        else:
            for rel, rentry in sorted(remote_files.items()):
                lpath = local_root / rel
                litem = local_files.get(rel)
                if litem is not None and litem[1] == rentry.size:
                    actions.append(SyncAction("skip", rel, lpath, rentry.path, rentry.size, "same size"))
                else:
                    reason = "new" if litem is None else f"size {litem[1]} -> {rentry.size}"
                    actions.append(SyncAction("download", rel, lpath, rentry.path, rentry.size, reason))
            if delete_extra:
                for rel, (lpath, lsize) in sorted(local_files.items()):
                    if rel not in remote_files:
                        rpath = normalize_remote_path(f"{remote_root}/{rel}")
                        actions.append(SyncAction("delete_local", rel, lpath, rpath, lsize, "extra local"))

        return actions

    def execute_sync(
        self,
        actions: list[SyncAction],
        *,
        space: str = "self",
        on_action: Callable[[SyncAction], None] | None = None,
    ) -> dict[str, int]:
        """Execute a list of SyncActions produced by :meth:`plan_sync`."""
        counts: dict[str, int] = {"upload": 0, "download": 0, "delete_remote": 0, "delete_local": 0, "skip": 0}
        ensured_remote_dirs: set[str] = set()

        for act in actions:
            if on_action:
                on_action(act)
            if act.kind == "skip":
                counts["skip"] += 1
                continue
            if act.kind == "upload":
                parent = normalize_remote_path(act.remote_path.rsplit("/", 1)[0] or "/")
                if parent != "/" and parent not in ensured_remote_dirs:
                    self.mkdir(parent, space=space, parents=True, exist_ok=True)
                    ensured_remote_dirs.add(parent)
                self.upload_file(act.local_path, act.remote_path, space=space)
                counts["upload"] += 1
            elif act.kind == "download":
                self.download_file(act.remote_path, act.local_path, space=space)
                counts["download"] += 1
            elif act.kind == "delete_remote":
                self.delete(act.remote_path, space=space)
                counts["delete_remote"] += 1
            elif act.kind == "delete_local":
                if act.local_path.exists():
                    act.local_path.unlink()
                counts["delete_local"] += 1
        return counts

    @staticmethod
    def _raise_for_api_error(resp: requests.Response, op: str) -> None:
        if 200 <= resp.status_code < 300:
            return
        payload: Any = None
        msg = resp.text[:300]
        try:
            payload = resp.json()
            if isinstance(payload, dict) and payload.get("message"):
                msg = f"{payload.get('code', '')}: {payload.get('message')}"
        except ValueError:
            pass
        raise EpanError(f"EPAN {op} failed (HTTP {resp.status_code}): {msg}", resp.status_code, payload)
