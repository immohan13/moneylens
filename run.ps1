<#
.SYNOPSIS
  Refresh portfolio data and open the dashboard.
.EXAMPLE
  .\run.ps1                 # full refresh (prices, news, filings, transcripts, AI), build, serve on :3000
  .\run.ps1 -Quick          # prices + news only (keeps previously extracted documents)
  .\run.ps1 -Only AAPL,INFY   # refresh just these symbols
  .\run.ps1 -NoServe        # refresh data only
  .\run.ps1 -NewAI          # AI only for up to 10 stocks with new results (or no insight yet); others keep theirs
  .\run.ps1 -ServeOnly      # just serve the last build
  .\run.ps1 -Demo           # also build the sample-data demo, served at /demo (kept up to date from then on)
.NOTES
  Runs Next.js via node directly (no npm/npx), so after the one-time install nothing contacts the
  npm registry. Serving uses Python's http.server.
#>
param(
    [switch]$Quick,
    [string[]]$Only,
    [switch]$NoAI,
    [switch]$NewAI,
    [int]$MaxAI = 10,
    [switch]$NoServe,
    [switch]$ServeOnly,
    [switch]$Demo,
    [int]$Port = 3000
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:NEXT_TELEMETRY_DISABLED = "1"

# Turn on the privacy hooks for this clone, so personal data can't be committed or pushed by mistake.
if ((Test-Path .git) -and (Get-Command git -ErrorAction SilentlyContinue) -and -not (git config core.hooksPath)) {
    git config core.hooksPath .githooks
}

if (-not (Test-Path .venv)) {
    python -m venv .venv
    .\.venv\Scripts\python -m pip install -q -r requirements.txt
}
if (-not (Test-Path web\node_modules\next\dist\bin\next)) {
    throw "web\node_modules is missing. Install once with 'cd web; npm ci' from a network/feed your IT policy allows (see README)."
}

if (-not $ServeOnly) {
    $pipelineArgs = @()
    if ($Quick) { $pipelineArgs += "--no-docs" }
    if ($NoAI) { $pipelineArgs += "--no-ai" } elseif ($NewAI) { $pipelineArgs += "--ai-new"; $pipelineArgs += $MaxAI }
    if ($Only) { $pipelineArgs += "--only"; $pipelineArgs += $Only }

    .\.venv\Scripts\python -m pipeline.build @pipelineArgs
    if ($LASTEXITCODE -ne 0) { throw "pipeline failed" }
    .\.venv\Scripts\python -m pipeline.verify
    if ($LASTEXITCODE -ne 0) { Write-Warning "Some numbers don't add up; see the list above." }

    Push-Location web
    try {
        node node_modules\next\dist\bin\next build
        if ($LASTEXITCODE -ne 0) { throw "next build failed" }
    } finally { Pop-Location }

    if (Test-Path users\accounts.db) {
        $accountArgs = @("refresh")
        if ($Quick) { $accountArgs += "--no-docs" }
        .\.venv\Scripts\python -m pipeline.accounts @accountArgs
        if ($LASTEXITCODE -ne 0) { Write-Warning "Some other accounts weren't refreshed; yours is fine." }
    }

    if ($Demo -or (Test-Path .cache\demo\site)) {
        .\.venv\Scripts\python -m pipeline.demo
        if ($LASTEXITCODE -ne 0) { Write-Warning "The demo wasn't updated; your own dashboard is fine." }
    }
}

if ($NoServe) { return }
.\.venv\Scripts\python -m pipeline.serve --port $Port
