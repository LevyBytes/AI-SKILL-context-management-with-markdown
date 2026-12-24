# Recycling

Open before removing, replacing or renaming a file in any project root, when restoring or checking a recycled file, or when checking that no route still names one.

## The rule

A file leaves a project by recycling, never by deletion. The agent moves it into the current task folder and records its SHA-256, so the owner can check it, restore it or delete it by hand. Only the owner deletes recycled files.

- The task folder is `<work root>/<yyyyMMddHHmm>_<subject>/`, under the work root that `context.work_root` declares, `work` in the manifest templates. Setup creates the work root.
- The file goes to `recycle/<root folder name>/<path relative to that root>` in the task folder. The root folder's name keeps a file from a source root or an auxiliary root apart from one in the context root.
- `recycle/recycle.sha256` lists `<sha256>  <path inside recycle/>` for each recycled file, one line each, with LF line endings, in the format `sha256sum -c` reads from inside `recycle/`.
- In the same change, update every route, link, catalog entry and manifest declaration that named the file.
- Leave no trace of the removal in the project: no old names, aliases, lines left as comments or "moved to" notes. The task's checkpoint says what was recycled and why.
- A link or junction is not recycled, because moving it would not keep what it points to. Change the manifest's `skill_links` or `skill_sources`, or remove the link by hand.

Never recycle from a folder that holds keys, passphrases or credentials; leave such a folder alone unless the owner says otherwise.

## The script

[`scripts/recycle.py`](../scripts/recycle.py) needs Python 3.12 or newer and only the standard library. It starts no process, and it writes only inside the task folder and to the paths it moves.

- `move --root <root> --task <task folder> <path>...` prints the plan. With `--apply` it moves each file or folder, hashes what it moved again and adds the hash lines. One refused path stops the whole call with nothing moved: a path outside the root, the root itself, a path inside the task folder, a missing path, a link or junction, a folder that holds one, paths that overlap, or a target that already exists in the recycle folder.
- `verify --task <task folder>` hashes every listed file again and reports changed, missing and unlisted files.
- `scripts/tests/test_recycle.py` runs its checks on sample files.

## The lint

[`scripts/lints/custom_lint_recycle.py`](../scripts/lints/custom_lint_recycle.py) checks what `recycle.py` cannot: that nothing in the project still names a recycled file. It needs Python 3.12 or newer and only the standard library, and it starts no process.

- `--root <context root> [--work-root work] [--also-root <root>]... [--exclude <folder name>]...` runs `recycle.py verify` on every task folder's recycle folder, then searches the project's text files for each recycled path, written as a path or as a Markdown link that leads to it. Each finding is a file and line to fix: a stale route, link, catalog entry or note about the removal.
- A recycled path that exists again at its old place, restored or replaced, is not reported. The work root is not searched, because task folders and checkpoints name recycled files on purpose.
- Folders named `cert`, `certs`, `secrets`, `keys`, `.ssh` or `.gnupg`, and any `--exclude` name, are skipped and never read, and so are links, junctions, `.git` and package folders.
- Exit status 0 means no problems, 1 a problem and 2 refused input. `scripts/tests/test_custom_lint_recycle.py` runs its checks on sample files.

To restore a file, move it back from the recycle folder, remove its line from `recycle.sha256` and restore the routes that named it.
