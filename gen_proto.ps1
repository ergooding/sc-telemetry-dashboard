# Generates the Python gRPC stubs (gen/) from the Star Citizen SDK's .proto files.
# Usage: .\gen_proto.ps1 -Sdk C:\path\to\starcitizen-sdk     (clone of https://github.com/cig-oss/starcitizen-sdk)
param([Parameter(Mandatory)][string]$Sdk)
$py = "$PSScriptRoot\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { Write-Host "No .venv yet. See README.md ('Set up')."; exit 1 }
$proto = Join-Path $Sdk 'crates\sc-telemetry-proto\proto'
if (-not (Test-Path $proto)) { Write-Host "Not found: $proto"; exit 1 }
& $py -m pip install --quiet grpcio-tools
New-Item -ItemType Directory -Force "$PSScriptRoot\gen" | Out-Null
& $py -m grpc_tools.protoc -I $proto --python_out="$PSScriptRoot\gen" --grpc_python_out="$PSScriptRoot\gen" `
  "$proto\sc\game\telemetry\v1\api.proto" "$proto\sc\game\telemetry\v1\types.proto"
if ($LASTEXITCODE -eq 0) { Write-Host "Generated gen/. The stubs are covered by the SDK's licence; do not commit or redistribute them." }
