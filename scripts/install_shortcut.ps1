<#
.SYNOPSIS
    Creates Windows Desktop and Start Menu shortcuts for AutoClipper.
.DESCRIPTION
    Uses native Windows WScript.Shell COM (zero external dependencies) to create
    AutoClipper.lnk pointing to launch.bat with pinned WorkingDirectory and custom icon.
#>

[CmdletBinding()]
param(
    [string]$Desktop = "true",
    [string]$StartMenu = "true",
    [string]$CustomTarget = "",
    [string]$CustomIcon = "",
    [string]$CustomOutputDir = ""
)

$ErrorActionPreference = "Stop"

$CreateDesktop   = ($Desktop -ne "false" -and $Desktop -ne "0" -and $Desktop -ne "$false" -and $Desktop -ne "")
$CreateStartMenu = ($StartMenu -ne "false" -and $StartMenu -ne "0" -and $StartMenu -ne "$false" -and $StartMenu -ne "")

# Determine canonical paths relative to script location
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$TargetBat = if ($CustomTarget -ne "") { $CustomTarget } else { Join-Path $RepoRoot "launch.bat" }
$IconFile  = if ($CustomIcon -ne "")   { $CustomIcon }   else { Join-Path $RepoRoot "assets\icons\autoclipper.ico" }

Write-Host "AutoClipper Shortcut Installer" -ForegroundColor Cyan
Write-Host "Target Script : $TargetBat"
Write-Host "Icon Asset    : $IconFile"
Write-Host "Working Dir   : $RepoRoot"

$WshShell = New-Object -ComObject WScript.Shell

if ($CreateDesktop) {
    try {
        $DesktopPath = if ($CustomOutputDir -ne "") { $CustomOutputDir } else { [Environment]::GetFolderPath([Environment+SpecialFolder]::Desktop) }
        $ShortcutPath = Join-Path $DesktopPath "AutoClipper.lnk"
        $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
        $Shortcut.TargetPath = $TargetBat
        $Shortcut.WorkingDirectory = $RepoRoot
        if (Test-Path $IconFile) {
            $Shortcut.IconLocation = "$IconFile,0"
        }
        $Shortcut.Description = "AutoClipper - Sovereign AI Studio"
        $Shortcut.Save()
        Write-Host "[OK] Desktop shortcut created: $ShortcutPath" -ForegroundColor Green
    }
    catch {
        Write-Warning "Could not create Desktop shortcut: $_"
    }
}

if ($CreateStartMenu) {
    try {
        $StartMenuPath = [Environment]::GetFolderPath([Environment+SpecialFolder]::StartMenu)
        $ProgramsPath = Join-Path $StartMenuPath "Programs"
        if (-not (Test-Path $ProgramsPath)) {
            $ProgramsPath = $StartMenuPath
        }
        $ShortcutPath = Join-Path $ProgramsPath "AutoClipper.lnk"
        $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
        $Shortcut.TargetPath = $TargetBat
        $Shortcut.WorkingDirectory = $RepoRoot
        if (Test-Path $IconFile) {
            $Shortcut.IconLocation = "$IconFile,0"
        }
        $Shortcut.Description = "AutoClipper - Sovereign AI Studio"
        $Shortcut.Save()
        Write-Host "[OK] Start Menu shortcut created: $ShortcutPath" -ForegroundColor Green
    }
    catch {
        Write-Warning "Could not create Start Menu shortcut: $_"
    }
}
