# Launch NetBox Power Port Audit app
# Run from PowerShell or double-click; uses py, python, or python3 from PATH
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $scriptDir

$exe = $null
foreach ($cmd in @('py', 'python', 'python3')) {
    $e = Get-Command $cmd -ErrorAction SilentlyContinue
    if ($e) { $exe = $e.Source; break }
}
if (-not $exe) {
    Write-Host "Python not found. Install Python and add it to PATH, or run from a terminal where 'py' or 'python' works."
    Read-Host "Press Enter to close"
    exit 1
}
& $exe netbox_power_port_audit_app.py
if ($LASTEXITCODE -ne 0) { Read-Host "Press Enter to close" }
