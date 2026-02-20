# NetBox Power Port Audit - launcher (tries to find Python)
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $scriptDir

$python = $null
$tried = @()

# 0. This project's venv (if you already ran the setup)
$venvPy = Join-Path $scriptDir "venv\Scripts\python.exe"
if (Test-Path $venvPy) { $python = "`"$venvPy`"" }

# 1. Your VDI / portable paths (if no venv)
if (-not $python) {
$yourPaths = @(
    "C:\Users\RolandoR\WinPython\WPy64-31241\python-3.12.4.amd64\python.exe",
    "C:\Users\RolandoR\WinPython\WPy64-31241\python.exe",
    "C:\Users\RolandoR\python-portable\py313\python.exe"
)
foreach ($p in $yourPaths) {
    if (Test-Path $p) { $python = "`"$p`""; break }
}
}

# 2. python in PATH
if (-not $python) {
    try {
        $null = Get-Command python -ErrorAction Stop
        $python = "python"
    } catch { $tried += "python" }
}

# 3. py launcher
if (-not $python) {
    try {
        $null = Get-Command py -ErrorAction Stop
        $python = "py -3"
    } catch { $tried += "py" }
}

# 4. python3
if (-not $python) {
    try {
        $null = Get-Command python3 -ErrorAction Stop
        $python = "python3"
    } catch { $tried += "python3" }
}

# 5. Other common locations
if (-not $python) {
    $paths = @(
        "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python310\python.exe",
        "$env:ProgramFiles\Python312\python.exe",
        "$env:ProgramFiles\Python311\python.exe",
        "$env:ProgramFiles\Python310\python.exe"
    )
    foreach ($p in $paths) {
        if (Test-Path $p) { $python = "`"$p`""; break }
    }
}

if (-not $python) {
    Write-Host "Python was not found. Tried: $($tried -join ', ') and common install folders." -ForegroundColor Red
    Write-Host ""
    Write-Host "Do one of the following:" -ForegroundColor Yellow
    Write-Host "  1. Install Python from https://www.python.org/downloads/ (check 'Add Python to PATH')"
    Write-Host "  2. Open a terminal where Python works (e.g. Anaconda Prompt) and run:"
    Write-Host "     cd '$scriptDir'"
    Write-Host "     python netbox_power_port_audit_app.py"
    Write-Host ""
    Read-Host "Press Enter to close"
    exit 1
}

Write-Host "Starting NetBox Power Port Audit with: $python"
& Invoke-Expression "$python netbox_power_port_audit_app.py"
if ($LASTEXITCODE -ne 0) { Read-Host "Press Enter to close" }
