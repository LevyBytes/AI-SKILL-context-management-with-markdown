#!/usr/bin/env python3
"""Tests for scripts/self_improvement/research/studies/api_keys.py."""

from __future__ import annotations

import base64
import getpass
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

S = support.load("self_improvement/research/studies/api_keys.py")

# A DPAPI blob starts with version 1 and the provider GUID df9d8cd0-1501-11d1-8c7a-00c04fc297eb.
DPAPI_HEADER = "01000000d08c9ddf0115d1118c7a00c04fc297eb"


def _security_text(path: Path) -> str:
    """What decides who can open a path: its owner and access list on Windows, its owner and mode on Linux."""
    if os.name == "nt":
        return S._windows_security(path)
    info = os.lstat(path)
    return "{0}:{1:o}".format(info.st_uid, stat.S_IMODE(info.st_mode))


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
        except S.KeysError as err:
            return re.search(pattern, str(err)) is not None and synthetic not in str(err)
        return False

    def quiet(argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = S.main(argv)
        return code, out.getvalue() + err.getvalue()

    def rewrite(path: Path, record) -> None:
        path.write_text(record if isinstance(record, str) else json.dumps(record) + "\n", encoding="utf-8",
                        newline="\n")

    @check("round_trip", "a key is encrypted for this user, readable back, absent from the record in plain text, and "
                         "a folder store creates opens only for the current user")
    def _():
        keys = temporary / "new-keys"
        path = S.store(keys, "core", synthetic)
        text = path.read_text(encoding="utf-8")
        record = json.loads(text)
        raw = path.read_bytes()
        backend = S._backend()
        shape = (record["cipherText"].startswith(DPAPI_HEADER) if backend == "dpapi"
                 else synthetic.encode("utf-8") not in base64.b64decode(record["cipherText"]))
        return (S.read_key(keys, "core") == synthetic and sorted(record) == ["cipherText", "createdUtc", "name",
                                                                           "protection"]
                and record["protection"] == S.BACKENDS[backend][0] and path.name == "core" + S.BACKENDS[backend][1]
                and shape and synthetic.encode("utf-8") not in raw and synthetic.encode("utf-16-le") not in raw
                and text.endswith("}\n") and "\r" not in text and S._is_private(keys) and S._is_private(path))

    @check("existing_folder_kept", "a keys folder that already exists keeps its access list or mode")
    def _():
        keys = temporary / "existing-keys"
        keys.mkdir()
        before = _security_text(keys)
        path = S.store(keys, "openalex", synthetic)
        return _security_text(keys) == before and S._is_private(path)

    @check("replace_rules", "a record is replaced only with replace, and only when the old one decrypts")
    def _():
        keys = temporary / "replace-keys"
        path = S.store(keys, "core", synthetic)
        refused = raises(lambda: S.store(keys, "core", synthetic + "-2"), "already exists")
        S.store(keys, "core", synthetic + "-2", replace=True)
        rotated = S.read_key(keys, "core") == synthetic + "-2"
        record = json.loads(path.read_text(encoding="utf-8"))
        cipher = record["cipherText"]
        record["cipherText"] = cipher[:-8] + ("1" if cipher[-8] == "0" else "0") + cipher[-7:]
        rewrite(path, record)
        guarded = raises(lambda: S.store(keys, "core", synthetic, replace=True), "could not decrypt")
        leftovers = [p.name for p in keys.iterdir() if p.name.startswith(".")]
        return refused and rotated and guarded and not leftovers

    @check("bad_records_refused", "a changed, foreign or malformed record is refused without its contents in the error")
    def _():
        keys = temporary / "bad-keys"
        path = S.store(keys, "core", synthetic)
        record = json.loads(path.read_text(encoding="utf-8"))
        junk = DPAPI_HEADER + "00" * 40 if S._backend() == "dpapi" else base64.b64encode(b"\0" * 60).decode("ascii")
        cases = []
        for change, pattern in (({"cipherText": junk}, "could not decrypt"),
                                ({"protection": "AES"}, "another protection"),
                                ({"cipherText": "not hex or base64!"}, "another protection")):
            rewrite(path, dict(record, **change))
            cases.append(raises(lambda: S.read_key(keys, "core"), pattern))
        for broken in ("{", "[1, 2]"):
            rewrite(path, broken)
            cases.append(raises(lambda: S.read_key(keys, "core"), "not a key record"))
        return all(cases) and S.read_key(keys, "absent") is None

    @check("name_bound", "a record renamed to another platform does not decrypt, since systemd-creds binds the name",
           only="systemd")
    def _():
        keys = temporary / "renamed-keys"
        path = S.store(keys, "core", synthetic)
        shutil.copyfile(path, keys / ("openalex" + S.BACKENDS["systemd"][1]))
        return raises(lambda: S.read_key(keys, "openalex"), "could not decrypt") and S.read_key(keys, "core") == synthetic

    @check("names_refused", "a name with a path, capitals, a dot or over 40 characters is refused")
    def _():
        return all(raises(lambda n=n: S.record_path(temporary, n), "lowercase ASCII")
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
        return (raises(lambda: S.store(link, "core", synthetic), "link or junction")
                and raises(lambda: S.store(link / "keys", "core", synthetic), "link or junction")
                and not list(target.iterdir()))

    @check("cli_quiet", "test, list and remove never print a key or its ciphertext; remove needs its confirmation")
    def _():
        keys = temporary / "cli-keys"
        path = S.store(keys, "core", synthetic)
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
                and len(prompts) == 1 and "core" in prompts[0] and S.read_key(keys, "core") == synthetic)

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
        path = S.record_path(keys, "semanticscholar")
        tested = quiet(["test", "--keys", str(keys), "--platform", "semanticscholar"])
        try:
            both = quiet(["test", "--keys", str(keys), "--platform", "core", "--name", "core"])[0]
        except SystemExit as err:
            both = err.code
        return (typed == (0, "RESULT=STORED Semantic Scholar (S2) key in {0}\n".format(path))
                and len(prompts) == 1 and "Semantic Scholar (S2) API key for {0}".format(path) in prompts[0]
                and path.name.startswith("semanticscholar.") and S.read_key(keys, "semanticscholar") == synthetic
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
        with mock.patch.dict(vars(S), {"ROUTER_NAMES": ("ROUTER-FIXTURE.md",)}):
            cases = [S.keys_folder(None, tools, outside) == secrets,
                     S.keys_folder(Path("secrets"), tools, outside) == secrets,
                     S.keys_folder(temporary / "absolute-keys", tools, outside) == temporary / "absolute-keys",
                     S.keys_folder(None, outside, project / "work") == secrets,
                     S.keys_folder(Path("secrets"), outside, project / "work") == secrets,
                     raises(lambda: S.keys_folder(None, outside, outside), "inside a project"),
                     raises(lambda: S.keys_folder(Path("secrets"), outside, outside), "inside a project")]
            if os.name == "nt":
                cases.append(S.keys_folder(Path("\\secrets"), tools, outside) == secrets)
        return all(cases)

    @check("cli_keys_folder", "the project's copy of the script, run from a terminal in another folder, reads and "
                              "names the project's secrets folder with no --keys and with a relative --keys")
    def _():
        project, outside = fixture_project("cli")
        secrets = project / "secrets"
        with mock.patch.dict(vars(S), {"ROUTER_NAMES": ("ROUTER-FIXTURE.md",),
                                         "__file__": str(project / "support_scripts" / "api_keys.py")}), \
                mock.patch.object(Path, "cwd", return_value=outside):
            S.store(secrets, "core", synthetic)
            default = quiet(["test", "--name", "core"])
            relative = quiet(["test", "--keys", "secrets", "--name", "core"])
            listed = quiet(["list"])
        expected = "RESULT=PASS CORE key in {0} decrypts for this user\n".format(S.record_path(secrets, "core"))
        return (default == (0, expected) and relative == (0, expected) and listed[0] == 0
                and str(S.record_path(secrets, "core").name) in listed[1] and not (outside / "secrets").exists())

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
            S.store(keys, "core", synthetic)
            S.read_key(keys, "core")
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
        cipher = json.loads(S.store(keys, "core", synthetic).read_text(encoding="utf-8"))["cipherText"]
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
                and S._dpapi(bytes.fromhex(written), protect=False).decode("utf-16-le") == synthetic)

    results = []
    try:
        try:
            backend = S._backend()
        except S.KeysError:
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
    raise SystemExit(support.main(run_self_test))
