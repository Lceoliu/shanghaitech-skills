"""Thread-safe wrapper around :class:`SKDLoginClient`."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from ._constants import DEFAULT_RELOGIN_COOLDOWN
from .client import SKDLoginClient


class ThreadSafeClient:
    """Adds a relogin lock and cooldown on top of :class:`SKDLoginClient`.

    All public methods delegate to the inner *client*; ``ensure_logged_in``
    serialises concurrent relogin attempts so only one thread performs the
    actual login while the rest wait.
    """

    def __init__(
        self,
        client: SKDLoginClient | None = None,
        *,
        relogin_cooldown: float = DEFAULT_RELOGIN_COOLDOWN,
        **client_kwargs: Any,
    ) -> None:
        self.client = client or SKDLoginClient(**client_kwargs)
        self.relogin_cooldown = relogin_cooldown
        self._lock = threading.Lock()
        self._last_relogin_ts: float = 0.0

    # -- Proxied properties -------------------------------------------

    @property
    def session(self):  # noqa: ANN201
        return self.client.session

    @property
    def is_logged_in(self) -> bool:
        return self.client.is_logged_in

    @property
    def username(self) -> str | None:
        return self.client.username

    @property
    def password(self) -> str | None:
        return self.client.password

    # -- Delegated methods --------------------------------------------

    def load_credentials_from_file(
        self, path: str | Path | None = None
    ) -> tuple[str, str]:
        return self.client.load_credentials_from_file(path)

    def load_credentials_from_env(self, **kwargs: str) -> tuple[str, str]:
        return self.client.load_credentials_from_env(**kwargs)

    def load_session_state(self, path: str | Path | None = None) -> bool:
        return self.client.load_session_state(path)

    def save_session_state(
        self,
        path: str | Path | None = None,
        *,
        include_credentials: bool = False,
        extra_metadata: dict[str, Any] | None = None,
    ) -> Path:
        return self.client.save_session_state(
            path,
            include_credentials=include_credentials,
            extra_metadata=extra_metadata,
        )

    def login(
        self,
        username: str | None = None,
        password: str | None = None,
    ) -> bool:
        return self.client.login(username, password)

    def validate_session(self) -> bool:
        return self.client.validate_session()

    def restore_or_login(
        self,
        username: str | None = None,
        password: str | None = None,
        *,
        force_relogin: bool = False,
    ) -> bool:
        return self.client.restore_or_login(
            username, password, force_relogin=force_relogin
        )

    def get_student_info(self) -> dict[str, str] | None:
        return self.client.get_student_info()

    def close(self) -> None:
        self.client.close()

    # -- Thread-safe relogin ------------------------------------------

    def ensure_logged_in(self, *, force_relogin: bool = False) -> bool:
        """Validate the session; relogin if needed with lock + cooldown."""
        if not force_relogin and self.client.is_logged_in:
            if self.client.validate_session():
                return True

        return self._guarded_relogin(force=force_relogin)

    def _guarded_relogin(self, *, force: bool = False) -> bool:
        now = time.monotonic()
        if not force and now - self._last_relogin_ts < self.relogin_cooldown:
            return False

        if not self._lock.acquire(blocking=False):
            return False
        try:
            self._last_relogin_ts = time.monotonic()
            return self.client.login()
        finally:
            self._lock.release()
