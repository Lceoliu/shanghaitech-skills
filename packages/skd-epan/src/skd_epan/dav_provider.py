"""WsgiDAV provider exposing ShanghaiTech EPAN over local WebDAV."""

from __future__ import annotations

import io
import logging
import mimetypes
import tempfile
import threading
import time
from typing import Any

from wsgidav.dav_error import (
    DAVError,
    HTTP_CONFLICT,
    HTTP_FORBIDDEN,
    HTTP_INTERNAL_ERROR,
)
from wsgidav.dav_provider import DAVCollection, DAVNonCollection, DAVProvider

from .client import EpanClient, EpanEntry, EpanError, normalize_remote_path

log = logging.getLogger(__name__)

MOUNTABLE_SPACES = ("self", "ent", "share_in")


class EpanRangeStream(io.RawIOBase):
    """Seekable binary stream over an EPAN file using HTTP Range requests."""

    def __init__(
        self,
        client: EpanClient,
        remote_path: str,
        space: str,
        total_size: int,
        *,
        nsid: int | None = None,
        prefix_neid: str | None = None,
        from_uid: str | None = None,
    ) -> None:
        self._client = client
        self._remote_path = remote_path
        self._space = space
        self._total_size = max(0, int(total_size))
        self._nsid = nsid
        self._prefix_neid = prefix_neid
        self._from_uid = from_uid
        self._pos = 0
        self._resp = None
        self._iter = None
        self._buf = bytearray()

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            target = offset
        elif whence == io.SEEK_CUR:
            target = self._pos + offset
        elif whence == io.SEEK_END:
            target = self._total_size + offset
        else:
            raise ValueError(f"Unsupported whence: {whence}")
        target = max(0, min(target, self._total_size))
        if target != self._pos:
            self._close_stream()
            self._pos = target
        return self._pos

    def _open_stream(self) -> None:
        if self._resp is not None:
            return
        self._resp = self._client.open_download(
            self._remote_path,
            space=self._space,
            start_byte=self._pos,
            nsid=self._nsid,
            prefix_neid=self._prefix_neid,
            from_uid=self._from_uid,
        )
        self._iter = self._resp.iter_content(chunk_size=1024 * 128)

    def _close_stream(self) -> None:
        if self._resp is not None:
            try:
                self._resp.close()
            except Exception:
                pass
            self._resp = None
            self._iter = None
            self._buf.clear()

    def read(self, size: int = -1) -> bytes:
        if self.closed or self._pos >= self._total_size:
            return b""
        if size == 0:
            return b""
        self._open_stream()
        assert self._iter is not None

        if size < 0:
            chunks = [bytes(self._buf)] if self._buf else []
            self._buf.clear()
            for chunk in self._iter:
                if chunk:
                    chunks.append(chunk)
            data = b"".join(chunks)
            self._pos += len(data)
            return data

        while len(self._buf) < size:
            try:
                chunk = next(self._iter)
            except StopIteration:
                break
            if chunk:
                self._buf.extend(chunk)

        out = bytes(self._buf[:size])
        del self._buf[:size]
        self._pos += len(out)
        return out

    def readinto(self, b: bytearray | memoryview) -> int:
        data = self.read(len(b))
        n = len(data)
        b[:n] = data
        return n

    def close(self) -> None:
        self._close_stream()
        super().close()


class _UploadBuffer:
    """Write buffer that stays open until end_write() finishes uploading."""

    def __init__(self) -> None:
        self._spool = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
        self.size = 0
        self._destroyed = False

    def write(self, data: bytes) -> int:
        n = self._spool.write(data)
        self.size += n
        return n

    def flush(self) -> None:
        if not self._destroyed:
            self._spool.flush()

    def close(self) -> None:
        if not self._destroyed:
            self._spool.flush()

    def rewind(self) -> None:
        self._spool.seek(0)

    @property
    def raw_file(self) -> Any:
        return self._spool

    def destroy(self) -> None:
        if not self._destroyed:
            self._destroyed = True
            try:
                self._spool.close()
            except Exception:
                pass


