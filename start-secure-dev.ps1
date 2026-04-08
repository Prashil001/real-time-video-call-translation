$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$toolsDir = Join-Path $root "tools"
$cloudflared = Join-Path $toolsDir "cloudflared.exe"
$backendDir = Join-Path $root "backend"
$frontendDir = Join-Path $root "frontend"
$backendPython = Join-Path $backendDir ".venv\Scripts\python.exe"
$logsDir = Join-Path $root ".runtime"

New-Item -ItemType Directory -Force $logsDir | Out-Null

$backendLog = Join-Path $logsDir "backend.log"
$backendErr = Join-Path $logsDir "backend.err.log"
$frontendLog = Join-Path $logsDir "frontend.log"
$frontendErr = Join-Path $logsDir "frontend.err.log"
$backendTunnelLog = Join-Path $logsDir "backend-tunnel.log"
$backendTunnelErr = Join-Path $logsDir "backend-tunnel.err.log"
$frontendTunnelLog = Join-Path $logsDir "frontend-tunnel.log"
$frontendTunnelErr = Join-Path $logsDir "frontend-tunnel.err.log"

Remove-Item -Force $backendLog, $backendErr, $frontendLog, $frontendErr, $backendTunnelLog, $backendTunnelErr, $frontendTunnelLog, $frontendTunnelErr -ErrorAction SilentlyContinue

Get-CimInstance Win32_Process |
    Where-Object {
        $_.CommandLine -and (
            $_.CommandLine -like "*main:app*" -or
            $_.CommandLine -like "*cloudflared*" -or
            $_.CommandLine -like "*vite*5173*"
        )
    } |
    ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }

function Wait-ForUrl {
    param(
        [string]$Path,
        [int]$TimeoutSeconds = 90
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Path $Path) {
            $match = Select-String -Path $Path -Pattern 'https://[-a-zA-Z0-9\.]+\.trycloudflare\.com' -AllMatches -ErrorAction SilentlyContinue
            if ($match) {
                return $match.Matches[0].Value
            }
        }
        Start-Sleep -Seconds 1
    }

    throw "Timed out waiting for tunnel URL in $Path"
}

function Update-EnvValue {
    param(
        [string]$Path,
        [string]$Key,
        [string]$Value
    )

    $lines = Get-Content $Path
    $updated = $false
    $next = foreach ($line in $lines) {
        if ($line -match "^$Key=") {
            $updated = $true
            "$Key=$Value"
        }
        else {
            $line
        }
    }

    if (-not $updated) {
        $next += "$Key=$Value"
    }

    Set-Content -Path $Path -Value $next
}

if (-not (Test-Path $backendPython)) {
    throw "Backend virtual environment not found at $backendPython"
}

Start-Process -FilePath $backendPython `
    -ArgumentList "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $backendDir `
    -RedirectStandardOutput $backendLog `
    -RedirectStandardError $backendErr `
    -WindowStyle Hidden | Out-Null

Start-Sleep -Seconds 4

Start-Process -FilePath $cloudflared `
    -ArgumentList "tunnel", "--url", "http://127.0.0.1:8000" `
    -WorkingDirectory $root `
    -RedirectStandardOutput $backendTunnelLog `
    -RedirectStandardError $backendTunnelErr `
    -WindowStyle Hidden | Out-Null

$backendHttps = Wait-ForUrl -Path $backendTunnelErr
$backendWss = $backendHttps -replace '^https://', 'wss://'

Update-EnvValue -Path (Join-Path $frontendDir ".env") -Key "VITE_BACKEND_WS_URL" -Value "$backendWss/ws/stream"

Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173" `
    -WorkingDirectory $frontendDir `
    -RedirectStandardOutput $frontendLog `
    -RedirectStandardError $frontendErr `
    -WindowStyle Hidden | Out-Null

Start-Sleep -Seconds 6

Start-Process -FilePath $cloudflared `
    -ArgumentList "tunnel", "--url", "http://127.0.0.1:5173" `
    -WorkingDirectory $root `
    -RedirectStandardOutput $frontendTunnelLog `
    -RedirectStandardError $frontendTunnelErr `
    -WindowStyle Hidden | Out-Null

$frontendHttps = Wait-ForUrl -Path $frontendTunnelErr

Write-Host ""
Write-Host "Secure frontend URL: $frontendHttps"
Write-Host "Secure backend WS URL: $backendWss/ws/stream"
Write-Host ""
Write-Host "Keep this machine running while testing from the other device."
