$ErrorActionPreference = 'Stop'
foreach ($entry in @(
    @{Marker='desktop-supervisor.pid'; Script='desktop_launcher.py'},
    @{Marker='server.pid'; Script='run.py'}
)) {
    $marker = Join-Path $PSScriptRoot $entry.Marker
    if (!(Test-Path -LiteralPath $marker)) { continue }
    $serviceId = [int](Get-Content -LiteralPath $marker -Raw)
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$serviceId"
    if ($process -and $process.CommandLine.Contains((Join-Path $PSScriptRoot $entry.Script))) {
        Stop-Process -Id $serviceId
    }
}
