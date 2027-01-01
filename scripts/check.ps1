<#
.SYNOPSIS
    KotoDeck unified local and CI verification entrypoint (F2).

.DESCRIPTION
    Locates the repository root from any working directory and executes the
    standard verification pipeline:
      Default:
        1. Ruff critical & anti-rot lint (E9,F63,F7,F82,F401,F841,B023)
        2. JS adapter loader syntax check (node --check)
        3. Python module bytecode compilation (compileall)
        4. Python unit test suite (unittest discover)
      With -Full:
        5. Desktop frontend clean install (npm ci) [unless -SkipNpmCi]
        6. Desktop frontend typecheck and build (npm run build)
        7. Tauri Rust shell check (cargo check) with safe placeholder sidecar

    PowerShell requirement:
      Windows PowerShell 5.1+ or PowerShell 7+ (pwsh).

    Dependency preparation:
      - Python 3.11+ (CI uses 3.13) with Pillow and Ruff:
          python -m pip install --upgrade pip pillow ruff
      - Node.js 22+ (for JS syntax check and desktop frontend build)
      - Rust stable toolchain + VS C++ Build Tools (required for -Full)

.PARAMETER Full
    Run desktop frontend (npm ci, npm run build) and Tauri Rust (cargo check)
    checks in addition to the default Python and JS checks.

.PARAMETER SkipNpmCi
    Only valid with -Full. Skip `npm ci` when desktop/node_modules is already
    prepared locally. CI always runs full `npm ci`.
#>
[CmdletBinding()]
param(
    [switch]$Full,
    [switch]$SkipNpmCi
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Ensure UTF-8 for Python subprocesses without breaking PS 5.1 native stderr handling
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

function Resolve-RepoRoot {
    param([string]$ScriptDir)
    $candidate = (Resolve-Path (Join-Path $ScriptDir '..')).Path
    $markers = @('run_server.py', 'CLAUDE.md', 'desktop\package.json')
    foreach ($m in $markers) {
        if (-not (Test-Path (Join-Path $candidate $m))) {
            throw "Unable to locate KotoDeck repository root from '$ScriptDir' (missing '$m')."
        }
    }
    return $candidate
}

function Assert-Tool {
    param(
        [string]$Name,
        [string]$InstallHint
    )
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if (-not $cmd) {
        Write-Host ""
        Write-Host "[FAIL] Required tool '$Name' was not found in PATH." -ForegroundColor Red
        Write-Host "       How to prepare: $InstallHint" -ForegroundColor Yellow
        exit 127
    }
    return $cmd.Source
}

function Resolve-RuffInvocation {
    $ruffCmd = Get-Command 'ruff' -ErrorAction SilentlyContinue
    if ($ruffCmd) {
        return @{
            Exe = $ruffCmd.Source
            PrefixArgs = @()
            Display = 'ruff'
        }
    }

    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & python -m ruff --version *> $null
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
    }

    if ($code -eq 0) {
        return @{
            Exe = 'python'
            PrefixArgs = @('-m', 'ruff')
            Display = 'python -m ruff'
        }
    }

    Write-Host ""
    Write-Host "[FAIL] Required tool 'ruff' was not found (neither 'ruff' in PATH nor 'python -m ruff')." -ForegroundColor Red
    Write-Host "       How to prepare: python -m pip install --upgrade ruff" -ForegroundColor Yellow
    exit 127
}

