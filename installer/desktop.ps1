# ComfyUI Desktop already on this PC (Comfy Desktop 1.x): its installs and the models it already has.
# Dot-sourced by bootstrap.ps1 (wizard detection) and engine.ps1 (installing on Desktop). Windows PowerShell 5.1.
# Never writes anything: Desktop's own files are only read.

$MinComfyVersion = "0.46.0"

function Get-DefaultDesktopConfig() {
    return (Join-Path $env:APPDATA "Comfy Desktop")
}

function Read-JsonFile([string]$Path) {
    if (-not [IO.File]::Exists($Path)) { return $null }
    try { return ([IO.File]::ReadAllText($Path, [Text.Encoding]::UTF8) | ConvertFrom-Json) } catch { return $null }
}

function Get-JsonField($Object, [string]$Name) {
    if ($null -eq $Object) { return $null }
    $p = $Object.PSObject.Properties[$Name]
    if ($p) { return $p.Value }
    return $null
}

# -1, 0 or 1, numerically, part by part ("0.46" equals "0.46.0").
function Compare-ComfyVersion([string]$A, [string]$B) {
    $pa = @($A.TrimStart("v") -split "\." | ForEach-Object { [int]("0" + ($_ -replace "\D", "")) })
    $pb = @($B.TrimStart("v") -split "\." | ForEach-Object { [int]("0" + ($_ -replace "\D", "")) })
    for ($i = 0; $i -lt [Math]::Max($pa.Count, $pb.Count); $i++) {
        $x = if ($i -lt $pa.Count) { $pa[$i] } else { 0 }
        $y = if ($i -lt $pb.Count) { $pb[$i] } else { 0 }
        if ($x -lt $y) { return -1 }
        if ($x -gt $y) { return 1 }
    }
    return 0
}

# Installed ComfyUIs managed by Desktop, those whose files are really there.
function Get-DesktopInstalls([string]$ConfigDir) {
    $list = Read-JsonFile (Join-Path $ConfigDir "installations.json")
    $out = @()
    foreach ($i in @($list)) {
        if ($null -eq $i -or (Get-JsonField $i "status") -ne "installed") { continue }
        $path = [string](Get-JsonField $i "installPath")
        if (-not $path) { continue }
        $python = Join-Path $path "ComfyUI\.venv\Scripts\python.exe"
        if (-not [IO.File]::Exists((Join-Path $path "ComfyUI\main.py")) -or -not [IO.File]::Exists($python)) { continue }
        $tag = [string](Get-JsonField (Get-JsonField $i "comfyVersion") "baseTag")
        if (-not $tag) { $tag = [string](Get-JsonField $i "comfyVersionTag") }
        $version = $tag.TrimStart("v")
        $supported = (-not $version) -or ((Compare-ComfyVersion $version $MinComfyVersion) -ge 0)
        $out += [pscustomobject]@{ Id = [string](Get-JsonField $i "id"); Name = [string](Get-JsonField $i "name")
                                   InstallPath = $path; Version = $version; Python = $python; Supported = $supported }
    }
    return $out
}

# Model base folders this install sees: its Desktop yaml (base_path lines), settings.json modelsDirs, its own
# ComfyUI\models. Existing folders only, no duplicates, in that order.
function Get-DesktopModelDirs([string]$ConfigDir, $Install) {
    $dirs = New-Object System.Collections.ArrayList
    $yaml = Join-Path $ConfigDir ("instance-model-paths\" + $Install.Id + ".yaml")
    if ([IO.File]::Exists($yaml)) {
        foreach ($line in [IO.File]::ReadAllLines($yaml, [Text.Encoding]::UTF8)) {
            if ($line -match "^\s*base_path\s*:\s*(.+?)\s*$") { [void]$dirs.Add($Matches[1].Trim("'", '"')) }
        }
    }
    $settings = Read-JsonFile (Join-Path $ConfigDir "settings.json")
    foreach ($d in @(Get-JsonField $settings "modelsDirs")) { if ($d) { [void]$dirs.Add([string]$d) } }
    [void]$dirs.Add((Join-Path $Install.InstallPath "ComfyUI\models"))
    $out = @()
    foreach ($d in $dirs) {
        $full = $d.TrimEnd("\", "/")
        if (-not [IO.Directory]::Exists($full)) { continue }
        if ($out | Where-Object { $_ -ieq $full }) { continue }
        $out += $full
    }
    return $out
}

# A model of the manifest ($RelPath without "models\") in these folders: found (same name, size and SHA-256),
# homonym (same name, other content) or absent.
function Find-ExistingModel([string[]]$BaseDirs, [string]$RelPath, [long]$Size, [string]$Sha) {
    $homonym = $false
    foreach ($base in $BaseDirs) {
        $p = Join-Path $base $RelPath
        if (-not [IO.File]::Exists($p)) { continue }
        if ((New-Object IO.FileInfo $p).Length -eq $Size) {
            $s = [Security.Cryptography.SHA256]::Create()
            $f = [IO.File]::OpenRead($p)
            try { $h = -join ($s.ComputeHash($f) | ForEach-Object { $_.ToString("x2") }) } finally { $f.Dispose(); $s.Dispose() }
            if ($h -eq $Sha.ToLowerInvariant()) { return @{ status = "found"; path = $p } }
        }
        $homonym = $true
    }
    if ($homonym) { return @{ status = "homonym"; path = "" } }
    return @{ status = "absent"; path = "" }
}
