# One-time setup. Double-click setup.bat instead of running this directly.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Fail($m) { Write-Host "`n$m`n" -ForegroundColor Yellow; Read-Host 'Press Enter to close'; exit 1 }

# 1. Python
$py = $null
foreach ($c in @('py -3', 'python')) {
  try { $v = & cmd /c "$c --version 2>&1"; if ($v -match 'Python 3\.(\d+)' -and [int]$Matches[1] -ge 9) { $py = $c; break } } catch {}
}
if (-not $py) { Fail "Python 3 was not found.`nInstall it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run setup.bat again." }

# 2. private environment + libraries
Write-Host 'Installing (this takes a minute)...'
if (-not (Test-Path .venv)) { & cmd /c "$py -m venv .venv"; if ($LASTEXITCODE) { Fail 'Could not create the Python environment.' } }
& .\.venv\Scripts\python.exe -m pip install --quiet --upgrade pip
& .\.venv\Scripts\python.exe -m pip install --quiet -r requirements.txt grpcio-tools
if ($LASTEXITCODE) { Fail 'Could not install the libraries. Check your internet connection and try again.' }
# optional: MIDI pedals and vJoy. The dashboard works without them, so a failure here is not an error.
& .\.venv\Scripts\python.exe -m pip install --quiet --only-binary python-rtmidi -r requirements-midi.txt
if ($LASTEXITCODE) { Write-Host 'MIDI support could not be installed; everything else works.' -ForegroundColor Yellow }

# 3. the game's protocol definitions come straight from CIG's SDK (covered by their terms: free, non-commercial, Star Citizen only)
if (-not (Test-Path gen\sc\game\telemetry\v1\api_pb2.py)) {
  Write-Host 'Downloading the Star Citizen telemetry definitions from CIG...'
  $tmp = Join-Path $env:TEMP ('sc-sdk-' + [guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory $tmp | Out-Null
  try {
    Invoke-WebRequest 'https://github.com/cig-oss/starcitizen-sdk/archive/refs/heads/main.zip' -OutFile "$tmp\sdk.zip" -UseBasicParsing
    Expand-Archive "$tmp\sdk.zip" -DestinationPath $tmp
    $proto = (Get-ChildItem $tmp -Recurse -Directory -Filter proto | Where-Object { $_.FullName -like '*sc-telemetry-proto*' } | Select-Object -First 1).FullName
    if (-not $proto) { Fail 'The SDK download did not look as expected.' }
    New-Item -ItemType Directory -Force gen | Out-Null
    & .\.venv\Scripts\python.exe -m grpc_tools.protoc -I $proto --python_out=gen --grpc_python_out=gen "$proto\sc\game\telemetry\v1\api.proto" "$proto\sc\game\telemetry\v1\types.proto"
    if ($LASTEXITCODE) { Fail 'Could not build the telemetry definitions.' }
  } finally { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }
}
Write-Host "`nAll set. Now double-click start.bat." -ForegroundColor Green
Read-Host 'Press Enter to close'