function Invoke-CheckStep {
    param(
        [string]$Name,
        [string]$WorkingDirectory,
        [string]$Executable,
        [string[]]$Arguments,
        [string]$DisplayCommand
    )

    Write-Host ""
    Write-Host "==> [$Name]" -ForegroundColor Cyan
    Write-Host "    cwd: $WorkingDirectory" -ForegroundColor DarkGray
    Write-Host "    cmd: $DisplayCommand" -ForegroundColor DarkGray

    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $exitCode = 0

    Push-Location $WorkingDirectory
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Executable @Arguments
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
        Pop-Location
        $sw.Stop()
    }

    $elapsed = '{0:N2}s' -f $sw.Elapsed.TotalSeconds
    if ($exitCode -ne 0) {
        Write-Host ""
        Write-Host "[FAIL] Step '$Name' failed (exit code: $exitCode, elapsed: $elapsed)." -ForegroundColor Red
        Write-Host "       Command: $DisplayCommand" -ForegroundColor Red
        Write-Host "       WorkDir: $WorkingDirectory" -ForegroundColor Red
        $script:FailureExitCode = $exitCode
        throw "Step '$Name' failed with exit code $exitCode."
    }

    Write-Host "[PASS] $Name ($elapsed)" -ForegroundColor Green
}

function Get-WindowsSidecarName {
    $arch = $env:PROCESSOR_ARCHITECTURE
    if ($arch -and $arch.ToUpperInvariant() -eq 'ARM64') {
        return 'kotodeck-server-aarch64-pc-windows-msvc.exe'
    }
    return 'kotodeck-server-x86_64-pc-windows-msvc.exe'
}

