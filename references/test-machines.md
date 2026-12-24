# Test machines

Open when a setup, an installer or another script that changes a machine needs a real run away from the owner's own machine: a throwaway Windows Sandbox or WSL distribution that an agent drives with `wsbctl.py` or `wslctl.py`, with each command's output kept, a processor limit, a console program's prompts answered, screenshots and dialogs.

## Why a throwaway machine

A setup script's real test changes the machine it runs on: environment variables, installed tools, PATH and files in the home folder. Run on the owner's machine, it leaves all of that behind. Windows Sandbox starts from a clean Windows every time and keeps nothing once it stops. A WSL distribution imported from a base image is separate from the owner's own distributions and stops alone. Both scripts hold each command to 2 processors by default, so a test runs beside the owner's work.

## Windows Sandbox

[`scripts/testing/wsbctl.py`](../scripts/testing/wsbctl.py) drives Windows Sandbox through its `wsb` command, which needs Windows 11 Pro, Enterprise or Education, 24H2 or newer, with the Windows Sandbox feature on. One sandbox runs at a time, except on Windows Enterprise multi-session.

- `new` writes a sandbox folder: `<name>.wsb`; `stage\`, which the sandbox reads at `<inside>\stage` and cannot change; `evidence\`, the one folder it can write; and `state\`, the script's records, which the sandbox never sees. The sandbox gets 4096 MB, no GPU, networking, and no audio, video, printer or clipboard. Copy the files under test into `stage\`.
- `start` refuses a setting Windows Sandbox would skip without a word, such as `<VGPU>`, because its element names are case-sensitive; it has no processor setting at all. `wait` returns once commands run as System.
- `exec` runs a command line as System, or as the signed-in user with `--as user`, which is elevated. Its stdout, stderr and exit status come back in `evidence\wsbctl\<run>\`, and `result` reads a run again after a timeout. The command is a line of a batch file, so batch rules apply, such as doubling `%`.
- `connect` opens the sandbox window, which signs the user in, and waits until that session runs commands; when the logon command writes `logon.log` in the evidence folder and ends with the line `logon command finished`, as the one `new` writes does, it also waits until that line comes. `--minimize` then minimizes the window. While a sandbox window is open, `connect` opens no other: a second `wsb connect` opens a second window for the same sandbox, which looks like a second sandbox. `screenshot` captures the desktop in that session as Print Screen does, and the session keeps drawing while its window is minimized. `windows` lists the session's visible windows, where class `#32770` is a dialog box.
- `console` runs a console program in a pseudo console in that session, as a terminal would, so the program finds a real console and asks its questions there. Each step of the steps file waits for its pattern in the output after the previous step's match, then types its reply and Enter. `console.txt` and `console.raw.txt` in the run folder keep what the program printed, and the result names a step whose prompt never came.
- `stop` stops the sandbox, and everything in it is gone. Closing the sandbox window does not stop it: it keeps running, and `wsb list` still shows it.

Three things hold a sandbox test up:

- Smart App Control starts on inside Windows Sandbox even where the host has it off, and it blocks unsigned files. python.org's installer extracts an unsigned `PythonBA.dll`, and the "Bad Image" dialog that follows holds the installer until someone closes it. A script cannot press that dialog's buttons, because a system process shows it; ending the process that hit the error closes it. The master setup therefore takes Python from python.org's package on nuget.org, which needs no installer. So `new` gives the sandbox a logon command that sets Smart App Control's policy value to 0, runs `CiTool.exe -r -json`, which applies it without a restart, and writes the state to `evidence\logon.log`. Without `-json`, CiTool ends with "Press Enter to Continue" and waits on its hidden console for good. [Windows Sandbox .wsb files](windows-sandbox-wsb-files.md) shows that command and how to fix a `.wsb` written by hand that hangs on CiTool. Defender stays on. `--smart-app-control on` keeps it on and only records the state, to see what an owner who has it on meets.
- The sandbox reads mapped folders through a cache that can hide a new run folder for about 10 seconds, and `wsb` then reports success though nothing ran. `exec` waits and runs it again, up to twice, and reports its tries.
- Windows refuses even an administrator a CPU set on the host process behind the sandbox. `exec --cores 2` instead runs the command in a job object inside the sandbox that allows only its last 2 processors, and everything the command starts joins the job: 8 busy processes in it used 1.98 host cores. Work Windows does in its own services, such as the Windows Installer service, is outside the job.

