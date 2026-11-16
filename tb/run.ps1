# Runs the testbenches with Vivado xsim (xvlog / xelab / xsim must be on PATH).
#   pwsh tb/run.ps1                 all testbenches
#   pwsh tb/run.ps1 tb_ws2812 ...   only the named ones
# Exits non-zero if any testbench does not print "ALL PASS".
$root = Split-Path $PSScriptRoot
$rtl  = 'pst_pkg.sv', 'chess_pkg.sv', 'eval.sv', 'search.sv', 'reed_scan.sv', 'ws2812.sv',
        'chess_axi.sv', 'magic_chess.v' | ForEach-Object { "$root/rtl/$_" }
$tbs  = if ($args) { $args } else { 'tb_reed_scan', 'tb_ws2812', 'tb_search', 'tb_axi' }
$bad  = @()

foreach ($tb in $tbs) {
    $dir = "$PSScriptRoot/build/$tb"
    New-Item -ItemType Directory -Force $dir | Out-Null
    Push-Location $dir
    Write-Host "=== $tb ==="
    xvlog -sv -nolog -i $PSScriptRoot @rtl "$PSScriptRoot/$tb.sv" | Select-String 'ERROR|WARNING'
    xelab $tb -s sim -nolog -timescale 1ns/1ps | Select-String 'ERROR'
    $out = xsim sim -R -nolog
    $out | Select-String 'PASS|FAIL|Error|Fatal' | ForEach-Object { $_.Line }
    if (-not ($out -match '^ALL PASS') -or ($out -match 'FAIL')) { $bad += $tb }
    Pop-Location
}

if ($bad) { Write-Host "`nFAILED: $bad"; exit 1 }
Write-Host "`nAll testbenches passed."
