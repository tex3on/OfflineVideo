[CmdletBinding()]
param([switch]$NoDesktop, [switch]$Uninstall)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Icon = Join-Path $Root "assets\logo\app_icon.ico"
$Target = Join-Path $Root "OfflineVideo.bat"
$Links = @(
  (Join-Path ([Environment]::GetFolderPath("Programs")) "OfflineVideo.lnk")
)
if (-not $NoDesktop) { $Links += (Join-Path ([Environment]::GetFolderPath("Desktop")) "OfflineVideo.lnk") }

if ($Uninstall) {
  $all = @($Links) + (Join-Path ([Environment]::GetFolderPath("Desktop")) "OfflineVideo.lnk")
  $all | ForEach-Object { if (Test-Path $_) { Remove-Item $_ -Force; Write-Host "Removed $_" } }
  return
}

Write-Host "[1/2] Preparing environment (first run downloads dependencies)..."
& (Join-Path $Root "setup_env.ps1")
if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) { throw "setup_env.ps1 failed" }

Write-Host "[2/2] Creating shortcuts..."
$shell = New-Object -ComObject WScript.Shell
foreach ($path in $Links) {
  $s = $shell.CreateShortcut($path)
  $s.TargetPath = $Target
  $s.WorkingDirectory = $Root
  $s.IconLocation = "$Icon,0"
  $s.WindowStyle = 7
  $s.Description = "OfflineVideo"
  $s.Save()
  Write-Host "Created $path"
}
Write-Host "Done. Launch OfflineVideo from the desktop or Start menu."
