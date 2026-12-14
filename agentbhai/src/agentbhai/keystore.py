"""Encrypted per-user API key storage.

Windows: DPAPI (CryptProtectData), tied to the signed-in user; no passphrase.
Elsewhere: Fernet from the optional `cryptography` package, keyed by a passphrase
(AGENTBHAI_KEYSTORE_PASSPHRASE or an interactive prompt) through PBKDF2.
"""
from __future__ import annotations

import base64
import getpass
import hashlib
import json
import os
import re
import sys
from pathlib import Path

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ENTROPY = b"agentbhai-keystore-v1"
_PBKDF2_ROUNDS = 600_000


class KeyStoreError(Exception):
    """The key store could not be read or written."""


def store_path() -> Path:
    base = os.environ.get("AGENTBHAI_HOME")
    if base:
        return Path(base) / "keys.json"
    try:
        return Path.home() / ".agentbhai" / "keys.json"
    except RuntimeError as error:
        raise KeyStoreError("Cannot find the home directory; set AGENTBHAI_HOME.") from error


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(raw: bytes) -> tuple[Blob, object]:
        buffer = ctypes.create_string_buffer(raw, len(raw))
        return Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer

    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    function.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR if protect else ctypes.c_void_p,
                         ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                         ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    data_in, _keep_in = blob(data)
    entropy, _keep_entropy = blob(_ENTROPY)
    data_out = Blob()
    ui_forbidden = 0x1
    ok = function(ctypes.byref(data_in), "agentbhai" if protect else None, ctypes.byref(entropy),
                  None, None, ui_forbidden, ctypes.byref(data_out))
    if not ok:
        raise KeyStoreError(f"Windows DPAPI failed: {ctypes.WinError()}")
    try:
        return ctypes.string_at(data_out.pbData, data_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(data_out.pbData, ctypes.c_void_p))


def _fernet(salt: bytes):
    try:
        from cryptography.fernet import Fernet
    except ImportError as error:
        raise KeyStoreError("The key store needs the 'cryptography' package on this OS: "
                            "pip install cryptography") from error
    passphrase = os.environ.get("AGENTBHAI_KEYSTORE_PASSPHRASE")
    if passphrase is None:
        if not sys.stdin.isatty():
            raise KeyStoreError("Set AGENTBHAI_KEYSTORE_PASSPHRASE to unlock the key store.")
        passphrase = getpass.getpass("Key store passphrase: ")
    if not passphrase:
        raise KeyStoreError("The key store passphrase must not be empty.")
    key = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    return Fernet(base64.urlsafe_b64encode(key))


def _load() -> dict:
    path = store_path()
    if not path.is_file():
        backend = "dpapi" if sys.platform == "win32" else "fernet"
        return {"version": 1, "backend": backend, "salt": base64.b64encode(os.urandom(16)).decode(), "keys": {}}
    try:
        store = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise KeyStoreError(f"Key store is unreadable: {path}") from error
    if not isinstance(store, dict) or store.get("backend") not in ("dpapi", "fernet") \
            or not isinstance(store.get("keys"), dict):
        raise KeyStoreError(f"Key store has an unknown format: {path}")
    return store


def _save(store: dict) -> None:
    path = store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(store, indent=2), encoding="utf-8")
    if os.name == "posix":
        os.chmod(temp, 0o600)
    os.replace(temp, path)


def _encrypt(store: dict, value: str) -> str:
    raw = value.encode("utf-8")
    if store["backend"] == "dpapi":
        if sys.platform != "win32":
            raise KeyStoreError("This key store was created with Windows DPAPI and can only be used on Windows.")
        return base64.b64encode(_dpapi(raw, protect=True)).decode()
    return _fernet(base64.b64decode(store["salt"])).encrypt(raw).decode()


def _decrypt(store: dict, token: str) -> str:
    if store["backend"] == "dpapi":
        if sys.platform != "win32":
            raise KeyStoreError("This key store was created with Windows DPAPI and can only be used on Windows.")
        return _dpapi(base64.b64decode(token), protect=False).decode("utf-8")
    from cryptography.fernet import InvalidToken

    try:
        return _fernet(base64.b64decode(store["salt"])).decrypt(token.encode()).decode("utf-8")
    except InvalidToken as error:
        raise KeyStoreError("Wrong passphrase, or the key store was tampered with.") from error


def _check_name(name: str) -> None:
    if not _NAME.match(name):
        raise KeyStoreError("Key names look like environment variables: letters, digits and underscores.")


def set_key(name: str, value: str) -> None:
    _check_name(name)
    if not value:
        raise KeyStoreError("The key value must not be empty.")
    store = _load()
    store["keys"][name] = _encrypt(store, value)
    _save(store)


def get_key(name: str) -> str | None:
    if not store_path().is_file():
        return None
    store = _load()
    token = store["keys"].get(name)
    return None if token is None else _decrypt(store, token)


def delete_key(name: str) -> bool:
    store = _load()
    if store["keys"].pop(name, None) is None:
        return False
    _save(store)
    return True


def list_keys() -> list[str]:
    return sorted(_load()["keys"]) if store_path().is_file() else []
