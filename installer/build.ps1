param(
    [string]$Version = '7.0.0'
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Build = Join-Path $PSScriptRoot 'build'
$Stage = Join-Path $Build 'stage'
$Images = Join-Path $Build 'images'

$iscc = @(
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
    (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe')
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup 6 not found. Install it with: winget install JRSoftware.InnoSetup' }

if (Test-Path $Stage) { Remove-Item -Recurse -Force $Stage }
New-Item -ItemType Directory -Force -Path $Stage | Out-Null

$skip = '^(tests|docs|extensions|installer|\.claude|\.github)/|^(autostart\.bat|start\.bat|forfuture\.md|\.gitignore)$'
$files = git -C $Root ls-files --cached | Where-Object { $_ -notmatch $skip }
foreach ($file in $files) {
    $source = Join-Path $Root $file
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { continue }
    $target = Join-Path $Stage $file
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
    Copy-Item -LiteralPath $source -Destination $target
}
New-Item -ItemType Directory -Force -Path (Join-Path $Stage 'installer') | Out-Null
Copy-Item (Join-Path $PSScriptRoot 'setup.ps1') (Join-Path $Stage 'installer\setup.ps1')

Add-Type -AssemblyName System.IO.Compression.FileSystem
$signed = Get-ChildItem (Join-Path $Root 'extensions\firefox\web-ext-artifacts') -Filter *.xpi -ErrorAction SilentlyContinue |
    Where-Object {
        $zip = [System.IO.Compression.ZipFile]::OpenRead($_.FullName)
        try { $zip.Entries.FullName -contains 'META-INF/mozilla.rsa' } finally { $zip.Dispose() }
    } |
    Sort-Object { [version](($_.BaseName -split '-')[-1]) } | Select-Object -Last 1
if ($signed) {
    New-Item -ItemType Directory -Force -Path (Join-Path $Stage 'extension') | Out-Null
    Copy-Item $signed.FullName (Join-Path $Stage 'extension\omniconv.xpi')
    Write-Host "Firefox extension: $($signed.Name)"
} else {
    Write-Host 'Firefox extension: no signed .xpi found, skipped'
}

& (Join-Path $Root '.venv\Scripts\python.exe') (Join-Path $Root 'scripts\build_extension.py') (Join-Path $Stage 'extension\chrome')
if ($LASTEXITCODE -ne 0) { throw 'The Chrome extension could not be built' }

& (Join-Path $Root '.venv\Scripts\python.exe') (Join-Path $PSScriptRoot 'make_images.py') $Images
if ($LASTEXITCODE -ne 0) { throw 'Wizard images could not be generated' }

Write-Host ("Staged {0} files" -f (Get-ChildItem -Recurse -File $Stage).Count)
& $iscc /Q "/DAppVersion=$Version" "/DStage=$Stage" "/DImages=$Images" (Join-Path $PSScriptRoot 'omniconv.iss')
if ($LASTEXITCODE -ne 0) { throw "ISCC failed ($LASTEXITCODE)" }
$exe = Join-Path $PSScriptRoot "dist\OmniConv_Setup_$Version.exe"
Write-Host ("Built {0} ({1:N1} MB)" -f $exe, ((Get-Item $exe).Length / 1MB))
