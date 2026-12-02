# Research API keys

Open when the owner gets a free API key for a research platform such as CORE, OpenAlex or Semantic Scholar, storing it encrypted for the current user on Windows or Linux with the key script, letting the study script send it, checking, replacing or removing a key, or choosing where a project keeps its key records.

## Keep keys out of the conversation

A key never passes through chat, a command line, an environment variable an agent sets, a log or a plain file. The owner runs the key script in a terminal of their own and types or pastes the key at its hidden prompt, which shows nothing. The script refuses input that does not come from an interactive terminal, so an agent's shell cannot feed it a key. Ask the owner to store a key; never ask them to send it.

## Where the records live

Keep a project's key records in `secrets/` at the context root, a folder that version control ignores, and add the folder to the ignore file before the first record is stored. The key script and the study script find that folder themselves, whatever folder the terminal is in.

- The context root is the nearest folder holding `AGENTS.md` or `CLAUDE.md` at or above the script's own folder, which finds the project for the project's copy of a script, and otherwise at or above the current folder.
- Without `--keys` the scripts use `<context root>/secrets`. A relative `--keys` is read from the context root, never from the terminal's folder, and an absolute one is used as given. Outside any project, the key script stops unless `--keys` is absolute, and the study script reads only the environment variables.
- Each platform has one record per system: `<platform>.dpapi.json` on Windows and `<platform>.systemd-creds.json` on Linux. The study script reads the `core`, `openalex` and `semanticscholar` records. A record made on one system cannot be read on another, so the owner stores the key again on each system.
- The folder and every folder above it must be plain local folders, not links, junctions or network shares.

Keep the folder out of skills, deliverables, commits, published pages and backups that others read: the encrypted text stays sensitive even though only its owner can decrypt it.

## Store, check and remove a key

The [key script](../scripts/self_improvement/research/studies/api_keys.py) needs Python 3.9 or newer with only the standard library, and Windows, or Linux with `systemd-creds` from systemd 256 or newer.

```text
python scripts/self_improvement/research/studies/api_keys.py store --keys <context root>/secrets --platform semanticscholar
python scripts/self_improvement/research/studies/api_keys.py test --keys <context root>/secrets --platform semanticscholar
python scripts/self_improvement/research/studies/api_keys.py list --keys <context root>/secrets
python scripts/self_improvement/research/studies/api_keys.py store --keys <context root>/secrets --platform core --replace
python scripts/self_improvement/research/studies/api_keys.py remove --keys <context root>/secrets --platform core --confirm-removal
```

Give the owner each command with the interpreter, the script and the keys folder as absolute paths, in the form the project already uses for its commands, and run the project's copy of the script: an editor's terminal often opens in another workspace folder, such as a skill's, and only the project's copy finds the project from there.

`--platform` says whose key it is, and so which record the research scripts read: `core` for CORE, `openalex` for OpenAlex and `semanticscholar` for Semantic Scholar, which also answers to its short name, `s2`. The prompt names the platform and the file it will write, and the result line names the file written. `--name <name>` in place of `--platform` keeps the key of any other platform.

`test` shows only that a record decrypts. To check that each platform accepts its key, run the study script with `--check-keys --keys <context root>/secrets`: it sends one small request to each platform whose key is stored or set, with that key, and prints `PASS`, `FAIL` with the platform's answer, or `no key` for each, exiting with status 1 when one fails.

`store` encrypts the key for the current user and writes the record in one step, so it is never half written. A keys folder that `store` creates opens only for the current user, through an access list that grants only that user on Windows and mode `0700` on Linux, and every record gets the same protection, mode `0600` on Linux; a folder that already exists keeps its own. It replaces a record only with `--replace`, and only after the old record decrypts for this user. `test` decrypts a record and prints `RESULT=PASS` without the key, `list` prints each record's file, name, protection and creation time, and `remove` needs `--confirm-removal`. Nothing prints a key or its encrypted text.

A record is one line of JSON with `name`, `protection`, `createdUtc` and `cipherText`:

- Windows, `WindowsCurrentUserDPAPI`: the key in UTF-16LE, encrypted by the Windows Data Protection API and written in hexadecimal. That is the form Windows PowerShell's `ConvertFrom-SecureString` writes when it is given no key, so PowerShell's `ConvertTo-SecureString` reads a record's `cipherText`, and a `cipherText` that `ConvertFrom-SecureString` wrote reads the same way here ([ConvertFrom-SecureString](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.security/convertfrom-securestring?view=powershell-5.1)).
- Linux, `SystemdUserCredential`: the Base64 credential that `systemd-creds encrypt --user --name=<platform>` writes, with the key passed through a pipe rather than in its arguments ([systemd-creds](https://www.freedesktop.org/software/systemd/man/latest/systemd-creds.html)).

## How the scripts send a key

The study script reads the project's keys folder, or the one `--keys` names. It reads this system's `openalex`, `core` and `semanticscholar` records once each, and sends OpenAlex's key as its `api_key` parameter, CORE's as an `Authorization: Bearer` header and Semantic Scholar's as an `x-api-key` header; no redirect carries either header to another address. A platform with no record falls back to its environment variable, `OPENALEX_API_KEY`, `CORE_API_KEY` or `S2_API_KEY`, when the owner sets one. Another script sends a key with the key script's `read_key(folder, name)`, which returns `None` when the record does not exist.

## What the protection covers

On Windows, DPAPI ties the encryption to the user's logon credentials: typically only the same user on the same computer can decrypt the data ([CryptProtectData](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)). On Linux, a credential for one user is encrypted with AES256-GCM under the host's credential key, and its TPM2 key when the machine has one, with the user's UID and name and the machine ID built into the key, so it decrypts only for that user, unless someone gains higher privileges, and only under the name it was stored with.

The records keep keys out of chat, process arguments, environment dumps, transcripts and plain files. They do not protect a key from a program running as the same user, an agent included, or from an administrator or root, who can decrypt it. Store only keys whose loss costs no more than asking the platform for a new one, such as a free research key.

A record is tied to the user and the computer. A new computer or profile, a password reset by an administrator on Windows, or a new machine ID or credential host key on Linux leaves it unreadable; store the key again with `--replace`. After a suspected leak, ask the platform for a new key and replace the record.

## On other systems

On macOS, and on Linux without systemd 256, the key script stops, and the study script reads each key from its environment variable, which the owner sets in their own shell profile.

## Free research keys

- CORE: the owner registers through [CORE's API form](https://core.ac.uk/services/api#form). Without a key, CORE allows 100 tokens a day and at most 10 a minute, and serves no full texts; a registered personal key allows 1,000 tokens a day and at most 25 a minute, and an academic one 5,000 a day and at most 10 a minute. A simple query costs one token, a heavier one three to five, and a download through the API more. CORE asks that a key stay private to the user who registered it ([CORE API v3](https://api.core.ac.uk/docs/v3)).
- OpenAlex: a free key raises the daily budget and belongs to a verified email address, as [Research store](research-store.md#fetch-related-studies) describes.
- Semantic Scholar, whose API calls itself S2: the owner asks for a key through [Semantic Scholar's API page](https://www.semanticscholar.org/product/api). Callers without a key share one limit among them all; a key gets one request a second across all endpoints, which the study script keeps by starting its Semantic Scholar requests 1.1 seconds apart, and the key goes in the `x-api-key` header ([API tutorial](https://www.semanticscholar.org/product/api/tutorial)). Store it as the `semanticscholar` record.
