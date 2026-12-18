"""Local secret encryption.

- Windows: DPAPI (current-user scope), prefix ``dpapi:``
- POSIX (Linux/macOS): Fernet via ``cryptography`` with a local key file
  ``~/.pa_agent/secret.key`` (mode 600), prefix ``fernet:``
"""
from __future__ import annotations

import base64
import ctypes
import os
import sys
from pathlib import Path

_PREFIX = "dpapi:"
_FERNET_PREFIX = "fernet:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01

try:  # Windows only
    from ctypes import wintypes as _wintypes
except Exception:  # noqa: BLE001
    _wintypes = None  # type: ignore[assignment]


class _DATA_BLOB(ctypes.Structure):
    if _wintypes is not None:
        _fields_ = [
            ("cbData", _wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]
    else:
        _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.c_void_p)]


def dpapi_available() -> bool:
    return sys.platform == "win32"


def _make_blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array]:
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def _blob_bytes(blob: _DATA_BLOB) -> bytes:
    return ctypes.string_at(blob.pbData, blob.cbData)


# ── POSIX Fernet fallback ─────────────────────────────────────────────────────


def _fernet_key_path() -> Path:
    return Path(os.path.expanduser("~")) / ".pa_agent" / "secret.key"


def _fernet() -> object:
    from cryptography.fernet import Fernet

    path = _fernet_key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    if not path.exists():
        path.write_bytes(Fernet.generate_key())
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return Fernet(path.read_bytes().strip())


def _fernet_encrypt(text: str) -> str:
    token = _fernet().encrypt(text.encode("utf-8"))  # type: ignore[attr-defined]
    return _FERNET_PREFIX + token.decode("ascii")


def _fernet_decrypt(cipher: str) -> str:
    token = cipher[len(_FERNET_PREFIX):].encode("ascii")
    return _fernet().decrypt(token).decode("utf-8")  # type: ignore[attr-defined]


# ── public API ────────────────────────────────────────────────────────────────


def encrypt_secret(plain: str) -> str:
    """Encrypt *plain* with platform-local encryption (DPAPI on Windows, Fernet on POSIX)."""
    text = (plain or "").strip()
    if not text:
        return ""
    if not dpapi_available():
        return _fernet_encrypt(text)
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        _wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        _wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = _wintypes.BOOL
    in_blob, _in_buf = _make_blob(text.encode("utf-8"))
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "pa-agent-binance",
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"CryptProtectData 失败: {ctypes.GetLastError()}")
    try:
        return _PREFIX + base64.b64encode(_blob_bytes(out_blob)).decode("ascii")
    finally:
        kernel32.LocalFree(out_blob.pbData)


def decrypt_secret(stored: str) -> str:
    """Decrypt a value produced by :func:`encrypt_secret`; plaintext passes through."""
    text = (stored or "").strip()
    if not text:
        return ""
    if text.startswith(_FERNET_PREFIX):
        return _fernet_decrypt(text)
    if not text.startswith(_PREFIX):
        return text
    if not dpapi_available():
        raise RuntimeError(
            "该密钥由 Windows DPAPI 加密，Linux/POSIX 下无法解密；"
            "请在当前系统重新保存密钥或使用环境变量 BINANCE_API_KEY / BINANCE_API_SECRET"
        )
    raw = base64.b64decode(text[len(_PREFIX):])
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        _wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = _wintypes.BOOL
    in_blob, _in_buf = _make_blob(raw)
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(
            f"CryptUnprotectData 失败: {ctypes.GetLastError()}（密钥可能是在其他 Windows 用户下加密的）"
        )
    try:
        return _blob_bytes(out_blob).decode("utf-8")
    finally:
        kernel32.LocalFree(out_blob.pbData)