## WSL

[`scripts/testing/wslctl.py`](../scripts/testing/wslctl.py) drives one distribution through `wsl.exe`. Only `create` and `adopt` take its name; every other operation reads it from `wslctl.json` in the distribution folder, so the script never touches the owner's other distributions. It never runs `wsl --shutdown`, which stops every distribution and WSL's virtual machine, and never unregisters a distribution, which deletes its disk. Removing a test distribution with `wsl --unregister <name>` is the owner's call.

- `create` downloads the image when given a web address, checks its SHA-256 against `--sha256` or a `SHA256SUMS` list before anything else, and imports it into `disk\`. It turns off automount and Windows interop in `/etc/wsl.conf`, so the distribution sees no host drive and runs no Windows program, and restarts the distribution to apply that. The empty `/mnt/c` and other drive folders left from the first start are only folders, and WSL's own read-only share of the host's GPU drivers, `/usr/lib/wsl/drivers`, stays. Then it installs `--packages` with apt-get and adds the user commands run as, `tester` by default.
- Ubuntu's base image, `ubuntu-base-<version>-base-amd64.tar.gz` under `https://cdimage.ubuntu.com/ubuntu-base/releases/`, is about 30 MB with a `SHA256SUMS` list beside it, and `--packages python3,ca-certificates` gives it Python and the certificates HTTPS needs.
- `adopt` records an existing throwaway distribution instead.
- `push` copies a host folder's contents, or one file, into a folder under the user's home; a folder that exists is refused unless `--replace`. `pull` copies a path back into a new or empty host folder, and `--exclude` leaves out what matches a tar pattern.
- `run` runs a command line with `sh` as the user, or as root with `--as root`, with stdin empty, and keeps its output in `runs\<run>\`. `--cores 2` holds it to the last 2 processors of WSL's virtual machine with `taskset`: 8 busy processes used 1.99 host cores.
- `stop` stops this distribution only.

## Trying the master setup

- Windows: `new`, copy the skill folder into `stage\` and an answers file into `evidence\`, `start`, `connect --minimize`, then `exec --as user` with `setup.cmd -Detect`, `-Answers` and `-Apply` from `<inside>\stage`, as [Master setup](master-setup.md) describes. The questions a person answers in a console are tried with `console` and `setup.cmd` without arguments, a step for each prompt. When a run stalls, `screenshot` and `windows` show the prompt or dialog holding it. Read the run folders, then `stop`.
- Linux: `create` from Ubuntu's base image with Python, `push` the skill folder, `run` `sh setup.sh --detect`, then `--answers` and `--apply`, `pull` what to keep, then `stop`.

## Commands

Both scripts need Python 3.12 or newer and only the standard library, and run on the Windows host. Each prints one JSON object with `ok` and exits 0 when it worked, 1 when it failed and 2 when it refused its input. `operations` lists every operation with its arguments.

```powershell
python scripts/testing/wsbctl.py new --folder <folder> [--name <name>] [--inside C:\wsb] [--smart-app-control off|on]
python scripts/testing/wsbctl.py start --folder <folder>
python scripts/testing/wsbctl.py connect --folder <folder> --minimize
python scripts/testing/wsbctl.py exec --folder <folder> --as user -- <command line>
python scripts/testing/wsbctl.py console --folder <folder> --steps <steps.json> -- <command line>
python scripts/testing/wsbctl.py screenshot --folder <folder> --out <file.png>
python scripts/testing/wsbctl.py windows --folder <folder>
python scripts/testing/wsbctl.py stop --folder <folder>
python scripts/testing/wslctl.py create --folder <folder> --name <name> --image <address or file> --sums <address or file> --packages python3,ca-certificates
python scripts/testing/wslctl.py push <host folder> --to <folder in home> --replace --folder <folder>
python scripts/testing/wslctl.py run --folder <folder> -- <command line>
python scripts/testing/wslctl.py pull <path in home> --to <new host folder> --folder <folder>
python scripts/testing/wslctl.py stop --folder <folder>
```

Their tests, `scripts/tests/test_wsbctl.py` and `test_wslctl.py`, use stand-ins for `wsb` and `wsl.exe` and run on any system.