class _VirtualRootCollection(DAVCollection):
    """Virtual '/' collection when --space all exposes /self, /ent, /share_in."""

    def __init__(self, path: str, environ: dict[str, Any]) -> None:
        super().__init__(path, environ)

    def get_member_names(self) -> list[str]:
        return list(MOUNTABLE_SPACES)

    def get_member(self, name: str):
        if name not in MOUNTABLE_SPACES:
            return None
        return self.provider.get_resource_inst(f"/{name}", self.environ)

    def get_used_bytes(self) -> int | None:
        return self.provider.get_quota_used()

    def get_available_bytes(self) -> int | None:
        return self.provider.get_quota_available()

    def create_collection(self, name: str):
        raise DAVError(HTTP_FORBIDDEN, "Cannot create folders directly under virtual root; use /self.")

    def create_empty_resource(self, name: str):
        raise DAVError(HTTP_FORBIDDEN, "Cannot create files directly under virtual root; use /self.")


class EpanCollection(DAVCollection):
    """WebDAV directory backed by an EPAN folder."""

    def __init__(
        self,
        path: str,
        environ: dict[str, Any],
        *,
        space: str,
        remote_path: str,
        entry: EpanEntry,
    ) -> None:
        super().__init__(path, environ)
        self.space = space
        self.remote_path = remote_path
        self.entry = entry

    def get_creation_date(self) -> float | None:
        return self.entry.modified_ts

    def get_last_modified(self) -> float | None:
        return self.entry.modified_ts

    def support_modified(self) -> bool:
        return True

    def support_etag(self) -> bool:
        return True

    def get_etag(self) -> str | None:
        return f"dir-{self.space}-{self.entry.neid or 'root'}-{int(self.entry.modified_ts)}"

    def get_used_bytes(self) -> int | None:
        if self.space == "self":
            return self.provider.get_quota_used()
        return None

    def get_available_bytes(self) -> int | None:
        if self.space == "self":
            return self.provider.get_quota_available()
        return None

    def get_member_names(self) -> list[str]:
        entries = self.provider.cached_list_dir(
            self.space,
            self.remote_path,
            nsid=self.entry.nsid or None,
            prefix_neid=self.entry.prefix_neid or None,
            from_uid=self.entry.from_uid or None,
        )
        names = [e.name for e in entries if e.name]
        for pname in self.provider.pending_names_in_dir(self.space, self.remote_path):
            if pname not in names:
                names.append(pname)
        return names

    def get_member(self, name: str):
        child_dav = f"{self.path.rstrip('/')}/{name}"
        return self.provider.get_resource_inst(child_dav, self.environ)

    def create_collection(self, name: str):
        self.provider.require_writable(self.space)
        target_remote = normalize_remote_path(f"{self.remote_path.rstrip('/')}/{name}")
        try:
            self.provider.client.mkdir(target_remote, space=self.space)
        except EpanError as exc:
            if exc.status_code == 409:
                raise DAVError(HTTP_CONFLICT, str(exc)) from exc
            if exc.status_code == 403:
                raise DAVError(HTTP_FORBIDDEN, str(exc)) from exc
            raise DAVError(HTTP_INTERNAL_ERROR, str(exc)) from exc
        self.provider.invalidate(self.space, self.remote_path, target_remote)
        return self.get_member(name)

    def create_empty_resource(self, name: str):
        self.provider.require_writable(self.space)
        target_remote = normalize_remote_path(f"{self.remote_path.rstrip('/')}/{name}")
        target_dav = f"{self.path.rstrip('/')}/{name}"
        entry = self.provider.register_pending_empty(self.space, target_remote)
        return EpanFileResource(
            target_dav,
            self.environ,
            space=self.space,
            remote_path=target_remote,
            entry=entry,
        )

    def support_recursive_delete(self) -> bool:
        return True

    def handle_delete(self) -> bool:
        self.provider.require_writable(self.space)
        if self.remote_path == "/":
            raise DAVError(HTTP_FORBIDDEN, "Cannot delete space root")
        try:
            self.provider.client.delete(self.remote_path, space=self.space)
        except FileNotFoundError:
            pass
        except EpanError as exc:
            raise DAVError(HTTP_INTERNAL_ERROR, str(exc)) from exc
        parent = normalize_remote_path(self.remote_path.rsplit("/", 1)[0] or "/")
        self.provider.invalidate(self.space, parent, self.remote_path)
        return True

    def support_recursive_move(self, dest_path: str) -> bool:
        return True

    def handle_move(self, dest_path: str) -> bool:
        self.provider.require_writable(self.space)
        dst_space, dst_remote = self.provider.resolve_space_path(dest_path)
        if dst_space != self.space or dst_remote is None:
            raise DAVError(HTTP_FORBIDDEN, "Cross-space move is not supported")
        self.provider.require_writable(dst_space)
        try:
            self.provider.client.move(self.remote_path, dst_remote, space=self.space)
        except EpanError as exc:
            raise DAVError(HTTP_INTERNAL_ERROR, str(exc)) from exc
        src_parent = normalize_remote_path(self.remote_path.rsplit("/", 1)[0] or "/")
        dst_parent = normalize_remote_path(dst_remote.rsplit("/", 1)[0] or "/")
        self.provider.invalidate(self.space, src_parent, dst_parent, self.remote_path, dst_remote)
        return True


