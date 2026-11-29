# Minimal serial terminal for the PYNQ-Z2 console (COM7, 115200 8N1).
# Ctrl-C is sent to the board; close the window to quit.
param([string]$Port = "COM7", [string]$Run = "")
$p = New-Object System.IO.Ports.SerialPort $Port, 115200
$p.Open()
try { [Console]::TreatControlCAsInput = $true } catch {}
if ($Run) { $p.Write("$Run`r") }
try {
  while ($true) {
    $s = $p.ReadExisting()
    if ($s) { [Console]::Write($s) }
    while ([Console]::KeyAvailable) {
      $k = [Console]::ReadKey($true)
      if ($k.Key -eq 'Enter') { $p.Write("`r") }
      elseif ($k.KeyChar -ne [char]0) { $p.Write([string]$k.KeyChar) }
    }
    Start-Sleep -Milliseconds 20
  }
} finally { $p.Close() }
