<#
.SYNOPSIS
    Install or update Antigravity Context Card on Windows (Desktop 2.0 / IDE / CLI).
.EXAMPLE
    irm https://raw.githubusercontent.com/Shawn1565/antigravity-context-card/main/install.ps1 | iex
.EXAMPLE
    & ([scriptblock]::Create((irm https://raw.githubusercontent.com/Shawn1565/antigravity-context-card/main/install.ps1))) -Cli
#>
[CmdletBinding()]
param(
    [switch]$Cli
)

$ErrorActionPreference = 'Stop'

$RepoUrl   = 'https://github.com/Shawn1565/antigravity-context-card.git'
$PluginDir = Join-Path $env:USERPROFILE '.gemini\config\plugins\context-card'

function Invoke-NativeQuiet {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$ArgumentList = @()
    )
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $FilePath @ArgumentList *> $null
        return $LASTEXITCODE
    } catch {
        return 1
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$ArgumentList = @()
    )
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $FilePath @ArgumentList
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Test-RealPython310 {
    param([string]$ExePath)
    if (-not $ExePath -or -not (Test-Path -LiteralPath $ExePath -PathType Leaf)) {
        return $false
    }
    if ($ExePath -match '(?i)\\Microsoft\\WindowsApps\\') {
        return $false
    }
    $rc = Invoke-NativeQuiet -FilePath $ExePath -ArgumentList @('-c', 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)')
    return ($rc -eq 0)
}

function Find-WindowsPython {
    # 1. Python Launcher (`py -3`) resolves real python.org installs reliably
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $resolved = (& $pyLauncher.Source -3 -c "import sys; print(sys.executable)" 2>$null | Select-Object -First 1)
            if ($resolved) {
                $resolved = $resolved.Trim()
                if (Test-RealPython310 $resolved) { return $resolved }
            }
        } catch {} finally {
            $ErrorActionPreference = $prev
        }
    }

    # 2. Scan PATH for real python.exe / python3.exe (skipping Microsoft Store stubs)
    foreach ($name in @('python', 'python3')) {
        $cmds = Get-Command $name -All -ErrorAction SilentlyContinue
        foreach ($c in $cmds) {
            if ($c.Source -and (Test-RealPython310 $c.Source)) {
                return $c.Source
            }
        }
    }

    # 3. Common per-user & system install locations
    $globs = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python3*\python.exe'),
        (Join-Path $env:ProgramFiles 'Python3*\python.exe'),
        (Join-Path $env:USERPROFILE 'miniconda3\python.exe'),
        (Join-Path $env:USERPROFILE 'anaconda3\python.exe')
    )
    foreach ($g in $globs) {
        $pyCandidates = Get-Item -Path $g -ErrorAction SilentlyContinue | Sort-Object FullName -Descending
        foreach ($m in $pyCandidates) {
            if (Test-RealPython310 $m.FullName) {
                return $m.FullName
            }
        }
    }

    return $null
}

Write-Host "==> Installing Antigravity Context Card into $PluginDir"

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Error "git is required. Install Git for Windows (https://git-scm.com/download/win) and re-run."
    exit 1
}

$PythonExe = Find-WindowsPython
if (-not $PythonExe) {
    Write-Error "Python 3.10+ is required (Microsoft Store python3 stub is not supported). Install Python 3.10+ from https://www.python.org/downloads/ (check 'Add python.exe to PATH') and re-run."
    exit 1
}
Write-Host "==> Using Python: $PythonExe"

$ParentDir = Split-Path -Parent $PluginDir
if (-not (Test-Path -LiteralPath $ParentDir)) {
    New-Item -ItemType Directory -Path $ParentDir -Force | Out-Null
}

if (Test-Path -LiteralPath (Join-Path $PluginDir '.git')) {
    Write-Host "==> Existing installation found; resetting generated configs and updating via git pull --ff-only..."
    [void](Invoke-NativeQuiet -FilePath 'git' -ArgumentList @('-C', $PluginDir, 'checkout', '--', 'mcp_config.json', 'hooks.json'))
    $pullRc = Invoke-Native -FilePath 'git' -ArgumentList @('-C', $PluginDir, 'pull', '--ff-only')
    if ($pullRc -ne 0) {
        Write-Error "git pull failed in $PluginDir. Resolve local changes or remove the folder and re-run."
        exit 1
    }
} elseif (Test-Path -LiteralPath $PluginDir) {
    Write-Error "$PluginDir already exists and is not a git repo. Move or remove it first."
    exit 1
} else {
    $cloneRc = Invoke-Native -FilePath 'git' -ArgumentList @('clone', $RepoUrl, $PluginDir)
    if ($cloneRc -ne 0) {
        Write-Error "git clone failed."
        exit 1
    }
}

$mcpCheck = Invoke-NativeQuiet -FilePath $PythonExe -ArgumentList @('-c', 'import mcp')
if ($mcpCheck -eq 0) {
    Write-Host "==> Python MCP SDK already installed."
} else {
    Write-Host "==> Installing Python MCP SDK (mcp>=1.2.0) for Desktop/IDE side panel..."
    $pipRc = Invoke-Native -FilePath $PythonExe -ArgumentList @('-m', 'pip', 'install', '--user', 'mcp>=1.2.0')
    if ($pipRc -ne 0) {
        $pipRc = Invoke-Native -FilePath $PythonExe -ArgumentList @('-m', 'pip', 'install', 'mcp>=1.2.0')
    }
    if ((Invoke-NativeQuiet -FilePath $PythonExe -ArgumentList @('-c', 'import mcp')) -ne 0) {
        Write-Warning "Could not auto-install 'mcp>=1.2.0'. Run manually: `"$PythonExe`" -m pip install `"mcp>=1.2.0`""
    } else {
        Write-Host "==> Installed mcp>=1.2.0."
    }
}

Write-Host "==> Binding plugin MCP server & hooks to Windows Python..."
$cfgRc = Invoke-Native -FilePath $PythonExe -ArgumentList @((Join-Path $PluginDir 'configure_windows.py'), '--python', $PythonExe, '--plugin-root', $PluginDir)
if ($cfgRc -ne 0) {
    Write-Error "configure_windows.py failed."
    exit 1
}

if ($Cli) {
    Write-Host "==> Configuring Antigravity CLI statusLine..."
    [void](Invoke-Native -FilePath $PythonExe -ArgumentList @((Join-Path $PluginDir 'cli_setup.py'), 'install', '--no-tmux'))
}

Write-Host ""
Write-Host "[OK] Antigravity Context Card is installed at $PluginDir"
Write-Host "  * Fully quit & reopen Antigravity Desktop 2.0 / IDE (so the updated MCP server & hooks reload)."
Write-Host "  * Open a chat or click '+ -> Context' in the right side panel."
