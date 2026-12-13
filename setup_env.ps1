[CmdletBinding()]
param(
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvDir = Join-Path $RootDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$ReqFile = Join-Path $RootDir "requirements.txt"
$BinDir = Join-Path $RootDir "bin"
$LibMpvPath = Join-Path $BinDir "libmpv-2.dll"

function Test-VenvDependencies {
    param([string]$PythonExe)
    if (-not (Test-Path $PythonExe)) {
        return $false
    }
    $checkCode = @"
import importlib.metadata as md
import importlib.util

required = {
    "PySide6-Essentials": "6.12.1",
    "python-mpv": "1.0.8",
    "imageio-ffmpeg": "0.8.2",
    "httpx": "0.29.0",
    "beautifulsoup4": "4.15.0",
    "lxml": "6.2.1",
    "pytest": "9.2.0",
}
for pkg, ver in required.items():
    if md.version(pkg) != ver:
        raise SystemExit(1)
pil_ver = tuple(int(p) for p in md.version("pillow").split(".")[:2])
if pil_ver < (11, 0):
    raise SystemExit(1)
if importlib.util.find_spec("offline_video") is None:
    raise SystemExit(1)
"@
    try {
        $checkCode | & $PythonExe - 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

function Install-LibMpv {
    param([string]$TargetDllPath)

    $TargetDir = Split-Path -Parent $TargetDllPath
    if (-not (Test-Path $TargetDir)) {
        New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
    }

    $Repos = @(
        "zhongfly/mpv-winbuild",
        "shinchiro/mpv-winbuild-cmake"
    )
    $Headers = @{
        "User-Agent" = "OfflineVideo-Setup/1.0"
        "Accept"     = "application/vnd.github+json"
    }

    $SelectedAsset = $null
    foreach ($Repo in $Repos) {
        $ApiUrl = "https://api.github.com/repos/$Repo/releases/latest"
        Write-Host "Querying $ApiUrl for libmpv-2.dll..."
        try {
            $Release = Invoke-RestMethod -Uri $ApiUrl -Headers $Headers -TimeoutSec 30
            if ($Release -and $Release.assets) {
                $SelectedAsset = $Release.assets | Where-Object {
                    $_.name -match '^mpv-dev-x86_64-2.*\.7z$' -and
                    $_.name -notmatch 'v3' -and
                    $_.name -notmatch 'lgpl'
                } | Select-Object -First 1
                if ($SelectedAsset) {
                    Write-Host "Selected asset: $($SelectedAsset.name) from $Repo"
                    break
                }
            }
        } catch {
            Write-Warning "Failed to query ${Repo}: $($_.Exception.Message)"
        }
    }

    if (-not $SelectedAsset) {
        throw "Could not find matching mpv-dev-x86_64-2*.7z release asset from GitHub."
    }

    $RunId = [Guid]::NewGuid().ToString("N")
    $TempArchive = Join-Path $env:TEMP "offlinevideo_mpv_$RunId.7z"
    $TempExtractDir = Join-Path $env:TEMP "offlinevideo_mpv_extract_$RunId"

    try {
        Write-Host "Downloading $($SelectedAsset.browser_download_url)..."
        Invoke-WebRequest -Uri $SelectedAsset.browser_download_url -OutFile $TempArchive -Headers @{ "User-Agent" = "OfflineVideo-Setup/1.0" } -TimeoutSec 180

        $ArchiveEntries = & tar -tf $TempArchive
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to inspect archive with tar -tf."
        }

        $DllEntry = $ArchiveEntries | ForEach-Object { $_.Trim() } | Where-Object {
            $_ -match '(^|[\\/])libmpv-2\.dll$'
        } | Select-Object -First 1

        if (-not $DllEntry) {
            throw "libmpv-2.dll not found inside $($SelectedAsset.name)."
        }

        New-Item -ItemType Directory -Path $TempExtractDir -Force | Out-Null
        & tar -xf $TempArchive -C $TempExtractDir $DllEntry
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to extract $DllEntry from $TempArchive."
        }

        $ExtractedDll = Get-ChildItem -Path $TempExtractDir -Recurse -Filter "libmpv-2.dll" | Select-Object -First 1
        if (-not $ExtractedDll) {
            throw "Extracted libmpv-2.dll could not be located in $TempExtractDir."
        }

        Copy-Item -Path $ExtractedDll.FullName -Destination $TargetDllPath -Force
        Write-Host "Installed libmpv-2.dll to $TargetDllPath"
    } finally {
        if (Test-Path $TempArchive) {
            Remove-Item -Path $TempArchive -Force -ErrorAction SilentlyContinue
        }
        if (Test-Path $TempExtractDir) {
            Remove-Item -Path $TempExtractDir -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

Write-Host "=== OfflineVideo Environment Setup ==="

if ($Force -or -not (Test-Path $VenvPython)) {
    Write-Host "Creating virtual environment at $VenvDir..."
    if ($Force -and (Test-Path $VenvDir)) {
        & python -m uv venv $VenvDir --python 3.12 --clear
    } else {
        & python -m uv venv $VenvDir --python 3.12
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create virtual environment."
    }
} else {
    Write-Host "Virtual environment already exists at $VenvDir."
}

if ($Force -or -not (Test-VenvDependencies -PythonExe $VenvPython)) {
    Write-Host "Installing dependencies from $ReqFile..."
    & python -m uv pip install --python $VenvPython -r $ReqFile
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install requirements."
    }

    Write-Host "Installing offline-video package in editable mode..."
    & python -m uv pip install --python $VenvPython -e $RootDir --no-deps
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install offline-video editable package."
    }
} else {
    Write-Host "Python dependencies and editable package already satisfied (offline idempotent)."
}

if ($Force -or -not (Test-Path $LibMpvPath)) {
    Install-LibMpv -TargetDllPath $LibMpvPath
} else {
    Write-Host "libmpv-2.dll already exists at $LibMpvPath (offline idempotent)."
}

Write-Host "Setup complete."
