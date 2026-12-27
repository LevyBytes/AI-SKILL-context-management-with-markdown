<#
.SYNOPSIS
Start the context management setup on Windows: path variables, Python 3.12 or newer and its venv, then setup.py.

.DESCRIPTION
setup.cmd runs this script, because a double-clicked .ps1 opens in Notepad. It sets DEVROOT, DEVSKILLS, DEVTOOLS and
RESEARCH, asks which venv runs the tools: an existing one the owner names, saved in DEVTOOLS\cm-setup\tools-venv.txt, or
DEVTOOLS\Python\venvs\cm, which it makes after finding Python 3.12 or newer or installing Python 3.14 into
DEVTOOLS\Python\Python314. Then it runs scripts\install\setup.py with that venv for everything else.

In a console it asks each question there, and Enter takes the suggested answer. An agent's shell takes no input, so an
agent runs setup.cmd -Detect to list candidates. To run Python during -Detect or -Maintain, give the approved
absolute executable path with -InspectionPython. The agent asks the owner in chat, writes the answers to JSON and runs
setup.cmd -Answers <file> -Apply. The same file then goes to setup.py, which may print its own questions as a second
round. A question that applies and has no answer stops setup before anything is written.

The variables are written at system scope through one elevated PowerShell, which shows one UAC prompt, or for this user
only when the variable_scope answer is user. System scope is suggested only when this account can approve a UAC prompt;
in a console, a declined prompt offers user scope instead. Python comes from python.org's package on nuget.org: its
SHA-512 must match nuget.org's record, its tools folder, a whole Python, is unpacked into the Python folder, and
python.exe must carry the Python Software Foundation's signature. No installer runs, so nothing changes outside that
folder and Smart App Control finds no unsigned installer file to block. Nothing is added to PATH here.

Before anything is written it checks what the plan needs: Windows PowerShell 5.1 or newer, free space on each drive
it writes to, nuget.org when Python is to be installed, and that the Python and venv folders are empty or setup's own.
-Detect reports candidates without launching Python. Checks of download hosts wait for the plan.

