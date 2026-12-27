#!/usr/bin/env python3
"""Keep the API keys the research scripts send, encrypted for the current user: DPAPI on Windows, systemd-creds on Linux.

Each key is one record in the keys folder, holding one line of JSON:
  {"name": "<name>", "protection": "<protection>", "createdUtc": "<time>", "cipherText": "<ciphertext>"}
  - Windows: <name>.dpapi.json, protection WindowsCurrentUserDPAPI. cipherText is the key in UTF-16LE, encrypted by
    the Windows Data Protection API for the current user and written in hexadecimal: the form PowerShell's
    ConvertFrom-SecureString writes when it is given no key, so PowerShell's ConvertTo-SecureString reads it.
    Typically only the same Windows user on the same computer can decrypt it.
  - Linux: <name>.systemd-creds.json, protection SystemdUserCredential. cipherText is the Base64 credential that
    systemd-creds encrypt --user writes (systemd 256 or newer): AES256-GCM keyed by the host's credential key, and
    its TPM2 key when the machine has one, with the user's UID and name, the machine ID and the platform's name
    built in, so only the same user on the same machine can decrypt it, and only under that name.

Usage (run the script by its path, with the interpreter named):
  python api_keys.py store [--keys <folder>] --platform core|openalex|semanticscholar [--replace]
  python api_keys.py test [--keys <folder>] --platform core|openalex|semanticscholar
  python api_keys.py list [--keys <folder>]
  python api_keys.py remove [--keys <folder>] --platform core|openalex|semanticscholar --confirm-removal
  (--name <name> in place of --platform stores, tests or removes the key of any other platform)
  python api_keys.py --self-test --work <empty folder>

Notes for agents driving this script
  - Never ask for a key in chat, and never put one in a command line, an environment variable, a log or a file. The
    owner runs store in their own terminal and types or pastes the key into its masked prompt, which shows nothing;
    store refuses input that does not come from an interactive terminal. On Linux the key reaches systemd-creds
    through a pipe, never its arguments.
  - --platform names the platform whose key it is, and so the record file: core for CORE, openalex for OpenAlex,
    semanticscholar (or s2, Semantic Scholar's short name) for Semantic Scholar, the three records the study script
    reads; the prompt and the result line name the platform and the file. --name gives the record name of any other
    platform's key: lowercase ASCII letters, digits and hyphens, at most 40 characters.
  - The keys folder is the project's secrets folder, <context root>/secrets, whatever folder the terminal is in. The
    context root is the nearest folder holding AGENTS.md or CLAUDE.md at or above this script's folder, which finds
    the project for the project's own copy of the script, and then at or above the current folder. Without --keys the
    script uses <context root>/secrets; a relative --keys is read against the context root, never the current folder;
    an absolute --keys is used as given. Outside any project the script stops unless --keys is absolute.
  - The keys folder belongs in the project, in a folder that version control ignores. store creates the folder so
    only the current user can open it (an access list granting only that user on Windows, mode 0700 on Linux) and
    gives each record the same protection (mode 0600 on Linux); it never changes a folder that already exists. The
    folder and every folder above it must be plain local folders, not links, junctions or network shares.
  - store refuses to replace a record without --replace, and with it only after the old record decrypts for this
    user. remove needs --confirm-removal and the same check.
  - test decrypts a record and prints RESULT=PASS without the key; list prints each record's file, name, protection
    and creation time. Nothing prints a key or its ciphertext.
  - Another script sends a key with read_key(folder, name), which reads this system's record and returns None when
    there is none. A record from the other system is not read: store the key again on each system.
  - Threat model: the records keep keys out of chat, process arguments, environment dumps, transcripts and plain
    files. They do not protect a key from programs running as the same user, which can ask DPAPI or systemd-creds to
    decrypt it, nor from an administrator or root, so keep only keys whose loss costs no more than asking the service
    for a new one.
  - Recovery: a record is tied to the user and the computer. A new computer or profile, a password reset by an
    administrator on Windows, or a new machine ID or credential host key on Linux leaves it unreadable; store a new
    key with --replace. Copying the folder elsewhere copies ciphertext that stays sensitive, so keep it out of backups
    that others read.
  Failure triage (each error prints one `error: ...` line to stderr and exits 1; bad arguments exit 2)
  - "need Windows DPAPI or systemd-creds": on another system, or a Linux without systemd 256, the scripts read each
    key from its environment variable.
  - "could not decrypt": the record belongs to another user or computer, was renamed or was changed; store the key
    again with --replace.
  - "not a plain local path": a folder in the path is a link, a junction or a network share; choose a plain folder.
  - "interactive terminal": store was run with redirected input, as from an agent's shell; the owner runs it in a
    terminal of their own.

This is an original implementation written from Microsoft's CryptProtectData, CryptUnprotectData and
ConvertFrom-SecureString documentation and the systemd-creds manual.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import ctypes
import datetime
import functools
import getpass
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Optional

TOOL_MAP = {
    "tags": ["design"],
    "lint": "none",
    "usage": "references/research-api-keys.md",
    "skill": "context-management-with-markdown",
    "project": False,
}

BACKENDS = {"dpapi": ("WindowsCurrentUserDPAPI", ".dpapi.json"),
            "systemd": ("SystemdUserCredential", ".systemd-creds.json")}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
HEX_RE = re.compile(r"^(?:[0-9a-fA-F]{2})+$")
BASE64_RE = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")
MAX_KEY = 4096
SYSTEMD_MIN = 256  # systemd-creds encrypt --user first appeared in systemd 256
# A DPAPI blob starts with version 1 and the provider GUID df9d8cd0-1501-11d1-8c7a-00c04fc297eb.
DPAPI_HEADER = "01000000d08c9ddf0115d1118c7a00c04fc297eb"
CRYPTPROTECT_UI_FORBIDDEN = 0x1
OWNER_SECURITY_INFORMATION = 0x1
DACL_SECURITY_INFORMATION = 0x4
PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
FILE_ATTRIBUTE_REPARSE_POINT = 0x400


class KeysError(Exception):
    """A key record could not be read or written; the message never holds a key."""


def _unsupported() -> KeysError:
    return KeysError("Key records need Windows DPAPI or, on Linux, systemd-creds from systemd {0} or newer; on this "
                     "system the scripts read each key from its environment variable.".format(SYSTEMD_MIN))


# --------------------------------------------------------------------------- Windows: DPAPI and access lists


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.c_void_p)]


@functools.lru_cache(maxsize=1)
def _api():
    if os.name != "nt":
        raise _unsupported()
    from ctypes import wintypes
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    blob = ctypes.POINTER(_Blob)
    for name in ("CryptProtectData", "CryptUnprotectData"):
        function = getattr(crypt32, name)
        function.argtypes = [blob, wintypes.LPCWSTR if name == "CryptProtectData" else ctypes.c_void_p, blob,
                             ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, blob]
        function.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                             ctypes.POINTER(wintypes.DWORD)]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL
    advapi32.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
    advapi32.SetFileSecurityW.restype = wintypes.BOOL
    advapi32.GetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                          ctypes.POINTER(wintypes.DWORD)]
    advapi32.GetFileSecurityW.restype = wintypes.BOOL
    return crypt32, kernel32, advapi32, wintypes


def _failed(action: str) -> KeysError:
    return KeysError("{0} failed (Windows error {1}).".format(action, ctypes.get_last_error()))


def _dpapi(data: bytes, protect: bool) -> bytes:
    crypt32, kernel32, _, _ = _api()
    buffer = ctypes.create_string_buffer(data, len(data))
    given, result = _Blob(len(data), ctypes.cast(buffer, ctypes.c_void_p)), _Blob()
    try:
        call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        if not call(ctypes.byref(given), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(result)):
            if protect:
                raise _failed("Encrypting the key with DPAPI")
            raise KeysError("DPAPI could not decrypt the record for this Windows user (error {0}).".format(
                ctypes.get_last_error()))
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        ctypes.memset(buffer, 0, len(data))
        if result.pbData:
            if not protect:
                ctypes.memset(result.pbData, 0, result.cbData)
            kernel32.LocalFree(result.pbData)


@functools.lru_cache(maxsize=1)
def _user_sid() -> str:
    _, kernel32, advapi32, wintypes = _api()
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        raise _failed("Reading the current user's token")
    try:
        size = wintypes.DWORD()
        advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi32.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            raise _failed("Reading the current user")
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]  # TOKEN_USER begins with the user's PSID
        text = ctypes.c_void_p()
        if not advapi32.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            raise _failed("Reading the current user's SID")
        try:
            return ctypes.wstring_at(text.value)
        finally:
            kernel32.LocalFree(text)
    finally:
        kernel32.CloseHandle(token)


def _windows_security(path: Path) -> str:
    """The SDDL text of a file's or folder's owner and access list."""
    _, kernel32, advapi32, wintypes = _api()
    info = OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION
    size = wintypes.DWORD()
    advapi32.GetFileSecurityW(str(path), info, None, 0, ctypes.byref(size))
    buffer = ctypes.create_string_buffer(size.value)
    if not size.value or not advapi32.GetFileSecurityW(str(path), info, buffer, size, ctypes.byref(size)):
        raise _failed("Reading the access list of {0}".format(path.name))
    text = ctypes.c_void_p()
    if not advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(buffer, 1, info, ctypes.byref(text), None):
        raise _failed("Reading the access list of {0}".format(path.name))
    try:
        return ctypes.wstring_at(text.value)
    finally:
        kernel32.LocalFree(text)


def _windows_private(path: Path) -> bool:
    """True when the owner is the current user and the access list is protected, inherits nothing and grants full
    control to the current user alone."""
    sid = _user_sid()
    match = re.match(r"^O:(.+?)D:([A-Z]*)((?:\([^)]*\))+)$", _windows_security(path))
    if not match or match.group(1) != sid or "P" not in match.group(2):
        return False
    for ace in re.findall(r"\(([^)]*)\)", match.group(3)):
        fields = ace.split(";")
        if len(fields) != 6 or fields[0] != "A" or "ID" in fields[1] or fields[2] not in ("FA", "0x1f01ff") \
                or fields[5] != sid:
            return False
    return True


def _windows_set_private(path: Path, directory: bool) -> None:
    _, kernel32, advapi32, _ = _api()
    sid = _user_sid()
    sddl = "O:{0}D:P(A;{1};FA;;;{0})".format(sid, "OICI" if directory else "")
    descriptor = ctypes.c_void_p()
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None):
        raise _failed("Building a private access list")
    try:
        if not advapi32.SetFileSecurityW(str(path), DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                                         descriptor):
            raise _failed("Limiting {0} to the current user".format(path.name))
        if not advapi32.SetFileSecurityW(str(path), OWNER_SECURITY_INFORMATION, descriptor):
            raise _failed("Making the current user the owner of {0}".format(path.name))
    finally:
        kernel32.LocalFree(descriptor)


# --------------------------------------------------------------------------- Linux: systemd-creds and modes


@functools.lru_cache(maxsize=1)
def _systemd_creds() -> str:
    if not sys.platform.startswith("linux"):
        raise _unsupported()
    executable = shutil.which("systemd-creds") or ("/usr/bin/systemd-creds" if os.path.isfile("/usr/bin/systemd-creds")
                                                   else None)
    if not executable:
        raise _unsupported()
    try:
        answer = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        raise _unsupported()
    match = re.match(r"systemd (\d+)", answer.stdout or "")
    if answer.returncode != 0 or not match or int(match.group(1)) < SYSTEMD_MIN:
        raise _unsupported()
    return executable


def _systemd(action: str, name: str, data: bytes) -> bytes:
    """Run systemd-creds encrypt or decrypt for the calling user with the data on a pipe; never in its arguments."""
    command = [_systemd_creds(), action, "--user", "--name=" + name]
    if action == "decrypt":
        command.append("--newline=no")
    try:
        answer = subprocess.run(command + ["-", "-"], input=data, capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as err:
        raise KeysError("systemd-creds could not run: {0}".format(type(err).__name__))
    if answer.returncode != 0:
        detail = (answer.stderr.decode("utf-8", "replace").strip().splitlines() or ["no detail"])[-1][:200]
        if action == "decrypt":
            raise KeysError("systemd-creds could not decrypt the record for this user under the name {0}: "
                            "{1}".format(name, detail))
        raise KeysError("systemd-creds could not encrypt the key: {0}".format(detail))
    return answer.stdout


def _posix_private(path: Path) -> bool:
    info = os.lstat(path)
    return (not stat.S_ISLNK(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077
            and info.st_mode & 0o700 == (0o700 if stat.S_ISDIR(info.st_mode) else 0o600))


# --------------------------------------------------------------------------- both systems


@functools.lru_cache(maxsize=1)
def _backend() -> str:
    """dpapi on Windows, systemd on a Linux with systemd-creds 256 or newer; otherwise KeysError."""
    if os.name == "nt":
        _api()
        return "dpapi"
    _systemd_creds()
    return "systemd"


def _encrypt(name: str, key: str) -> str:
    if _backend() == "dpapi":
        return _dpapi(key.encode("utf-16-le"), protect=True).hex()
    return re.sub(r"\s+", "", _systemd("encrypt", name, key.encode("utf-8")).decode("ascii"))


def _decrypt_text(name: str, cipher: str) -> str:
    if _backend() == "dpapi":
        plain, encoding = _dpapi(bytes.fromhex(cipher), protect=False), "utf-16-le"
    else:
        plain, encoding = _systemd("decrypt", name, cipher.encode("ascii") + b"\n"), "utf-8"
    try:
        return plain.decode(encoding)
    except UnicodeDecodeError:
        raise KeysError("The {0} record could not decrypt to text.".format(name))


def _cipher_valid(cipher) -> bool:
    if not isinstance(cipher, str):
        return False
    if _backend() == "dpapi":
        return bool(HEX_RE.match(cipher))
    if not BASE64_RE.match(cipher) or len(cipher) % 4:
        return False
    try:
        base64.b64decode(cipher, validate=True)
    except (binascii.Error, ValueError):
        return False
    return True


def _security_text(path: Path) -> str:
    """What decides who can open a path: its owner and access list on Windows, its owner and mode on Linux."""
    if os.name == "nt":
        return _windows_security(path)
    info = os.lstat(path)
    return "{0}:{1:o}".format(info.st_uid, stat.S_IMODE(info.st_mode))


def _is_private(path: Path) -> bool:
    return _windows_private(path) if os.name == "nt" else _posix_private(path)


def _set_private(path: Path, directory: bool) -> None:
    if os.name == "nt":
        _windows_set_private(path, directory)
    else:
        os.chmod(path, 0o700 if directory else 0o600)
    if not _is_private(path):
        raise KeysError("{0} is not limited to the current user.".format(path.name))


def _plain_local(path: Path) -> Path:
    full = Path(os.path.abspath(path))
    if os.name == "nt" and str(full).startswith("\\\\"):
        raise KeysError("{0} is not a plain local path: it is a network share.".format(full))
    for part in [full] + list(full.parents):
        if os.path.lexists(part):
            info = os.lstat(part)
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                raise KeysError("{0} is not a plain local path: {1} is a link or junction.".format(full, part))
    return full


ROUTER_NAMES = ("AGENTS.md", "CLAUDE.md")  # a folder holding either is a project's context root
KEYS_FOLDER = "secrets"  # the project's keys folder, at its context root


def context_root(start) -> Optional[Path]:
    """The nearest folder at or above start that holds a project router, AGENTS.md or CLAUDE.md; None when none does."""
    start = Path(os.path.abspath(start))
    for folder in [start] + list(start.parents):
        if any((folder / name).is_file() for name in ROUTER_NAMES):
            return folder
    return None


def keys_folder(given=None, script_folder=None, current=None) -> Path:
    """The project's keys folder, whatever folder the terminal is in: an absolute given folder as given; otherwise
    <context root>/secrets, or a relative given folder read against the context root, never against the current
    folder. The context root is found at or above script_folder (this script's folder: the project's copy of the
    script finds its project), then at or above current (the current folder: the skill's copy run from a project). On
    Windows a folder that starts with a slash but names no drive counts as relative."""
    given = None if given is None else Path(given)
    if given is not None and given.is_absolute():
        return given
    if given is not None and given.root and not given.drive:
        given = Path(*given.parts[1:]) if len(given.parts) > 1 else None
    script_folder = Path(os.path.abspath(__file__)).parent if script_folder is None else Path(script_folder)
    root = context_root(script_folder) or context_root(Path.cwd() if current is None else current)
    if root is None:
        raise KeysError("Neither this script's folder nor the current folder is inside a project (no AGENTS.md or "
                        "CLAUDE.md above them), so the project's secrets folder is unknown; run the project's copy of "
                        "this script, or give --keys as the secrets folder's absolute path.")
    return root / (given if given is not None else KEYS_FOLDER)


def record_path(folder, name: str) -> Path:
    """This system's record of one platform's key: <folder>/<name>.dpapi.json or <name>.systemd-creds.json."""
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise KeysError("A key's name is lowercase ASCII letters, digits and hyphens, starting with a letter or digit, "
                        "at most 40 characters: {0!r}".format(name))
    return _plain_local(Path(folder)) / (name + BACKENDS[_backend()][1])


def _decrypt(path: Path, name: str) -> str:
    protection = BACKENDS[_backend()][0]
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise KeysError("{0} is not a key record.".format(path.name))
    if not isinstance(record, dict):
        raise KeysError("{0} is not a key record.".format(path.name))
    if record.get("protection") != protection or not _cipher_valid(record.get("cipherText")):
        raise KeysError("{0} is incomplete or uses another protection.".format(path.name))
    key = _decrypt_text(name, record["cipherText"])
    if not key:
        raise KeysError("{0} holds an empty key.".format(path.name))
    return key


def read_key(folder, name: str) -> Optional[str]:
    """Return the platform's key from this system's record in folder, or None when there is no record."""
    path = record_path(folder, name)
    if not path.is_file():
        return None
    return _decrypt(path, name)


def store(folder, name: str, key: str, replace: bool = False) -> Path:
    """Encrypt key for the current user and save it as the platform's record; return the record's path."""
    path = record_path(folder, name)
    key = key.strip()
    if not key or len(key) > MAX_KEY:
        raise KeysError("A key is between 1 and {0} characters.".format(MAX_KEY))
    existed = path.is_file()
    if existed and not replace:
        raise KeysError("A {0} key record already exists; check it and pass --replace to rotate it.".format(name))
    if existed:
        _decrypt(path, name)
    keys = path.parent
    if not keys.exists():
        keys.mkdir(mode=0o700)
        _set_private(keys, directory=True)
    elif not keys.is_dir():
        raise KeysError("{0} is not a folder.".format(keys))
    record = {"name": name, "protection": BACKENDS[_backend()][0],
              "createdUtc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
              "cipherText": _encrypt(name, key)}
    token = uuid.uuid4().hex
    temporary, backup = keys / ".{0}.{1}.tmp".format(path.name, token), keys / ".{0}.{1}.backup".format(path.name, token)
    done = False
    # Before the try: a file that is there already is not this call's to delete.
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write((json.dumps(record, separators=(",", ":")) + "\n").encode("utf-8"))
        _set_private(temporary, directory=False)
        if existed:
            os.replace(path, backup)
        try:
            os.replace(temporary, path)
            if not _is_private(path):
                raise KeysError("The saved record is not limited to the current user.")
            done = True
        finally:
            if not done:
                if path.exists() and not temporary.exists():
                    path.unlink()
                if backup.exists():
                    os.replace(backup, path)
    finally:
        if temporary.exists():
            temporary.unlink()
        if done and backup.exists():
            backup.unlink()
    return path


def list_records(folder) -> list:
    """Each record's file, name, protection and creation time, on either system, without its ciphertext."""
    keys = _plain_local(Path(folder))
    rows = []
    paths = sorted(p for suffix in (s for _, s in BACKENDS.values()) for p in keys.glob("*" + suffix)) \
        if keys.is_dir() else []
    for path in paths:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            record = {}
        record = record if isinstance(record, dict) else {}
        rows.append({"file": path.name, "name": record.get("name", ""), "protection": record.get("protection", ""),
                     "createdUtc": record.get("createdUtc", "")})
    return rows


def remove(folder, name: str) -> bool:
    """Delete the platform's record after it decrypts for this user; return whether one existed."""
    path = record_path(folder, name)
    if not path.is_file():
        return False
    _decrypt(path, name)
    path.unlink()
    return True


PLATFORMS = {"core": "CORE", "openalex": "OpenAlex", "semanticscholar": "Semantic Scholar (S2)"}
PLATFORM_ALIASES = {"s2": "semanticscholar"}


def describe(name: str) -> str:
    """The key's platform as people call it, such as Semantic Scholar (S2), or the record name for any other key."""
    return PLATFORMS.get(name, name)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Keep research API keys encrypted for the current user: DPAPI on "
                                                 "Windows, systemd-creds on Linux.")
    parser.add_argument("--self-test", action="store_true", help="run the self-test under --work and exit")
    parser.add_argument("--work", type=Path, help="an approved folder for the self-test's sample files")
    actions = parser.add_subparsers(dest="action")
    for action, text in (("store", "save a key typed into a masked prompt"), ("test", "check that a record decrypts"),
                         ("list", "show each record without its ciphertext"), ("remove", "delete a record")):
        command = actions.add_parser(action, help=text)
        command.add_argument("--keys", type=Path,
                             help="the project's keys folder: by default <context root>/secrets, the context root "
                                  "being the nearest folder above this script, or else above the current folder, "
                                  "that holds AGENTS.md or CLAUDE.md; a relative folder is read against it")
        if action != "list":
            which = command.add_mutually_exclusive_group(required=True)
            which.add_argument("--platform", choices=sorted(PLATFORMS) + sorted(PLATFORM_ALIASES),
                               help="the platform whose key this is: core (CORE), openalex (OpenAlex) or "
                                    "semanticscholar (Semantic Scholar, also s2); it names the record file, such as "
                                    "semanticscholar.dpapi.json, that the research scripts read")
            which.add_argument("--name", help="the record name for a key of another platform, lowercase letters, "
                                              "digits and hyphens")
        if action == "store":
            command.add_argument("--replace", action="store_true", help="rotate an existing record")
        if action == "remove":
            command.add_argument("--confirm-removal", action="store_true", help="confirm deleting the record")
    args = parser.parse_args(argv)
    if args.self_test:
        if args.work is None:
            print("FAILED   self_test_work: --self-test needs --work, an approved folder for its sample files")
            return 2
        return run_self_test(args.work)
    if not args.action:
        parser.print_usage(sys.stderr)
        return 2
    try:
        args.keys = keys_folder(args.keys)
        if args.action != "list":
            name = PLATFORM_ALIASES.get(args.platform, args.platform) if args.platform else args.name
            label = describe(name)
        if args.action == "store":
            target = record_path(args.keys, name)
            if not sys.stdin or not sys.stdin.isatty():
                raise KeysError("store reads the key from an interactive terminal only; run it in a terminal of "
                                "your own and type or paste the key at the prompt.")
            key = getpass.getpass("Type or paste the {0} API key for {1}; nothing is shown: ".format(label, target))
            path = store(args.keys, name, key, replace=args.replace)
            print("RESULT=STORED {0} key in {1}".format(label, path))
        elif args.action == "test":
            if read_key(args.keys, name) is None:
                raise KeysError("No {0} key record for this system in {1}.".format(label, args.keys))
            print("RESULT=PASS {0} key in {1} decrypts for this user".format(label, record_path(args.keys, name)))
        elif args.action == "list":
            for row in list_records(args.keys):
                print("{file}  name={name}  platform={0}  protection={protection}  created={createdUtc}".format(
                    describe(row["name"]), **row))
        else:
            if not args.confirm_removal:
                raise KeysError("remove needs --confirm-removal.")
            print("RESULT=REMOVED {0} key".format(label) if remove(args.keys, name)
                  else "RESULT=ABSENT {0} key".format(label))
    except KeysError as err:
        print("error: {0}".format(err), file=sys.stderr)
        return 1
    return 0


