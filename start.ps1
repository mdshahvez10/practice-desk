$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Set up the Python virtual environment first. See README.md.'
}
if (-not (Test-Path -LiteralPath 'dist/index.html')) {
    npm.cmd run build
    if ($LASTEXITCODE) { throw 'Web build failed. Run npm ci first.' }
}
& $python -m uvicorn desk.api:app --host 127.0.0.1 --port 8173 --no-access-log