.EXAMPLE
setup.cmd
setup.cmd -Detect
setup.cmd -Answers answers.json -Apply
#>
#Requires -Version 5.1
[CmdletBinding()]
param(
    [switch]$Detect,
    [switch]$Maintain,
    [string]$InspectionPython,
    [switch]$Optional,
    [string]$Answers,
    [switch]$Apply,
    [switch]$SelfTest,
    [string]$Work
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$SkillRoot = $PSScriptRoot
$SetupPy = Join-Path $SkillRoot 'scripts\install\setup.py'
$VariableNames = @('DEVROOT', 'DEVSKILLS', 'DEVTOOLS', 'RESEARCH')
$VariableList = 'DEVROOT, DEVSKILLS, DEVTOOLS and RESEARCH'
$PythonSeries = '3.14'
# python.org publishes each Windows release to nuget.org as the package "python", whose tools folder is a whole Python.
$PythonIndex = 'https://api.nuget.org/v3-flatcontainer/python/index.json'
$PythonRegistration = 'https://api.nuget.org/v3/registration5-semver1/python/'
$PythonSigner = 'Python Software Foundation'
# Prints Python's major and minor version on two lines. It holds no double quote, because Windows PowerShell 5.1 passes
# double quotes inside an argument to a program without escaping them, which would break the code Python receives.
$PythonProbe = 'import sys; print(sys.version_info[0]); print(sys.version_info[1])'
$PythonRoomBytes = 800MB  # the package, the unpacked Python and room to spare
$VenvRoomBytes = 200MB

class SetupStop : System.Exception {
    SetupStop([string]$Message) : base($Message) {}
}

function Write-Line([string]$Text = '') { [Console]::Out.WriteLine($Text) }

# ------------------------------------------------------------------ pure decisions

function Test-FolderAnswer([string]$Path) {
    # Returns $null for a usable folder, or the reason it is refused.
    if ([string]::IsNullOrWhiteSpace($Path)) { return 'the folder is empty' }
    if ($Path.Contains('"')) { return 'the folder must not hold a quote' }
    if (-not ($Path -match '^[A-Za-z]:\\' -or $Path.StartsWith('\\'))) { return 'the folder must be an absolute path' }
    $trimmed = $Path.TrimEnd('\')
    if ($trimmed -match '^[A-Za-z]:$') { return 'a drive root is not a folder for this' }
    foreach ($system in @($env:windir, $env:ProgramFiles, ${env:ProgramFiles(x86)})) {
        if ($system -and ($trimmed -eq $system -or $trimmed.StartsWith($system + '\', [StringComparison]::OrdinalIgnoreCase))) {
            return "the folder must not be inside $system"
        }
    }
    return $null
}

function Get-SuggestedDrive([object[]]$Drives, [string]$SystemDrive) {
    # The first fixed drive other than the system drive with 5 GB free, else the system drive.
    $other = @($Drives | Where-Object { $_.DeviceID -ne $SystemDrive -and $_.FreeSpace -ge 5GB } | Sort-Object DeviceID)
    if ($other.Count -gt 0) { return $other[0].DeviceID }
    return $SystemDrive
}

function Get-Suggestion([string]$Name, [hashtable]$Chosen, [string]$Drive) {
    switch ($Name) {
        'DEVROOT' { return "$Drive\dev" }
        'DEVSKILLS' {
            $root = $Chosen['DEVROOT']
            if (-not $root) { $root = "$Drive\dev" }
            return "$root\SKILLS"
        }
        'DEVTOOLS' {
            if ($Chosen['DEVROOT']) {
                $local = Join-Path $Chosen['DEVROOT'] 'tools'
                if (Get-ChildItem -LiteralPath $local -Force -ErrorAction SilentlyContinue | Select-Object -First 1) { return $local }
            }
            return "$Drive\tools"
        }
        'RESEARCH' {
            $root = $Chosen['DEVROOT']
            if (-not $root) { $root = "$Drive\dev" }
            return "$root\RESEARCH"
        }
    }
    throw "unknown variable $Name"
}

function Get-ScopeAnswer([hashtable]$AnswerTable, [string[]]$Asked) {
    # Where the other variables were set already, an older file names no scope: the account's own needs no UAC prompt.
    if ($AnswerTable.ContainsKey('variable_scope')) { return ([string]$AnswerTable['variable_scope']).Trim().ToLower() }
    if (($Asked -join ',') -eq 'RESEARCH') { return 'user' }
    throw [SetupStop]::new('no answer for variable_scope')
}

function Get-FolderAnswer([string]$Name, [hashtable]$AnswerTable, [string]$Suggested) {
    # An answers file from before RESEARCH was asked still works: it gets the usual folder, and the plan says so.
    if ($AnswerTable.ContainsKey($Name)) { return Resolve-FolderAnswer $Name $AnswerTable[$Name] $Suggested }
    if ($Name -eq 'RESEARCH') { return $Suggested }
    throw [SetupStop]::new("no answer for $Name; run setup.cmd -Detect for the questions")
}

function Resolve-FolderAnswer([string]$Name, $Raw, [string]$Suggested) {
    $text = ([string]$Raw).Trim()
    if ($text -match '^(y|yes)$') { return $Suggested }
    if ($text -match '^(n|no)$') { throw [SetupStop]::new("$Name declined: setup cannot go on without $VariableList") }
    $reason = Test-FolderAnswer $text
    if ($reason) { throw [SetupStop]::new("${Name}: $reason ($text)") }
    return $text
}

function Resolve-PythonAnswer($Raw, [string]$DefaultFolder) {
    # y, n, {"folder": ...} or {"existing": ...}; returns a hashtable with Action and Path.
    if ($Raw -is [System.Management.Automation.PSCustomObject]) {
        $names = @($Raw.PSObject.Properties.Name)
        if ($names.Count -eq 1 -and $names[0] -eq 'folder') {
            $reason = Test-FolderAnswer ([string]$Raw.folder)
            if ($reason) { throw [SetupStop]::new("python folder: $reason") }
            return @{ Action = 'install'; Path = [string]$Raw.folder }
        }
        if ($names.Count -eq 1 -and $names[0] -eq 'existing') { return @{ Action = 'existing'; Path = [string]$Raw.existing } }
        throw [SetupStop]::new('the python answer object holds only folder or existing')
    }
    $text = ([string]$Raw).Trim()
    if ($text -match '^(y|yes)$') { return @{ Action = 'install'; Path = $DefaultFolder } }
    if ($text -match '^(n|no)$') { throw [SetupStop]::new('setup needs Python 3.12 or newer; install it, or give its python.exe') }
    throw [SetupStop]::new("the python answer is y, n, {`"folder`": ...} or {`"existing`": ...}, not $text")
}

function Select-PythonVersion([string[]]$Versions, [string]$Series) {
    # The newest release of one series in nuget.org's version list; previews such as 3.14.0-a1 are left out.
    $pattern = '^' + [regex]::Escape($Series) + '\.(\d+)$'
    $found = @($Versions | Where-Object { $_ -match $pattern } | Sort-Object { [int]($_.Split('.')[-1]) } -Descending)
    if ($found.Count -eq 0) { return $null }
    return $found[0]
}

function Get-PackageHash($CatalogEntry) {
    # The SHA-512 nuget.org recorded for a package, in hexadecimal, from its catalog entry; $null without one.
    if (-not $CatalogEntry -or -not $CatalogEntry.PSObject.Properties['packageHash'] -or -not $CatalogEntry.PSObject.Properties['packageHashAlgorithm']) { return $null }
    if ($CatalogEntry.packageHashAlgorithm -ne 'SHA512' -or -not $CatalogEntry.packageHash) { return $null }
    return ([BitConverter]::ToString([Convert]::FromBase64String([string]$CatalogEntry.packageHash)) -replace '-', '').ToLowerInvariant()
}

function Expand-PythonPackage([string]$Package, [string]$Folder) {
    # Unpacks the package's tools folder, which is the whole Python, into $Folder. Nothing else in the zip is written,
    # names are decoded as NuGet stores them, and an entry that would land outside $Folder stops setup.
    Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
    $root = [IO.Path]::GetFullPath($Folder).TrimEnd('\') + '\'
    $zip = [IO.Compression.ZipFile]::OpenRead($Package)
    try {
        foreach ($entry in $zip.Entries) {
            $name = [Uri]::UnescapeDataString($entry.FullName).Replace('/', '\')
            if (-not $name.StartsWith('tools\', [StringComparison]::OrdinalIgnoreCase) -or $name.EndsWith('\')) { continue }
            $target = [IO.Path]::GetFullPath($root + $name.Substring(6))
            if (-not $target.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) {
                throw [SetupStop]::new("the Python package holds a path outside its folder: $($entry.FullName)")
            }
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target, $true)
        }
    } finally { $zip.Dispose() }
}

function Get-ElevationState([string[]]$GroupSids) {
    # From the token's group SIDs: a high or system integrity label means elevated; the Administrators group, enabled
    # or deny-only, means this account can approve a UAC prompt; otherwise system scope needs another account.
    if ($GroupSids -contains 'S-1-16-12288' -or $GroupSids -contains 'S-1-16-16384') { return 'elevated' }
    if ($GroupSids -contains 'S-1-5-32-544') { return 'can-elevate' }
    return 'standard'
}

function Get-ScopeSuggestion([string]$Elevation) {
    if ($Elevation -eq 'standard') { return 'user' }
    return 'system'
}

function Test-Room($FreeBytes, [long]$NeedBytes) {
    # $null free space (a network drive, say) is not checked.
    return ($null -eq $FreeBytes) -or ([long]$FreeBytes -ge $NeedBytes)
}

function Get-RoomProblems([object[]]$Wants, [scriptblock]$Free) {
    # Adds up what each folder needs per drive and names each drive with too little free space; $Free reads a folder's.
    $drives = [ordered]@{}
    foreach ($want in $Wants) {
        $root = ([IO.Path]::GetPathRoot($want.Path)).ToUpperInvariant()
        if (-not $drives.Contains($root)) { $drives[$root] = [pscustomobject]@{ Path = $want.Path; Need = [long]0; What = New-Object System.Collections.Generic.List[string] } }
        $drives[$root].Need += $want.Bytes
        $drives[$root].What.Add($want.What)
    }
    foreach ($entry in $drives.Values) {
        $freeBytes = & $Free $entry.Path
        if (-not (Test-Room $freeBytes $entry.Need)) {
            "the drive of $($entry.Path) has $([math]::Round($freeBytes / 1MB)) MB free; $($entry.What -join ' and ') need about $([math]::Round($entry.Need / 1MB)) MB"
        }
    }
}

function Get-TargetProblem([string]$Folder, [string]$What, [string]$Marker) {
    # Why setup cannot install into a folder: it is a file, or it holds files that are not setup's own ($Marker).
    if (-not (Test-Path -LiteralPath $Folder)) { return $null }
    if (-not (Test-Path -LiteralPath $Folder -PathType Container)) { return "$What $Folder is a file, not a folder" }
    if ($Marker -and (Test-Path -LiteralPath (Join-Path $Folder $Marker))) { return $null }
    if (@(Get-ChildItem -LiteralPath $Folder -Force -ErrorAction SilentlyContinue).Count -eq 0) { return $null }
    return "$What $Folder already holds other files; empty it or choose another folder"
}

function Get-SmartAppControlState {
    try {
        $value = (Get-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy' -Name 'VerifiedAndReputablePolicyState' -ErrorAction Stop).VerifiedAndReputablePolicyState
        switch ($value) { 0 { return 'off' } 1 { return 'on' } 2 { return 'evaluation' } }
    } catch { }
    return 'unknown'
}

# ------------------------------------------------------------------ finding things

function Get-VariableState {
    $state = [ordered]@{}
    foreach ($name in $VariableNames) {
        $machine = [Environment]::GetEnvironmentVariable($name, 'Machine')
        $user = [Environment]::GetEnvironmentVariable($name, 'User')
        $value = $user
        if (-not $value) { $value = $machine }
        $state[$name] = [pscustomobject]@{ Machine = $machine; User = $user; Value = $value; Conflict = [bool]($machine -and $user -and $machine -ne $user) }
    }
    return $state
}

function Get-GroupSids {
    # whoami lists the token's groups, deny-only ones included; the SID column reads the same in every language.
    try {
        $rows = & "$env:windir\System32\whoami.exe" /groups /fo csv /nh 2>$null | ConvertFrom-Csv -Header 'Name', 'Type', 'Sid', 'Attributes'
        return @($rows | ForEach-Object { [string]$_.Sid })
    } catch { return @() }
}

function Get-FreeBytes([string]$Path) {
    # Free bytes on the drive that holds the path, or $null when it cannot be read, such as on a network path.
    try {
        $root = [IO.Path]::GetPathRoot($Path)
        if (-not $root -or $root.StartsWith('\\')) { return $null }
        return ([IO.DriveInfo]::new($root)).AvailableFreeSpace
    } catch { return $null }
}

function Test-Reachable([string]$Url) {
    # $null when the host answers with any HTTP status, else the reason it does not.
    try {
        Invoke-WebRequest -Uri $Url -Method Head -UseBasicParsing -TimeoutSec 15 | Out-Null
        return $null
    } catch [System.Net.WebException] {
        if ($_.Exception.Response) { return $null }
        return $_.Exception.Message
    } catch { return $_.Exception.Message }
}

function Test-PythonExe([string]$Path) {
    # The version of a python.exe that runs and is 3.12 or newer, else $null. The Store alias in WindowsApps is skipped.
    if (-not $Path -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
    if ($Path -like '*\WindowsApps\*') { return $null }
    try {
        $version = @(& $Path -X utf8 -I -B -c $PythonProbe 2>$null) -join '.'
        if ($LASTEXITCODE -eq 0 -and $version -match '^3\.(\d+)$' -and [int]$Matches[1] -ge 12) { return $version }
    } catch { }
    return $null
}

function Get-PythonCandidates([string]$Tools, [string]$Root) {
    $candidates = New-Object System.Collections.Generic.List[string]
    foreach ($base in @($Root, $Tools)) {
        if (-not $base) { continue }
        Get-ChildItem -LiteralPath (Join-Path $base 'Python') -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending | ForEach-Object { $candidates.Add((Join-Path $_.FullName 'python.exe')) }
    }
    foreach ($hive in @('HKCU:', 'HKLM:')) {
        Get-ChildItem -Path "$hive\Software\Python\PythonCore" -ErrorAction SilentlyContinue | Sort-Object PSChildName -Descending | ForEach-Object {
            $install = Get-ItemProperty -Path (Join-Path $_.PSPath 'InstallPath') -ErrorAction SilentlyContinue
            if ($install -and $install.PSObject.Properties['ExecutablePath']) { $candidates.Add([string]$install.ExecutablePath) }
        }
    }
    Get-Command python.exe -All -ErrorAction SilentlyContinue | ForEach-Object { $candidates.Add($_.Source) }
    $candidates | Where-Object { $_ -notlike '*\WindowsApps\*' -and (Test-Path -LiteralPath $_ -PathType Leaf) } | Select-Object -Unique
}

function Find-Python([string]$Tools) {
    foreach ($candidate in (Get-PythonCandidates $Tools '')) {
        if (Test-PythonExe $candidate) { return $candidate }
    }
    return $null
}

function Get-ToolsVenv([string]$Tools, [switch]$Inspect) {
    # The tools' venv: the existing one the owner chose, saved in DEVTOOLS\cm-setup\tools-venv.txt, while its
    # python.exe still runs Python 3.12 or newer; else DEVTOOLS\Python\venvs\cm. setup.py reads the same file.
    $saved = Join-Path $Tools 'cm-setup\tools-venv.txt'
    if (Test-Path -LiteralPath $saved -PathType Leaf) {
        $folder = ([string](Get-Content -LiteralPath $saved -Raw -Encoding UTF8)).Trim()
        if ($folder -and [IO.Path]::IsPathRooted($folder) -and ($Inspect -or (Test-PythonExe (Join-Path $folder 'Scripts\python.exe')))) { return $folder }
    }
    return (Join-Path $Tools 'Python\venvs\cm')
}

function Get-InspectionPython([string]$Path) {
    if (-not $Path) { return $null }
    if ($Path -notmatch '^(?:[A-Za-z]:\\|\\\\)' -or -not (Test-PythonExe $Path)) {
        throw [SetupStop]::new('-InspectionPython requires an approved absolute path to Python 3.12 or newer.')
    }
    return $Path
}

function Resolve-VenvAnswer([string]$Reply) {
    # Enter, y or n: make the default venv ($null). A folder: an existing venv whose python.exe is 3.12 or newer.
    $text = $Reply.Trim().Trim('"')
    if ($text -eq '' -or $text -match '^(y|yes|n|no)$') { return $null }
    if (-not [IO.Path]::IsPathRooted($text)) { throw [SetupStop]::new("tools_venv must be an absolute folder: $text") }
    if (-not (Test-Path -LiteralPath (Join-Path $text 'pyvenv.cfg') -PathType Leaf) -or -not (Test-PythonExe (Join-Path $text 'Scripts\python.exe'))) {
        throw [SetupStop]::new("tools_venv: $text holds no venv of Python 3.12 or newer; give a venv's folder, or Enter to make one")
    }
    return $text
}

# ------------------------------------------------------------------ questions

function Get-BootstrapQuestions($State, [hashtable]$Chosen, [string]$Drive, [bool]$NeedPython, [string]$DefaultPythonFolder, [string]$Elevation = 'can-elevate', [string]$MissingVenv = '') {
    $questions = New-Object System.Collections.Generic.List[object]
    $missing = @($VariableNames | Where-Object { -not $State[$_].Value -or $State[$_].Conflict })
    foreach ($name in $missing) {
        $purpose = @{ DEVROOT = 'the folder for projects and development files'; DEVSKILLS = 'the folder that keeps your skills'; DEVTOOLS = 'the folder for tools such as Python, VS Code and Codex'; RESEARCH = 'the research store every project shares' }[$name]
        $text = "$name, $purpose"
        if ($State[$name].Conflict) { $text += " (now $($State[$name].User) for you and $($State[$name].Machine) for the system)" }
        $questions.Add([pscustomobject]@{ id = $name; text = $text; suggested = (Get-Suggestion $name $Chosen $Drive); answers = 'y, n or a folder' })
    }
    if ($missing.Count -gt 0) {
        $text = 'Set the variables for the whole system (one UAC prompt) or for your account only?'
        if ($Elevation -eq 'standard') { $text += ' This account cannot approve a UAC prompt, so system scope would need an administrator to sign in.' }
        $questions.Add([pscustomobject]@{ id = 'variable_scope'; text = $text; suggested = (Get-ScopeSuggestion $Elevation); answers = 'system or user' })
    }
    if ($MissingVenv) {
        $questions.Add([pscustomobject]@{ id = 'tools_venv'; text = "Which venv should run the context tools? Enter makes $MissingVenv; or give an existing venv's folder."; suggested = 'y'; answers = "y to make $MissingVenv, or an existing venv's folder" })
    }
    if ($NeedPython) {
        $questions.Add([pscustomobject]@{ id = 'python'; text = "Python 3.12 or newer was not found. Install Python $PythonSeries into ${DefaultPythonFolder}?"; suggested = 'y'; answers = 'y, n, {"folder": <folder>} or {"existing": <python.exe>}; not needed when tools_venv names an existing venv' })
    }
    return $questions
}

function Read-Answer([string]$Text, [string]$Hint) {
    Write-Line ''
    Write-Line $Text
    return (Read-Host -Prompt "$Hint").Trim()
}

# ------------------------------------------------------------------ doing it

function Set-PathVariables([hashtable]$Values, [string]$Scope) {
    foreach ($name in $VariableNames) { New-Item -ItemType Directory -Force -Path $Values[$name] | Out-Null }
    if ($Scope -eq 'system') {
        $lines = foreach ($name in $VariableNames) {
            "[Environment]::SetEnvironmentVariable('$name', '$($Values[$name].Replace("'", "''"))', 'Machine')"
        }
        $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes(($lines -join '; ')))
        try {
            $process = Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile', '-NonInteractive', '-EncodedCommand', $encoded) -Verb RunAs -WindowStyle Hidden -Wait -PassThru
        } catch {
            throw [SetupStop]::new('the UAC prompt was declined or is not available; answer variable_scope with user to set them for your account only')
        }
        if ($process.ExitCode -ne 0) { throw [SetupStop]::new("setting the system variables failed with exit status $($process.ExitCode)") }
        foreach ($name in $VariableNames) {
            if ([Environment]::GetEnvironmentVariable($name, 'Machine') -ne $Values[$name]) { throw [SetupStop]::new("$name was not set at system scope") }
            if ([Environment]::GetEnvironmentVariable($name, 'User')) {
                Write-Line "  Note: a user variable $name also exists and hides the system one for you; it was left as it is."
            }
        }
    } else {
        foreach ($name in $VariableNames) { [Environment]::SetEnvironmentVariable($name, $Values[$name], 'User') }
    }
    foreach ($name in $VariableNames) { Set-Item -Path "Env:$name" -Value $Values[$name] }
}

function Install-Python([string]$Folder, [string]$Downloads) {
    # python.org's package on nuget.org: the newest release of the series, checked against the SHA-512 nuget.org records
    # before it is unpacked, then python.exe's signature. No installer runs.
    $index = Invoke-RestMethod -Uri $PythonIndex -UseBasicParsing
    $version = Select-PythonVersion @($index.versions) $PythonSeries
    if (-not $version) { throw [SetupStop]::new("nuget.org lists no Python $PythonSeries release at $PythonIndex") }
    $leaf = Invoke-RestMethod -Uri "$PythonRegistration$version.json" -UseBasicParsing
    $expected = Get-PackageHash (Invoke-RestMethod -Uri $leaf.catalogEntry -UseBasicParsing)
    if (-not $expected) { throw [SetupStop]::new("nuget.org records no SHA-512 for Python $version, so it was not downloaded") }
    New-Item -ItemType Directory -Force -Path $Downloads | Out-Null
    $package = Join-Path $Downloads "python.$version.nupkg"
    Write-Line "  Downloading Python $version"
    Invoke-WebRequest -Uri $leaf.packageContent -OutFile $package -UseBasicParsing
    if ((Get-FileHash -LiteralPath $package -Algorithm SHA512).Hash.ToLowerInvariant() -ne $expected) {
        Remove-Item -LiteralPath $package -Force
        throw [SetupStop]::new("the Python package's SHA-512 does not match nuget.org's record, so it was deleted")
    }
    Expand-PythonPackage $package $Folder
    Remove-Item -LiteralPath $package -Force -ErrorAction SilentlyContinue
    $python = Join-Path $Folder 'python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw [SetupStop]::new("the Python $version package held no tools\python.exe") }
    $signature = Get-AuthenticodeSignature -LiteralPath $python
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notlike "*$PythonSigner*") {
        Remove-Item -LiteralPath $Folder -Recurse -Force -ErrorAction SilentlyContinue
        throw [SetupStop]::new("python.exe from the package has no valid $PythonSigner signature, so the folder setup unpacked was removed")
    }
    if (-not (Test-PythonExe $python)) { throw [SetupStop]::new("Python $version was unpacked into $Folder, but $python does not run") }
    return $python
}

function ConvertTo-NativeArgument([string]$Value) {
    # Quotes one argument as Windows programs split their command line: backslashes before a quote are doubled.
    if ($Value -and $Value -notmatch '[\s"]') { return $Value }
    $escaped = [regex]::Replace($Value, '(\\*)"', [Text.RegularExpressions.MatchEvaluator] { param($m) ($m.Groups[1].Value * 2) + '\"' })
    $escaped = [regex]::Replace($escaped, '(\\+)$', [Text.RegularExpressions.MatchEvaluator] { param($m) $m.Groups[1].Value * 2 })
    return '"' + $escaped + '"'
}

function Invoke-Native([string]$File, [string[]]$Arguments) {
    # Runs a program on this console's own input and output and returns its exit code. Called with &, a program's
    # output would become the calling function's result instead of reaching stdout, and its exit code would be lost.
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $File
    $info.Arguments = (@($Arguments | ForEach-Object { ConvertTo-NativeArgument $_ }) -join ' ')
    $info.UseShellExecute = $false
    [Console]::Out.Flush()
    $process = [System.Diagnostics.Process]::Start($info)
    $process.WaitForExit()
    return [int]$process.ExitCode
}

function New-Venv([string]$Python, [string]$Venv) {
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Venv) | Out-Null
    $status = Invoke-Native $Python @('-m', 'venv', $Venv)
    $venvPython = Join-Path $Venv 'Scripts\python.exe'
    if ($status -ne 0 -or -not (Test-PythonExe $venvPython)) { throw [SetupStop]::new("python -m venv $Venv failed") }
    return $venvPython
}

# ------------------------------------------------------------------ the run

function Invoke-Setup {
    if (-not [Environment]::Is64BitOperatingSystem) { throw [SetupStop]::new('setup needs 64-bit Windows') }
    if ($Optional -and -not $Maintain) { throw [SetupStop]::new('-Optional requires -Maintain') }
    if (($Detect -or $Maintain) -and ($Apply -or $Answers -or ($Detect -and $Maintain))) {
        throw [SetupStop]::new('Use -Detect or -Maintain alone, without answers or apply')
    }
    $interactive = [Environment]::UserInteractive -and -not [Console]::IsInputRedirected
    $answerTable = @{}
    if ($Answers) {
        $parsed = Get-Content -LiteralPath $Answers -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($property in $parsed.PSObject.Properties) { $answerTable[$property.Name] = $property.Value }
    } elseif (-not $Detect -and -not $Maintain -and -not $interactive) {
        throw [SetupStop]::new('this console takes no input: run setup.cmd -Detect, then setup.cmd -Answers <file> -Apply')
    }

    $state = Get-VariableState
    $drives = @(Get-CimInstance -ClassName Win32_LogicalDisk -Filter 'DriveType=3' -ErrorAction SilentlyContinue)
    $drive = Get-SuggestedDrive $drives $env:SystemDrive
    $elevation = Get-ElevationState (Get-GroupSids)
    $chosen = @{}
    foreach ($name in $VariableNames) { if ($state[$name].Value -and -not $state[$name].Conflict) { $chosen[$name] = $state[$name].Value } }
    $tools = $chosen['DEVTOOLS']
    if (-not $tools) { $tools = Get-Suggestion 'DEVTOOLS' $chosen $drive }
    $inspection = $Detect -or $Maintain
    if ($InspectionPython -and -not $inspection) { throw [SetupStop]::new('Use -InspectionPython only with -Detect or -Maintain.') }
    $probe = Get-InspectionPython $InspectionPython
    if ($Maintain) {
        if (-not $probe) { throw [SetupStop]::new('Use -Detect to list candidates, then -Maintain -InspectionPython with an approved executable.') }
        $inspect = @('-X', 'utf8', '-I', '-B', $SetupPy, '--maintain')
        if ($Optional) { $inspect += '--optional' }
        return (Invoke-Native $probe $inspect)
    }
    # A named answer supersedes the saved path. Do not launch the superseded interpreter to choose between them.
    $chosenVenv = if ($answerTable.ContainsKey('tools_venv')) { Resolve-VenvAnswer $answerTable['tools_venv'] }
    $venv = if ($chosenVenv) { $chosenVenv } else { Get-ToolsVenv $tools -Inspect:$Detect }
    $venvPython = Join-Path $venv 'Scripts\python.exe'
    $python = $null
    if ($Detect) {
        $candidates = @(Get-PythonCandidates $tools $chosen['DEVROOT'])
        $haveVenv = $probe -and $probe -eq $venvPython
        # A DEVROOT discovery alone does not select the interpreter for a future setup.
        if ($probe -and $probe -in @(Get-PythonCandidates $tools '')) { $python = $probe }
    } else {
        $haveVenv = [bool](Test-PythonExe $venvPython)
        if (-not $haveVenv) { $python = Find-Python $tools }
    }
    $venvs = @()
    if ($chosen['DEVROOT']) {
        $venvs = @(Get-ChildItem -LiteralPath (Join-Path $chosen['DEVROOT'] 'Python\venvs') -Directory -ErrorAction SilentlyContinue |
            Where-Object { (Test-Path -LiteralPath (Join-Path $_.FullName 'pyvenv.cfg')) -and
                           (Test-Path -LiteralPath (Join-Path $_.FullName 'Scripts\python.exe')) } | ForEach-Object { $_.FullName })
    }
    $profiles = @(Get-CimInstance -ClassName Win32_UserProfile -Filter 'Special=False' -ErrorAction SilentlyContinue)
    $shared = $profiles.Count -gt 1
    $pythonFolder = Join-Path $tools ('Python\Python' + $PythonSeries.Replace('.', ''))
    $needPython = -not $haveVenv -and -not $python
    # Always an array: under strict mode, Windows PowerShell 5.1 has no Count for no result or for a single object.
    $questions = @(Get-BootstrapQuestions $state $chosen $drive $needPython $pythonFolder $elevation $(if ($haveVenv) { '' } else { $venv }))
    $sac = Get-SmartAppControlState

    foreach ($entry in $questions) {
        if ($Detect -and $entry.id -eq 'python') {
            $entry.text = 'If creating a tools venv, choose an approved Python 3.12 or newer or review the install option.'
            $entry.suggested = if ($probe -in $candidates) { @{existing = $probe} } else { $null }
        }
        if ($entry.id -eq 'variable_scope' -and $shared) { $entry.suggested = 'user' }
        if ($entry.id -eq 'tools_venv' -and $probe) {
            foreach ($folder in $venvs) {
                if ((Join-Path $folder 'Scripts\python.exe') -eq $probe) { $entry.suggested = $folder }
            }
        }
    }
    if ($Detect) {
        $second = $null
        if ($probe) {
            # Supply proposed roots only to the detection child. Keep the original variables in the report.
            $before = @{}
            $encoding = [Console]::OutputEncoding
            try {
                [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
                foreach ($name in $VariableNames) {
                    $before[$name] = [Environment]::GetEnvironmentVariable($name)
                    $value = $chosen[$name]
                    if (-not $value) { $value = Get-Suggestion $name $chosen $drive }
                    [Environment]::SetEnvironmentVariable($name, $value, 'Process')
                }
                $json = & $probe -X utf8 -I -B $SetupPy --detect
                if ($LASTEXITCODE -ne 0) { throw [SetupStop]::new('Second stage detection failed') }
                $second = ($json -join " ") | ConvertFrom-Json
                $second.questions = @($second.questions | Where-Object { $_.id -notin $VariableNames -and $_.id -ne 'tools_venv' })
            } finally {
                [Console]::OutputEncoding = $encoding
                foreach ($name in $before.Keys) { [Environment]::SetEnvironmentVariable($name, $before[$name], 'Process') }
            }
        }
        $report = [ordered]@{
            other_profiles = $shared; existing_venvs = $venvs; next_stage = $second
            python_candidates = $candidates; inspection_python = $probe
            tools_interpreter = $(if (Test-Path -LiteralPath $venvPython -PathType Leaf) { $venvPython } else { $null })
            ok = $true; system = 'windows'; stage = 'bootstrap'; smart_app_control = $sac
            powershell = $PSVersionTable.PSVersion.ToString(); elevation = $elevation
            drives = @($drives | ForEach-Object { [ordered]@{ drive = $_.DeviceID; free_gb = [math]::Round($_.FreeSpace / 1GB, 1); size_gb = [math]::Round($_.Size / 1GB, 1) } })
            suggested_drive = $drive
            variables = $state; python = $python; venv = $(if ($haveVenv) { $venvPython } else { $null })
            nuget_org = 'not checked during detection'
            questions = $questions
            next = if (-not $probe) { 'Candidates are unverified. With owner approval, rerun -Detect -InspectionPython <absolute python.exe> for both stages. If none is available, plan bootstrap first.' }
                   else { 'Ask the owner these questions, write the answers as one JSON object keyed by id, and run setup.cmd -Answers <file> to see the plan; show the owner the whole plan, and run again with -Apply only after the owner''s yes. setup.py may then ask its own questions in the same way.' }
        }
        Write-Line ($report | ConvertTo-Json -Depth 12)
        return 0
    }

    # Answers, from the file or the console.
    foreach ($question in $questions) {
        if ($question.id -in $VariableNames) {
            $declined = $false
            while ($true) {
                $suggested = Get-Suggestion $question.id $chosen $drive
                if ($Answers) {
                    $chosen[$question.id] = Get-FolderAnswer $question.id $answerTable $suggested
                    break
                }
                $reply = Read-Answer $question.text "[Y = $suggested, n, or another folder]"
                if ($reply -eq '') { $reply = 'y' }
                if ($reply -match '^(n|no)$' -and -not $declined) {
                    Write-Line "Setup cannot go on without $VariableList. Answer n again to stop."
                    $declined = $true
                    continue
                }
                try { $chosen[$question.id] = Resolve-FolderAnswer $question.id $reply $suggested; break }
                catch [SetupStop] { if ($reply -match '^(n|no)$') { throw }; Write-Line "  $($_.Exception.Message)" }
            }
        }
    }
    $scope = if ($shared) { 'user' } else { Get-ScopeSuggestion $elevation }
    $scopeQuestion = $questions | Where-Object { $_.id -eq 'variable_scope' }
    if ($scopeQuestion) {
        if ($Answers) {
            $scope = Get-ScopeAnswer $answerTable @($questions | Where-Object { $_.id -in $VariableNames } | ForEach-Object { $_.id })
        } else {
            $suggestedScope = $scope
            $scope = (Read-Answer $scopeQuestion.text "[system / user; Enter = $suggestedScope]").ToLower()
            if (-not $scope) { $scope = $suggestedScope }
        }
        if ($scope -notin @('system', 'user')) { throw [SetupStop]::new("variable_scope is system or user, not $scope") }
    }
    foreach ($name in $VariableNames) { if (-not $chosen[$name]) { $chosen[$name] = $state[$name].Value } }
    $tools = $chosen['DEVTOOLS']
    $venv = Get-ToolsVenv $tools -Inspect:([bool]$chosenVenv)
    if ($questions | Where-Object { $_.id -eq 'tools_venv' }) {
        if ($Answers) {
            if (-not $answerTable.ContainsKey('tools_venv')) { throw [SetupStop]::new('no answer for tools_venv') }
        } else {
            while ($true) {
                $reply = Read-Answer 'Which venv should run the context tools?' "[Enter = make $venv, or an existing venv's folder]"
                try { $chosenVenv = Resolve-VenvAnswer $reply; break }
                catch [SetupStop] { Write-Line "  $($_.Exception.Message)" }
            }
        }
    }
    if ($chosenVenv -eq $venv) { $chosenVenv = $null }
    if ($chosenVenv) { $venv = $chosenVenv }
    $venvPython = Join-Path $venv 'Scripts\python.exe'
    $pythonFolder = Join-Path $tools ('Python\Python' + $PythonSeries.Replace('.', ''))
    $pythonChoice = $null
    if (($questions | Where-Object { $_.id -eq 'python' }) -and -not $chosenVenv) {
        while ($true) {
            if ($Answers) {
                if (-not $answerTable.ContainsKey('python')) { throw [SetupStop]::new('no answer for python') }
                $pythonChoice = Resolve-PythonAnswer $answerTable['python'] $pythonFolder
            } else {
                $reply = Read-Answer "Python 3.12 or newer was not found. Install Python $PythonSeries into ${pythonFolder}?" '[Y/n, c = another folder, p = an existing python.exe]'
                if ($reply -eq '') { $reply = 'y' }
                try {
                    if ($reply -eq 'c') { $pythonChoice = Resolve-PythonAnswer ([pscustomobject]@{ folder = (Read-Host -Prompt 'Folder to install into').Trim() }) $pythonFolder }
                    elseif ($reply -eq 'p') { $pythonChoice = Resolve-PythonAnswer ([pscustomobject]@{ existing = (Read-Host -Prompt 'Path to python.exe').Trim() }) $pythonFolder }
                    else { $pythonChoice = Resolve-PythonAnswer $reply $pythonFolder }
                } catch [SetupStop] { if ($reply -match '^(n|no)$') { throw }; Write-Line "  $($_.Exception.Message)"; continue }
            }
            if ($pythonChoice.Action -eq 'existing' -and -not (Test-PythonExe $pythonChoice.Path)) {
                if ($Answers) { throw [SetupStop]::new("python: $($pythonChoice.Path) is not Python 3.12 or newer") }
                Write-Line '  That is not a python.exe of 3.12 or newer.'
                continue
            }
            if ($pythonChoice.Action -eq 'install') {
                $problem = Get-TargetProblem $pythonChoice.Path 'The Python folder' ''
                if ($problem) {
                    if ($Answers) { throw [SetupStop]::new("python: $problem") }
                    Write-Line "  $problem."
                    continue
                }
            }
            break
        }
    }

    # The plan, then one confirmation.
    $plan = New-Object System.Collections.Generic.List[string]
    $toSet = @($VariableNames | Where-Object { $chosen[$_] -ne $state[$_].Value -or $state[$_].Conflict })
    if ($toSet.Count -gt 0) { $plan.Add("Set $(($VariableNames | ForEach-Object { "$_=$($chosen[$_])" }) -join ', ') for the $scope and make the folders") }
    if ($Answers -and $toSet -contains 'RESEARCH' -and -not $answerTable.ContainsKey('RESEARCH')) { $plan.Add("RESEARCH is not in the answers file, so it is $($chosen['RESEARCH']), its usual folder; add it to the file for another one") }
    if ($pythonChoice -and $pythonChoice.Action -eq 'install') { $plan.Add("Install Python $PythonSeries into $($pythonChoice.Path) from python.org's package on nuget.org, with no installer and no PATH change") }
    $savedVenv = Join-Path $tools 'cm-setup\tools-venv.txt'
    if ($chosenVenv) { $plan.Add("Run the context tools with the venv $venv, saved in $savedVenv") }
    if (-not (Test-PythonExe $venvPython)) { $plan.Add("Make the venv $venv") }
    $plan.Add('Run scripts\install\setup.py with the venv for the tools, the skill, skill links and a project')
    Write-Line ''
    Write-Line 'PLAN:'
    for ($i = 0; $i -lt $plan.Count; $i++) { Write-Line "$($i + 1). $($plan[$i])" }

    # Checks before anything is written: room on each drive written to, nuget.org, and the venv folder.
    $problems = New-Object System.Collections.Generic.List[string]
    $installing = $pythonChoice -and $pythonChoice.Action -eq 'install'
    $madeVenv = $false
    if (-not (Test-PythonExe $venvPython)) {
        $problem = Get-TargetProblem $venv 'The venv folder' 'pyvenv.cfg'
        if ($problem) { $problems.Add($problem) }
        $wants = New-Object System.Collections.Generic.List[object]
        $wants.Add([pscustomobject]@{ Path = $venv; Bytes = $VenvRoomBytes; What = 'the venv' })
        if ($installing) { $wants.Add([pscustomobject]@{ Path = $pythonChoice.Path; Bytes = $PythonRoomBytes; What = 'Python and its package' }) }
        foreach ($problem in @(Get-RoomProblems $wants.ToArray() { param($Path) Get-FreeBytes $Path })) { $problems.Add($problem) }
    }
    if ($installing) {
        $reason = Test-Reachable $PythonIndex
        if ($reason) { $problems.Add("nuget.org, where Python comes from, cannot be reached ($reason); check the network or proxy, or answer python with {`"existing`": <python.exe>}") }
    }
    if ($problems.Count -gt 0) {
        Write-Line ''
        Write-Line 'CHECKS FAILED, so nothing was changed:'
        foreach ($problem in $problems) { Write-Line "- $problem" }
        return 2
    }
    $checked = @()
    if (-not (Test-PythonExe $venvPython)) { $checked += 'free space', 'the venv folder' }
    if ($installing) { $checked += 'nuget.org' }
    if ($checked.Count -gt 0) {
        Write-Line ''
        Write-Line "CHECKS passed: $($checked -join ', ')."
    }
    if ($Answers -and -not $Apply) {
        Write-Line ("After approval from the skill folder in PowerShell: .\setup.cmd -Answers '" + $Answers.Replace("'", "''") + "' -Apply")
        if (Test-PythonExe $venvPython) {
            foreach ($name in $VariableNames) { Set-Item -Path "Env:$name" -Value $chosen[$name] }
            return (Invoke-Native $venvPython @('-X', 'utf8', '-I', '-B', $SetupPy, '--answers', $Answers))
        }
        Write-Line 'Nothing was changed. setup.py plans the rest once the venv exists. Show the owner this whole plan, and run again with -Apply only after the owner''s yes.'
        return 0
    }
    if (-not $Answers) {
        $confirm = Read-Answer 'Apply this plan?' '[y/N]'
        if ($confirm -notmatch '^(y|yes)$') { Write-Line 'Nothing was changed.'; return 2 }
    }

    if ($toSet.Count -gt 0) {
        Write-Line "`nSetting the path variables"
        try {
            Set-PathVariables $chosen $scope
        } catch [SetupStop] {
            # In a console, a declined UAC prompt offers the account scope instead of ending setup.
            if ($Answers -or $scope -ne 'system' -or $_.Exception.Message -notlike 'the UAC prompt*') { throw }
            $reply = Read-Answer 'The UAC prompt was declined. Set the variables for your account only instead?' '[Y/n]'
            if ($reply -and $reply -notmatch '^(y|yes)$') { throw }
            Set-PathVariables $chosen 'user'
        }
    } else {
        foreach ($name in $VariableNames) { Set-Item -Path "Env:$name" -Value $chosen[$name] }
    }
    if ($chosenVenv) {
        Write-Line "`nSaving the tools' venv $venv"
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $savedVenv) | Out-Null
        [IO.File]::WriteAllText($savedVenv, "$venv`n", (New-Object Text.UTF8Encoding $false))
    }
    if (-not (Test-PythonExe $venvPython)) {
        $base = $python
        if ($pythonChoice -and $pythonChoice.Action -eq 'existing') { $base = $pythonChoice.Path }
        if ($pythonChoice -and $pythonChoice.Action -eq 'install') {
            Write-Line "`nInstalling Python $PythonSeries"
            $base = Install-Python $pythonChoice.Path (Join-Path $tools 'cm-setup\downloads')
        }
        Write-Line "`nMaking the venv $venv"
        $venvPython = New-Venv $base $venv
        $madeVenv = $true
    }
    Write-Line "`nHanding over to setup.py"
    $arguments = @('-X', 'utf8', '-I', '-B', $SetupPy)
    if ($Answers) {
        $arguments += @('--answers', $Answers)
        # The owner's yes covered this script's plan only: setup.py's plan, which needs the venv just made, is shown first.
        if (-not $madeVenv) { $arguments += '--apply' }
    }
    $code = Invoke-Native $venvPython $arguments
    if ($Answers -and $madeVenv) {
        Write-Line 'setup.py changed nothing yet. Show the owner its plan above, and run again with -Apply only after the owner''s yes.'
    }
    return $code
}

# ------------------------------------------------------------------ self-test

function Invoke-SelfTest([string]$Folder) {
    if (-not $Folder) { throw [SetupStop]::new('-SelfTest needs -Work <folder>') }
    if ((Test-Path -LiteralPath $Folder) -and @(Get-ChildItem -LiteralPath $Folder -Force).Count -gt 0) { throw [SetupStop]::new("-Work must be a new or empty folder: $Folder") }
    New-Item -ItemType Directory -Force -Path $Folder | Out-Null
    $results = New-Object System.Collections.Generic.List[object]
    function Expect([string]$Name, [bool]$Ok, [string]$Detail = '') {
        $results.Add([pscustomobject]@{ Name = $Name; Ok = $Ok })
        if ($Ok) { Write-Line "PASS   $Name" } else { Write-Line "FAILED $Name $Detail" }
    }
    function Get-Stop([scriptblock]$Block) { try { & $Block; return '' } catch [SetupStop] { return $_.Exception.Message } }

    Expect 'folder_refusals' ((Test-FolderAnswer 'relative\dev') -and (Test-FolderAnswer 'D:\') -and (Test-FolderAnswer 'D:\a"b') -and
        (Test-FolderAnswer "$env:windir\dev") -and -not (Test-FolderAnswer 'D:\dev'))
    $drives = @([pscustomobject]@{ DeviceID = 'C:'; FreeSpace = 100GB }, [pscustomobject]@{ DeviceID = 'E:'; FreeSpace = 1GB }, [pscustomobject]@{ DeviceID = 'D:'; FreeSpace = 80GB })
    Expect 'suggested_drive' ((Get-SuggestedDrive $drives 'C:') -eq 'D:' -and (Get-SuggestedDrive @($drives[0]) 'C:') -eq 'C:')
    $populated = Join-Path $Folder 'dev\tools'
    New-Item -ItemType Directory -Force -Path (Join-Path $populated 'Git') | Out-Null
    Expect 'populated_tools' ((Get-Suggestion 'DEVTOOLS' @{ DEVROOT = (Join-Path $Folder 'dev') } 'F:') -eq $populated)
    Expect 'suggestions' ((Get-Suggestion 'DEVSKILLS' @{ DEVROOT = 'F:\work' } 'D:') -eq 'F:\work\SKILLS' -and (Get-Suggestion 'DEVTOOLS' @{} 'D:') -eq 'D:\tools' -and
        (Get-Suggestion 'RESEARCH' @{ DEVROOT = 'F:\work' } 'D:') -eq 'F:\work\RESEARCH' -and (Get-Suggestion 'RESEARCH' @{} 'D:') -eq 'D:\dev\RESEARCH')
    Expect 'folder_answers' ((Resolve-FolderAnswer 'DEVROOT' 'y' 'D:\dev') -eq 'D:\dev' -and (Resolve-FolderAnswer 'DEVROOT' 'E:\x' 'D:\dev') -eq 'E:\x' -and
        (Get-Stop { Resolve-FolderAnswer 'DEVROOT' 'n' 'D:\dev' }) -like '*declined*')
    $folderAnswer = Resolve-PythonAnswer ([pscustomobject]@{ folder = 'E:\Py' }) 'D:\tools\Python\Python314'
    Expect 'python_answers' ((Resolve-PythonAnswer 'Y' 'D:\t').Path -eq 'D:\t' -and $folderAnswer.Path -eq 'E:\Py' -and
        (Get-Stop { Resolve-PythonAnswer 'n' 'D:\t' }) -like '*needs Python*' -and (Get-Stop { Resolve-PythonAnswer 'maybe' 'D:\t' }) -like '*answer is*')
    # The tools' venv: the saved choice while its python.exe runs Python 3.12 or newer, else the default; an answer must
    # be a real venv. A fixture python.exe is a text file naming the version it stands for, which this stand-in for
    # Test-PythonExe reads; PowerShell finds the nearest definition first, so Get-ToolsVenv uses it while it is here.
    function Test-PythonExe([string]$Path) {
        if (-not $Path -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
        if ([IO.File]::ReadAllText($Path).Trim() -match '^fixture python 3\.(\d+)$' -and [int]$Matches[1] -ge 12) { return "3.$($Matches[1])" }
        return $null
    }
    $toolsRoot = Join-Path $Folder 'tools'
    $ownVenv = Join-Path $Folder 'own-venv'
    New-Item -ItemType Directory -Force -Path (Join-Path $ownVenv 'Scripts'), (Join-Path $toolsRoot 'cm-setup') | Out-Null
    $defaultVenv = Get-ToolsVenv $toolsRoot
    [IO.File]::WriteAllText((Join-Path $toolsRoot 'cm-setup\tools-venv.txt'), "$ownVenv`n", (New-Object Text.UTF8Encoding $false))
    $withoutPython = Get-ToolsVenv $toolsRoot
    Set-Content -LiteralPath (Join-Path $ownVenv 'Scripts\python.exe') -Value 'fixture python 3.11' -Encoding Ascii
    $tooOld = Get-ToolsVenv $toolsRoot
    Expect 'inspection_without_selection' ($null -eq (Get-InspectionPython '') -and
        (Get-ToolsVenv $toolsRoot -Inspect) -eq $ownVenv)
    Expect 'inspection_rejects_old' ((Get-Stop { Get-InspectionPython (Join-Path $ownVenv 'Scripts\python.exe') }) -like '*3.12*')
    Set-Content -LiteralPath (Join-Path $ownVenv 'Scripts\python.exe') -Value 'fixture python 3.12' -Encoding Ascii
    $withPython = Get-ToolsVenv $toolsRoot
    Expect 'inspection_explicit' ((Get-InspectionPython (Join-Path $ownVenv 'Scripts\python.exe')) -eq (Join-Path $ownVenv 'Scripts\python.exe'))
    Remove-Item -LiteralPath Function:\Test-PythonExe
    $venvState = [ordered]@{}
    foreach ($name in $VariableNames) { $venvState[$name] = [pscustomobject]@{ Machine = "D:\$name"; User = $null; Value = "D:\$name"; Conflict = $false } }
    $venvAsked = @(Get-BootstrapQuestions $venvState @{}'D:' $false 'D:\t' 'can-elevate' 'D:\tools\Python\venvs\cm' | Where-Object { $_.id -eq 'tools_venv' })
    Expect 'tools_venv_choice' ($defaultVenv -eq (Join-Path $toolsRoot 'Python\venvs\cm') -and $withoutPython -eq $defaultVenv -and
        $tooOld -eq $defaultVenv -and $withPython -eq $ownVenv -and $null -eq (Resolve-VenvAnswer '') -and $null -eq (Resolve-VenvAnswer 'n') -and
        (Get-Stop { Resolve-VenvAnswer 'relative\venv' }) -like '*absolute*' -and (Get-Stop { Resolve-VenvAnswer $toolsRoot }) -like '*holds no venv*' -and
        $venvAsked.Count -eq 1 -and $venvAsked[0].text -like '*D:\tools\Python\venvs\cm*') "$defaultVenv | $withoutPython | $withPython"
    $versions = @('3.13.9', '3.14.2', '3.14.0-a1', '3.14.10', '3.15.0-b2', '3.14.9')
    Expect 'python_version_choice' ((Select-PythonVersion $versions '3.14') -eq '3.14.10' -and $null -eq (Select-PythonVersion $versions '3.16') -and
        $null -eq (Select-PythonVersion @('3.14.0-rc1') '3.14'))
    $hashed = [pscustomobject]@{ packageHash = [Convert]::ToBase64String([byte[]](0, 15, 171, 255)); packageHashAlgorithm = 'SHA512' }
    Expect 'package_hash' ((Get-PackageHash $hashed) -eq '000fabff' -and $null -eq (Get-PackageHash ([pscustomobject]@{ packageHash = 'AA=='; packageHashAlgorithm = 'SHA256' })) -and
        $null -eq (Get-PackageHash ([pscustomobject]@{ id = 'python' })))
    Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
    function New-TestZip([string]$Path, [string[]]$Names) {
        $zip = [IO.Compression.ZipFile]::Open($Path, [IO.Compression.ZipArchiveMode]::Create)
        try {
            foreach ($name in $Names) {
                $writer = New-Object IO.StreamWriter($zip.CreateEntry($name).Open())
                try { $writer.Write("content of $name") } finally { $writer.Dispose() }
            }
        } finally { $zip.Dispose() }
    }
    $good = Join-Path $Folder 'good.nupkg'
    New-TestZip $good @('tools/python.exe', 'tools/Lib/os.py', 'tools/Lib/a%20b.txt', 'python.nuspec', '[Content_Types].xml', '_rels/.rels')
    $unpacked = Join-Path $Folder 'unpacked'
    Expand-PythonPackage $good $unpacked
    $files = @(Get-ChildItem -LiteralPath $unpacked -Recurse -File | ForEach-Object { $_.FullName.Substring($unpacked.Length + 1) } | Sort-Object)
    Expect 'package_unpacks_tools_only' (($files -join ',') -eq 'Lib\a b.txt,Lib\os.py,python.exe') ($files -join ',')
    $evil = Join-Path $Folder 'evil.nupkg'
    New-TestZip $evil @('tools/../outside.txt')
    Expect 'package_refuses_outside_paths' ((Get-Stop { Expand-PythonPackage $evil (Join-Path $Folder 'evil') }) -like '*outside its folder*' -and
        -not (Test-Path -LiteralPath (Join-Path $Folder 'outside.txt')))
    $state = [ordered]@{
        DEVROOT = [pscustomobject]@{ Machine = 'D:\dev'; User = $null; Value = 'D:\dev'; Conflict = $false }
        DEVSKILLS = [pscustomobject]@{ Machine = 'D:\dev\SKILLS'; User = 'E:\SKILLS'; Value = 'E:\SKILLS'; Conflict = $true }
        DEVTOOLS = [pscustomobject]@{ Machine = $null; User = $null; Value = $null; Conflict = $false }
        RESEARCH = [pscustomobject]@{ Machine = $null; User = $null; Value = $null; Conflict = $false }
    }
    $asked = @(Get-BootstrapQuestions $state @{ DEVROOT = 'D:\dev' } 'D:' $true 'D:\tools\Python\Python314' | ForEach-Object { $_.id })
    Expect 'bootstrap_questions' (($asked -join ',') -eq 'DEVSKILLS,DEVTOOLS,RESEARCH,variable_scope,python') ($asked -join ',')
    $older = @{ DEVROOT = 'E:\mine' }
    Expect 'answers_before_research' ((Get-FolderAnswer 'DEVROOT' $older 'D:\dev') -eq 'E:\mine' -and
        (Get-FolderAnswer 'RESEARCH' $older 'E:\mine\RESEARCH') -eq 'E:\mine\RESEARCH' -and
        (Get-Stop { Get-FolderAnswer 'DEVTOOLS' $older 'D:\tools' }) -like 'no answer for DEVTOOLS*' -and
        (Get-ScopeAnswer $older @('RESEARCH')) -eq 'user' -and (Get-ScopeAnswer @{ variable_scope = ' System ' } @('RESEARCH')) -eq 'system' -and
        (Get-Stop { Get-ScopeAnswer $older @('DEVTOOLS', 'RESEARCH') }) -like 'no answer for variable_scope*')
    $settled = [ordered]@{}
    foreach ($name in $VariableNames) { $settled[$name] = [pscustomobject]@{ Machine = "D:\$name"; User = $null; Value = "D:\$name"; Conflict = $false } }
    $none = @(Get-BootstrapQuestions $settled @{} 'D:' $false 'D:\t')
    $one = @(Get-BootstrapQuestions $settled @{} 'D:' $true 'D:\t')
    Expect 'bootstrap_questions_none_or_one' ($none.Count -eq 0 -and $one.Count -eq 1 -and $one[0].id -eq 'python') "$($none.Count) $($one.Count)"
    Expect 'elevation_state' ((Get-ElevationState @('S-1-5-32-544', 'S-1-16-8192')) -eq 'can-elevate' -and
        (Get-ElevationState @('S-1-5-32-544', 'S-1-16-12288')) -eq 'elevated' -and (Get-ElevationState @('S-1-5-32-545', 'S-1-16-8192')) -eq 'standard')
    $standardScope = @(Get-BootstrapQuestions $state @{ DEVROOT = 'D:\dev' } 'D:' $false 'D:\t' 'standard' | Where-Object { $_.id -eq 'variable_scope' })
    $adminScope = @(Get-BootstrapQuestions $state @{ DEVROOT = 'D:\dev' } 'D:' $false 'D:\t' 'can-elevate' | Where-Object { $_.id -eq 'variable_scope' })
    Expect 'scope_follows_elevation' ($standardScope[0].suggested -eq 'user' -and $standardScope[0].text -like '*cannot approve*' -and
        $adminScope[0].suggested -eq 'system')
    Expect 'python_probe_unquoted' (-not $PythonProbe.Contains('"') -and $PythonProbe -like '*version_info*')
    $quoted = @('plain', 'two words', 'C:\my dir\', 'say "hi"', '') | ForEach-Object { ConvertTo-NativeArgument $_ }
    Expect 'native_argument_quoting' (($quoted -join '|') -eq 'plain|"two words"|"C:\my dir\\"|"say \"hi\""|""') ($quoted -join '|')
    $code = @(Invoke-Native $env:ComSpec @('/d', '/c', 'echo native output reaches stdout & exit 3'))
    Expect 'native_output_not_captured' ($code.Count -eq 1 -and $code[0] -is [int] -and $code[0] -eq 3) "$($code -join ',')"
    Expect 'room' ((Test-Room $null 5GB) -and -not (Test-Room 100MB 1GB) -and (Test-Room 2GB 1GB))
    $wants = @([pscustomobject]@{ Path = 'c:\tools\venv'; Bytes = 200MB; What = 'the venv' },
        [pscustomobject]@{ Path = 'C:\Python'; Bytes = 800MB; What = 'Python' }, [pscustomobject]@{ Path = 'E:\x'; Bytes = 100MB; What = 'other' })
    $short = @(Get-RoomProblems $wants { param($Path) if ($Path -like 'c:*') { 900MB } else { 5GB } })
    $enough = @(Get-RoomProblems $wants { param($Path) 2GB })
    Expect 'room_by_drive' ($short.Count -eq 1 -and $short[0] -like '*900 MB free; the venv and Python need about 1000 MB' -and $enough.Count -eq 0) ($short -join ' | ')
    New-Item -ItemType Directory -Force -Path (Join-Path $Folder 'empty'), (Join-Path $Folder 'junk'), (Join-Path $Folder 'venv') | Out-Null
    Set-Content -LiteralPath (Join-Path $Folder 'junk\notes.txt') -Value 'x' -Encoding ASCII
    Set-Content -LiteralPath (Join-Path $Folder 'venv\pyvenv.cfg') -Value 'home = x' -Encoding ASCII
    Set-Content -LiteralPath (Join-Path $Folder 'a-file') -Value 'x' -Encoding ASCII
    Expect 'target_folders' (-not (Get-TargetProblem (Join-Path $Folder 'missing') 'The Python folder' '') -and
        -not (Get-TargetProblem (Join-Path $Folder 'empty') 'The Python folder' '') -and
        (Get-TargetProblem (Join-Path $Folder 'junk') 'The Python folder' '') -like '*already holds other files*' -and
        -not (Get-TargetProblem (Join-Path $Folder 'venv') 'The venv folder' 'pyvenv.cfg') -and
        (Get-TargetProblem (Join-Path $Folder 'a-file') 'The venv folder' 'pyvenv.cfg') -like '*is a file*')
    $script:SelfTestFailed = @($results | Where-Object { -not $_.Ok }).Count
    Write-Line "SUMMARY passed=$($results.Count - $script:SelfTestFailed) failed=$($script:SelfTestFailed) skipped=0 not-run=0"
    if ($script:SelfTestFailed) { return 1 }
    return 0
}

try {
    if ($SelfTest) { exit (Invoke-SelfTest $Work) }
    exit (Invoke-Setup)
} catch [SetupStop] {
    [Console]::Error.WriteLine("SETUP STOPPED: $($_.Exception.Message)")
    exit 2
}
