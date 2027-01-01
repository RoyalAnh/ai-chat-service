<#
.SYNOPSIS
Create .env for ai-chat-service (without overwriting an existing one) and start Docker Compose.
.DESCRIPTION
Never prints API keys or the JWT secret.
.EXAMPLE
powershell -ExecutionPolicy Bypass -File setup.ps1 -Repo . -Provider openai
#>
param(
    [string]$Repo = ".",
    [ValidateSet("openai", "gemini", "anthropic", "openrouter", "deepseek", "custom")]
    [string]$Provider = "openai",
    [switch]$NoStart
)
$ErrorActionPreference = "Stop"

Push-Location $Repo
try {
    if (-not (Test-Path "docker-compose.yml") -or -not (Test-Path ".env.example")) {
        throw "Not an ai-chat-service checkout: docker-compose.yml or .env.example is missing."
    }

    $keyVar = switch ($Provider) {
        "gemini" { "GEMINI_API_KEY" }
        "anthropic" { "ANTHROPIC_API_KEY" }
        "openrouter" { "OPENROUTER_API_KEY" }
        "deepseek" { "DEEPSEEK_API_KEY" }
        default { "OPENAI_API_KEY" }
    }

    if (Test-Path ".env") {
        Write-Output ".env already exists; leaving it unchanged."
    }
    else {
        $bytes = New-Object byte[] 48
        [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $secret = [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")
        $lines = [System.IO.File]::ReadAllLines((Join-Path (Get-Location) ".env.example"))
        $out = foreach ($line in $lines) {
            if ($line -match "^JWT_SECRET=") { "JWT_SECRET=$secret" }
            elseif ($line -match "^LLM_PROVIDER=") { "LLM_PROVIDER=$Provider" }
            else { $line }
        }
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllLines((Join-Path (Get-Location) ".env"), [string[]]$out, $utf8NoBom)
        Write-Output "Created .env with LLM_PROVIDER=$Provider and a generated JWT_SECRET."
    }

    $keyValue = ""
    foreach ($line in [System.IO.File]::ReadAllLines((Join-Path (Get-Location) ".env"))) {
        if ($line -match ("^" + [regex]::Escape($keyVar) + "=(.*)$")) { $keyValue = $Matches[1].Trim() }
    }
    if ($keyValue -eq "" -or $keyValue -eq "sk-your-key-here" -or $keyValue -like "your-*-key-here") {
        Write-Output "Action needed: set $keyVar in .env (not needed for local servers such as Ollama)."
    }
    else {
        Write-Output "$keyVar is set in .env."
    }

    if (-not $NoStart) {
        docker compose up --build -d
        if ($LASTEXITCODE -ne 0) { throw "docker compose up failed." }
        Write-Output "Service starting at http://localhost:8000 (docs: http://localhost:8000/docs)."
    }
}
finally {
    Pop-Location
}
