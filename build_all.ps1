# Rebuilds and re-verifies everything generated in this project (Windows, KiCad 9 + Python 3 + Visual Studio C++).
#   powershell -ExecutionPolicy Bypass -File build_all.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$kicad = if ($env:KICAD_BIN) { $env:KICAD_BIN } else { "C:\Program Files\KiCad\9.0\bin" }
function Step($name, [scriptblock]$body) {
    Write-Host "`n=== $name" -ForegroundColor Cyan
    & $body
    if ($LASTEXITCODE -ne 0) { throw "$name failed" }
}
Set-Location $root
Step "Export firmware LED tables (board_map.h)"        { python hardware\export_firmware.py }
Step "Generate schematic"                              { python hardware\generate_schematic.py }
Step "Generate PCB (KiCad's Python)"                   { & "$kicad\python.exe" hardware\generate_board.py }
Step "DRC + schematic parity (empty = clean)"          { python hardware\drc_summary.py --parity }
Step "Verify board against firmware tables"            { & "$kicad\python.exe" hardware\verify_board.py }
Step "Export Gerbers / BOM / placement"                { python hardware\export_fab.py }
Step "Replay real Link feed through the tracker"       { powershell -NoProfile -ExecutionPolicy Bypass -File firmware\test\run_tests.ps1 }
Write-Host "`nAll steps finished." -ForegroundColor Green
