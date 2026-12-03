# Windows Sandbox .wsb files

Open when writing, checking or fixing the `.wsb` file of a test sandbox by hand: the settings Windows Sandbox reads, its mapped folders, the XML of its logon command, and a logon command that turns Smart App Control off, hangs on CiTool, or runs without `wsbctl.py connect` waiting for it.

## What Windows Sandbox reads

A `.wsb` file is XML with one `<Configuration>` element. Windows Sandbox matches each element name by case and skips a name it does not know without a word, so `<VGPU>Disable</VGPU>` leaves the GPU on, and it has no processor setting. `wsbctl.py start` reads the file first and refuses such a name; [Test machines](test-machines.md) shows the file `wsbctl.py new` writes.

- `MappedFolders` holds a `MappedFolder` for each shared host folder: `HostFolder`, which must exist or the sandbox does not start, `SandboxFolder`, its path inside the sandbox, and `ReadOnly`. `wsbctl.py` also refuses a sandbox path with spaces, and keeps its run folders in the first writable one.
- `LogonCommand` holds one `Command`, which Windows Sandbox runs as the sandbox user, an administrator, once that user signs in. `wsbctl.py connect` signs the user in by opening the sandbox window.

## The logon command's text

The command is the text of an XML element, so `&`, `<` and `>` in it are written `&amp;`, `&lt;` and `&gt;`: PowerShell's `2>&1` becomes `2&gt;&amp;1`. A PowerShell command is one line, `powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "..."`, with its statements joined by `;` and a space, and only single quotes inside the double quotes.

## Smart App Control inside the sandbox

Smart App Control starts on inside Windows Sandbox even where the host has it off, and it blocks unsigned files, such as the `PythonBA.dll` that python.org's installer extracts. To turn it off inside the sandbox only, the logon command sets `VerifiedAndReputablePolicyState` under `HKLM\SYSTEM\CurrentControlSet\Control\CI\Policy` to 0 with `reg.exe add`, then runs `CiTool.exe -r -json`, which applies the policy without a restart.

`CiTool.exe -r` without `-json` ends with "Press Enter to Continue" and waits for a key. Started hidden, it waits for good: nothing can press a key on a console nobody sees, so `Start-Process -Wait` never returns and the logon command never finishes. `-json` skips the prompt.

## Fixing a logon command that hangs on CiTool

The smallest fix adds `-json` and changes nothing else:

```powershell
# hangs: CiTool waits for Enter on a console nobody sees
$p = Start-Process -FilePath $ci -ArgumentList '-r' -Wait -PassThru -WindowStyle Hidden
# returns once CiTool ends
$p = Start-Process -FilePath $ci -ArgumentList '-r','-json' -Wait -PassThru -WindowStyle Hidden
```

A bounded wait also ends a CiTool that hangs for any other reason: start it without `-Wait`, read `$p.Handle` so its exit code stays readable, and give it 60 seconds, as the command below does.

## The logon command wsbctl.py new writes

`wsbctl.py connect` waits for a logon command only when the command writes `logon.log` in the sandbox path of the first writable mapped folder and ends by writing the line `logon command finished`. Then it waits up to `--timeout` seconds for that last line, returns the log's lines, and fails when the line never comes. A logon command without that line runs unwatched: `connect` returns once the session runs commands, even while the logon command still hangs.

`new` writes this command, shown here one statement per line, with `<evidence>` standing for the writable folder's path inside the sandbox, such as `C:\wsb\evidence`. In the file the statements are joined by `;` and a space inside `powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "..."`:

```powershell
$log = '<evidence>\logon.log'
('logon ' + (Get-Date -Format s)) | Out-File -FilePath $log -Encoding UTF8
reg.exe add 'HKLM\SYSTEM\CurrentControlSet\Control\CI\Policy' /v VerifiedAndReputablePolicyState /t REG_DWORD /d 0 /f | Out-File -FilePath $log -Append -Encoding UTF8
$p = Start-Process -FilePath (Join-Path $env:windir 'System32\CiTool.exe') -ArgumentList '-r','-json' -PassThru -WindowStyle Hidden
$null = $p.Handle
if ($p.WaitForExit(60000)) { ('CiTool exit ' + $p.ExitCode) | Out-File -FilePath $log -Append -Encoding UTF8 } else { $p.Kill(); 'CiTool did not finish within 60 seconds and was ended' | Out-File -FilePath $log -Append -Encoding UTF8 }
('Smart App Control state ' + (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy').VerifiedAndReputablePolicyState) | Out-File -FilePath $log -Append -Encoding UTF8
'logon command finished' | Out-File -FilePath $log -Append -Encoding UTF8
```

With `--smart-app-control on`, `new` leaves out the `reg.exe` and CiTool statements, and the command only records the state. For a sandbox folder written by hand, or by an earlier `wsbctl.py`, replace only the text of its `Command` element with this command, setting `<evidence>` to the path its writable mapped folder has inside the sandbox.

## Checking a .wsb before starting it

1. Parse its logon command with PowerShell's parser, which runs nothing; a count of 0 means no syntax errors:

   ```powershell
   [xml]$wsb = Get-Content -LiteralPath '<file.wsb>' -Raw -Encoding UTF8
   $command = $wsb.Configuration.LogonCommand.Command
   $start = $command.IndexOf('-Command "') + '-Command "'.Length
   $script = $command.Substring($start, $command.Length - $start - 1)
   $tokens = $null; $errors = $null
   [void][System.Management.Automation.Language.Parser]::ParseInput($script, [ref]$tokens, [ref]$errors)
   @($errors).Count
   ```

2. `wsbctl.py start` checks the names, the memory and the mapped folders before the sandbox starts.
3. After `connect`, `logon.log` in the evidence folder ends with `CiTool exit 0`, `Smart App Control state 0` and `logon command finished`.
