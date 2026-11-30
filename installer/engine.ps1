# CraftBar install engine (Windows PowerShell 5.1).
# Driven by the Inno Setup wizard and install.ps1; reports through a progress file.
# Exit codes: 0 done, 1 error, 2 cancelled, 3 need_close_photocraft.
param(
    [string]$Root,
    [string]$Manifest,
    [string]$ProgressFile,
    [string]$Skip = "",
    [switch]$NoModels,
    [string]$SevenZip,
    [string]$Uv,
    [string]$CodeDir,   # the bar's code folder (default <Root>\CraftBar): venv and ComfyUI node link
    [ValidateSet("fr", "en")][string]$Lang = "fr",
    [int]$OwnerPid = 0, # the process the wizard watches (bootstrap.ps1): written as pid= in the progress file
    [ValidateSet("portable", "desktop")][string]$ComfyMode = "portable",   # desktop: install on ComfyUI Desktop
    [string]$DesktopId = "",
    [ValidateSet("desktop", "craftbar")][string]$ModelsTo = "desktop",     # where missing models go
    [string]$DesktopConfig = ""   # Desktop's settings folder (default %APPDATA%\Comfy Desktop)
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2

# A PowerShell 7 parent can leave its module folders first in PSModulePath; 5.1 must load its own.
$env:PSModulePath = "$PSHOME\Modules;" + $env:PSModulePath
. (Join-Path $PSScriptRoot "desktop.ps1")

$script:Messages = @{
    fr = @{
        verifying     = "Vérification…"
        manifest_conn = "Impossible de lire la liste des composants (pas de connexion) : {0}"
        manifest_read = "Impossible de lire la liste des composants : {0}"
        download_conn = "Échec du téléchargement de {0} (problème de connexion) : {1}"
        download_http = "Échec du téléchargement de {0} : erreur HTTP {1}"
        incomplete    = "Téléchargement incomplet de {0} ({1} octets reçus sur {2}). Relancez l'installation pour reprendre."
        bad_size      = "Taille incorrecte pour {0} : {1} octets au lieu de {2}. Le fichier a été supprimé."
        bad_sha       = "Fichier corrompu : {0} (somme de contrôle SHA-256 incorrecte). Le fichier a été supprimé, relancez l'installation."
        cancelled     = "Installation annulée."
        done          = "Installation terminée."
        no_root       = "Dossier d'installation non indiqué (-Root)."
        no_manifest   = "Liste des composants non indiquée (-Manifest)."
        step_error    = "Erreur pendant « {0} » : {1}"
        env_label     = "Environnement Python"
        config_label  = "Configuration de ComfyUI"
        desktop_label = "ComfyUI Desktop : nœuds de CraftBar"
        desktop_none  = "ComfyUI Desktop introuvable ({0}). Relancez l'installation et choisissez un autre ComfyUI."
        desktop_old   = "ComfyUI {0} (Comfy Desktop) est trop ancien pour CraftBar, qui demande la version {1} ou plus récente. Mettez ComfyUI à jour dans Comfy Desktop, puis relancez l'installation."
        need_close    = "PhotoCraft est ouvert. Enregistrez votre travail puis fermez PhotoCraft pour qu'il puisse être mis à jour."
        no_7zip       = "7-Zip (7zr.exe) introuvable : impossible d'extraire {0}."
        no_uv         = "uv.exe introuvable : impossible de préparer l'environnement Python."
        no_pyproject  = "{0} introuvable : le code de CraftBar n'est pas installé."
        extract_fail  = "Impossible d'extraire {0} (code {1}). Détails dans {2}."
        bad_archive   = "Contenu inattendu dans l'archive de {0}."
        copy_fail     = "Impossible de copier les fichiers de {0} (robocopy, code {1}). Détails dans {2}."
        uv_fail       = "Impossible de préparer l'environnement Python (uv, code {0}). Détails dans {1}."
    }
    en = @{
        verifying     = "Verifying…"
        manifest_conn = "Cannot read the component list (no connection): {0}"
        manifest_read = "Cannot read the component list: {0}"
        download_conn = "Download of {0} failed (connection problem): {1}"
        download_http = "Download of {0} failed: HTTP error {1}"
        incomplete    = "Incomplete download of {0} ({1} of {2} bytes received). Run the installation again to resume."
        bad_size      = "Wrong size for {0}: {1} bytes instead of {2}. The file was deleted."
        bad_sha       = "Corrupted file: {0} (wrong SHA-256 checksum). The file was deleted, run the installation again."
        cancelled     = "Installation cancelled."
        done          = "Installation complete."
        no_root       = "Installation folder not given (-Root)."
        no_manifest   = "Component list not given (-Manifest)."
        step_error    = 'Error while installing “{0}”: {1}'
        env_label     = "Python environment"
        config_label  = "ComfyUI configuration"
        desktop_label = "ComfyUI Desktop: CraftBar's nodes"
        desktop_none  = "ComfyUI Desktop not found ({0}). Run the installer again and choose another ComfyUI."
        desktop_old   = "ComfyUI {0} (Comfy Desktop) is too old for CraftBar, which needs version {1} or newer. Update ComfyUI in Comfy Desktop, then run the installer again."
        need_close    = "PhotoCraft is open. Save your work, then close PhotoCraft so that it can be updated."
        no_7zip       = "7-Zip (7zr.exe) not found: cannot extract {0}."
        no_uv         = "uv.exe not found: cannot set up the Python environment."
        no_pyproject  = "{0} not found: the CraftBar code is not installed."
        extract_fail  = "Could not extract {0} (exit code {1}). Details in {2}."
        bad_archive   = "Unexpected content in the {0} archive."
        copy_fail     = "Could not copy the {0} files (robocopy, exit code {1}). Details in {2}."
        uv_fail       = "Could not set up the Python environment (uv, exit code {0}). Details in {1}."
    }
}

function Get-Text([string]$Key) {
    $table = $script:Messages[$script:Lang]
    if ($null -eq $table) { $table = $script:Messages["fr"] }
    $text = $table[$Key]
    if ($args.Count -gt 0) { $text = $text -f $args }
    return $text
}

$script:State = $null
$script:LogFile = $null
$script:ProgressPath = $null
$script:RootPath = $null
$script:CurrentLabel = ""
$script:ProgressWarned = $false

# .NET exceptions raised by a method call arrive wrapped in a MethodInvocationException.
function Get-InnerException($Exception) {
    $ex = $Exception
    while ($ex -is [System.Management.Automation.MethodInvocationException] -and $null -ne $ex.InnerException) {
        $ex = $ex.InnerException
    }
    return $ex
}

# An error whose message is already meant for the user.
function New-EngineError([string]$Message) {
    $e = New-Object System.Exception($Message)
    $e.Data["engine"] = $true
    return $e
}

# A download error worth retrying within the same run (dropped connection, HTTP 5xx...).
function New-RetryError([string]$Message) {
    $e = New-EngineError $Message
    $e.Data["retry"] = $true
    return $e
}

function Write-Log([string]$Line) {
    if (-not $script:LogFile) { return }
    try {
        $stamp = [DateTime]::Now.ToString("yyyy-MM-dd HH:mm:ss")
        [IO.File]::AppendAllText($script:LogFile, "$stamp $Line`r`n", (New-Object System.Text.UTF8Encoding($false)))
    } catch { }
}

# ---------------------------------------------------------------- progress / cancel

function New-EngineState([string]$Version) {
    return @{
        state = "running"; version = $Version; step = ""; file = ""
        file_done = [long]0; file_total = [long]0; speed = [long]0
        all_done = [long]0; all_total = [long]0; message = ""
        items = New-Object System.Collections.ArrayList
    }
}

function Set-ItemState($State, [string]$Id, [string]$ItemState) {
    foreach ($item in $State.items) {
        if ($item.id -eq $Id) { $item.state = $ItemState }
    }
}

function Write-ProgressFile($State) {
    if (-not $script:ProgressPath) { return }
    $clean = { param($v) ([string]$v) -replace "[\r\n]+", " " }
    $sb = New-Object System.Text.StringBuilder
    foreach ($key in @("state", "version", "step", "file", "file_done", "file_total", "speed",
                       "all_done", "all_total", "message")) {
        [void]$sb.Append($key).Append("=").Append((& $clean $State[$key])).Append("`r`n")
    }
    if ($OwnerPid -gt 0) { [void]$sb.Append("pid=").Append($OwnerPid).Append("`r`n") }
    foreach ($item in $State.items) {
        [void]$sb.Append("item=").Append((& $clean $item.id)).Append("|").Append((& $clean $item.label))
        [void]$sb.Append("|").Append($item.state).Append("`r`n")
    }
    $tmp = "$($script:ProgressPath).tmp"
    $encoding = New-Object System.Text.UTF8Encoding($false)
    $lastError = ""
    for ($try = 0; $try -lt 20; $try++) {
        try {
            [IO.File]::WriteAllText($tmp, $sb.ToString(), $encoding)
            if ([IO.File]::Exists($script:ProgressPath)) {
                [IO.File]::Replace($tmp, $script:ProgressPath, [NullString]::Value)
            } else {
                [IO.File]::Move($tmp, $script:ProgressPath)
            }
            return
        } catch [System.IO.IOException], [System.UnauthorizedAccessException] {
            # a reader holds the file for a moment
            $lastError = (Get-InnerException $_.Exception).Message
            Start-Sleep -Milliseconds 25
        }
    }
    if (-not $script:ProgressWarned) {   # once per run: the log must not fill up with it
        $script:ProgressWarned = $true
        Write-Log "progress file could not be written ($($script:ProgressPath)): $lastError"
    }
}

function Test-CancelRequested() {
    if (-not $script:ProgressPath) { return $false }
    return [IO.File]::Exists("$($script:ProgressPath).cancel")
}

function Stop-IfCancelRequested() {
    if (Test-CancelRequested) { throw (New-Object System.OperationCanceledException) }
}

# ---------------------------------------------------------------- manifest

function Read-Manifest([string]$PathOrUrl) {
    try {
        if ($PathOrUrl -match '^https?://') {
            $client = New-Object System.Net.WebClient
            $client.Encoding = [System.Text.Encoding]::UTF8
            try { $text = $client.DownloadString($PathOrUrl) } finally { $client.Dispose() }
        } else {
            $text = [IO.File]::ReadAllText($PathOrUrl, [System.Text.Encoding]::UTF8)
        }
        return ($text | ConvertFrom-Json)
    } catch [System.Net.WebException] {
        $ex = Get-InnerException $_.Exception
        if ($ex -is [System.Net.WebException] -and $null -ne $ex.Response) { throw (New-EngineError (Get-Text "manifest_read" $ex.Message)) }
        throw (New-EngineError (Get-Text "manifest_conn" $ex.Message))
    } catch {
        if ($_.Exception.Data["engine"]) { throw }
        throw (New-EngineError (Get-Text "manifest_read" (Get-InnerException $_.Exception).Message))
    }
}

# ---------------------------------------------------------------- download

function Wait-Seconds([double]$Seconds) {
    $clock = [Diagnostics.Stopwatch]::StartNew()
    while ($clock.Elapsed.TotalSeconds -lt $Seconds) {
        Stop-IfCancelRequested
        Start-Sleep -Milliseconds 100
    }
    Stop-IfCancelRequested
}

# Back-off before each automatic retry of a download (CRAFTBAR_RETRY_DELAYS="0,0,0" in tests).
function Get-RetryDelays() {
    $raw = [string]$env:CRAFTBAR_RETRY_DELAYS
    if ($raw.Trim()) {
        return @($raw -split "[,;\s]+" | Where-Object { $_ -ne "" } | ForEach-Object {
            [double]::Parse($_, [Globalization.CultureInfo]::InvariantCulture) })
    }
    return @(2.0, 5.0, 10.0)
}

# SHA-256 read in chunks, so that a cancel request is noticed while a large file is checked.
function Get-Sha256([string]$Path) {
    $state = $script:State
    $sha = [Security.Cryptography.SHA256]::Create()
    $stream = New-Object System.IO.FileStream($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read,
                                              [IO.FileShare]::Read, 1048576)
    try {
        $buffer = New-Object byte[] 4194304
        $done = [long]0
        $clock = [Diagnostics.Stopwatch]::StartNew()
        $lastWrite = 0.0
        while ($true) {
            $n = $stream.Read($buffer, 0, $buffer.Length)
            if ($n -le 0) { break }
            [void]$sha.TransformBlock($buffer, 0, $n, $null, 0)
            $done += $n
            if ($state -and ($clock.Elapsed.TotalSeconds - $lastWrite) -ge 0.3) {
                $state.file_done = $done
                Write-ProgressFile $state
                $lastWrite = $clock.Elapsed.TotalSeconds
            }
            Stop-IfCancelRequested
        }
        [void]$sha.TransformFinalBlock($buffer, 0, 0)
        $hash = $sha.Hash
    } finally {
        $stream.Dispose()
        $sha.Dispose()
    }
    return ([BitConverter]::ToString($hash) -replace "-", "").ToLowerInvariant()
}

# One request: appends to $Part (Range request when it exists). Throws New-RetryError when
# another attempt can go on from the .part.
function Receive-Part([string]$Url, [string]$Part, [string]$Name, [long]$Size, [long]$BaseDone) {
    $state = $script:State
    $have = [long]0
    if ([IO.File]::Exists($Part)) { $have = (New-Object IO.FileInfo($Part)).Length }
    if ($Size -gt 0 -and $have -gt $Size) { [IO.File]::Delete($Part); $have = 0 }
    if ($Size -gt 0 -and $have -eq $Size) { return }

    Stop-IfCancelRequested
    $request = [System.Net.HttpWebRequest]::Create($Url)
    $request.UserAgent = "CraftBar-Installer"
    $request.Timeout = 30000
    $request.ReadWriteTimeout = 60000
    $request.AllowAutoRedirect = $true
    if ($have -gt 0) { $request.AddRange([long]$have) }
    Write-Log "GET $Url (from $have)"
    try {
        $response = $request.GetResponse()
    } catch [System.Net.WebException] {
        $ex = Get-InnerException $_.Exception
        if ($ex -is [System.Net.WebException] -and $null -ne $ex.Response) {
            $status = [int]$ex.Response.StatusCode
            $ex.Response.Close()
            $e = New-EngineError (Get-Text "download_http" $Name $status)
            if ($status -eq 416) {
                # the .part is not a prefix of this file (it changed, or it is already whole): start over
                [IO.File]::Delete($Part)
                $e.Data["retry"] = $true
                $e.Data["now"] = $true
            } elseif ($status -ge 500) {
                $e.Data["retry"] = $true
            }
            throw $e
        }
        throw (New-RetryError (Get-Text "download_conn" $Name $ex.Message))
    }
    try {
        $status = [int]$response.StatusCode
        if ($have -gt 0 -and $status -ne 206) { $have = 0 }  # no resume: start over
        # Expected length of the whole file, from the response (used when the manifest has no size).
        $expected = [long]-1
        if ($status -eq 206) {
            $range = [string]$response.Headers["Content-Range"]
            if ($range -match '/(\d+)\s*$') { $expected = [long]$Matches[1] }
            elseif ($response.ContentLength -ge 0) { $expected = $have + $response.ContentLength }
        } elseif ($response.ContentLength -ge 0) {
            $expected = $response.ContentLength
        }
        $mode = [IO.FileMode]::Create
        if ($have -gt 0) { $mode = [IO.FileMode]::Append }
        $total = $Size
        if ($total -le 0 -and $expected -gt 0) { $total = $expected }
        $done = $have
        $counted = $Size -gt 0   # all_total only holds the sizes the manifest gives
        if ($state) {
            $state.file_done = $done; $state.file_total = $total; $state.speed = 0
            if ($counted) { $state.all_done = $BaseDone + $done }
            Write-ProgressFile $state
        }
        $samples = New-Object System.Collections.Queue
        $clock = [Diagnostics.Stopwatch]::StartNew()
        $samples.Enqueue(@(0.0, $done))
        $lastWrite = 0.0
        $buffer = New-Object byte[] 1048576
        $out = New-Object System.IO.FileStream($Part, $mode, [IO.FileAccess]::Write, [IO.FileShare]::Read)
        $in = $response.GetResponseStream()
        try {
            while ($true) {
                try {
                    $n = $in.Read($buffer, 0, $buffer.Length)
                } catch {
                    throw (New-RetryError (Get-Text "download_conn" $Name (Get-InnerException $_.Exception).Message))
                }
                if ($n -le 0) { break }
                $out.Write($buffer, 0, $n)
                $done += $n
                $now = $clock.Elapsed.TotalSeconds
                if ($state -and ($now - $lastWrite) -ge 0.3) {
                    $samples.Enqueue(@($now, $done))
                    while ($samples.Count -gt 1 -and ($now - $samples.Peek()[0]) -gt 2.0) { [void]$samples.Dequeue() }
                    $oldest = $samples.Peek()
                    if ($now -gt $oldest[0]) { $state.speed = [long](($done - $oldest[1]) / ($now - $oldest[0])) }
                    $state.file_done = $done
                    if ($counted) { $state.all_done = $BaseDone + $done }
                    $out.Flush()
                    Write-ProgressFile $state
                    $lastWrite = $now
                }
                Stop-IfCancelRequested
            }
        } finally {
            $out.Dispose()
            $in.Dispose()
        }
    } finally {
        $response.Close()
    }
    $have = (New-Object IO.FileInfo($Part)).Length
    if ($Size -gt 0 -and $have -lt $Size) {
        throw (New-RetryError (Get-Text "incomplete" $Name $have $Size))
    }
    if ($Size -le 0 -and $expected -ge 0 -and $have -lt $expected) {
        throw (New-RetryError (Get-Text "incomplete" $Name $have $expected))
    }
}

# Downloads $Url to $Dest through "$Dest.part" (resumed with a Range request when it exists; up to
# 3 automatic retries with back-off), checks the size then the SHA-256, and renames the .part.
# Updates $script:State while running.
function Save-Download([string]$Url, [string]$Dest, [long]$Size, [string]$Sha) {
    $state = $script:State
    $name = [IO.Path]::GetFileName($Dest)
    $label = $name
    if ($state -and $state.file) { $label = $state.file }
    $part = "$Dest.part"
    $dir = [IO.Path]::GetDirectoryName($Dest)
    if ($dir) { [void][IO.Directory]::CreateDirectory($dir) }
    $baseDone = [long]0
    if ($state) { $baseDone = [long]$state.all_done }

    $delays = @(Get-RetryDelays)
    $attempt = 0
    while ($true) {
        try {
            Receive-Part $Url $part $name $Size $baseDone
            break
        } catch {
            $ex = Get-InnerException $_.Exception
            if (-not $ex.Data["retry"] -or $attempt -ge $delays.Count) { throw }
            Write-Log "retry $($attempt + 1)/$($delays.Count) of $name in $($delays[$attempt]) s: $($ex.Message)"
            if ($state) { $state.speed = 0; Write-ProgressFile $state }
            if (-not $ex.Data["now"]) { Wait-Seconds $delays[$attempt] }
            $attempt++
        }
    }

    $have = (New-Object IO.FileInfo($part)).Length
    if ($Size -gt 0 -and $have -ne $Size) {
        [IO.File]::Delete($part)
        throw (New-EngineError (Get-Text "bad_size" $name $have $Size))
    }
    if ($Sha) {
        if ($state) {
            $state.file = Get-Text "verifying"
            $state.file_done = 0; $state.file_total = $have; $state.speed = 0
            Write-ProgressFile $state
        }
        $actual = Get-Sha256 $part
        if ($actual -ne $Sha.ToLowerInvariant()) {
            [IO.File]::Delete($part)
            Write-Log "sha mismatch for $name : $actual"
            throw (New-EngineError (Get-Text "bad_sha" "$label ($name)"))
        }
    }
    if ([IO.File]::Exists($Dest)) { [IO.File]::Delete($Dest) }
    [IO.File]::Move($part, $Dest)
    if ($state) {
        if ($Size -gt 0) { $state.all_done = $baseDone + $have }
        $state.file_done = $have; $state.file = $label
    }
    Write-Log "OK $Dest"
}

# ---------------------------------------------------------------- tools

# Quotes one argument for a Windows command line (CommandLineToArgvW rules).
function ConvertTo-ArgumentText([string]$Value) {
    if ($Value -eq "") { return '""' }
    if ($Value -notmatch '[\s"]') { return $Value }
    $s = $Value -replace '(\\*)"', '$1$1\"'
    $s = $s -replace '(\\+)$', '$1$1'
    return '"' + $s + '"'
}

# Runs a program, its output going to the log; stops it on a cancel request. Returns the exit code.
function Invoke-Tool([string]$Exe, [string[]]$Arguments) {
    $line = (@($Arguments) | ForEach-Object { ConvertTo-ArgumentText $_ }) -join " "
    $logs = [IO.Path]::GetDirectoryName($script:LogFile)
    $out = Join-Path $logs "tool-output.txt"
    $err = Join-Path $logs "tool-errors.txt"
    Write-Log "run: $Exe $line"
    $p = Start-Process -FilePath $Exe -ArgumentList $line -NoNewWindow -PassThru `
                       -RedirectStandardOutput $out -RedirectStandardError $err
    $null = $p.Handle   # keeps the exit code readable once the process is gone
    $cancelled = $false
    while (-not $p.WaitForExit(200)) {
        if (Test-CancelRequested) {
            $cancelled = $true
            try { & "$env:SystemRoot\System32\taskkill.exe" /PID $p.Id /T /F *> $null } catch { }
            [void]$p.WaitForExit(10000)
            break
        }
    }
    $p.WaitForExit()
    foreach ($f in @($out, $err)) {
        try {
            if ([IO.File]::Exists($f)) {
                $text = [IO.File]::ReadAllText($f).Trim()
                if ($text) { Write-Log ($text -replace "\r?\n", "`r`n") }
                [IO.File]::Delete($f)
            }
        } catch { }
    }
    if ($cancelled) { throw (New-Object System.OperationCanceledException) }
    Write-Log "exit code $($p.ExitCode)"
    return [int]$p.ExitCode
}

# -Given path (must exist), else <name> next to engine.ps1 (or in its bin\), else on the PATH.
function Find-Tool([string]$Given, [string]$FileName, [string[]]$OnPath) {
    if ($Given) {
        if ([IO.File]::Exists($Given)) { return [IO.Path]::GetFullPath($Given) }
        return $null
    }
    foreach ($dir in @($PSScriptRoot, (Join-Path $PSScriptRoot "bin"))) {
        $candidate = Join-Path $dir $FileName
        if ([IO.File]::Exists($candidate)) { return $candidate }
    }
    foreach ($n in $OnPath) {
        $cmd = Get-Command $n -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cmd) { return $cmd.Source }
    }
    return $null
}

function Remove-Tree([string]$Path) {
    if ([IO.Directory]::Exists($Path)) { [IO.Directory]::Delete($Path, $true) }
}

function Get-DownloadPath($Component) {
    $name = ""
    try { $name = [Uri]::UnescapeDataString(([Uri][string]$Component.url).Segments[-1]) } catch { }
    if (-not $name -or $name -match '[\\/:*?"<>|]') { $name = "$($Component.id).download" }
    return Join-Path (Join-Path $script:RootPath "downloads") $name
}

# Downloads a component's archive into downloads\ (kept there when already complete).
function Save-Archive($Component) {
    $archive = Get-DownloadPath $Component
    $size = [long]$Component.size
    if ($size -gt 0 -and [IO.File]::Exists($archive) -and (New-Object IO.FileInfo($archive)).Length -eq $size) {
        Write-Log "already downloaded: $archive"
        $script:State.all_done = [long]$script:State.all_done + $size
    } else {
        Save-Download ([string]$Component.url) $archive $size ([string]$Component.sha256)
    }
    return $archive
}

# Extracts a zip into $Dest, overwriting existing files.
function Expand-ZipTo([string]$Zip, [string]$Dest) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $destFull = [IO.Path]::GetFullPath($Dest).TrimEnd('\')
    [void][IO.Directory]::CreateDirectory($destFull)
    $archive = [IO.Compression.ZipFile]::OpenRead($Zip)
    try {
        foreach ($entry in $archive.Entries) {
            $target = [IO.Path]::GetFullPath((Join-Path $destFull $entry.FullName))
            if (-not $target.StartsWith($destFull + '\', [StringComparison]::OrdinalIgnoreCase)) {
                throw (New-EngineError (Get-Text "bad_archive" ([IO.Path]::GetFileName($Zip))))
            }
            if ($entry.FullName.EndsWith("/") -or $entry.FullName.EndsWith("\")) {
                [void][IO.Directory]::CreateDirectory($target)
                continue
            }
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target, $true)
            Stop-IfCancelRequested
        }
    } finally {
        $archive.Dispose()
    }
}

# The folder of an extracted archive that holds its content: the one containing $Marker, else the
# only top folder when the archive wraps everything in one.
function Get-ContentRoot([string]$Extracted, [string]$Marker) {
    if ($Marker) {
        if ([IO.File]::Exists((Join-Path $Extracted $Marker))) { return $Extracted }
        foreach ($d in [IO.Directory]::GetDirectories($Extracted)) {
            if ([IO.File]::Exists((Join-Path $d $Marker))) { return $d }
        }
        return $null
    }
    $dirs = [IO.Directory]::GetDirectories($Extracted)
    if ($dirs.Count -eq 1 -and [IO.Directory]::GetFiles($Extracted).Count -eq 0) { return $dirs[0] }
    return $Extracted
}

function Invoke-Robocopy([string]$From, [string]$To, [string]$Label, [string[]]$Options) {
    $code = Invoke-Tool "$env:SystemRoot\System32\robocopy.exe" (@($From, $To) + $Options +
                                                                @("/R:2", "/W:1", "/NP", "/NJH", "/NJS", "/NFL", "/NDL"))
    if ($code -ge 8) { throw (New-EngineError (Get-Text "copy_fail" $Label $code $script:LogFile)) }
}

# A command line naming $Path as a whole path (not a prefix of a longer folder name).
function Test-MentionsPath([string]$Text, [string]$Path) {
    if (-not $Text) { return $false }
    return $Text -match ('(?i)' + [regex]::Escape($Path.TrimEnd('\')) + '(?=$|[\\/"\s])')
}

# The bar and ComfyUI of this installation hold files the code update replaces: stop them first.
function Stop-AppProcesses() {
    $root = $script:RootPath
    $comfy = (Join-Path $root "ComfyUI").TrimEnd('\')
    $comfyMain = Join-Path $comfy "ComfyUI\main.py"
    foreach ($p in @(Get-CimInstance Win32_Process)) {
        if ($p.ProcessId -eq $PID) { continue }
        $cmd = [string]$p.CommandLine
        $exe = [string]$p.ExecutablePath
        $bar = ($cmd -match '(?i)craftbar\.(app|launch)\b') -and ((Test-MentionsPath $cmd $root) -or (Test-MentionsPath $exe $root))
        # ComfyUI: a program under <D>\ComfyUI, or a python running <D>\ComfyUI\ComfyUI\main.py.
        # Not anything that merely names a file in there (an editor, a viewer, a shell).
        $isComfy = $exe.StartsWith($comfy + '\', [StringComparison]::OrdinalIgnoreCase) -or
                   (([string]$p.Name -like "python*.exe") -and (Test-MentionsPath $cmd $comfyMain))
        if (-not ($bar -or $isComfy)) { continue }
        Write-Log "stopping process $($p.ProcessId): $cmd"
        try {
            $proc = [Diagnostics.Process]::GetProcessById([int]$p.ProcessId)
            $proc.Kill()
            [void]$proc.WaitForExit(10000)
        } catch {
            Write-Log "could not stop $($p.ProcessId): $((Get-InnerException $_.Exception).Message)"
        }
    }
}

# Exit code 3: PhotoCraft from this installation runs; the user must save and close it first.
function Assert-PhotoCraftClosed([string]$Dest) {
    $dir = [IO.Path]::GetFullPath($Dest).TrimEnd('\') + '\'
    foreach ($p in @(Get-CimInstance Win32_Process -Filter "Name = 'photocraft.exe'")) {
        $exe = [string]$p.ExecutablePath
        if ($exe -and $exe.StartsWith($dir, [StringComparison]::OrdinalIgnoreCase)) {
            Write-Log "PhotoCraft runs (process $($p.ProcessId)): asking to close it"
            $e = New-EngineError (Get-Text "need_close")
            $e.Data["need_close"] = $true
            throw $e
        }
    }
}

function Write-TextFile([string]$Path, [string]$Text, [bool]$Bom = $false) {
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($Path))
    [IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.UTF8Encoding($Bom)))
}

function Read-TextFile([string]$Path) {
    if (-not [IO.File]::Exists($Path)) { return $null }
    return [IO.File]::ReadAllText($Path).Trim()
}

# ---------------------------------------------------------------- steps

function Install-FileComponent($Component) {
    $dest = Join-Path $script:RootPath $Component.dest
    $size = [long]$Component.size
    if ($script:Desktop -and ([string]$Component.dest) -like "models\*") {
        $rel = ([string]$Component.dest).Substring(7)
        $found = Find-ExistingModel $script:ModelSearchDirs $rel $size ([string]$Component.sha256)
        if ($found.status -eq "found") {
            Write-Log "already there: $($found.path)"
            $script:State.all_done = [long]$script:State.all_done + $size
            return
        }
        if ($found.status -eq "homonym") {
            # another file of that name is the user's: ours goes beside it, the bar is told its name
            $leaf = Split-Path $rel -Leaf
            $rel = Join-Path (Split-Path $rel -Parent) (Join-Path "craftbar" $leaf)
            $script:ModelNames[$leaf] = "craftbar/$leaf"
            Write-BarConfig
        }
        $dest = Join-Path $script:ModelsBase $rel
        if ($script:ModelsToDesktop) { Add-DesktopFile "model|$dest" }
    }
    if ($size -gt 0 -and [IO.File]::Exists($dest) -and (New-Object IO.FileInfo($dest)).Length -eq $size) {
        Write-Log "present: $dest"
        $script:State.all_done = [long]$script:State.all_done + $size
        return
    }
    Save-Download $Component.url $dest $size ([string]$Component.sha256)
}

# code: the zip mirrored into dest, keeping .venv and config.toml; dest\.version = manifest version.
# A git checkout at dest (dev clone) is left alone.
function Install-CodeComponent($Component) {
    $dest = Join-Path $script:RootPath $Component.dest
    $version = [string]$script:State.version
    $versionFile = Join-Path $dest ".version"
    if ($version -and (Read-TextFile $versionFile) -eq $version) {
        Write-Log "code $version present: $dest"
        return
    }
    if ([IO.Directory]::Exists((Join-Path $dest ".git")) -or [IO.File]::Exists((Join-Path $dest ".git"))) {
        # A developer clone: never mirror a release zip over a git checkout.
        Write-Log "code mirror skipped: $dest is a git checkout"
        return
    }
    $archive = Save-Archive $Component
    $tmp = Join-Path (Join-Path $script:RootPath "downloads") "code-$version"
    Remove-Tree $tmp
    Expand-ZipTo $archive $tmp
    $source = Get-ContentRoot $tmp ""
    Stop-IfCancelRequested
    Stop-AppProcesses
    [void][IO.Directory]::CreateDirectory($dest)
    Invoke-Robocopy $source $dest ([string]$Component.label) @("/MIR", "/XD", ".venv", ".git", "/XF", "config.toml", "extra_model_paths.yaml")
    Remove-Tree $tmp
    [IO.File]::Delete($archive)
    Write-TextFile $versionFile $version
}

# 7z: extracted with 7zr.exe unless dest\marker exists; the folder holding the marker becomes dest.
function Install-SevenZipComponent($Component) {
    $dest = Join-Path $script:RootPath $Component.dest
    $marker = [string](Get-Field $Component "marker")
    $size = [long]$Component.size
    if ($marker -and [IO.File]::Exists((Join-Path $dest $marker))) {
        Write-Log "present: $dest"
        $script:State.all_done = [long]$script:State.all_done + $size
        return
    }
    $seven = Find-Tool $SevenZip "7zr.exe" @("7zr.exe", "7z.exe")
    if (-not $seven) { throw (New-EngineError (Get-Text "no_7zip" ([string]$Component.label))) }
    $archive = Save-Archive $Component
    $tmp = Join-Path (Join-Path $script:RootPath "downloads") "$($Component.id)-extract"
    Remove-Tree $tmp
    $code = Invoke-Tool $seven @("x", $archive, "-o$tmp", "-y")
    if ($code -ne 0) { throw (New-EngineError (Get-Text "extract_fail" ([string]$Component.label) $code $script:LogFile)) }
    $source = Get-ContentRoot $tmp $marker
    if (-not $source) { throw (New-EngineError (Get-Text "bad_archive" ([string]$Component.label))) }
    Stop-IfCancelRequested
    if ([IO.Directory]::Exists($dest) -or [IO.File]::Exists($dest)) {
        Invoke-Robocopy $source $dest ([string]$Component.label) @("/E", "/MOVE")
    } else {
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($dest))
        [IO.Directory]::Move($source, $dest)
    }
    Remove-Tree $tmp
    [IO.File]::Delete($archive)
}

# zip: extracted into dest when dest\marker is missing or dest\.version differs from the label.
function Install-ZipComponent($Component) {
    $dest = Join-Path $script:RootPath $Component.dest
    $marker = [string](Get-Field $Component "marker")
    $label = [string]$Component.label
    $versionFile = Join-Path $dest ".version"
    $present = (-not $marker) -or [IO.File]::Exists((Join-Path $dest $marker))
    if ($present -and (Read-TextFile $versionFile) -eq $label) {
        Write-Log "present: $dest ($label)"
        $script:State.all_done = [long]$script:State.all_done + [long]$Component.size
        return
    }
    $archive = Save-Archive $Component
    if ((Get-Field $Component "app") -eq "photocraft") { Assert-PhotoCraftClosed $dest }
    Expand-ZipTo $archive $dest
    Write-TextFile $versionFile $label
    [IO.File]::Delete($archive)
}

# Pseudo-item "env": the bar's Python environment, everything uv writes kept under <D>\.uv.
function Install-PythonEnv($Component) {
    $bar = $script:CodeDir
    $pyproject = Join-Path $bar "pyproject.toml"
    if (-not [IO.File]::Exists($pyproject)) { throw (New-EngineError (Get-Text "no_pyproject" $pyproject)) }
    # The pinned, hashed dependency list; pyproject.toml only for an old checkout without it.
    $lock = Join-Path $bar "requirements.lock"
    if ([IO.File]::Exists($lock)) { $requirements = @("-r", $lock, "--require-hashes") }
    else { Write-Log "no requirements.lock in $bar, installing from pyproject.toml"; $requirements = @("-r", $pyproject) }
    $uvExe = Find-Tool $Uv "uv.exe" @("uv.exe")
    if (-not $uvExe) { throw (New-EngineError (Get-Text "no_uv")) }
    $env:UV_CACHE_DIR = Join-Path $script:RootPath ".uv\cache"
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $script:RootPath ".uv\python"
    $env:UV_MANAGED_PYTHON = "1"   # a Python of its own under <D>, not one that may go away
    $venv = Join-Path $bar ".venv"
    $python = Join-Path $venv "Scripts\python.exe"
    if (-not [IO.File]::Exists($python)) {
        $venvArgs = @("venv", "--python", "3.12", $venv)
        if ([IO.Directory]::Exists($venv)) { $venvArgs += "--clear" }   # a broken one
        $code = Invoke-Tool $uvExe $venvArgs
        if ($code -ne 0) { throw (New-EngineError (Get-Text "uv_fail" $code $script:LogFile)) }
    }
    $code = Invoke-Tool $uvExe (@("pip", "install", "--python", $python) + $requirements)
    if ($code -ne 0) { throw (New-EngineError (Get-Text "uv_fail" $code $script:LogFile)) }
    Repair-WindowlessPython $venv
}

# PE subsystem of an .exe: 2 = windowed (GUI), 3 = console; 0 when unreadable.
function Get-PeSubsystem([string]$Path) {
    try {
        $b = [IO.File]::ReadAllBytes($Path)
        $pe = [BitConverter]::ToInt32($b, 0x3C)
        return [int][BitConverter]::ToUInt16($b, $pe + 24 + 68)
    } catch { return 0 }
}

# uv makes the venv's pythonw.exe a console launcher, so a terminal opens with the bar. The base Python's
# own pythonw.exe (windowed) runs the venv as well when it sits in Scripts with its DLLs (pyvenv.cfg one
# folder up gives it the venv): it replaces the launcher. python.exe stays as uv made it.
function Repair-WindowlessPython([string]$Venv) {
    $scripts = Join-Path $Venv "Scripts"
    $pythonw = Join-Path $scripts "pythonw.exe"
    $cfg = Join-Path $Venv "pyvenv.cfg"
    if (-not [IO.File]::Exists($pythonw) -or -not [IO.File]::Exists($cfg)) { return }
    if ((Get-PeSubsystem $pythonw) -eq 2) { return }
    $home_ = $null
    foreach ($line in [IO.File]::ReadAllLines($cfg)) {
        if ($line -match '^\s*home\s*=\s*(.+?)\s*$') { $home_ = $Matches[1] }
    }
    if (-not $home_) { Write-Log "pythonw: no home in $cfg"; return }
    $basew = Join-Path $home_ "pythonw.exe"
    if (-not [IO.File]::Exists($basew) -or (Get-PeSubsystem $basew) -ne 2) { Write-Log "pythonw: no windowed pythonw.exe in $home_"; return }
    foreach ($dll in [IO.Directory]::GetFiles($home_, "*.dll")) {
        $name = [IO.Path]::GetFileName($dll)
        if ($name -like "python3*.dll" -or $name -like "vcruntime*.dll") {
            Copy-Item -LiteralPath $dll -Destination (Join-Path $scripts $name) -Force
        }
    }
    Copy-Item -LiteralPath $basew -Destination $pythonw -Force
    Write-Log "pythonw.exe: windowed copy from $home_"
}

function Get-ExtraModelPaths([string]$Models) {
    $lines = @(
        "# Written by CraftBar's install.ps1: models live outside ComfyUI (they survive its updates).",
        "craftbar:",
        "    base_path: $($Models.Replace('\', '/'))/",
        "    is_default: true",
        "    checkpoints: checkpoints/",
        "    diffusion_models: |",
        "        diffusion_models/",
        "        unet/",
        "    text_encoders: text_encoders/",
        "    clip: text_encoders/",
        "    vae: vae/",
        "    loras: loras/",
        "    upscale_models: upscale_models/",
        "    model_patches: model_patches/",
        "    background_removal: background_removal/"
    )
    # byte for byte what install.ps1 wrote (a here-string, LF, then Set-Content's CRLF and BOM)
    return ($lines -join "`n") + "`r`n"
}

# custom_nodes\craftbar_nodes -> the bar's nodes. True when the link is (now) there.
function Set-NodesJunction([string]$Nodes) {
    $link = Join-Path $Nodes "craftbar_nodes"
    $target = Join-Path $script:CodeDir "comfy_nodes\craftbar_nodes"
    if (-not [IO.Directory]::Exists($target)) {
        Write-Log "no $target : custom node not linked"
        return $false
    }
    $item = $null
    try { $item = Get-Item -LiteralPath $link -Force -ErrorAction Stop } catch { }
    if ($item) {
        if (-not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            Write-Log "$link is a real folder: left alone"
            return $false
        }
        $points = [string](@($item.Target) | Select-Object -First 1)
        if ($points.TrimEnd('\') -ieq $target) {
            Write-Log "custom node already linked"
            return $true
        }
        Write-Log "replacing the stale link $link -> $points"
        [IO.Directory]::Delete($link)   # the link only, never what it points to
    }
    [void][IO.Directory]::CreateDirectory($Nodes)
    New-Item -ItemType Junction -Path $link -Target $target | Out-Null
    Write-Log "custom node linked: $link -> $target"
    return $true
}

# ---------------------------------------------------------------- ComfyUI Desktop

# What CraftBar adds at Desktop's (the nodes link, models put in its folders), for the uninstaller.
function Add-DesktopFile([string]$Line) {
    $list = Join-Path $script:RootPath "logs\desktop-files.txt"
    $lines = @()
    if ([IO.File]::Exists($list)) { $lines = @([IO.File]::ReadAllLines($list, [Text.Encoding]::UTF8)) }
    if ($lines -contains $Line) { return }
    [IO.File]::AppendAllText($list, "$Line`r`n", (New-Object Text.UTF8Encoding $false))
}

# The bar's settings for Desktop, in a block of <CodeDir>\config.toml that only the installer writes.
function Write-BarConfig() {
    $file = Join-Path $script:CodeDir "config.toml"
    $begin = "# --- installer: comfy ---"
    $end = "# --- end installer: comfy ---"
    $block = @($begin, "[comfy]", 'mode = "desktop"', ('install_id = "' + $script:Desktop.Id + '"'))
    if (-not $script:ModelsToDesktop) {
        $block += ('extra_model_paths = "' + (Join-Path $script:CodeDir "extra_model_paths.yaml").Replace('\', '/') + '"')
    }
    if ($script:ModelNames.Count) {
        $block += "[models]"
        foreach ($k in ($script:ModelNames.Keys | Sort-Object)) { $block += ('"' + $k + '" = "' + $script:ModelNames[$k] + '"') }
    }
    $block += $end
    $kept = @()
    $current = Read-TextFile $file
    if ($null -ne $current) {
        $inside = $false
        foreach ($line in ($current -split "`r?`n")) {
            if ($line -eq $begin) { $inside = $true; continue }
            if ($line -eq $end) { $inside = $false; continue }
            if (-not $inside) { $kept += $line }
        }
        while ($kept.Count -and $kept[-1] -eq "") { $kept = @($kept | Select-Object -First ($kept.Count - 1)) }
    }
    $text = (@($kept) + @($block)) -join "`r`n"
    Write-TextFile $file ($text.TrimStart() + "`r`n") $false
}

# Pseudo-item "desktop-config": CraftBar's nodes linked into the Desktop install, the bar's settings, and
# CraftBar's own model folder declared for the hidden ComfyUI when the models go there.
function Install-DesktopConfig($Component) {
    $nodes = Join-Path $script:Desktop.InstallPath "ComfyUI\custom_nodes"
    if (Set-NodesJunction $nodes) { Add-DesktopFile ("junction|" + (Join-Path $nodes "craftbar_nodes")) }
    if (-not $script:ModelsToDesktop) {
        [void][IO.Directory]::CreateDirectory($script:ModelsBase)
        Write-TextFile (Join-Path $script:CodeDir "extra_model_paths.yaml") (Get-ExtraModelPaths $script:ModelsBase) $true
    }
    Write-BarConfig
}

# Desktop mode: the chosen install, refused when too old for CraftBar; where models are looked for and go.
function Initialize-Desktop($Data) {
    $script:Desktop = $null
    $script:ModelNames = @{}
    if ($ComfyMode -ne "desktop") { return }
    $config = if ($DesktopConfig) { $DesktopConfig } else { Get-DefaultDesktopConfig }
    $install = @(Get-DesktopInstalls $config | Where-Object { $_.Id -eq $DesktopId }) | Select-Object -First 1
    if (-not $install) { throw (New-EngineError (Get-Text "desktop_none" $DesktopId)) }
    $minimum = [string](Get-Field $Data "min_comfyui")
    if (-not $minimum) { $minimum = $MinComfyVersion }
    if ($install.Version -and (Compare-ComfyVersion $install.Version $minimum) -lt 0) {
        throw (New-EngineError (Get-Text "desktop_old" $install.Version $minimum))
    }
    $script:Desktop = $install
    $desktopDirs = @(Get-DesktopModelDirs $config $install)
    $own = Join-Path $script:RootPath "models"
    $script:ModelSearchDirs = @($desktopDirs) + @($own)
    $script:ModelsToDesktop = ($ModelsTo -eq "desktop") -and $desktopDirs.Count -gt 0
    $script:ModelsBase = if ($script:ModelsToDesktop) { $desktopDirs[0] } else { $own }
    Write-Log "ComfyUI Desktop: $($install.InstallPath) ($($install.Version)), models to $($script:ModelsBase)"
}

# Pseudo-item "comfyui-config": extra_model_paths.yaml (as install.ps1 writes it) and the
# custom_nodes\craftbar_nodes junction to the bar's nodes.
function Install-ComfyConfig($Component) {
    $comfy = Join-Path $script:RootPath $Component.dest
    $inner = Join-Path $comfy "ComfyUI"
    $models = Join-Path $script:RootPath "models"
    $yaml = Join-Path $inner "extra_model_paths.yaml"
    $current = Read-TextFile $yaml
    if ($null -ne $current -and $current.IndexOf($models.Replace('\', '/'), [StringComparison]::OrdinalIgnoreCase) -ge 0) {
        Write-Log "extra_model_paths.yaml already points to $models"
    } else {
        if ($null -ne $current) {
            [IO.File]::Copy($yaml, "$yaml.bak", $true)
            Write-Log "previous extra_model_paths.yaml saved as .bak"
        }
        Write-TextFile $yaml (Get-ExtraModelPaths $models) $true
        Write-Log "extra_model_paths.yaml written"
    }

    [void](Set-NodesJunction (Join-Path $inner "custom_nodes"))
}

# kind -> handler; components of a kind without a handler are marked skipped.
$script:KindHandlers = @{
    file           = { param($c) Install-FileComponent $c }
    code           = { param($c) Install-CodeComponent $c }
    "7z"           = { param($c) Install-SevenZipComponent $c }
    zip            = { param($c) Install-ZipComponent $c }
    env            = { param($c) Install-PythonEnv $c }
    "comfy-config" = { param($c) Install-ComfyConfig $c }
    "desktop-config" = { param($c) Install-DesktopConfig $c }
}

function Get-Field($Object, [string]$Name) {
    $p = $Object.PSObject.Properties[$Name]
    if ($null -eq $p) { return $null }
    return $p.Value
}

function Test-Skipped($Component, $SkipList) {
    if ($SkipList -contains [string]$Component.id) { return $true }
    $parent = Get-Field $Component "parent"
    if ($parent -and ($SkipList -contains [string]$parent)) { return $true }
    $group = Get-Field $Component "optional"
    if ($group -and ($SkipList -contains [string]$group)) { return $true }
    if ($script:NoModelsFlag -and $Component.kind -eq "file" -and ([string]$Component.dest) -like "models\*") { return $true }
    return $false
}

function Invoke-Engine() {
    $script:State = New-EngineState ""
    if (-not $Root) { throw (New-EngineError (Get-Text "no_root")) }
    $script:RootPath = [IO.Path]::GetFullPath($Root)
    if ($CodeDir) { $script:CodeDir = [IO.Path]::GetFullPath($CodeDir) }
    else { $script:CodeDir = Join-Path $script:RootPath "CraftBar" }
    $logs = Join-Path $script:RootPath "logs"
    [void][IO.Directory]::CreateDirectory($logs)
    $script:LogFile = Join-Path $logs "install.log"
    if ($ProgressFile) { $script:ProgressPath = [IO.Path]::GetFullPath($ProgressFile) }
    else { $script:ProgressPath = Join-Path $logs "install-progress.txt" }
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($script:ProgressPath))
    $cancelFile = "$($script:ProgressPath).cancel"
    if ([IO.File]::Exists($cancelFile)) { [IO.File]::Delete($cancelFile) }  # stale request from a previous run
    Write-Log "engine start: root=$($script:RootPath) manifest=$Manifest skip=$Skip lang=$Lang"
    Write-ProgressFile $script:State

    if (-not $Manifest) { throw (New-EngineError (Get-Text "no_manifest")) }
    $data = Read-Manifest $Manifest
    $script:State.version = [string]$data.version
    Initialize-Desktop $data

    $skipList = @($Skip -split "[,;\s]+" | Where-Object { $_ })
    if ($script:Desktop) { $skipList += "comfyui" }   # Desktop's own ComfyUI is used
    # Pseudo-items: the Python environment after the code, ComfyUI's configuration after ComfyUI.
    $steps = New-Object System.Collections.ArrayList
    foreach ($c in @($data.components)) {
        [void]$steps.Add($c)
        if ($c.kind -eq "code") {
            [void]$steps.Add([pscustomobject]@{ id = "env"; label = (Get-Text "env_label"); kind = "env"
                                                size = 0; dest = [string]$c.dest })
        } elseif ($c.kind -eq "7z" -and $c.id -eq "comfyui" -and $script:Desktop) {
            [void]$steps.Add([pscustomobject]@{ id = "desktop-config"; label = (Get-Text "desktop_label")
                                                kind = "desktop-config"; size = 0; dest = "" })
        } elseif ($c.kind -eq "7z" -and $c.id -eq "comfyui") {
            [void]$steps.Add([pscustomobject]@{ id = "comfyui-config"; label = (Get-Text "config_label")
                                                kind = "comfy-config"; size = 0; dest = [string]$c.dest
                                                parent = [string]$c.id })
        }
    }
    $plan = New-Object System.Collections.ArrayList
    foreach ($c in $steps) {
        $itemState = "pending"
        if ((Test-Skipped $c $skipList) -or -not $script:KindHandlers.ContainsKey([string]$c.kind)) {
            $itemState = "skipped"
        } else {
            [void]$plan.Add($c)
            $script:State.all_total = [long]$script:State.all_total + [long]$c.size
        }
        [void]$script:State.items.Add(@{ id = [string]$c.id; label = [string]$c.label; state = $itemState })
    }
    Write-ProgressFile $script:State

    foreach ($c in $plan) {
        Stop-IfCancelRequested
        $script:State.step = [string]$c.id
        $script:State.file = [string]$c.label
        $script:State.file_done = 0
        $script:State.file_total = [long]$c.size
        $script:State.speed = 0
        Set-ItemState $script:State $c.id "running"
        Write-ProgressFile $script:State
        Write-Log "step $($c.id) ($($c.kind))"
        $script:CurrentLabel = [string]$c.label
        & $script:KindHandlers[[string]$c.kind] $c
        $script:CurrentLabel = ""
        Set-ItemState $script:State $c.id "done"
        $script:State.speed = 0
        Write-ProgressFile $script:State
    }

    foreach ($dir in @("photocraft-bridge", "outputs")) {
        [void][IO.Directory]::CreateDirectory((Join-Path $script:RootPath $dir))
    }
    $script:State.state = "done"
    $script:State.step = ""
    $script:State.file = ""
    $script:State.message = ""
    Write-ProgressFile $script:State
    Write-Log (Get-Text "done")
}

function Complete-Item($ItemState) {
    foreach ($item in $script:State.items) {
        if ($item.state -eq "running") { $item.state = $ItemState }
    }
}

function Main() {
    $script:Lang = $Lang
    $script:NoModelsFlag = [bool]$NoModels
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    try {
        $null = Invoke-Engine
        return 0
    } catch [System.OperationCanceledException] {
        Complete-Item "pending"
        $script:State.state = "cancelled"
        $script:State.speed = 0
        $script:State.message = Get-Text "cancelled"
        Write-ProgressFile $script:State
        Write-Log $script:State.message
        return 2
    } catch {
        $ex = Get-InnerException $_.Exception
        if ($null -eq $script:State) { $script:State = New-EngineState "" }
        if ($ex.Data["need_close"]) {
            Complete-Item "pending"
            $script:State.state = "need_close_photocraft"
            $script:State.speed = 0
            $script:State.message = $ex.Message
            Write-ProgressFile $script:State
            Write-Log $ex.Message
            return 3
        }
        $message = $ex.Message
        $details = ""
        if (-not $ex.Data["engine"]) {
            # unexpected: say which component it hit; where in the engine goes to the log only
            if ($script:CurrentLabel) { $message = Get-Text "step_error" $script:CurrentLabel $ex.Message }
            $details = " ($($_.InvocationInfo.PositionMessage -replace '\s+', ' '))"
        }
        Complete-Item "error"
        $script:State.state = "error"
        $script:State.speed = 0
        $script:State.message = $message
        Write-ProgressFile $script:State
        Write-Log "ERROR: $message$details"
        [Console]::Error.WriteLine($message)
        return 1
    }
}

# Dot-sourcing (". engine.ps1") only loads the functions.
if ($MyInvocation.InvocationName -ne ".") {
    $code = Main
    exit ([int]@($code)[-1])
}