# --------------------------------------------------------------------------- self-test


def run_self_test(work: Path) -> int:
    """Run the self-test with made-up keys in an approved folder; on a system with neither DPAPI nor
    systemd-creds 256, every check is skipped."""
    import contextlib
    import io
    import tempfile
    from unittest import mock

    work = Path(os.path.abspath(work))
    work.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="api-keys-fixtures-", dir=work))
    synthetic = "synthetic-test-key-not-a-credential"
    checks = []

    def check(code: str, detail: str, only: Optional[str] = None):
        def register(func):
            checks.append((code, detail, only, func))
            return func
        return register

    def raises(func, pattern: str) -> bool:
        try:
            func()
        except KeysError as err:
            return re.search(pattern, str(err)) is not None and synthetic not in str(err)
        return False

    def quiet(argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue() + err.getvalue()

    def rewrite(path: Path, record) -> None:
        path.write_text(record if isinstance(record, str) else json.dumps(record) + "\n", encoding="utf-8",
                        newline="\n")

    @check("round_trip", "a key is encrypted for this user, readable back, absent from the record in plain text, and "
                         "a folder store creates opens only for the current user")
    def _():
        keys = temporary / "new-keys"
        path = store(keys, "core", synthetic)
        text = path.read_text(encoding="utf-8")
        record = json.loads(text)
        raw = path.read_bytes()
        backend = _backend()
        shape = (record["cipherText"].startswith(DPAPI_HEADER) if backend == "dpapi"
                 else synthetic.encode("utf-8") not in base64.b64decode(record["cipherText"]))
        return (read_key(keys, "core") == synthetic and sorted(record) == ["cipherText", "createdUtc", "name",
                                                                           "protection"]
                and record["protection"] == BACKENDS[backend][0] and path.name == "core" + BACKENDS[backend][1]
                and shape and synthetic.encode("utf-8") not in raw and synthetic.encode("utf-16-le") not in raw
                and text.endswith("}\n") and "\r" not in text and _is_private(keys) and _is_private(path))

    @check("existing_folder_kept", "a keys folder that already exists keeps its access list or mode")
    def _():
        keys = temporary / "existing-keys"
        keys.mkdir()
        before = _security_text(keys)
        path = store(keys, "openalex", synthetic)
        return _security_text(keys) == before and _is_private(path)

    @check("replace_rules", "a record is replaced only with replace, and only when the old one decrypts")
    def _():
        keys = temporary / "replace-keys"
        path = store(keys, "core", synthetic)
        refused = raises(lambda: store(keys, "core", synthetic + "-2"), "already exists")
        store(keys, "core", synthetic + "-2", replace=True)
        rotated = read_key(keys, "core") == synthetic + "-2"
        record = json.loads(path.read_text(encoding="utf-8"))
        cipher = record["cipherText"]
        record["cipherText"] = cipher[:-8] + ("1" if cipher[-8] == "0" else "0") + cipher[-7:]
        rewrite(path, record)
        guarded = raises(lambda: store(keys, "core", synthetic, replace=True), "could not decrypt")
        leftovers = [p.name for p in keys.iterdir() if p.name.startswith(".")]
        return refused and rotated and guarded and not leftovers

    @check("taken_name_kept", "a file that already has the name drawn for a write stays as it is")
    def _():
        path = store(temporary / "taken-keys", "core", synthetic)
        theirs, before = path.with_name(".{0}.0.tmp".format(path.name)), path.read_bytes()
        theirs.write_bytes(b"theirs")
        draw, uuid.uuid4 = uuid.uuid4, lambda: argparse.Namespace(hex="0")
        try:
            store(path.parent, "core", synthetic + "-2", replace=True)
        except FileExistsError:
            return theirs.read_bytes() == b"theirs" and path.read_bytes() == before
        finally:
            uuid.uuid4 = draw
        return False

    @check("bad_records_refused", "a changed, foreign or malformed record is refused without its contents in the error")
    def _():
        keys = temporary / "bad-keys"
        path = store(keys, "core", synthetic)
        record = json.loads(path.read_text(encoding="utf-8"))
        junk = DPAPI_HEADER + "00" * 40 if _backend() == "dpapi" else base64.b64encode(b"\0" * 60).decode("ascii")
        cases = []
        for change, pattern in (({"cipherText": junk}, "could not decrypt"),
                                ({"protection": "AES"}, "another protection"),
                                ({"cipherText": "not hex or base64!"}, "another protection")):
            rewrite(path, dict(record, **change))
            cases.append(raises(lambda: read_key(keys, "core"), pattern))
        for broken in ("{", "[1, 2]"):
            rewrite(path, broken)
            cases.append(raises(lambda: read_key(keys, "core"), "not a key record"))
        return all(cases) and read_key(keys, "absent") is None

    @check("name_bound", "a record renamed to another platform does not decrypt, since systemd-creds binds the name",
           only="systemd")
    def _():
        keys = temporary / "renamed-keys"
        path = store(keys, "core", synthetic)
        shutil.copyfile(path, keys / ("openalex" + BACKENDS["systemd"][1]))
        return raises(lambda: read_key(keys, "openalex"), "could not decrypt") and read_key(keys, "core") == synthetic

    @check("names_refused", "a name with a path, capitals, a dot or over 40 characters is refused")
    def _():
        return all(raises(lambda n=n: record_path(temporary, n), "lowercase ASCII")
                   for n in ("../core", "Core", "", "core.key", "a" * 41, "-core", "core key"))

    @check("links_refused", "a junction or symlink anywhere in the keys path is refused")
    def _():
        target, link = temporary / "outside", temporary / "linked"
        target.mkdir()
        try:
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(target), str(link))
            else:
                os.symlink(str(target), str(link), target_is_directory=True)
        except (AttributeError, ImportError, NotImplementedError, OSError):
            return None
        return (raises(lambda: store(link, "core", synthetic), "link or junction")
                and raises(lambda: store(link / "keys", "core", synthetic), "link or junction")
                and not list(target.iterdir()))

    @check("cli_quiet", "test, list and remove never print a key or its ciphertext; remove needs its confirmation")
    def _():
        keys = temporary / "cli-keys"
        path = store(keys, "core", synthetic)
        cipher = json.loads(path.read_text(encoding="utf-8"))["cipherText"]
        tested = quiet(["test", "--keys", str(keys), "--name", "core"])
        listed = quiet(["list", "--keys", str(keys)])
        unconfirmed = quiet(["remove", "--keys", str(keys), "--name", "core"])
        removed = quiet(["remove", "--keys", str(keys), "--name", "core", "--confirm-removal"])
        missing = quiet(["test", "--keys", str(keys), "--name", "core"])
        outputs = tested[1] + listed[1] + unconfirmed[1] + removed[1] + missing[1]
        return (tested == (0, "RESULT=PASS CORE key in {0} decrypts for this user\n".format(path))
                and listed[0] == 0 and "name=core  platform=CORE" in listed[1]
                and unconfirmed[0] == 1 and removed == (0, "RESULT=REMOVED CORE key\n") and missing[0] == 1
                and synthetic not in outputs and cipher[:40] not in outputs and not path.exists())

    @check("cli_store_terminal", "store reads the key only from an interactive masked prompt and never prints it")
    def _():
        keys = temporary / "prompt-keys"
        with mock.patch.object(sys, "stdin", io.StringIO(synthetic + "\n")), \
                mock.patch.object(getpass, "getpass", side_effect=AssertionError("prompted")):
            redirected = quiet(["store", "--keys", str(keys), "--name", "core"])
        untouched = not keys.exists()
        prompts = []

        class Terminal(io.StringIO):
            def isatty(self):
                return True
        with mock.patch.object(sys, "stdin", Terminal()), \
                mock.patch.object(getpass, "getpass", side_effect=lambda prompt: prompts.append(prompt) or synthetic):
            typed = quiet(["store", "--keys", str(keys), "--name", "core"])
        return (redirected[0] == 1 and "interactive terminal" in redirected[1] and untouched
                and typed[0] == 0 and typed[1].startswith("RESULT=STORED") and synthetic not in typed[1]
                and len(prompts) == 1 and "core" in prompts[0] and read_key(keys, "core") == synthetic)

    @check("cli_platform", "--platform names the key's platform, s2 as Semantic Scholar's short name, so its prompt "
                           "and result name the platform and the record file; --platform with --name is refused")
    def _():
        keys = temporary / "platform-keys"
        prompts = []

        class Terminal(io.StringIO):
            def isatty(self):
                return True
        with mock.patch.object(sys, "stdin", Terminal()), \
                mock.patch.object(getpass, "getpass", side_effect=lambda prompt: prompts.append(prompt) or synthetic):
            typed = quiet(["store", "--keys", str(keys), "--platform", "s2"])
        path = record_path(keys, "semanticscholar")
        tested = quiet(["test", "--keys", str(keys), "--platform", "semanticscholar"])
        try:
            both = quiet(["test", "--keys", str(keys), "--platform", "core", "--name", "core"])[0]
        except SystemExit as err:
            both = err.code
        return (typed == (0, "RESULT=STORED Semantic Scholar (S2) key in {0}\n".format(path))
                and len(prompts) == 1 and "Semantic Scholar (S2) API key for {0}".format(path) in prompts[0]
                and path.name.startswith("semanticscholar.") and read_key(keys, "semanticscholar") == synthetic
                and tested[0] == 0 and tested[1].startswith("RESULT=PASS Semantic Scholar (S2) key in")
                and both == 2 and synthetic not in typed[1] + tested[1])

    def fixture_project(label: str):
        """A project with a router file named only in this self-test, its tool folder, and a folder outside it."""
        project = temporary / label / "project"
        (project / "support_scripts").mkdir(parents=True)
        (project / "work").mkdir()
        (project / "ROUTER-FIXTURE.md").write_bytes(("# fixture router\n").encode("utf-8"))
        outside = temporary / label / "skills" / "context-skill"
        outside.mkdir(parents=True)
        return project, outside

    @check("keys_folder", "the keys folder is the project's secrets folder whatever the current folder is: found from "
                          "the script's folder, then the current folder; a relative --keys is read against the project, "
                          "an absolute one kept; outside any project a missing or relative --keys is refused", "none")
    def _():
        project, outside = fixture_project("resolve")
        tools, secrets = project / "support_scripts", project / "secrets"
        with mock.patch.dict(globals(), {"ROUTER_NAMES": ("ROUTER-FIXTURE.md",)}):
            cases = [keys_folder(None, tools, outside) == secrets,
                     keys_folder(Path("secrets"), tools, outside) == secrets,
                     keys_folder(temporary / "absolute-keys", tools, outside) == temporary / "absolute-keys",
                     keys_folder(None, outside, project / "work") == secrets,
                     keys_folder(Path("secrets"), outside, project / "work") == secrets,
                     raises(lambda: keys_folder(None, outside, outside), "inside a project"),
                     raises(lambda: keys_folder(Path("secrets"), outside, outside), "inside a project")]
            if os.name == "nt":
                cases.append(keys_folder(Path("\\secrets"), tools, outside) == secrets)
        return all(cases)

    @check("cli_keys_folder", "the project's copy of the script, run from a terminal in another folder, reads and "
                              "names the project's secrets folder with no --keys and with a relative --keys")
    def _():
        project, outside = fixture_project("cli")
        secrets = project / "secrets"
        with mock.patch.dict(globals(), {"ROUTER_NAMES": ("ROUTER-FIXTURE.md",),
                                         "__file__": str(project / "support_scripts" / "api_keys.py")}), \
                mock.patch.object(Path, "cwd", return_value=outside):
            store(secrets, "core", synthetic)
            default = quiet(["test", "--name", "core"])
            relative = quiet(["test", "--keys", "secrets", "--name", "core"])
            listed = quiet(["list"])
        expected = "RESULT=PASS CORE key in {0} decrypts for this user\n".format(record_path(secrets, "core"))
        return (default == (0, expected) and relative == (0, expected) and listed[0] == 0
                and str(record_path(secrets, "core").name) in listed[1] and not (outside / "secrets").exists())

    @check("key_not_in_arguments", "systemd-creds gets the key on a pipe: no argument of any call holds it",
           only="systemd")
    def _():
        calls = []
        real = subprocess.run

        def spy(command, *rest, **options):
            calls.append(list(command))
            return real(command, *rest, **options)
        with mock.patch.object(subprocess, "run", side_effect=spy):
            keys = temporary / "pipe-keys"
            store(keys, "core", synthetic)
            read_key(keys, "core")
        return (len(calls) >= 2 and not any(synthetic in part for call in calls for part in call)
                and all(call[-2:] == ["-", "-"] and "--user" in call for call in calls))

    @check("powershell_format", "PowerShell's ConvertTo-SecureString reads a record this script writes, and this "
                                "script reads what ConvertFrom-SecureString writes", only="dpapi")
    def _():
        shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" \
            / "powershell.exe"
        if not shell.is_file():
            return None
        keys = temporary / "powershell-keys"
        cipher = json.loads(store(keys, "core", synthetic).read_text(encoding="utf-8"))["cipherText"]
        read = ("$s = ConvertTo-SecureString -String ([Console]::In.ReadLine()); "
                "$b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s); "
                "try { [Console]::Out.Write([Runtime.InteropServices.Marshal]::PtrToStringBSTR($b)) } "
                "finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }")
        write = ("$s = ConvertTo-SecureString -String ([Console]::In.ReadLine()) -AsPlainText -Force; "
                 "[Console]::Out.Write((ConvertFrom-SecureString -SecureString $s))")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        def powershell(script: str, given: str) -> str:
            return subprocess.run([str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
                                  input=given + "\n", capture_output=True, text=True, timeout=120,
                                  creationflags=flags).stdout
        written = powershell(write, synthetic).strip()
        return (powershell(read, cipher) == synthetic and written.startswith(DPAPI_HEADER)
                and _dpapi(bytes.fromhex(written), protect=False).decode("utf-16-le") == synthetic)

    results = []
    try:
        try:
            backend = _backend()
        except KeysError:
            backend = None
        for code, detail, only, func in checks:
            if only != "none" and (backend is None or (only and only != backend)):
                results.append(("skipped", code, detail + (" (needs {0})".format(
                    {"dpapi": "Windows", "systemd": "Linux with systemd-creds"}.get(only, "DPAPI or systemd-creds"))
                    if backend is None or only else "")))
                continue
            try:
                outcome = func()
            except Exception as exc:  # an exception fails only its own check
                outcome, detail = False, "{0} ({1}: {2})".format(detail, type(exc).__name__, exc)
            results.append(("skipped" if outcome is None else "passed" if outcome else "failed", code, detail))
    finally:
        if os.path.commonpath((os.path.realpath(work), os.path.realpath(temporary))) == os.path.realpath(work):
            shutil.rmtree(temporary, ignore_errors=True)
    for status, code, detail in results:
        print("{0:8} {1}: {2}".format(status.upper(), code, detail))
    counts = {name: sum(1 for r in results if r[0] == name) for name in ("passed", "failed", "skipped")}
    print("passed {passed}, failed {failed}, skipped {skipped}".format(**counts))
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