class EpanFileResource(DAVNonCollection):
    """WebDAV file backed by an EPAN file."""

    def __init__(
        self,
        path: str,
        environ: dict[str, Any],
        *,
        space: str,
        remote_path: str,
        entry: EpanEntry,
    ) -> None:
        super().__init__(path, environ)
        self.space = space
        self.remote_path = remote_path
        self.entry = entry
        self._upload_buf: _UploadBuffer | None = None

    def get_content_length(self) -> int:
        return self.entry.size

    def get_content_type(self) -> str:
        guessed, _ = mimetypes.guess_type(self.entry.name)
        return guessed or "application/octet-stream"

    def get_creation_date(self) -> float | None:
        return self.entry.modified_ts

    def get_last_modified(self) -> float | None:
        return self.entry.modified_ts

    def support_modified(self) -> bool:
        return True

    def support_etag(self) -> bool:
        return True

    def support_ranges(self) -> bool:
        return True

    def get_etag(self) -> str | None:
        return (
            self.entry.rev
            or self.entry.hash
            or f"{self.entry.neid}-{self.entry.size}-{int(self.entry.modified_ts)}"
        )

    def get_content(self):
        if self.entry.size == 0 and self.provider.is_pending_empty(self.space, self.remote_path):
            return io.BytesIO(b"")
        return EpanRangeStream(
            self.provider.client,
            self.remote_path,
            self.space,
            self.entry.size,
            nsid=self.entry.nsid or None,
            prefix_neid=self.entry.prefix_neid or None,
            from_uid=self.entry.from_uid or None,
        )

    def begin_write(self, *, content_type: str | None = None):
        self.provider.require_writable(self.space)
        self._upload_buf = _UploadBuffer()
        return self._upload_buf

    def end_write(self, *, with_errors: bool) -> None:
        buf = self._upload_buf
        self._upload_buf = None
        if buf is None:
            return
        try:
            if with_errors:
                return
            buf.rewind()
            try:
                self.provider.client.upload_stream(
                    self.remote_path,
                    buf.raw_file,
                    size=buf.size,
                    space=self.space,
                )
                self.provider.clear_pending_empty(self.space, self.remote_path)
            except EpanError as exc:
                if buf.size == 0:
                    log.debug("0-byte upload rejected by EPAN (%s); keeping pending placeholder.", exc)
                    self.provider.register_pending_empty(self.space, self.remote_path)
                    return
                if exc.status_code == 403:
                    raise DAVError(HTTP_FORBIDDEN, str(exc)) from exc
                raise DAVError(HTTP_INTERNAL_ERROR, str(exc)) from exc
            parent = normalize_remote_path(self.remote_path.rsplit("/", 1)[0] or "/")
            self.provider.invalidate(self.space, parent, self.remote_path)
        finally:
            buf.destroy()

    def handle_delete(self) -> bool:
        self.provider.require_writable(self.space)
        if self.provider.clear_pending_empty(self.space, self.remote_path):
            return True
        try:
            self.provider.client.delete(self.remote_path, space=self.space)
        except FileNotFoundError:
            pass
        except EpanError as exc:
            raise DAVError(HTTP_INTERNAL_ERROR, str(exc)) from exc
        parent = normalize_remote_path(self.remote_path.rsplit("/", 1)[0] or "/")
        self.provider.invalidate(self.space, parent, self.remote_path)
        return True

    def handle_move(self, dest_path: str) -> bool:
        self.provider.require_writable(self.space)
        dst_space, dst_remote = self.provider.resolve_space_path(dest_path)
        if dst_space != self.space or dst_remote is None:
            raise DAVError(HTTP_FORBIDDEN, "Cross-space move is not supported")
        self.provider.require_writable(dst_space)
        try:
            self.provider.client.move(self.remote_path, dst_remote, space=self.space)
        except EpanError as exc:
            raise DAVError(HTTP_INTERNAL_ERROR, str(exc)) from exc
        src_parent = normalize_remote_path(self.remote_path.rsplit("/", 1)[0] or "/")
        dst_parent = normalize_remote_path(dst_remote.rsplit("/", 1)[0] or "/")
        self.provider.invalidate(self.space, src_parent, dst_parent, self.remote_path, dst_remote)
        return True

    def handle_copy(self, dest_path: str, *, depth_infinity: bool) -> bool:
        self.provider.require_writable(self.space)
        dst_space, dst_remote = self.provider.resolve_space_path(dest_path)
        if dst_space != self.space or dst_remote is None:
            raise DAVError(HTTP_FORBIDDEN, "Cross-space copy is not supported")
        self.provider.require_writable(dst_space)
        try:
            self.provider.client.copy(self.remote_path, dst_remote, space=self.space)
        except EpanError as exc:
            raise DAVError(HTTP_INTERNAL_ERROR, str(exc)) from exc
        dst_parent = normalize_remote_path(dst_remote.rsplit("/", 1)[0] or "/")
        self.provider.invalidate(self.space, dst_parent, dst_remote)
        return True


