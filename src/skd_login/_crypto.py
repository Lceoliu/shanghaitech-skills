"""AES password encryption mirroring the CAS client-side obfuscation."""

from __future__ import annotations

import base64
import random

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

_AES_CHARS = "ABCDEFGHJKMNPQRSTWXYZabcdefhijkmnprstwxyz2345678"


def _random_string(length: int) -> str:
    return "".join(random.choice(_AES_CHARS) for _ in range(length))


def _aes_cbc_encrypt(plain: str, key: str, iv: str) -> str:
    key_bytes = key.strip().encode("utf-8")[:16].ljust(16, b"\0")
    iv_bytes = iv.encode("utf-8")
    cipher = AES.new(key_bytes, AES.MODE_CBC, iv_bytes)
    ct = cipher.encrypt(pad(plain.encode("utf-8"), AES.block_size))
    return base64.b64encode(ct).decode("utf-8")


def encrypt_password(password: str, salt: str) -> str:
    """Encrypt *password* with *salt* using the CAS AES-CBC scheme.

    Returns the original *password* unchanged when *salt* is empty.
    """
    if not salt:
        return password
    prefixed = _random_string(64) + password
    iv = _random_string(16)
    return _aes_cbc_encrypt(prefixed, salt, iv)
