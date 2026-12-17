# Serve the Android/PWA app (www/) on your LAN so you can open it on a phone.
# Usage: .\serve.ps1 [-Port 8000]
# Binds 0.0.0.0 via Python's http.server. LAN HTTP is for UI/data trials
# only: PWA install + offline need HTTPS/localhost, and real API keys
# must never be typed into an http:// page (cleartext on your Wi-Fi).
# Stop with Ctrl+C.
param([int]$Port = 8000)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$www = Join-Path $root "www"
if (-not (Test-Path $www)) { throw "www/ folder not found next to this script." }

$ip = Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" -and $_.InterfaceAlias -notmatch "Loopback" } |
    Sort-Object InterfaceMetric -ErrorAction SilentlyContinue |
    Select-Object -First 1 -ExpandProperty IPAddress

Write-Host ""
Write-Host "Job Tracker (Android/PWA) preview server" -ForegroundColor Cyan
Write-Host "  On this PC : http://localhost:$Port/"
if ($ip) { Write-Host "  On your phone (same Wi-Fi): http://$($ip):$Port/" }
Write-Host ""
Write-Host "Note: PWA install/offline service worker need HTTPS or localhost;"
Write-Host "a LAN http:// address is fine for trying the UI and data features."
Write-Host "Firewall: if the phone cannot connect, allow python/http.server through Windows Firewall."
Write-Host "Press Ctrl+C to stop."
Write-Host ""

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { $python = Get-Command py -ErrorAction SilentlyContinue }
if (-not $python) { throw "Python not found. Install Python 3.11+ (https://www.python.org/downloads/) or serve www/ with any static server." }
if ($python.Name -eq "py.exe") {
    & py -m http.server $Port --directory $www --bind 0.0.0.0
} else {
    & python -m http.server $Port --directory $www --bind 0.0.0.0
}
