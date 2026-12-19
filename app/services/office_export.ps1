param([string]$App, [string]$Source, [string]$Target, [int]$Format)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$name = if ($App -eq 'word') { 'WINWORD' } else { 'POWERPNT' }
$before = @(Get-Process -Name $name -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
$office = $null
$document = $null
$own = $false
try {
    if ($App -eq 'word') {
        $office = New-Object -ComObject Word.Application
        $own = $true
    } else {
        $office = New-Object -ComObject PowerPoint.Application
        $own = $before.Count -eq 0
    }
    if ($own) {
        Get-Process -Name $name -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.Id } | ForEach-Object { Write-Output "PID $($_.Id)" }
    }
    $security = $office.AutomationSecurity
    $office.AutomationSecurity = 3
    if ($App -eq 'word') {
        $office.Visible = $false
        $office.DisplayAlerts = 0
        $document = $office.Documents.Open($Source, $false, $true, $false, 'omniconv')
        $office.AutomationSecurity = $security
        $document.SaveAs2($Target, $Format, $false, '', $false)
    } else {
        $document = $office.Presentations.Open($Source, 0, 0, 0)
        $office.AutomationSecurity = $security
        foreach ($slide in $document.Slides) { $slide.SlideShowTransition.Hidden = 0 }
        $document.SaveCopyAs($Target, $Format)
    }
    Write-Output 'DONE'
} catch {
    Write-Output "ERROR $($_.Exception.Message)"
} finally {
    if ($document) {
        try { if ($App -eq 'word') { $document.Saved = $true } else { $document.Saved = -1 }; $document.Close() } catch { Write-Output "CLOSE $($_.Exception.Message)" }
        [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($document)
    }
    if ($office -and $own) {
        try { if ($App -eq 'word' -or $office.Presentations.Count -eq 0) { $office.Quit() } } catch { Write-Output "QUIT $($_.Exception.Message)" }
        [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($office)
    }
    $document = $null
    $office = $null
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}
