param(
    [ValidateSet('detect', 'install', 'models', 'plan')]
    [string]$Mode = 'install',
    [string]$AppDir = (Split-Path -Parent $PSScriptRoot),
    [string]$Out = '',
    [switch]$Gpu,
    [switch]$Ffmpeg,
    [switch]$LmStudio,
    [switch]$Models,
    [string]$Pull = '',
    [string]$Cases = ''
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$LogDir = Join-Path $AppDir 'logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Log = Join-Path $LogDir ($(if ($Mode -eq 'models') { 'models.log' } else { 'install.log' }))

function Write-Log([string]$Text) {
    $line = '{0:yyyy-MM-dd HH:mm:ss}  {1}' -f (Get-Date), $Text
    Add-Content -Path $Log -Value $line -Encoding UTF8
    Write-Host $Text
}

function Set-Status([hashtable]$Values) {
    $pairs = $Values.GetEnumerator() | Sort-Object Name | ForEach-Object { '{0}={1}' -f $_.Name, $_.Value }
    [Console]::Out.WriteLine('@@' + ($pairs -join ';'))
    [Console]::Out.Flush()
}

function Update-Path {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $extra = @(
        (Join-Path $env:USERPROFILE '.local\bin'),
        (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links'),
        (Join-Path $env:USERPROFILE '.lmstudio\bin')
    )
    $env:Path = (@($machine, $user) + $extra | Where-Object { $_ }) -join ';'
}

function Find-Command([string]$Name) {
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    return $null
}

function Invoke-Logged([string]$File, [string[]]$Arguments, [string]$WorkDir = $AppDir) {
    Write-Log ("> {0} {1}" -f (Split-Path -Leaf $File), ($Arguments -join ' '))
    $stdout = [System.IO.Path]::GetTempFileName()
    $stderr = [System.IO.Path]::GetTempFileName()
    try {
        $quoted = $Arguments | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }
        $proc = Start-Process -FilePath $File -ArgumentList $quoted -WorkingDirectory $WorkDir -NoNewWindow -Wait -PassThru `
            -RedirectStandardOutput $stdout -RedirectStandardError $stderr
        foreach ($path in @($stdout, $stderr)) {
            $text = Get-Content -Raw -Path $path -ErrorAction SilentlyContinue
            if ($text) { Add-Content -Path $Log -Value ($text -replace '\x1b\[[0-9;]*m', '').TrimEnd() -Encoding UTF8 }
        }
        return $proc.ExitCode
    } finally {
        Remove-Item -Force -ErrorAction SilentlyContinue $stdout, $stderr
    }
}

function Get-Winget {
    Update-Path
    return Find-Command 'winget'
}

function Install-WingetPackage([string]$Id) {
    $winget = Get-Winget
    if (-not $winget) { throw "winget is not available" }
    $code = Invoke-Logged $winget @('install', '--id', $Id, '-e', '--silent', '--scope', 'user',
        '--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity')
    if ($code -ne 0 -and $code -ne -1978335189) {
        $code = Invoke-Logged $winget @('install', '--id', $Id, '-e', '--silent',
            '--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity')
    }
    if ($code -ne 0 -and $code -ne -1978335189) { throw "winget install $Id failed ($code)" }
    Update-Path
}

function Get-Uv {
    Update-Path
    return Find-Command 'uv'
}

$UvVersion = '0.13.16'
$UvSha256 = '340717c4fb84fe07e4ffe8fa44c2108626992f7a0c8607dfe780ff7cb915c351'

function Install-PinnedUv {
    $target = Join-Path $env:USERPROFILE '.local\bin'
    $archive = Join-Path ([System.IO.Path]::GetTempPath()) ("uv-{0}.zip" -f [guid]::NewGuid())
    $unpacked = Join-Path ([System.IO.Path]::GetTempPath()) ("uv-{0}" -f [guid]::NewGuid())
    try {
        $url = "https://github.com/astral-sh/uv/releases/download/$UvVersion/uv-x86_64-pc-windows-msvc.zip"
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $archive
        $hash = (Get-FileHash -Algorithm SHA256 -Path $archive).Hash
        if ($hash -ne $UvSha256) { throw "uv checksum does not match ($hash)" }
        Expand-Archive -Path $archive -DestinationPath $unpacked
        New-Item -ItemType Directory -Force -Path $target | Out-Null
        Copy-Item -Force -Path (Join-Path $unpacked '*.exe') -Destination $target
    } finally {
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $archive, $unpacked
    }
    Update-Path
}

function Get-Gpu {
    $nvidia = $null
    $smi = Find-Command 'nvidia-smi'
    if (-not $smi) {
        $candidate = Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'
        if (Test-Path $candidate) { $smi = $candidate }
    }
    if ($smi) {
        try {
            $line = & $smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null | Select-Object -First 1
            if ($line) {
                $parts = $line -split ','
                $nvidia = @{ Name = $parts[0].Trim(); Vram = [math]::Round([double]$parts[1].Trim() / 1024); Nvidia = $true }
            }
        } catch { }
    }
    $shown = @(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
    $other = Get-DriverCards | Where-Object { $shown -contains $_.Name } | Sort-Object { $_.Vram } -Descending | Select-Object -First 1
    if ($nvidia) {
        if ($other -and $other.Vram -gt $nvidia.Vram) { return @{ Name = $other.Name; Vram = $other.Vram; Nvidia = $true } }
        return $nvidia
    }
    if ($other) { return @{ Name = $other.Name; Vram = $other.Vram; Nvidia = $false } }
    $card = $shown | Where-Object { $_ -notmatch 'Basic|Remote|Virtual' } | Select-Object -First 1
    return @{ Name = [string]$card; Vram = 0; Nvidia = $false }
}

function Get-DriverCards {
    $drivers = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
    foreach ($key in Get-ChildItem $drivers -ErrorAction SilentlyContinue | Where-Object { $_.PSChildName -match '^\d{4}$' }) {
        if ([string]$key.GetValue('MatchingDeviceId') -notmatch 'ven_(10de|1002|8086)') { continue }
        $size = $key.GetValue('HardwareInformation.qwMemorySize')
        if ($size -is [byte[]] -and $size.Length -ge 8) { $size = [BitConverter]::ToInt64($size, 0) }
        if ($size -is [byte[]] -or -not $size) { $size = 0 }
        @{ Name = [string]$key.GetValue('DriverDesc'); Vram = [int][math]::Round([double]$size / 1GB) }
    }
}

function Get-LmStudioExe {
    $roots = @(
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall',
        'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall',
        'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'
    )
    foreach ($root in $roots) {
        $entry = Get-ChildItem $root -ErrorAction SilentlyContinue | ForEach-Object { Get-ItemProperty $_.PSPath } |
            Where-Object { $_.DisplayName -like 'LM Studio*' } | Select-Object -First 1
        if ($entry -and $entry.DisplayIcon) {
            $exe = ($entry.DisplayIcon -split ',')[0].Trim('"')
            if (Test-Path $exe) { return $exe }
        }
    }
    $default = Join-Path $env:LOCALAPPDATA 'Programs\LM Studio\LM Studio.exe'
    if (Test-Path $default) { return $default }
    return $null
}

function Get-Lms {
    $userLms = Join-Path $env:USERPROFILE '.lmstudio\bin\lms.exe'
    if (Test-Path $userLms) { return $userLms }
    $exe = Get-LmStudioExe
    if ($exe) {
        $bundled = Join-Path (Split-Path -Parent $exe) 'resources\app\.webpack\lms.exe'
        if (Test-Path $bundled) { return $bundled }
    }
    return $null
}

function Get-InstalledModels([string]$Lms) {
    if (-not $Lms) { return @() }
    try {
        $json = & $Lms ls --json 2>$null | Out-String
        return @((ConvertFrom-Json $json) | Where-Object { $_.type -eq 'llm' } | ForEach-Object { $_.modelKey })
    } catch {
        return @()
    }
}

function Read-EnvFile {
    $values = @{}
    $path = Join-Path $AppDir '.env'
    if (Test-Path $path) {
        foreach ($line in Get-Content -Path $path -Encoding UTF8) {
            if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') { $values[$Matches[1]] = $Matches[2].Trim() }
        }
    }
    return $values
}

function Add-EnvValues([hashtable]$Values) {
    $path = Join-Path $AppDir '.env'
    $current = Read-EnvFile
    $missing = $Values.GetEnumerator() | Where-Object { $_.Value -and -not $current.ContainsKey($_.Name) } | Sort-Object Name
    if (-not $missing) { return }
    $lines = $missing | ForEach-Object { '{0}={1}' -f $_.Name, $_.Value }
    $prefix = ''
    if ((Test-Path $path) -and (Get-Item $path).Length -gt 0) {
        $raw = [System.IO.File]::ReadAllText($path)
        if (-not $raw.EndsWith("`n")) { $prefix = "`r`n" }
    }
    [System.IO.File]::AppendAllText($path, $prefix + (($lines -join "`r`n") + "`r`n"), (New-Object System.Text.UTF8Encoding $false))
    foreach ($item in $missing) { Write-Log ("set {0}" -f $item.Name) }
}

$CatalogFile = @((Join-Path $PSScriptRoot 'model_catalog.json'), (Join-Path (Split-Path -Parent $PSScriptRoot) 'app\model_catalog.json')) |
    Where-Object { Test-Path $_ } | Select-Object -First 1
$Catalog = @((Get-Content -Raw -Encoding UTF8 -Path $CatalogFile | ConvertFrom-Json).models)
$EnvKeys = @{ ocr = 'LLM_OCR_MODEL'; main = 'LLM_MODEL' }

function Test-Fits($Model, [int]$Vram, [int]$Ram) {
    foreach ($rule in $Model.fits) {
        if ($Vram -ge [int]$rule.card -and $Ram -ge [int]$rule.ram) { return $true }
    }
    return $false
}

function Get-ModelPlan([int]$Vram, [int]$Ram, [string[]]$Installed, [hashtable]$EnvValues = (Read-EnvFile)) {
    $plan = [ordered]@{}
    foreach ($role in @('main', 'ocr')) {
        $configured = $EnvValues[$EnvKeys[$role]]
        if ($configured) {
            $plan[$role] = @{ Key = $configured; Gb = 0; State = 'env' }
            continue
        }
        $options = @($Catalog | Where-Object { $_.role -eq $role -and (Test-Fits $_ $Vram $Ram) })
        $have = $options | Where-Object { $Installed -contains $_.key } | Select-Object -First 1
        if ($have) {
            $plan[$role] = @{ Key = $have.key; Gb = 0; State = 'have' }
            continue
        }
        if ($role -eq 'ocr' -and $plan['main']) {
            $main = $Catalog | Where-Object { $_.key -eq $plan['main'].Key } | Select-Object -First 1
            if ($main -and $main.sight) {
                $plan[$role] = @{ Key = $main.key; Gb = 0; State = 'main' }
                continue
            }
        }
        $pick = $options | Where-Object { -not $_.retired } | Select-Object -First 1
        if ($pick) { $plan[$role] = @{ Key = $pick.key; Gb = $pick.gb; State = 'get' } }
    }
    return $plan
}

function Invoke-Plan {
    $answers = foreach ($case in (Get-Content -Raw -Encoding UTF8 -Path $Cases | ConvertFrom-Json)) {
        $envValues = @{}
        foreach ($item in $case.env.PSObject.Properties) { $envValues[$item.Name] = $item.Value }
        $plan = Get-ModelPlan $case.card $case.ram @($case.installed) $envValues
        $answer = @{}
        foreach ($role in $plan.Keys) { $answer[$role] = @{ key = $plan[$role].Key; state = $plan[$role].State } }
        $answer
    }
    ConvertTo-Json -InputObject @($answers) -Depth 4 -Compress
}

function Invoke-Detect {
    Update-Path
    $gpu = Get-Gpu
    $ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
    $drive = (Split-Path -Qualifier $AppDir) + '\'
    $free = 0
    try { $free = [math]::Floor((Get-PSDrive -Name $drive.Substring(0, 1)).Free / 1GB) } catch { }
    $lms = Get-Lms
    $lmExe = Get-LmStudioExe
    $installed = Get-InstalledModels $lms
    $plan = Get-ModelPlan $gpu.Vram $ram $installed
    $firefox = ''
    foreach ($path in @("$env:ProgramFiles\Mozilla Firefox\firefox.exe", "${env:ProgramFiles(x86)}\Mozilla Firefox\firefox.exe",
            "$env:LOCALAPPDATA\Mozilla Firefox\firefox.exe", "$env:ProgramFiles\Firefox Developer Edition\firefox.exe")) {
        if ($path -and (Test-Path $path)) { $firefox = $path; break }
    }
    $download = 0.0
    $pull = @()
    foreach ($item in $plan.Values) {
        if ($item.State -eq 'get' -and $pull -notcontains $item.Key) { $download += $item.Gb; $pull += $item.Key }
    }
    $lines = @(
        "gpu=$($gpu.Name)",
        "vram=$($gpu.Vram)",
        "nvidia=$([int]$gpu.Nvidia)",
        "ram=$ram",
        "free=$free",
        "uv=$([int][bool](Get-Uv))",
        "winget=$([int][bool](Get-Winget))",
        "ffmpeg=$([int][bool](Find-Command 'ffmpeg'))",
        "lmstudio=$([int][bool]($lmExe -or $lms))",
        "firefox=$firefox",
        "pull=$($pull -join ',')",
        "download=$([math]::Round($download, 1))"
    )
    foreach ($role in $plan.Keys) {
        $item = $plan[$role]
        $lines += "model_$role=$($item.Key)"
        $lines += "state_$role=$($item.State)"
    }
    if ($Out) { [System.IO.File]::WriteAllLines($Out, [string[]]$lines) } else { $lines }
}

function Start-LmServer([string]$Lms) {
    Invoke-Logged $Lms @('server', 'start') | Out-Null
    for ($i = 0; $i -lt 20; $i++) {
        try {
            Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri 'http://127.0.0.1:1234/api/v1/models' | Out-Null
            return $true
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    return $false
}

function Invoke-Install {
    $steps = @('uv', 'python')
    if ($Ffmpeg) { $steps += 'ffmpeg' }
    if ($LmStudio) { $steps += 'lmstudio' }
    if ($LmStudio -or $Models) { $steps += 'server' }
    if ($Models) { $steps += 'models' }
    $warnings = @()
    Write-Log ("OmniConv setup in {0}: {1}" -f $AppDir, ($steps -join ', '))

    for ($i = 0; $i -lt $steps.Count; $i++) {
        $step = $steps[$i]
        Set-Status @{ step = $step; index = $i; total = $steps.Count }
        Write-Log "== $step"
        try {
            switch ($step) {
                'uv' {
                    if (-not (Get-Uv)) {
                        try {
                            Install-WingetPackage 'astral-sh.uv'
                        } catch {
                            Write-Log "winget uv failed, downloading the pinned release: $_"
                            Install-PinnedUv
                        }
                    }
                    if (-not (Get-Uv)) { throw 'uv could not be installed' }
                }
                'python' {
                    $uv = Get-Uv
                    $syncArgs = @('sync', '--frozen', '--no-dev')
                    if ($Gpu) { $syncArgs += @('--extra', 'gpu') }
                    $code = Invoke-Logged $uv $syncArgs
                    if ($code -ne 0 -and $Gpu) {
                        Write-Log 'GPU packages failed, installing without them'
                        $warnings += 'gpu'
                        $code = Invoke-Logged $uv @('sync', '--frozen', '--no-dev')
                    }
                    if ($code -ne 0) { throw "uv sync failed ($code)" }
                }
                'ffmpeg' {
                    if (-not (Find-Command 'ffmpeg')) { Install-WingetPackage 'Gyan.FFmpeg' }
                }
                'lmstudio' {
                    if (-not (Get-LmStudioExe) -and -not (Get-Lms)) { Install-WingetPackage 'ElementLabs.LMStudio' }
                    $lms = Get-Lms
                    if (-not $lms) { throw 'LM Studio CLI not found' }
                    if ($lms -notlike "$env:USERPROFILE*") { Invoke-Logged $lms @('bootstrap') | Out-Null }
                }
                'server' {
                    $lms = Get-Lms
                    if (-not $lms) { throw 'LM Studio CLI not found' }
                    if (-not (Start-LmServer $lms)) { throw 'LM Studio server did not start' }
                }
                'models' {
                    $gpu = Get-Gpu
                    $ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
                    $plan = Get-ModelPlan $gpu.Vram $ram (Get-InstalledModels (Get-Lms))
                    $values = @{}
                    foreach ($role in $plan.Keys) { if ($plan[$role].State -ne 'main') { $values[$EnvKeys[$role]] = $plan[$role].Key } }
                    Add-EnvValues $values
                    $pull = @($plan.Values | Where-Object { $_.State -eq 'get' } | ForEach-Object { $_.Key } | Select-Object -Unique)
                    if ($pull.Count) {
                        $self = $PSCommandPath
                        $argList = "-NoProfile -ExecutionPolicy Bypass -File `"$self`" -Mode models -AppDir `"$AppDir`" -Pull `"$($pull -join ',')`""
                        Start-Process -FilePath 'powershell.exe' -ArgumentList $argList -WindowStyle Minimized
                        Write-Log ("model download started: {0}" -f ($pull -join ', '))
                    }
                }
            }
        } catch {
            Write-Log "!! $step failed: $_"
            if ($step -in @('uv', 'python')) {
                Set-Status @{ done = 1; failed = $step }
                exit 1
            }
            $warnings += $step
        }
    }
    Set-Status @{ index = $steps.Count; warn = ($warnings -join ','); done = 0 }
    Write-Log 'setup finished'
}

function Invoke-Models {
    $Host.UI.RawUI.WindowTitle = 'OmniConv - AI models'
    $lms = Get-Lms
    if (-not $lms) { Write-Log 'LM Studio CLI not found'; exit 1 }
    foreach ($key in ($Pull -split ',' | Where-Object { $_ })) {
        Write-Log "Downloading $key"
        & $lms get $key --yes --gguf
        Write-Log ("{0}: exit {1}" -f $key, $LASTEXITCODE)
    }
    Write-Log 'models finished'
}

switch ($Mode) {
    'detect' { Invoke-Detect }
    'install' { Invoke-Install }
    'models' { Invoke-Models }
    'plan' { Invoke-Plan }
}
