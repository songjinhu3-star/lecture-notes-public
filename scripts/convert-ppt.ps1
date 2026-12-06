param([string]$Source, [string]$Target)
$ErrorActionPreference = 'Stop'
$notesPpt = $null
$notesPresentation = $null
$notesCountBefore = 0
$notesSecurity = $null
try {
    $notesPpt = New-Object -ComObject PowerPoint.Application
    $notesCountBefore = $notesPpt.Presentations.Count
    $notesSecurity = $notesPpt.AutomationSecurity
    $notesPpt.AutomationSecurity = 3
    $notesPresentation = $notesPpt.Presentations.Open($Source, -1, 0, 0)
    $notesPresentation.SaveAs($Target, 32)
} finally {
    if ($notesPresentation) { $notesPresentation.Close(); [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($notesPresentation) }
    if ($notesPpt) {
        if ($null -ne $notesSecurity) { $notesPpt.AutomationSecurity = $notesSecurity }
        if ($notesCountBefore -eq 0 -and $notesPpt.Presentations.Count -eq 0) { $notesPpt.Quit() }
        [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($notesPpt)
    }
}
