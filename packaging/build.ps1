<#
.SYNOPSIS
  Makes dist\Emerus (the app with Python inside) and dist\Emerus-Setup-<version>.exe.
.DESCRIPTION
  Needs PyInstaller in the Python you pass, Inno Setup 7, and the speech and voice models (scripts\setup.ps1 -DownloadModels).
#>
param(
    [string]$Python = ".venv\Scripts\python.exe",
    [string]$Iscc = "$env:ProgramFiles\Inno Setup 7\ISCC.exe",
    [string]$Models = "models",
    [string]$Out = "dist"
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$env:EMERUS_MODELS_DIR = (Resolve-Path $Models).Path

& $Python packaging\prepare.py
if ($LASTEXITCODE) { throw "prepare.py failed" }
& $Python packaging\pictures.py
if ($LASTEXITCODE) { throw "pictures.py failed" }
& $Python -m PyInstaller packaging\emerus.spec --noconfirm --clean --distpath $Out --workpath build
if ($LASTEXITCODE) { throw "PyInstaller failed" }
$version = & $Python -c "import emerus; print(emerus.__version__)"
& $Iscc "/DVersion=$version" "/DSource=$((Resolve-Path "$Out\Emerus").Path)" "/O$((Resolve-Path $Out).Path)" packaging\emerus.iss
if ($LASTEXITCODE) { throw "Inno Setup failed" }
Get-Item "$Out\Emerus-Setup-$version.exe" | Select-Object Name, Length
