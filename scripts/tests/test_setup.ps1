<#
.SYNOPSIS
Tests for setup.ps1, in Windows PowerShell 5.1 or newer.

.DESCRIPTION
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\tests\test_setup.ps1

It loads setup.ps1's functions without running setup, and writes only in a new folder in the folder that TMPDIR, TEMP or TMP names,
which it removes afterwards. Without one of them, or when it is inside a skill, no test runs. It downloads nothing.
#>
#Requires -Version 5.1
. (Join-Path $PSScriptRoot '..\..\setup.ps1')

function Invoke-Test([string]$Folder) {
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
    $failed = @($results | Where-Object { -not $_.Ok }).Count
    Write-Line "SUMMARY passed=$($results.Count - $failed) failed=$failed skipped=0 not-run=0"
    if ($failed) { return 1 }
    return 0
}

$given = @('TMPDIR', 'TEMP', 'TMP' | Where-Object { [Environment]::GetEnvironmentVariable($_) })
if (-not $given) {
    Write-Line 'WARNING  no test ran: set TMPDIR, TEMP or TMP to the folder for temporary files, which the tests write in'
    exit 2
}
$temp = [Environment]::GetEnvironmentVariable($given[0])
if (-not (Test-Path -LiteralPath $temp -PathType Container)) {
    Write-Line "WARNING  no test ran: $($given[0]) names $temp, which is not a folder"
    exit 2
}
for ($place = Get-Item -LiteralPath $temp -Force; $place; $place = $place.Parent) {
    if (Test-Path -LiteralPath (Join-Path $place.FullName 'SKILL.md') -PathType Leaf) {
        Write-Line "WARNING  no test ran: $($given[0]) names $temp, inside the skill; tests write nothing there"
        exit 2
    }
}
$folder = Join-Path (Get-Item -LiteralPath $temp -Force).FullName "test-$([Guid]::NewGuid().ToString('N').Substring(0, 8))"
$code = 1
try { $code = Invoke-Test $folder } finally { Remove-Item -LiteralPath $folder -Recurse -Force -ErrorAction SilentlyContinue }
exit $code
