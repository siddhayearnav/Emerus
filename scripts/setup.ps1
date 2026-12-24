<#
.SYNOPSIS
  Sets up Emerus on Windows. No administrator rights needed.

.DESCRIPTION
  1. Creates a Python virtual environment in .venv and installs the packages
     listed in requirements.txt (from pypi.org).
  2. With -DownloadModels, downloads the local model files Emerus needs. It
     tells you each URL first and asks before downloading. These are the ONLY
     network downloads; Emerus itself does not use the network at runtime.
  3. Checks for Ollama (the local language model server) and can pull a model.
  4. Runs "python -m emerus --check" to report what is ready.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -DownloadModels
#>
param(
    [switch]$DownloadModels,
    [string]$OllamaModel = "llama3.2:3b",
    [string]$WhisperModel = "ggml-base.en.bin",
    [string]$PiperVoice = "en_US-joe-medium"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Ask($question) {
    $a = Read-Host "$question [y/N]"
    return $a -match '^(y|yes)$'
}

Write-Host "== Emerus setup ==" -ForegroundColor Cyan
Write-Host "Project folder: $Root"

# ---------------------------------------------------------------- Python
$py = $null
foreach ($v in @("3.12", "3.13", "3.11")) {
    try {
        & py "-$v" -c "import sys" 2>$null
        if ($LASTEXITCODE -eq 0) { $py = @("py", "-$v"); break }
    } catch {}
}
if (-not $py) {
    try {
        $ver = & python -c "import sys; print('%d.%d' % sys.version_info[:2])"
        if ($ver -in @("3.11", "3.12", "3.13")) { $py = @("python") }
    } catch {}
}
if (-not $py) {
    Write-Host "Python 3.11, 3.12 or 3.13 is required. Install Python 3.12 from python.org (tick 'Add python.exe to PATH'), then run this again." -ForegroundColor Red
    exit 1
}
Write-Host "Using Python: $($py -join ' ')"

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment in .venv ..."
    $pyArgs = @()
    if ($py.Length -gt 1) { $pyArgs = $py[1..($py.Length - 1)] }
    & $py[0] @pyArgs -m venv .venv
}
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
Write-Host "Installing packages from pypi.org ..."
& $venvPy -m pip install --upgrade pip | Out-Null
& $venvPy -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { Write-Host "Package install failed." -ForegroundColor Red; exit 1 }

# ---------------------------------------------------------------- Models
New-Item -ItemType Directory -Force -Path "models\whisper", "models\piper", "models\kokoro", "models\wakeword" | Out-Null

# What the downloaded files must be, byte for byte. A changed file is deleted instead of used.
$Known = @{
    "ggml-base.en.bin" = "a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002"
    "en_US-joe-medium.onnx" = "abf4b998e34045cbd00eaf050de2de620f81ded6eb8b85a24b022a1c2b3f08d2"
    "en_US-lessac-medium.onnx" = "5efe09e69902187827af646e1a6e9d269dee769f9877d17b16b1b46eeaaf019f"
    "kokoro-v1.0.fp16.onnx" = "c1610a859f3bdea01107e73e50100685af38fff88f5cd8e5c56df109ec880204"
    "voices-v1.0.bin" = "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"
}
function Confirm-Model($Path) {
    $want = $Known[(Split-Path $Path -Leaf)]
    if ($want -and (Test-Path $Path) -and (Get-FileHash $Path -Algorithm SHA256).Hash -ne $want) {
        Remove-Item $Path
        Write-Host "$Path isn't the file it should be, so it was deleted. Run setup again." -ForegroundColor Red
        exit 1
    }
}

