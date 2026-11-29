<#
.SYNOPSIS
  Installs everything CraftBar needs next to this repository: ComfyUI (portable), PhotoCraft (portable),
  the AI models, the bar's Python environment, and a launcher. Console front-end of installer\engine.ps1.

.DESCRIPTION
  Layout (default <root> = the folder that contains this repository):
    <root>\CraftBar\       this repository (the bar)
    <root>\ComfyUI\        ComfyUI portable (NVIDIA)
    <root>\PhotoCraft\     PhotoCraft portable
    <root>\models\         shared model folders (ComfyUI reads them through extra_model_paths.yaml)
    <root>\photocraft-bridge\, outputs\, logs\
  The downloads and extractions are done by installer\engine.ps1 (the same engine as the CraftBar-Setup
  wizard). Safe to run again: finished downloads are kept (size checked), interrupted ones resume, every
  download is checked against its SHA-256, existing installs are left alone.

.PARAMETER Root
  Where to install. Default: the parent folder of this repository.
.PARAMETER SkipModels
  Do not download the AI models (~19 GB).
.PARAMETER SkipViTMatte
  Do not download ViTMatte (only used by the optional "refine hair" setting).
.PARAMETER NoShortcut
  Do not create the 'PhotoCraft CraftBar' shortcuts.
.PARAMETER Yes
  Do not ask for confirmation.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install.ps1
#>
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [switch]$SkipModels,
    [switch]$SkipViTMatte,
    [switch]$NoShortcut,
    [switch]$Yes,
    # Hidden (tests): another component list, and another repository folder.
    [string]$Manifest = (Join-Path $PSScriptRoot 'installer\components.json'),
    [string]$Repo = $PSScriptRoot
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with its progress bar
$Repo = [IO.Path]::GetFullPath($Repo)
$Root = [IO.Path]::GetFullPath($Root)
$Engine = Join-Path $PSScriptRoot 'installer\engine.ps1'
# Windows' own tools (another curl on the PATH, e.g. Git's, may behave differently)
$Curl = Join-Path $env:SystemRoot 'System32\curl.exe'

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Info($text) { Write-Host "    $text" }
function Warn($text) { Write-Host "    ! $text" -ForegroundColor Yellow }

function Read-Progress($Path) {
    # The engine's key=value progress file (rewritten atomically): Values hashtable and Items list.
    $values = @{}; $items = @()
    $lines = $null
    try { $lines = [IO.File]::ReadAllLines($Path, [Text.Encoding]::UTF8) } catch { return $null }
    foreach ($line in $lines) {
        $i = $line.IndexOf('=')
        if ($i -lt 1) { continue }
        $key = $line.Substring(0, $i); $value = $line.Substring($i + 1)
        if ($key -eq 'item') {
            $p = $value.Split('|')
            if ($p.Count -ge 3) { $items += , @($p[0], (($p[1..($p.Count - 2)]) -join '|'), $p[-1]) }
        } else { $values[$key] = $value }
    }
    return @{ Values = $values; Items = $items }
}

function Format-Size([double]$Bytes) {
    if ($Bytes -ge 1GB) { return ('{0:N1} GB' -f ($Bytes / 1GB)) }
    return ('{0:N0} MB' -f ($Bytes / 1MB))
}

# ---------------------------------------------------------------------------------------------------
Write-Host "CraftBar installer" -ForegroundColor Green
Info "repository : $Repo"
Info "install to : $Root"

Step 'Checking this computer'
if ($env:OS -ne 'Windows_NT') { throw 'Windows only.' }
$gpu = $null
try { $gpu = & nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null } catch { }
if (-not $gpu) { throw 'No NVIDIA GPU found (nvidia-smi). ComfyUI portable for NVIDIA is required.' }
$name, $vram = ($gpu | Select-Object -First 1).Split(',')
Info ("GPU: {0}, {1:N1} GB VRAM" -f $name.Trim(), ([double]$vram / 1024))
if ([double]$vram -lt 9500) { Warn 'Less than 10 GB of VRAM: generation will be slow or fail.' }
$ram = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB
Info ("RAM: {0:N0} GB" -f $ram)
if ($ram -lt 30) { Warn 'Less than 32 GB of RAM: the models may not fit.' }
New-Item -ItemType Directory -Force -Path $Root | Out-Null
$needed = if ($SkipModels) { 8 } else { 30 }
$free = (Get-PSDrive -Name ($Root.Substring(0, 1))).Free / 1GB
Info ("free space on {0}: {1:N0} GB (about {2} GB needed)" -f $Root.Substring(0, 2), $free, $needed)
if ($free -lt $needed) { throw 'Not enough free disk space.' }
if (-not (Test-Path $Curl)) { throw 'curl.exe not found in System32 (Windows 10 1803 or later needed).' }
if (-not (Test-Path $Engine)) { throw "Install engine not found: $Engine" }

