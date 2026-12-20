# Starts the collector + dashboard. Credentials are entered in the dashboard's Settings tab (http://127.0.0.1:8650/).
# -Prompt     ask for the passphrase / UEX token here instead (held in memory only for this run)
# -Capture    also record raw frames (tens of MB per hour)
param([switch]$Capture, [switch]$Prompt)
$py = "$PSScriptRoot\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { Write-Host "No .venv yet. See README.md ('Set up')."; exit 1 }
if ($Prompt) {
  $sec = Read-Host 'Telemetry passphrase' -AsSecureString
  $env:SC_TELEMETRY_PASSPHRASE = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
  $u = Read-Host 'UEX Bearer token (optional, Enter to skip)' -AsSecureString
  $ut = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($u))
  if ($ut) { $env:UEX_TOKEN = $ut }
}
$extra = @(); if ($Capture) { $extra += '--capture' }
& $py "$PSScriptRoot\collector.py" @extra
Remove-Item Env:SC_TELEMETRY_PASSPHRASE, Env:UEX_TOKEN -ErrorAction SilentlyContinue
