[CmdletBinding()]
param(
    [string]$TargetDllPath = ""
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if (-not $TargetDllPath) {
    $TargetDllPath = Join-Path (Join-Path $RootDir "bin") "libmpv-2.dll"
}

if (Test-Path $TargetDllPath) {
    Write-Host "libmpv-2.dll already exists at $TargetDllPath"
    exit 0
}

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
if ($env:GITHUB_TOKEN) {
    $Headers["Authorization"] = "Bearer $($env:GITHUB_TOKEN)"
}

$SelectedAsset = $null
foreach ($Repo in $Repos) {
    $ApiUrl = "https://api.github.com/repos/$Repo/releases/latest"
    Write-Host "Querying $ApiUrl for libmpv-2.dll..."
    try {
        $Release = Invoke-RestMethod -Uri $ApiUrl -Headers $Headers -TimeoutSec 45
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
    Invoke-WebRequest -Uri $SelectedAsset.browser_download_url -OutFile $TempArchive -Headers @{ "User-Agent" = "OfflineVideo-Setup/1.0" } -TimeoutSec 240

    New-Item -ItemType Directory -Path $TempExtractDir -Force | Out-Null
    $SevenZip = Get-Command 7z -ErrorAction SilentlyContinue
    if ($SevenZip) {
        & 7z e $TempArchive "-o$TempExtractDir" "libmpv-2.dll" -r -y | Out-Null
    } else {
        $ArchiveEntries = & tar -tf $TempArchive
        $DllEntry = $ArchiveEntries | ForEach-Object { $_.Trim() } | Where-Object {
            $_ -match '(^|[\\/])libmpv-2\.dll$'
        } | Select-Object -First 1
        if (-not $DllEntry) {
            throw "libmpv-2.dll not found inside $($SelectedAsset.name)."
        }
        & tar -xf $TempArchive -C $TempExtractDir $DllEntry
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