$script:FailureExitCode = 1
$totalSw = [System.Diagnostics.Stopwatch]::StartNew()
try {
$repoRoot = Resolve-RepoRoot -ScriptDir $PSScriptRoot
$modeLabel = if ($Full) { 'full' } else { 'default' }

Write-Host "KotoDeck Check Entrypoint (mode: $modeLabel)" -ForegroundColor White
Write-Host "Repository : $repoRoot" -ForegroundColor DarkGray
Write-Host "PowerShell : $($PSVersionTable.PSVersion)" -ForegroundColor DarkGray

# Pre-flight tool checks (fail fast with actionable instructions)
$null = Assert-Tool -Name 'python' -InstallHint 'Install Python 3.11+ (recommended 3.13) and add it to PATH.'
$ruff = Resolve-RuffInvocation
$null = Assert-Tool -Name 'node' -InstallHint 'Install Node.js 22+ (https://nodejs.org/) and add it to PATH.'

if ($Full) {
    $null = Assert-Tool -Name 'npm' -InstallHint 'Install Node.js 22+ (includes npm) and add it to PATH.'
    $null = Assert-Tool -Name 'cargo' -InstallHint 'Install Rust stable via rustup (winget install Rustlang.Rustup) and VS C++ Build Tools.'
}

# 1. Ruff critical error lint
$ruffArgs = @($ruff.PrefixArgs) + @(
    'check', '--select', 'E9,F63,F7,F82,F401,F841,B023',
    'core', 'server', 'adapters', 'tests', 'scripts', 'contracts', 'cli.py', 'run_server.py', 'build_exe.py'
)
Invoke-CheckStep `
    -Name 'Lint Python critical & anti-rot rules (ruff)' `
    -WorkingDirectory $repoRoot `
    -Executable $ruff.Exe `
    -Arguments $ruffArgs `
    -DisplayCommand "$($ruff.Display) check --select E9,F63,F7,F82,F401,F841,B023 core server adapters tests scripts contracts cli.py run_server.py build_exe.py"

# 1b. File size governance check (F3)
Invoke-CheckStep `
    -Name 'Check source file size limits' `
    -WorkingDirectory $repoRoot `
    -Executable 'python' `
    -Arguments @('scripts/check_file_sizes.py') `
    -DisplayCommand 'python scripts/check_file_sizes.py'

# 1c. Python architecture & dependency boundary check (F3)
Invoke-CheckStep `
    -Name 'Check architecture dependency boundaries' `
    -WorkingDirectory $repoRoot `
    -Executable 'python' `
    -Arguments @('scripts/check_architecture.py') `
    -DisplayCommand 'python scripts/check_architecture.py'

# 2. JS adapter loader syntax checks
Invoke-CheckStep `
    -Name 'Check Tyrano JS loader syntax' `
    -WorkingDirectory $repoRoot `
    -Executable 'node' `
    -Arguments @('--check', 'adapters/tyrano/loader_template.js') `
    -DisplayCommand 'node --check adapters/tyrano/loader_template.js'

Invoke-CheckStep `
    -Name 'Check RPG Maker JS loader syntax' `
    -WorkingDirectory $repoRoot `
    -Executable 'node' `
    -Arguments @('--check', 'adapters/rpgmaker/loader_template.js') `
    -DisplayCommand 'node --check adapters/rpgmaker/loader_template.js'

# 3. Python module compilation
Invoke-CheckStep `
    -Name 'Compile Python modules' `
    -WorkingDirectory $repoRoot `
    -Executable 'python' `
    -Arguments @('-m', 'compileall', '-q', 'core', 'server', 'adapters', 'scripts', 'contracts', 'cli.py', 'run_server.py', 'build_exe.py') `
    -DisplayCommand 'python -m compileall -q core server adapters scripts contracts cli.py run_server.py build_exe.py'

if ($Full) {
    $desktopDir = Join-Path $repoRoot 'desktop'
    $tauriDir = Join-Path $desktopDir 'src-tauri'
    $binariesDir = Join-Path $tauriDir 'binaries'
    $sidecarName = Get-WindowsSidecarName
    $sidecarPath = Join-Path $binariesDir $sidecarName

    # Install TypeScript before discovery so clean CI runs the shared contract tests.
    if (-not $SkipNpmCi) {
        Invoke-CheckStep `
            -Name 'Install desktop frontend dependencies (npm ci)' `
            -WorkingDirectory $desktopDir `
            -Executable 'npm' `
            -Arguments @('ci') `
            -DisplayCommand 'npm ci'
    } else {
        Write-Host ""
        Write-Host "==> [Install desktop frontend dependencies (npm ci)] SKIPPED (-SkipNpmCi)" -ForegroundColor Yellow
    }

    if (-not (Test-Path (Join-Path $desktopDir 'node_modules/typescript/bin/tsc'))) {
        throw 'Missing desktop TypeScript compiler. Run npm ci in desktop.'
    }
}

# Python unit tests, shared API contracts, and project-memory Markdown navigation
Invoke-CheckStep `
    -Name 'Run Python unit tests and agent-memory doc checks' `
    -WorkingDirectory $repoRoot `
    -Executable 'python' `
    -Arguments @('-m', 'unittest', 'discover', '-s', 'tests', '-v') `
    -DisplayCommand 'python -m unittest discover -s tests -v'

if ($Full) {
    foreach ($suite in @('test', 'test:e2e')) {
        Invoke-CheckStep -Name "Desktop $suite" -WorkingDirectory $desktopDir `
            -Executable 'npm' -Arguments @('run', $suite) -DisplayCommand "npm run $suite"
    }

    # 6. Desktop frontend typecheck and build
    Invoke-CheckStep `
        -Name 'Build Vue 3 desktop frontend (vue-tsc + vite)' `
        -WorkingDirectory $desktopDir `
        -Executable 'npm' `
        -Arguments @('run', 'build') `
        -DisplayCommand 'npm run build'

    # 7. Tauri Rust shell check (cargo check) with safe placeholder management
    $createdBinariesDir = $false
    $createdPlaceholder = $false
    $internalDir = Join-Path $binariesDir '_internal'
    $internalPlaceholder = Join-Path $internalDir '.placeholder'
    $createdInternalDir = $false
    $createdInternalPlaceholder = $false

    if (Test-Path -LiteralPath $sidecarPath) {
        $existingSize = (Get-Item -LiteralPath $sidecarPath).Length
        Write-Host ""
        Write-Host "[INFO] Preserving existing sidecar binary: $sidecarPath ($existingSize bytes)" -ForegroundColor DarkGray
    } else {
        if (-not (Test-Path -LiteralPath $binariesDir)) {
            New-Item -ItemType Directory -Force -Path $binariesDir | Out-Null
            $createdBinariesDir = $true
        }
        New-Item -ItemType File -Force -Path $sidecarPath | Out-Null
        $createdPlaceholder = $true
        Write-Host ""
        Write-Host "[INFO] Created temporary placeholder sidecar for cargo check: $sidecarPath" -ForegroundColor DarkGray
    }

    if (Test-Path -LiteralPath $internalDir) {
        $hasInternalFiles = @(Get-ChildItem -LiteralPath $internalDir -Recurse -File -Force -ErrorAction SilentlyContinue).Count -gt 0
        if ($hasInternalFiles) {
            Write-Host "[INFO] Preserving existing sidecar _internal directory: $internalDir" -ForegroundColor DarkGray
        } else {
            New-Item -ItemType File -Force -Path $internalPlaceholder | Out-Null
            $createdInternalPlaceholder = $true
            Write-Host "[INFO] Created temporary placeholder file in empty _internal dir: $internalPlaceholder" -ForegroundColor DarkGray
        }
    } else {
        if (-not (Test-Path -LiteralPath $binariesDir)) {
            New-Item -ItemType Directory -Force -Path $binariesDir | Out-Null
            $createdBinariesDir = $true
        }
        New-Item -ItemType Directory -Force -Path $internalDir | Out-Null
        $createdInternalDir = $true
        New-Item -ItemType File -Force -Path $internalPlaceholder | Out-Null
        $createdInternalPlaceholder = $true
        Write-Host "[INFO] Created temporary placeholder _internal dir for cargo check: $internalDir" -ForegroundColor DarkGray
    }

    try {
        Invoke-CheckStep `
            -Name 'Check Tauri Rust shell (cargo check)' `
            -WorkingDirectory $tauriDir `
            -Executable 'cargo' `
            -Arguments @('check', '--locked') `
            -DisplayCommand 'cargo check --locked'
    } finally {
        if ($createdInternalPlaceholder -and (Test-Path -LiteralPath $internalPlaceholder)) {
            Remove-Item -LiteralPath $internalPlaceholder -Force
            Write-Host "[INFO] Cleaned up temporary _internal placeholder: $internalPlaceholder" -ForegroundColor DarkGray
        }
        if ($createdInternalDir -and (Test-Path -LiteralPath $internalDir)) {
            $remInternal = @(Get-ChildItem -LiteralPath $internalDir -Force -ErrorAction SilentlyContinue)
            if ($remInternal.Count -eq 0) {
                Remove-Item -LiteralPath $internalDir -Force
                Write-Host "[INFO] Cleaned up temporary _internal directory: $internalDir" -ForegroundColor DarkGray
            }
        }
        if ($createdPlaceholder -and (Test-Path -LiteralPath $sidecarPath)) {
            Remove-Item -LiteralPath $sidecarPath -Force
            Write-Host "[INFO] Cleaned up temporary placeholder sidecar: $sidecarPath" -ForegroundColor DarkGray
        }
        if ($createdBinariesDir -and (Test-Path -LiteralPath $binariesDir)) {
            $remaining = @(Get-ChildItem -LiteralPath $binariesDir -Force -ErrorAction SilentlyContinue)
            if ($remaining.Count -eq 0) {
                Remove-Item -LiteralPath $binariesDir -Force
                Write-Host "[INFO] Cleaned up temporary binaries directory: $binariesDir" -ForegroundColor DarkGray
            }
        }
    }
}

$totalSw.Stop()
$totalElapsed = '{0:N2}s' -f $totalSw.Elapsed.TotalSeconds
Write-Host ""
Write-Host "[OK] All KotoDeck checks passed (mode: $modeLabel, total: $totalElapsed)." -ForegroundColor Green
exit 0
} catch {
    $totalSw.Stop()
    $totalElapsed = '{0:N2}s' -f $totalSw.Elapsed.TotalSeconds
    if ($script:FailureExitCode -eq 1 -and $_.Exception.Message -notmatch '^Step .* failed with exit code') {
        Write-Host ""
        Write-Host "[FAIL] $($_.Exception.Message)" -ForegroundColor Red
    }
    Write-Host "[ABORT] KotoDeck checks failed (mode: $modeLabel, total: $totalElapsed)." -ForegroundColor Red
    exit $script:FailureExitCode
}