if (-not $Yes) {
    Write-Host ''
    Write-Host 'The models are downloaded from Hugging Face and GitHub under their own licences' -ForegroundColor Yellow
    Write-Host '(Qwen-Image 2.1: qwen-research; SAM 3.1: SAM licence; BiRefNet: MIT; LaMa, ViTMatte: Apache-2.0).' -ForegroundColor Yellow
    Write-Host 'Read them before use. See README.md.' -ForegroundColor Yellow
    $answer = Read-Host 'Continue? [y/N]'
    if ($answer -notmatch '^(y|yes|o|oui)$') { Write-Host 'Cancelled.'; exit 1 }
}

$PhotoCraft = Join-Path $Root 'PhotoCraft'
$Comfy = Join-Path $Root 'ComfyUI'

# ---------------------------------------------------------------------------------------------------
# An install made by the previous install.ps1 has no PhotoCraft\.version: record it (the engine compares
# it with the manifest label), or the engine would extract PhotoCraft again and ask to close it.
$manifestData = $null
try { $manifestData = Get-Content -Raw -Encoding UTF8 -LiteralPath $Manifest | ConvertFrom-Json } catch { }
if ($manifestData) {
    $pc = @($manifestData.components) | Where-Object { $_.PSObject.Properties['app'] -and $_.app -eq 'photocraft' } | Select-Object -First 1
    if ($pc) {
        $pcDir = Join-Path $Root ([string]$pc.dest)
        $pcExe = Join-Path $pcDir ([string]$pc.marker)
        $pcVersion = Join-Path $pcDir '.version'
        if ((Test-Path -LiteralPath $pcExe) -and -not (Test-Path -LiteralPath $pcVersion)) {
            [IO.File]::WriteAllText($pcVersion, [string]$pc.label, (New-Object Text.UTF8Encoding($false)))
            Info "PhotoCraft already installed: version recorded ($($pc.label))"
        }
    }
}

# ---------------------------------------------------------------------------------------------------
Step 'Installing components'
$engineArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $Engine, '-Root', $Root, '-Manifest', $Manifest, '-Lang', 'en')
# Code and environment: this repository is the code, and its environment is made below.
$skip = @('craftbar', 'env')
if ($SkipViTMatte) { $skip += 'vitmatte' }
$engineArgs += @('-Skip', ($skip -join ','))
if ($SkipModels) { $engineArgs += '-NoModels' }

# 7zr.exe (extracts ComfyUI): next to the engine or on the PATH, else downloaded.
$sevenFound = $false
foreach ($d in @((Split-Path -Parent $Engine), (Join-Path (Split-Path -Parent $Engine) 'bin'))) {
    if (Test-Path (Join-Path $d '7zr.exe')) { $sevenFound = $true }
}
if (-not $sevenFound -and (Get-Command 7zr.exe, 7z.exe -ErrorAction SilentlyContinue)) { $sevenFound = $true }
if (-not $sevenFound -and -not (Test-Path (Join-Path $Comfy 'python_embeded\python.exe'))) {
    $seven = Join-Path $Root 'downloads\7zr.exe'
    if (-not (Test-Path $seven)) {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $seven) | Out-Null
        Info 'downloading 7zr.exe'
        & $Curl -L --fail --retry 5 --retry-delay 5 -s -o "$seven.part" 'https://www.7-zip.org/a/7zr.exe'
        if ($LASTEXITCODE -ne 0) { throw 'Could not download 7zr.exe.' }
        Move-Item -Force "$seven.part" $seven
    }
    $engineArgs += @('-SevenZip', $seven)
}

$progressFile = Join-Path $Root 'logs\install-progress.txt'
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $progressFile) | Out-Null
$job = Start-Job -ArgumentList (, $engineArgs) -ScriptBlock {
    param($a)
    $powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    & $powershell @a *> $null
    $LASTEXITCODE
}

$reported = @{}
$onLine = $false
$engineExit = 1
function Show-Progress($Progress) {
    foreach ($item in $Progress.Items) {
        $id, $label, $state = $item
        if ($reported[$id] -eq $state -or @('done', 'skipped', 'error') -notcontains $state) { continue }
        $reported[$id] = $state
        if ($script:onLine) { Write-Host ("`r" + (' ' * 78) + "`r") -NoNewline; $script:onLine = $false }
        switch ($state) {
            'done'    { Write-Host "    $label OK" -ForegroundColor Green }
            'skipped' { Write-Host "    $label (skipped)" -ForegroundColor DarkGray }
            'error'   { Write-Host "    $label FAILED" -ForegroundColor Red }
        }
    }
    $v = $Progress.Values
    if ($v['state'] -eq 'running' -and $v['file']) {
        $text = "    $($v['file'])"
        $total = 0.0; [void][double]::TryParse($v['file_total'], [ref]$total)
        $done = 0.0; [void][double]::TryParse($v['file_done'], [ref]$done)
        if ($total -gt 0) { $text += (' {0:N0}% ({1} / {2})' -f (100 * $done / $total), (Format-Size $done), (Format-Size $total)) }
        $speed = 0.0; [void][double]::TryParse($v['speed'], [ref]$speed)
        if ($speed -gt 0) { $text += ' ' + (Format-Size $speed) + '/s' }
        Write-Host ("`r" + $text.PadRight(78)) -NoNewline
        $script:onLine = $true
    }
}

