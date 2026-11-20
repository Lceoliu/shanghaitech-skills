"""Tests for the AES encryption module."""

from __future__ import annotations

from skd_login._crypto import encrypt_password


def test_encrypt_password_returns_original_when_salt_empty() -> None:
    assert encrypt_password("hunter2", "") == "hunter2"


def test_encrypt_password_returns_base64_with_salt() -> None:
    result = encrypt_password("hunter2", "abcdefgh12345678")
    assert result != "hunter2"
    # AES-CBC + base64 output should only contain base64 chars
    import base64
    base64.b64decode(result)  # should not raise


def test_encrypt_password_produces_different_ciphertexts() -> None:
    # Random IV means two calls yield different results
    a = encrypt_password("pw", "abcdefgh12345678")
    b = encrypt_password("pw", "abcdefgh12345678")
    assert a != b