if ($DownloadModels) {
    $whisperUrl = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/$WhisperModel"
    $whisperOut = "models\whisper\$WhisperModel"
    Write-Host ""
    Write-Host "Model downloads (one time). Each is a plain file download; nothing about you is sent." -ForegroundColor Cyan
    Write-Host "  Speech recognition: $whisperUrl  (~150 MB for base.en)"
    $kokoroUrl = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
    Write-Host "  Slower, deep voice: Kokoro model and voices from $kokoroUrl (~205 MB)"
    Write-Host "  Voices:             Piper voices '$PiperVoice' and 'en_US-lessac-medium' from huggingface.co/rhasspy/piper-voices (~60 MB each)"
    Write-Host "  Wake word:          openWakeWord 'hey_jarvis' and feature models from github.com/dscripka/openWakeWord releases (~5 MB)"
    if (Ask "Download these now?") {
        if (-not (Test-Path $whisperOut)) {
            Write-Host "Downloading $WhisperModel ..."
            Invoke-WebRequest -Uri $whisperUrl -OutFile $whisperOut -UseBasicParsing
            Confirm-Model $whisperOut
        } else { Write-Host "Already have $WhisperModel" }

        foreach ($v in @($PiperVoice, "en_US-lessac-medium") | Select-Object -Unique) {
            if (-not (Test-Path "models\piper\$v.onnx")) {
                Write-Host "Downloading Piper voice $v ..."
                & $venvPy -m piper_tts.download_voices $v --download-dir models\piper
                if ($LASTEXITCODE -ne 0) { & $venvPy -m piper.download_voices $v --download-dir models\piper }
                Confirm-Model "models\piper\$v.onnx"
            } else { Write-Host "Already have $v" }
        }

        foreach ($f in @("kokoro-v1.0.fp16.onnx", "voices-v1.0.bin")) {
            if (-not (Test-Path "models\kokoro\$f")) {
                Write-Host "Downloading $f ..."
                Invoke-WebRequest -Uri "$kokoroUrl/$f" -OutFile "models\kokoro\$f.part" -UseBasicParsing
                Move-Item "models\kokoro\$f.part" "models\kokoro\$f"
                Confirm-Model "models\kokoro\$f"
            } else { Write-Host "Already have $f" }
        }

        Write-Host "Downloading wake word model ..."
        & $venvPy -c "import openwakeword, openwakeword.utils as u; f=getattr(u,'download_models',None); f(model_names=['hey_jarvis']) if f else print('Wake word models are bundled with this openWakeWord version.')"
    } else {
        Write-Host "Skipped downloads. Voice features will show setup messages until the files are in models\." -ForegroundColor Yellow
    }
}

# ---------------------------------------------------------------- Ollama
Write-Host ""
$ollama = Get-Command ollama -ErrorAction SilentlyContinue
if (-not $ollama) {
    Write-Host "Ollama (local language model) is not installed. It is optional: built-in phrases work without it." -ForegroundColor Yellow
    Write-Host "  To install: winget install Ollama.Ollama   (or download from https://ollama.com/download)"
    Write-Host "  Then run:   ollama pull $OllamaModel"
} else {
    Write-Host "Ollama found: $($ollama.Source)"
    if (Ask "Pull the local model '$OllamaModel' now (about 2 GB)?") {
        & ollama pull $OllamaModel
    }
    if ([Environment]::GetEnvironmentVariable("OLLAMA_NO_CLOUD", "User") -ne "1") {
        Write-Host "Ollama has optional cloud features. Setting OLLAMA_NO_CLOUD=1 turns them off so prompts can't leave this PC."
        if (Ask "Set OLLAMA_NO_CLOUD=1 for your user account (restart Ollama afterwards)?") {
            [Environment]::SetEnvironmentVariable("OLLAMA_NO_CLOUD", "1", "User")
            Write-Host "Done. Quit Ollama from its tray icon and start it again."
        }
    }
}

# ---------------------------------------------------------------- Check
Write-Host ""
Write-Host "== Status ==" -ForegroundColor Cyan
& $venvPy -m emerus --check
Write-Host ""
Write-Host "Start Emerus by double-clicking run_emerus.bat (or run_emerus_debug.bat to see logs)." -ForegroundColor Green
