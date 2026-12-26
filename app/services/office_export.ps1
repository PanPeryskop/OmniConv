param([string]$App)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$name = @{ word = 'WINWORD'; powerpoint = 'POWERPNT'; excel = 'EXCEL' }[$App]
$before = @(Get-Process -Name $name -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
$office = $null
$own = $false

function Invoke-WhenReady([scriptblock]$Action) {
    for ($attempt = 1; $attempt -le 20; $attempt++) {
        try {
            return & $Action
        } catch {
            $failure = $_.Exception
            while ($failure.InnerException) { $failure = $failure.InnerException }
            if ($attempt -eq 20 -or @(-2147418111, -2147417846) -notcontains $failure.HResult) { throw }
            Start-Sleep -Milliseconds 500
        }
    }
}

function Show-Numbers($Sheet) {
    try {
        if ($Sheet.ProtectContents) { return }
        $columns = $Sheet.UsedRange.Columns
        for ($number = 1; $number -le [Math]::Min($columns.Count, 200); $number++) {
            $column = $columns.Item($number)
            if (-not $column.Hidden -and $column.Find('###', [Type]::Missing, -4163, 2)) { [void]$column.EntireColumn.AutoFit() }
        }
    } catch {
        [Console]::Out.WriteLine('WIDTH ' + ($_.Exception.Message -replace '\s+', ' '))
    }
}

function Export-Document([string]$Source, [string]$Target, [int]$Format) {
    $document = $null
    $security = $office.AutomationSecurity
    try {
        $office.AutomationSecurity = 3
        if ($App -eq 'word') {
            $document = Invoke-WhenReady { $office.Documents.Open($Source, $false, $true, $false, 'omniconv') }
            $office.AutomationSecurity = $security
            Invoke-WhenReady { $document.SaveAs2($Target, $Format, $false, '', $false) }
        } elseif ($App -eq 'excel') {
            $document = Invoke-WhenReady { $office.Workbooks.Open($Source, 0, $true, [Type]::Missing, 'omniconv', 'omniconv', $true, [Type]::Missing, [Type]::Missing, $false, $false, [Type]::Missing, $false) }
            $office.AutomationSecurity = $security
            if ($Format -eq 0) {
                foreach ($sheet in $document.Worksheets) { Show-Numbers $sheet }
                Invoke-WhenReady { $document.ExportAsFixedFormat(0, $Target, 0, $true, $false) }
            } else {
                Invoke-WhenReady { $document.SaveAs($Target, $Format) }
            }
        } else {
            $document = Invoke-WhenReady { $office.Presentations.Open($Source, 0, 0, 0) }
            $office.AutomationSecurity = $security
            foreach ($slide in $document.Slides) { $slide.SlideShowTransition.Hidden = 0 }
            Invoke-WhenReady { $document.SaveCopyAs($Target, $Format) }
        }
    } finally {
        if ($document) {
            if ($App -eq 'powerpoint') { $document.Saved = -1 } else { $document.Saved = $true }
            if ($App -eq 'excel') { Invoke-WhenReady { $document.Close($false) } } else { Invoke-WhenReady { $document.Close() } }
            [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($document)
        }
    }
}

try {
    if ($App -eq 'word') {
        $office = New-Object -ComObject Word.Application
        $own = $true
    } elseif ($App -eq 'excel') {
        $office = New-Object -ComObject Excel.Application
        $own = $true
    } else {
        $office = New-Object -ComObject PowerPoint.Application
        $own = $before.Count -eq 0
    }
    if ($own) {
        Get-Process -Name $name -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.Id } | ForEach-Object { [Console]::Out.WriteLine("PID $($_.Id)") }
    }
    if ($App -eq 'word') {
        $office.Visible = $false
        $office.DisplayAlerts = 0
    }
    if ($App -eq 'excel') {
        $office.Visible = $false
        $office.DisplayAlerts = $false
        $office.AskToUpdateLinks = $false
        $office.EnableEvents = $false
    }
    while ($line = [Console]::In.ReadLine()) {
        $task = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line)) | ConvertFrom-Json
        try {
            [void](Export-Document $task.source $task.target $task.format)
            [Console]::Out.WriteLine('DONE')
        } catch {
            [Console]::Out.WriteLine('ERROR ' + ($_.Exception.Message -replace '\s+', ' '))
        }
    }
} catch {
    [Console]::Out.WriteLine('ERROR ' + ($_.Exception.Message -replace '\s+', ' '))
} finally {
    if ($office -and $own) {
        try {
            $open = if ($App -eq 'word') { $office.Documents.Count } elseif ($App -eq 'excel') { $office.Workbooks.Count } else { $office.Presentations.Count }
            if ($open -eq 0) {
                $office.Quit()
            } else {
                $office.Visible = -1
                [Console]::Out.WriteLine('KEEP')
            }
        } catch {
            [Console]::Out.WriteLine('QUIT ' + ($_.Exception.Message -replace '\s+', ' '))
        }
    }
    if ($office) { [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($office) }
    $office = $null
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}
