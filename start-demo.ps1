# Starts the HealthSpeak AI local demo on Windows (synthetic data only). Do LAPTOP_SETUP.md first.
#
#   powershell -ExecutionPolicy Bypass -File .\start-demo.ps1                  Whisper Medium on the NVIDIA GPU
#   ... -Device cpu            run on the processor on purpose (Medium is slow there)
#   ... -Speech small          low-resource fallback, only when you ask for it
#   ... -CheckOnly             run the checks, start nothing
#
# Without -Device the script requires a working NVIDIA GPU and stops if there is none.
# It never changes to a smaller model or to the CPU by itself.
#
# Opens two windows (backend and website). Close both to stop them; "docker compose stop" stops the database.
# Nothing is written to .env.
param(
    [ValidateSet('medium', 'small')] [string]$Speech = 'medium',
    [ValidateSet('auto', 'cpu', 'cuda')] [string]$Device = 'auto',
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$backend = Join-Path $root 'backend'
$python = Join-Path $root '.venv\Scripts\python.exe'

function Stop-Demo($message) { Write-Host "STOP: $message" -ForegroundColor Red; exit 1 }

if (-not (Test-Path (Join-Path $root '.env'))) { Stop-Demo '.env is missing. Copy .env.example to .env and set the passwords.' }
if (-not (Test-Path $python)) { Stop-Demo '.venv is missing. Create it and install the backend requirements.' }
if (-not (Test-Path (Join-Path $root 'node_modules'))) { Stop-Demo 'node_modules is missing. Run: npm.cmd ci' }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Stop-Demo 'docker was not found. Install Docker Desktop and start it.' }
foreach ($name in 'DATABASE_URL', 'HEALTHSPEAK_ENV_FILE') {
    if (Test-Path "env:$name") { Stop-Demo "$name is set in this window and would override .env. Open a new PowerShell window." }
}
foreach ($port in 8000, 5173) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        Stop-Demo "Port $port is already in use. Close the earlier demo windows first."
    }
}

# compose.yaml always names its container "healthspeak-db". If that container belongs to ANOTHER folder's
# project, do not touch it: it may hold a different database.
$existing = & docker ps -a --filter 'name=^/healthspeak-db$' --format '{{.Names}}'
if ($LASTEXITCODE -ne 0) { Stop-Demo 'Docker is not responding. Start Docker Desktop and wait until it is running.' }
if ($existing) {
    $owner = (& docker inspect healthspeak-db | ConvertFrom-Json)[0].Config.Labels.'com.docker.compose.project.working_dir'
    if (-not $owner -or ($owner.TrimEnd('\') -ne $root.TrimEnd('\'))) {
        Stop-Demo "A healthspeak-db container already belongs to another setup ($owner). Nothing was started or changed."
    }
}

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Warning 'ffmpeg is not on PATH: voice recording will not be transcribed.'
}
if (-not (Test-Path (Join-Path $backend 'app\ml\artifacts\department.joblib'))) {
    Write-Warning 'ML models are not built (the rules still work). From backend\: ..\.venv\Scripts\python.exe -m app.ml.train'
}
# Settings for this window and the windows opened below; they take priority over .env. Always set
# explicitly, so that an older ASR_MODEL_ID or AI_DEVICE line in .env cannot quietly change the choice.
if ($Speech -eq 'medium') {
    $env:ASR_MODEL_ID = 'openai/whisper-medium'
    $env:ASR_MODEL_REVISION = 'abdf7c39ab9d0397620ccaea8974cc764cd0953e'
} else {
    $env:ASR_MODEL_ID = 'openai/whisper-small'
    $env:ASR_MODEL_REVISION = '973afd24965f72e36ca33b3055d56a652f456b4d'
}
$env:AI_DEVICE = $Device
$env:HF_HUB_OFFLINE = '1'

# Load the speech model once, on the chosen device, before starting anything.
$check = @('-m', 'app.ai.preflight', '--load')
if ($Device -eq 'auto') { $check += '--require-gpu' }
Push-Location $backend
try { & $python @check; $code = $LASTEXITCODE } finally { Pop-Location }
if ($code -ne 0) {
    Stop-Demo "Speech model check failed (see above). Fix it, or choose on purpose: -Device cpu (slow with Medium) or -Speech small -Device cpu."
}
if ($CheckOnly) { Write-Host 'Checks passed. Nothing was started.'; exit 0 }

Push-Location $root
try { & docker compose up -d --wait; $code = $LASTEXITCODE } finally { Pop-Location }
if ($code -ne 0) { Stop-Demo 'The database did not start. See the Docker message above.' }

Start-Process powershell -WorkingDirectory $backend -ArgumentList '-NoExit', '-Command', '..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000'
Start-Process powershell -WorkingDirectory $root -ArgumentList '-NoExit', '-Command', 'npm.cmd run dev -- --port 5173 --strictPort'

Write-Host "Starting with Whisper $Speech. Open http://localhost:5173 in about 15 seconds."
Write-Host 'Demo account password: SEED_DEMO_PASSWORD in .env'