class EpanDAVProvider(DAVProvider):
    """WsgiDAV provider with short TTL metadata caching and thread-safe EPAN access."""

    def __init__(
        self,
        client: EpanClient,
        *,
        space: str = "self",
        read_only: bool = False,
        allow_ent_write: bool = False,
        cache_ttl: float = 5.0,
    ) -> None:
        super().__init__()
        if space not in (*MOUNTABLE_SPACES, "all"):
            raise ValueError(f"Unsupported mount space: {space!r}")
        self.client = client
        self.space = space
        self.read_only = read_only
        self.allow_ent_write = allow_ent_write
        self.cache_ttl = max(0.0, float(cache_ttl))

        self._cache_lock = threading.RLock()
        self._dir_cache: dict[tuple[str, str], tuple[float, list[EpanEntry]]] = {}
        self._entry_cache: dict[tuple[str, str], tuple[float, EpanEntry | None]] = {}
        self._pending_empty: dict[tuple[str, str], tuple[float, EpanEntry]] = {}
        self._quota_cache: tuple[float, int, int] | None = None

    def is_readonly(self) -> bool:
        return self.read_only

    def require_writable(self, space: str) -> None:
        if self.read_only:
            raise DAVError(HTTP_FORBIDDEN, "EPAN mount is in read-only mode.")
        if space == "ent" and not self.allow_ent_write:
            raise DAVError(HTTP_FORBIDDEN, "Public space (/ent) is read-only unless --allow-ent-write is enabled.")
        if space == "share_in":
            raise DAVError(HTTP_FORBIDDEN, "Shared-with-me (/share_in) is mounted read-only for safety.")

    def resolve_space_path(self, dav_path: str) -> tuple[str | None, str | None]:
        norm = normalize_remote_path(dav_path)
        if self.space in MOUNTABLE_SPACES:
            return self.space, norm
        if norm == "/":
            return None, "/"
        parts = norm.lstrip("/").split("/", 1)
        head = parts[0]
        if head not in MOUNTABLE_SPACES:
            return None, None
        sub = "/" + parts[1] if len(parts) > 1 else "/"
        return head, normalize_remote_path(sub)

    def register_pending_empty(self, space: str, remote_path: str) -> EpanEntry:
        norm = normalize_remote_path(remote_path)
        entry = EpanEntry(
            path=norm,
            name=norm.rsplit("/", 1)[-1],
            is_dir=False,
            size=0,
            modified_ts=time.time(),
            modified_str="",
            neid="",
            nsid=self.client.get_nsid(space),
            rev="pending-empty",
            hash="",
            path_type=space,
            mime_type="application/octet-stream",
            access_mode=4095,
        )
        with self._cache_lock:
            self._pending_empty[(space, norm)] = (time.monotonic() + 60.0, entry)
        return entry

    def is_pending_empty(self, space: str, remote_path: str) -> bool:
        norm = normalize_remote_path(remote_path)
        with self._cache_lock:
            item = self._pending_empty.get((space, norm))
            if not item:
                return False
            if time.monotonic() > item[0]:
                del self._pending_empty[(space, norm)]
                return False
            return True

    def clear_pending_empty(self, space: str, remote_path: str) -> bool:
        norm = normalize_remote_path(remote_path)
        with self._cache_lock:
            return self._pending_empty.pop((space, norm), None) is not None

    def pending_names_in_dir(self, space: str, dir_path: str) -> list[str]:
        norm_dir = normalize_remote_path(dir_path)
        now = time.monotonic()
        names: list[str] = []
        with self._cache_lock:
            expired = []
            for (sp, rpath), (exp, entry) in self._pending_empty.items():
                if now > exp:
                    expired.append((sp, rpath))
                    continue
                if sp != space:
                    continue
                parent = normalize_remote_path(rpath.rsplit("/", 1)[0] or "/")
                if parent == norm_dir:
                    names.append(entry.name)
            for k in expired:
                self._pending_empty.pop(k, None)
        return names

    def invalidate(self, space: str, *remote_paths: str) -> None:
        with self._cache_lock:
            for rp in remote_paths:
                norm = normalize_remote_path(rp)
                self._dir_cache.pop((space, norm), None)
                self._entry_cache.pop((space, norm), None)
                prefix = "/" if norm == "/" else norm + "/"
                for k in list(self._dir_cache.keys()):
                    if k[0] == space and k[1].startswith(prefix):
                        self._dir_cache.pop(k, None)
                for k in list(self._entry_cache.keys()):
                    if k[0] == space and k[1].startswith(prefix):
                        self._entry_cache.pop(k, None)
            self._quota_cache = None

    def cached_list_dir(
        self,
        space: str,
        remote_path: str,
        *,
        nsid: int | None = None,
        prefix_neid: str | None = None,
        from_uid: str | None = None,
    ) -> list[EpanEntry]:
        norm = normalize_remote_path(remote_path)
        now = time.monotonic()
        with self._cache_lock:
            hit = self._dir_cache.get((space, norm))
            if hit and now < hit[0]:
                return hit[1]

        entries = self.client.list_dir(
            norm,
            space=space,
            nsid=nsid,
            prefix_neid=prefix_neid,
            from_uid=from_uid,
        )
        exp = time.monotonic() + self.cache_ttl
        with self._cache_lock:
            self._dir_cache[(space, norm)] = (exp, entries)
            for e in entries:
                self._entry_cache[(space, e.path)] = (exp, e)
        return entries

    def cached_stat(self, space: str, remote_path: str) -> EpanEntry | None:
        norm = normalize_remote_path(remote_path)
        now = time.monotonic()
        with self._cache_lock:
            pending = self._pending_empty.get((space, norm))
            if pending:
                if now < pending[0]:
                    return pending[1]
                self._pending_empty.pop((space, norm), None)

            hit = self._entry_cache.get((space, norm))
            if hit and now < hit[0]:
                return hit[1]

            if norm != "/":
                parent = normalize_remote_path(norm.rsplit("/", 1)[0] or "/")
                dir_hit = self._dir_cache.get((space, parent))
                if dir_hit and now < dir_hit[0]:
                    for e in dir_hit[1]:
                        if e.path == norm:
                            self._entry_cache[(space, norm)] = (dir_hit[0], e)
                            return e
                    return None

        entry = self.client.stat(norm, space=space)
        exp = time.monotonic() + self.cache_ttl
        with self._cache_lock:
            self._entry_cache[(space, norm)] = (exp, entry)
        return entry

    def _get_quota(self) -> tuple[int, int]:
        now = time.monotonic()
        with self._cache_lock:
            if self._quota_cache and now < self._quota_cache[0]:
                return self._quota_cache[1], self._quota_cache[2]
        info = self.client.get_user_info(refresh=False)
        with self._cache_lock:
            self._quota_cache = (time.monotonic() + 60.0, info.used, info.available)
        return info.used, info.available

    def get_quota_used(self) -> int:
        return self._get_quota()[0]

    def get_quota_available(self) -> int:
        return self._get_quota()[1]

    def get_resource_inst(self, path: str, environ: dict[str, Any]):
        norm_dav = normalize_remote_path(path)
        if self.space == "all" and norm_dav == "/":
            return _VirtualRootCollection("/", environ)

        space, remote_path = self.resolve_space_path(norm_dav)
        if space is None or remote_path is None:
            return None

        entry = self.cached_stat(space, remote_path)
        if entry is None:
            return None

        if entry.is_dir:
            return EpanCollection(
                norm_dav,
                environ,
                space=space,
                remote_path=remote_path,
                entry=entry,
            )
        return EpanFileResource(
            norm_dav,
            environ,
            space=space,
            remote_path=remote_path,
            entry=entry,
        )
