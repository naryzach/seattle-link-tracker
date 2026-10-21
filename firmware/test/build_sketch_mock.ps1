# Compile-checks the real sketch against mock Arduino headers (MSVC) and runs it in demo mode.
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$out = Join-Path $here "build"
New-Item -ItemType Directory -Force $out | Out-Null
$vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
$bat = Join-Path $out "build_sketch.bat"
@(
    "@echo off",
    "call `"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul",
    "cd /d `"$out`"",
    "cl /nologo /EHsc /std:c++17 /W3 /I `"$here\mocks`" /Fe:sketch_mock.exe `"$here\compile_sketch.cpp`""
) | Set-Content -Encoding ascii $bat
& cmd /c $bat
if ($LASTEXITCODE -ne 0) { throw "compile failed" }
& (Join-Path $out "sketch_mock.exe") | Select-Object -Last 12
exit $LASTEXITCODE
