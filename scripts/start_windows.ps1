<#
.SYNOPSIS
  Set up and start the slim LADIP v2 backend on Windows (Python 3.11/3.12).

.DESCRIPTION
  Verifies Python 3.11 or 3.12 (required by rapidocr-onnxruntime <1.5),
  creates .venv, installs requirements-v2.txt, builds missing DDInter /
  OCR lexicon SQLite databases, disables legacy demo auth, prints the LAN IP
  and Cloudflare Quick Tunnel command, and starts uvicorn backend.v2_app:app.
#>
param(
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

function Get-CompatiblePython {
    $candidates = @(
        @{ Exe = "py"; Args = @("-3.12") },
        @{ Exe = "py"; Args = @("-3.11") },
        @{ Exe = "python"; Args = @() }
    )
    foreach ($cand in $candidates) {
        if (-not (Get-Command $cand.Exe -ErrorAction SilentlyContinue)) {
            continue
        }
        try {
            $ver = & $cand.Exe @($cand.Args + @("-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")) 2>$null
            if ($LASTEXITCODE -eq 0 -and ($ver.Trim() -eq "3.11" -or $ver.Trim() -eq "3.12")) {
                return @{ Exe = $cand.Exe; Args = $cand.Args; Version = $ver.Trim() }
            }
        } catch {
            continue
        }
    }
    return $null
}

$py = Get-CompatiblePython
if (-not $py) {
    Write-Error "Python 3.11 or 3.12 is required (rapidocr-onnxruntime <1.5 does not support Python 3.13+). Install Python 3.11 or 3.12 and re-run."
    exit 1
}
Write-Host "Using Python $($py.Version) ($($py.Exe) $($py.Args -join ' '))" -ForegroundColor Green

$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "Creating virtual environment at $VenvDir..."
    & $py.Exe @($py.Args + @("-m", "venv", $VenvDir))
}

Write-Host "Installing slim v2 dependencies from requirements-v2.txt..."
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r (Join-Path $RepoRoot "requirements-v2.txt")

$DdinterDb = Join-Path $RepoRoot "data\ddinter.db"
if (-not (Test-Path $DdinterDb)) {
    Write-Host "data\ddinter.db missing — building via scripts\build_ddinter_db.py..." -ForegroundColor Yellow
    & $VenvPython (Join-Path $RepoRoot "scripts\build_ddinter_db.py")
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "ddinter.db build failed; backend will run in degraded overlay-only mode."
    }
}

$LexiconDb = Join-Path $RepoRoot "data\ocr_lexicon.db"
if (-not (Test-Path $LexiconDb)) {
    Write-Host "data\ocr_lexicon.db missing — building via scripts\build_ocr_lexicon.py --download..." -ForegroundColor Yellow
    & $VenvPython (Join-Path $RepoRoot "scripts\build_ocr_lexicon.py") --download
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "ocr_lexicon.db build failed; OCR will run in demo_seed_only mode."
    }
}

$env:LADIP_ENABLE_LEGACY_DEMO_AUTH = "false"

$LanIps = @()
try {
    $LanIps = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
        Select-Object -ExpandProperty IPAddress
} catch {
    $LanIps = @()
}

Write-Host ""
Write-Host "=== LADIP v2 Backend Ready ===" -ForegroundColor Cyan
Write-Host "Local:  http://127.0.0.1:$Port"
foreach ($ip in $LanIps) {
    Write-Host "LAN:    http://${ip}:$Port"
}
Write-Host "HTTPS tunnel (run in a second terminal for Expo/Android HTTPS):" -ForegroundColor Yellow
Write-Host "  cloudflared tunnel --url http://127.0.0.1:$Port" -ForegroundColor White
Write-Host "LADIP_ENABLE_LEGACY_DEMO_AUTH=$($env:LADIP_ENABLE_LEGACY_DEMO_AUTH)"
Write-Host ""

& $VenvPython -m uvicorn backend.v2_app:app --host 0.0.0.0 --port $Port
