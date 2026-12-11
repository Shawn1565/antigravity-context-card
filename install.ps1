<#
.SYNOPSIS
    Install or update Antigravity Context Card on Windows (Desktop 2.0 / IDE / CLI),
    optionally installing Antigravity CLI (`agy`) and guiding Google subscription OAuth login.
.EXAMPLE
    irm https://raw.githubusercontent.com/Shawn1565/antigravity-context-card/main/install.ps1 | iex
.EXAMPLE
    & ([scriptblock]::Create((irm https://raw.githubusercontent.com/Shawn1565/antigravity-context-card/main/install.ps1))) -NoAgy
.EXAMPLE
    & ([scriptblock]::Create((irm https://raw.githubusercontent.com/Shawn1565/antigravity-context-card/main/install.ps1))) -Cli
#>
[CmdletBinding()]
param(
    [switch]$Cli,
    [switch]$NoAgy
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
} catch {}

$RepoUrl        = 'https://github.com/Shawn1565/antigravity-context-card.git'
$ZipUrl         = 'https://github.com/Shawn1565/antigravity-context-card/archive/refs/heads/main.zip'
$AgyInstallUrl  = 'https://antigravity.google/cli/install.ps1'
$PluginDir      = Join-Path $env:USERPROFILE '.gemini\config\plugins\context-card'

function Invoke-NativeQuiet {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$ArgumentList = @()
    )
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $FilePath @ArgumentList *> $null
        return [int]$LASTEXITCODE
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
        & $FilePath @ArgumentList | Out-Host
        return [int]$LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Test-WorkingGit {
    $gitCmd = Get-Command git -ErrorAction SilentlyContinue
    if (-not $gitCmd) { return $false }
    return ((Invoke-NativeQuiet -FilePath $gitCmd.Source -ArgumentList @('--version')) -eq 0)
}

function Install-FromZip {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$TargetDir
    )
    $tmpRoot = Join-Path $env:TEMP ("context-card-install-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
    $zipPath = Join-Path $tmpRoot 'repo.zip'
    $extDir  = Join-Path $tmpRoot 'extract'
    New-Item -ItemType Directory -Path $tmpRoot -Force | Out-Null
    try {
        Write-Host "==> Downloading release archive from GitHub..."
        Invoke-WebRequest -Uri $Url -OutFile $zipPath -UseBasicParsing
        Expand-Archive -Path $zipPath -DestinationPath $extDir -Force
        $inner = Get-ChildItem -Path $extDir -Directory | Select-Object -First 1
        if (-not $inner) {
            throw "Downloaded archive did not contain a top-level folder."
        }
        if (-not (Test-Path -LiteralPath $TargetDir)) {
            New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
        }
        Copy-Item -Path (Join-Path $inner.FullName '*') -Destination $TargetDir -Recurse -Force
    } finally {
        if (Test-Path -LiteralPath $tmpRoot) {
            Remove-Item -LiteralPath $tmpRoot -Recurse -Force -ErrorAction SilentlyContinue
        }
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

function Find-WindowsAgy {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'agy\bin\agy.exe'),
        (Join-Path $env:USERPROFILE '.local\bin\agy.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\agy\agy.exe')
    )
    foreach ($p in $candidates) {
        if ($p -and (Test-Path -LiteralPath $p -PathType Leaf)) {
            return $p
        }
    }
    $cmd = Get-Command agy -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -and (Test-Path -LiteralPath $cmd.Source -PathType Leaf)) {
        return $cmd.Source
    }
    return $null
}

function Test-IsInteractiveShell {
    if ($env:CONTEXT_CARD_NONINTERACTIVE -eq '1') { return $false }
    try {
        return ([Environment]::UserInteractive -and (-not [Console]::IsInputRedirected))
    } catch {
        return $false
    }
}

Write-Host "==> Installing Antigravity Context Card into $PluginDir"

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

$HasGit = Test-WorkingGit
$InstalledViaGit = $false

if ($HasGit -and (Test-Path -LiteralPath (Join-Path $PluginDir '.git'))) {
    Write-Host "==> Existing git installation found; resetting generated configs and updating..."
    [void](Invoke-NativeQuiet -FilePath 'git' -ArgumentList @('-C', $PluginDir, 'checkout', '--', 'mcp_config.json', 'hooks.json'))
    $pullRc = Invoke-Native -FilePath 'git' -ArgumentList @('-C', $PluginDir, 'pull', '--ff-only')
    if ($pullRc -eq 0) {
        $InstalledViaGit = $true
    } else {
        Write-Warning "git pull failed; falling back to GitHub archive download..."
    }
} elseif ($HasGit -and -not (Test-Path -LiteralPath $PluginDir)) {
    $cloneRc = Invoke-Native -FilePath 'git' -ArgumentList @('clone', $RepoUrl, $PluginDir)
    if ($cloneRc -eq 0) {
        $InstalledViaGit = $true
    } else {
        Write-Warning "git clone failed; falling back to GitHub archive download..."
    }
}

if (-not $InstalledViaGit) {
    Install-FromZip -Url $ZipUrl -TargetDir $PluginDir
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

$AgySignedIn = $false
$AgyExe = $null
if (-not $NoAgy) {
    $AgyExe = Find-WindowsAgy
    if (-not $AgyExe) {
        Write-Host "==> Installing Antigravity CLI (agy) for zero-key Gemini subscription Suggested Replies..."
        try {
            # Run official Google installer in an isolated child scope so its StrictMode never leaks
            $agyScript = Invoke-RestMethod -Uri $AgyInstallUrl
            & ([scriptblock]::Create($agyScript)) | Out-Host
        } catch {
            Write-Warning "Could not auto-install Antigravity CLI (agy): $($_.Exception.Message)"
            Write-Warning "Context monitoring still works 100% offline. You can install agy later or set an API key in the panel."
        }
        $AgyExe = Find-WindowsAgy
    } else {
        Write-Host "==> Antigravity CLI (agy) already installed: $AgyExe"
    }

    if ($AgyExe) {
        $agyBinDir = Split-Path -Parent $AgyExe
        if ($env:PATH -notlike "*$agyBinDir*") {
            $env:PATH = "$agyBinDir;$env:PATH"
        }
        if ((Invoke-NativeQuiet -FilePath $AgyExe -ArgumentList @('login', '--status')) -eq 0) {
            Write-Host "==> Antigravity CLI (agy) is already signed in."
            $AgySignedIn = $true
        } elseif (Test-IsInteractiveShell) {
            Write-Host "==> Opening browser to sign in with your Google subscription (agy login)..."
            Write-Host "    (Click Allow in the browser, or press Ctrl+C to skip and sign in later.)"
            try {
                [void](Invoke-Native -FilePath $AgyExe -ArgumentList @('login'))
            } catch {
                Write-Warning "Skipped or interrupted agy login. You can run `"$AgyExe`" login anytime later."
            }
            if ((Invoke-NativeQuiet -FilePath $AgyExe -ArgumentList @('login', '--status')) -eq 0) {
                $AgySignedIn = $true
            }
        } else {
            Write-Host "==> Non-interactive shell detected; run `"$AgyExe`" login once to enable Google subscription Suggested Replies."
        }
    }
}

Write-Host "==> Binding plugin MCP server & hooks to Windows Python..."
$cfgArgs = @((Join-Path $PluginDir 'configure_windows.py'), '--python', $PythonExe, '--plugin-root', $PluginDir)
if ($AgySignedIn) {
    $cfgArgs += '--auto-agy'
}
$cfgRc = Invoke-Native -FilePath $PythonExe -ArgumentList $cfgArgs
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
if ($AgySignedIn) {
    Write-Host "  * Suggested Replies: Ready via your Google subscription (agy) -- zero API key needed."
} elseif ($AgyExe) {
    Write-Host "  * Suggested Replies: Run `"$AgyExe`" login once in PowerShell, then click 'Use Subscription (agy)' in the panel."
}
