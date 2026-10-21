# Builds and runs the host-side tracker test with g++ or MSVC (Visual Studio C++ tools).
#   run_tests.ps1                         replays samples\polls (Saturday 2026-10-10) against the full feed capture
#   run_tests.ps1 -PollsDir samples\weekday_2026-10-12   replays any folder of poll_N.pb files (e.g. from tools\capture_feed.py)
param(
    [string]$PollsDir = "samples\polls",
    [string]$FullFeed = ""
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = (Resolve-Path (Join-Path $here "..\..")).Path
$out = Join-Path $here "build"
New-Item -ItemType Directory -Force $out | Out-Null
$pollDirPath = if ([System.IO.Path]::IsPathRooted($PollsDir)) { $PollsDir } else { Join-Path $root $PollsDir }
$pollFiles = @(Get-ChildItem (Join-Path $pollDirPath "poll_*.pb") | Sort-Object { [int]($_.BaseName -replace 'poll_','') } | ForEach-Object { $_.FullName })
if ($pollFiles.Count -eq 0) { throw "no poll_*.pb files in $pollDirPath" }
$fullFeedPath = if ($FullFeed) { $FullFeed } elseif ($PollsDir -eq "samples\polls") { Join-Path $root "samples\vehicle_positions_2026-10-10.pb" } else { $pollFiles[0] }
$exe = Join-Path $out "test_tracker.exe"
$src = Join-Path $here "test_tracker.cpp"

$gpp = Get-Command g++ -ErrorAction SilentlyContinue
if ($gpp) {
    & g++ -std=c++17 -Wall -Wextra -O1 $src -o $exe
    if ($LASTEXITCODE -ne 0) { throw "compile failed" }
} else {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
    $vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (-not $vs) { throw "No C++ compiler found (install Visual Studio C++ tools or g++)" }
    $bat = Join-Path $out "build.bat"
    @(
        "@echo off",
        "call `"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul",
        "cd /d `"$out`"",
        "cl /nologo /EHsc /std:c++17 /W3 /Fe:test_tracker.exe `"$src`""
    ) | Set-Content -Encoding ascii $bat
    & cmd /c $bat
    if ($LASTEXITCODE -ne 0) { throw "compile failed" }
}
& $exe $fullFeedPath @pollFiles
exit $LASTEXITCODE
