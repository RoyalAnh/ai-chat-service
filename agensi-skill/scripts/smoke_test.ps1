<#
.SYNOPSIS
Smoke-test a running ai-chat-service: health check, dev token, one chat turn.
.DESCRIPTION
Makes one real model call. Does not print the token or any secret.
.EXAMPLE
powershell -ExecutionPolicy Bypass -File smoke_test.ps1 -Repo .
#>
param(
    [string]$Repo = ".",
    [string]$Url = "http://localhost:8000"
)
$ErrorActionPreference = "Stop"
Push-Location $Repo
try {
    try {
        $health = Invoke-RestMethod -Uri "$Url/api/v1/health" -TimeoutSec 10
    }
    catch {
        Write-Error "Health check failed at $Url/api/v1/health"
        exit 1
    }
    if ($health.status -ne "ok") {
        Write-Error "Health check returned an unexpected response."
        exit 1
    }
    Write-Output "Health check: ok"

    $token = (& docker compose exec -T app python scripts/create_dev_jwt.py --sub skill-smoke-test | Out-String).Trim()
    if (-not $token) {
        Write-Error "Could not create a development token. Is the app container running?"
        exit 1
    }

    $session = [guid]::NewGuid().ToString()
    $body = @{ session_id = $session; message = "Reply with the single word: ready" } | ConvertTo-Json -Compress
    $headers = @{ Authorization = "Bearer $token" }
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$Url/api/v1/chat/stream" -Headers $headers -ContentType "application/json" -Body $body -TimeoutSec 120
        $stream = [string]$response.Content
    }
    catch {
        $status = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { "no response" }
        Write-Error "Chat request failed (HTTP $status)."
        exit 1
    }

    $events = [regex]::Matches($stream, "(?m)^event: (.+)$") | ForEach-Object { $_.Groups[1].Value.Trim() }
    if ($events.Count -gt 0 -and $events[-1] -eq "agent.message.done" -and $events -notcontains "agent.workflow.failed") {
        Write-Output "Chat stream: completed with agent.message.done"
        $text = ""
        foreach ($mm in [regex]::Matches($stream, "(?m)^event: agent\.message\.delta\r?\ndata: (.+)$")) {
            $text += ($mm.Groups[1].Value | ConvertFrom-Json).text
        }
        Write-Output "Reply: $text"
        try { Invoke-WebRequest -UseBasicParsing -Method Delete -Uri "$Url/api/v1/sessions/$session" -Headers $headers | Out-Null } catch { }
        exit 0
    }

    Write-Output "Chat stream did not finish with agent.message.done."
    $events | Group-Object | ForEach-Object { Write-Output ("  " + $_.Name + ": " + $_.Count) }
    exit 1
}
finally {
    Remove-Variable token, headers -ErrorAction SilentlyContinue
    Pop-Location
}