try {
    do {
        $finished = $job.State -ne 'Running'
        $p = Read-Progress $progressFile
        if ($p) { Show-Progress $p }
        if (-not $finished) { Start-Sleep -Milliseconds 500 }
    } while (-not $finished)
    $out = @(Receive-Job $job)
    if ($out.Count) { $engineExit = [int]$out[-1] }
} finally {
    if ($job.State -eq 'Running') {   # Ctrl+C: ask the engine to stop, then wait for it
        New-Item -ItemType File -Force -Path "$progressFile.cancel" | Out-Null
        Wait-Job $job -Timeout 60 | Out-Null
    }
    Remove-Job $job -Force -ErrorAction SilentlyContinue
}
if ($onLine) { Write-Host ("`r" + (' ' * 78) + "`r") -NoNewline }

if ($engineExit -ne 0) {
    $p = Read-Progress $progressFile
    $message = if ($p) { $p.Values['message'] } else { '' }
    switch ($engineExit) {
        2 { Write-Host "`nCancelled." -ForegroundColor Yellow }
        3 { Write-Host "`nClose PhotoCraft (save your work first), then run the installer again." -ForegroundColor Yellow }
        default { Write-Host "`nInstall failed." -ForegroundColor Red }
    }
    if ($message) { Write-Host "    $message" }
    Write-Host "    Log: $(Join-Path $Root 'logs\install.log')"
    exit $engineExit
}

# ---------------------------------------------------------------------------------------------------
Step "The bar's Python environment"
$py = Join-Path $Repo '.venv\Scripts\python.exe'
if (Test-Path $py) {
    Info "already there: $py"
} else {
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if (-not $uv) {
        $local = Join-Path $PSScriptRoot 'installer\bin\uv.exe'
        if (Test-Path $local) { $env:Path = "$(Split-Path -Parent $local);$env:Path" }
        else {
            Info 'installing uv (Python package manager, astral.sh)...'
            powershell -NoProfile -ExecutionPolicy Bypass -Command 'irm https://astral.sh/uv/install.ps1 | iex' | Out-Null
            $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
        }
        $uv = Get-Command uv -ErrorAction SilentlyContinue
        if (-not $uv) { throw 'uv could not be installed; see https://docs.astral.sh/uv/' }
    }
    & uv venv --python 3.12 (Join-Path $Repo '.venv') | Out-Null
    & uv pip install --python $py -r (Join-Path $Repo 'pyproject.toml')
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the Python packages.' }
}

Step 'Configuration and launcher'
$node = Join-Path $Comfy 'ComfyUI\custom_nodes\craftbar_nodes'
$nodeTarget = Join-Path $Repo 'comfy_nodes\craftbar_nodes'
if ((Test-Path $nodeTarget) -and (Test-Path (Split-Path -Parent $node)) -and -not (Test-Path $node)) {
    New-Item -ItemType Junction -Path $node -Target $nodeTarget | Out-Null
    Info 'custom node linked: craftbar_nodes'
}
$defaultRoot = [IO.Path]::GetFullPath((Split-Path -Parent $Repo))
$config = Join-Path $Repo 'config.toml'
if ($Root -ne $defaultRoot) {
    Set-Content -Encoding UTF8 -Path $config -Value "root = `"$($Root.Replace('\', '/'))`""
    Info "config.toml written (root = $Root)"
} elseif (Test-Path $config) { Info 'config.toml kept' } else { Info 'default layout: no config.toml needed' }

if ($NoShortcut) { Info 'shortcuts skipped (-NoShortcut)' } else {
$shell = New-Object -ComObject WScript.Shell
foreach ($dir in @($Root, [Environment]::GetFolderPath('Desktop'))) {
    $lnk = $shell.CreateShortcut((Join-Path $dir 'PhotoCraft CraftBar.lnk'))
    $lnk.TargetPath = Join-Path $Repo '.venv\Scripts\pythonw.exe'
    $lnk.Arguments = '-m craftbar.launch'
    $lnk.WorkingDirectory = $Repo
    $lnk.IconLocation = (Join-Path $PhotoCraft 'photocraft.exe') + ',0'
    $lnk.Description = 'PhotoCraft with CraftBar (local AI)'
    $lnk.Save()
}
Info "shortcut 'PhotoCraft CraftBar' created in $Root and on the desktop"
}

Write-Host "`nDone. Start 'PhotoCraft CraftBar' (desktop shortcut)." -ForegroundColor Green
Write-Host 'The first generation takes longer: ComfyUI starts and loads the models.'
