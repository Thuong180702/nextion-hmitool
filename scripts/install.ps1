<#
.SYNOPSIS
    One-command setup for hmitool (Python CLI + dependencies + PATH + AI Agent Plugins/Skills for Antigravity, Claude Code, and Codex).
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Targets all
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Targets claude,codex
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -NoPlugin
#>
[CmdletBinding()]
param(
    [switch]$SystemPython,
    [switch]$NoPath,
    [switch]$NoPlugin,
    [string[]]$Targets = @("auto")
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

function Find-Python3 {
    $candidates = @()
    foreach ($ver in @("313", "312", "311", "310", "39")) {
        $p = Join-Path $env:LOCALAPPDATA "Programs\Python\Python$ver\python.exe"
        if (Test-Path $p) { $candidates += $p }
    }
    $cmdPy = Get-Command python -ErrorAction SilentlyContinue
    if ($cmdPy) { $candidates += $cmdPy.Source }

    foreach ($exe in $candidates) {
        try {
            $verStr = & $exe -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
            if ($verStr -match '^3\.(\d+)$' -and [int]$Matches[1] -ge 9) {
                return $exe
            }
        } catch {}
    }
    throw "Khong tim thay Python >= 3.9. Hay cai Python 3.9+ tu https://www.python.org/downloads/ roi chay lai."
}

function Resolve-AgentTargets {
    param([string[]]$RawTargets)
    $flat = @()
    foreach ($t in $RawTargets) {
        foreach ($part in ($t -split ',')) {
            $v = $part.Trim().ToLowerInvariant()
            if ($v) { $flat += $v }
        }
    }
    if ($flat -contains "all") {
        return @("antigravity", "claude", "codex")
    }
    if ($flat -contains "auto") {
        $detected = @()
        if (Test-Path (Join-Path $env:USERPROFILE ".gemini")) { $detected += "antigravity" }
        if (Test-Path (Join-Path $env:USERPROFILE ".claude")) { $detected += "claude" }
        if (Test-Path (Join-Path $env:USERPROFILE ".codex"))  { $detected += "codex" }
        if ($detected.Count -eq 0) {
            # Default to Antigravity if no agent directory exists yet
            $detected = @("antigravity")
        }
        return $detected
    }
    $valid = @("antigravity", "claude", "codex")
    foreach ($item in $flat) {
        if ($valid -notcontains $item) {
            throw "Target khong hop le: '$item'. Chi ho tro: auto, all, antigravity, claude, codex."
        }
    }
    return ($flat | Select-Object -Unique)
}

function Install-SkillFile {
    param(
        [string]$DestSkillDir,
        [string]$Label
    )
    $srcSkill = Join-Path $RepoRoot "skills\nextion-hmitool\SKILL.md"
    if (-not (Test-Path $srcSkill)) {
        throw "Khong tim thay $srcSkill"
    }
    New-Item -ItemType Directory -Force -Path $DestSkillDir | Out-Null
    $content = [IO.File]::ReadAllText($srcSkill, [Text.Encoding]::UTF8)
    $content = $content.Replace("<plugin_root>", $RepoRoot)
    $destFile = Join-Path $DestSkillDir "SKILL.md"
    [IO.File]::WriteAllText($destFile, $content, (New-Object Text.UTF8Encoding($false)))
    Write-Host "Da cai skill cho ${Label}: $destFile" -ForegroundColor Green
}

Write-Host "=== Cai dat hmitool tu: $RepoRoot ===" -ForegroundColor Cyan
$PyExe = Find-Python3
Write-Host "Python: $PyExe"

if ($SystemPython) {
    Write-Host "Dang cai hmitool vao moi truong Python hien tai..."
    & $PyExe -m pip install --upgrade pip
    & $PyExe -m pip install -e $RepoRoot
    $BinDir = $RepoRoot
    $RunnerExe = $PyExe
} else {
    $VenvDir = Join-Path $RepoRoot ".venv"
    $VenvPy = Join-Path $VenvDir "Scripts\python.exe"
    if (-not (Test-Path $VenvPy)) {
        Write-Host "Dang tao virtual environment (.venv)..."
        & $PyExe -m venv $VenvDir
    }
    Write-Host "Dang cai dat hmitool va cac thu vien phu thuoc..."
    & $VenvPy -m pip install --upgrade pip
    & $VenvPy -m pip install -e $RepoRoot
    $BinDir = Join-Path $VenvDir "Scripts"
    $RunnerExe = $VenvPy
}

if (-not $NoPath) {
    $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $parts = @()
    if ($UserPath) { $parts = $UserPath -split ';' | Where-Object { $_ -ne '' } }
    if ($parts -notcontains $BinDir) {
        $NewPath = ($parts + $BinDir) -join ';'
        [Environment]::SetEnvironmentVariable("Path", $NewPath, "User")
        if (($env:Path -split ';') -notcontains $BinDir) {
            $env:Path = "$BinDir;$env:Path"
        }
        Write-Host "Da them vao User PATH: $BinDir (mo terminal moi de go 'hmitool' o moi noi)" -ForegroundColor Green
    } else {
        Write-Host "User PATH da co: $BinDir"
    }
}

if (-not $NoPlugin) {
    $resolvedTargets = Resolve-AgentTargets -RawTargets $Targets
    Write-Host "Dang cai dat plugin/skill cho: $($resolvedTargets -join ', ')" -ForegroundColor Cyan

    if ($resolvedTargets -contains "antigravity") {
        $PluginsRoot = Join-Path $env:USERPROFILE ".gemini\config\plugins"
        $PluginTarget = Join-Path $PluginsRoot "hmitool"
        $normRepo = $RepoRoot.TrimEnd('\').ToLowerInvariant()
        $normTarget = $PluginTarget.TrimEnd('\').ToLowerInvariant()

        if ($normRepo -eq $normTarget) {
            Write-Host "hmitool da nam san trong thu muc Antigravity plugins: $PluginTarget" -ForegroundColor Green
        } else {
            New-Item -ItemType Directory -Force -Path $PluginsRoot | Out-Null
            if (Test-Path $PluginTarget) {
                $item = Get-Item $PluginTarget -Force
                if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                    $item.Delete()
                } else {
                    Remove-Item -Path $PluginTarget -Recurse -Force
                }
            }
            New-Item -ItemType Directory -Force -Path $PluginTarget | Out-Null
            $includeItems = @(
                "plugin.json", ".claude-plugin", "skills", "rules",
                "hmitool", "scripts", "hmitool.bat", "hmitool.sh",
                "pyproject.toml", "README.md"
            )
            foreach ($rel in $includeItems) {
                $src = Join-Path $RepoRoot $rel
                if (Test-Path $src) {
                    Copy-Item -Path $src -Destination (Join-Path $PluginTarget $rel) -Recurse -Force
                }
            }
            Get-ChildItem -Path $PluginTarget -Directory -Recurse -Filter "__pycache__" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
            Write-Host "Da cai Antigravity plugin vao: $PluginTarget" -ForegroundColor Green
        }
    }

    if ($resolvedTargets -contains "claude") {
        $claudeSkillDir = Join-Path $env:USERPROFILE ".claude\skills\nextion-hmitool"
        Install-SkillFile -DestSkillDir $claudeSkillDir -Label "Claude Code"
    }

    if ($resolvedTargets -contains "codex") {
        $codexSkillDir = Join-Path $env:USERPROFILE ".codex\skills\nextion-hmitool"
        Install-SkillFile -DestSkillDir $codexSkillDir -Label "Codex"
    }
}

Write-Host "`n=== Kiem tra moi truong (hmitool doctor) ===" -ForegroundColor Cyan
Push-Location $RepoRoot
try {
    & $RunnerExe -m hmitool doctor
} finally {
    Pop-Location
}
