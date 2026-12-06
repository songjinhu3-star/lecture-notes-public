$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$notesPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $notesPython)) {
    $notesPython = Join-Path (Split-Path $PSScriptRoot -Parent) '.venv\Scripts\python.exe'
}
if (-not (Test-Path -LiteralPath $notesPython)) {
    throw 'Python 가상환경이 없습니다. README의 설치 방법을 먼저 실행하세요.'
}
& $notesPython (Join-Path $PSScriptRoot 'run.py')
