"""Captcha image fetching and pluggable recognition.

When ShanghaiTech CAS challenges a login with a captcha
(``checkNeedCaptcha.htl`` returns ``isNeed=true``), the user must include
a ``captcha`` form field whose value matches the 4-character text shown
in ``getCaptcha.htl``.

This module gives clients a way to plug a recognizer into that loop.
A :data:`CaptchaSolver` is just a callable ``bytes -> str`` — bring any
backend you like (cloud OCR, local model, manual prompt).  The default
backend uses `ddddocr <https://github.com/sml2h3/ddddocr>`_, an open
source OCR with a built-in model that does not require an API key.

ddddocr is **not** a hard dependency.  Install with::

    pip install skd-login[captcha]   # or [full]

If you would rather use a different backend, write your own solver and
hand it to :class:`SKDLoginClient` directly:

    >>> def my_solver(image_bytes: bytes) -> str:
    ...     return tencent_ocr_api(image_bytes)
    >>> SKDLoginClient(..., captcha_solver=my_solver)
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Callable

from ._constants import CAS_CAPTCHA_IMAGE_URL

if TYPE_CHECKING:
    import requests


CaptchaSolver = Callable[[bytes], str]
"""Callable that turns captcha image bytes into the text shown in the image."""


def fetch_captcha_image(
    session: "requests.Session",
    *,
    url: str = CAS_CAPTCHA_IMAGE_URL,
    timeout: float = 10.0,
) -> bytes:
    """Download the current CAS captcha image and return its raw bytes."""
    resp = session.get(
        url,
        params={"ts": int(time.time() * 1000)},
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.content


def default_ddddocr_solver() -> CaptchaSolver:
    """Build a :data:`CaptchaSolver` backed by ``ddddocr``.

    Raises :class:`ImportError` with an install hint if ddddocr is not
    installed in the current environment.

    The returned solver lazily constructs a single ``DdddOcr`` instance
    on first invocation and reuses it across calls.
    """
    try:
        import ddddocr  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ImportError(
            "ddddocr is required for the default captcha solver.  "
            "Install it with: pip install 'skd-login[captcha]'"
        ) from exc

    ocr_holder: list = []

    def _solve(image_bytes: bytes) -> str:
        if not ocr_holder:
            ocr_holder.append(ddddocr.DdddOcr(show_ad=False))
        return ocr_holder[0].classification(image_bytes)

    return _solve
