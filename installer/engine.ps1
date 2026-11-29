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
    [ValidateSet("fr", "en")][string]$Lang = "fr"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2

# A PowerShell 7 parent can leave its module folders first in PSModulePath; 5.1 must load its own.
$env:PSModulePath = "$PSHOME\Modules;" + $env:PSModulePath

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
    foreach ($item in $State.items) {
        [void]$sb.Append("item=").Append((& $clean $item.id)).Append("|").Append((& $clean $item.label))
        [void]$sb.Append("|").Append($item.state).Append("`r`n")
    }
    $tmp = "$($script:ProgressPath).tmp"
    $encoding = New-Object System.Text.UTF8Encoding($false)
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
            Start-Sleep -Milliseconds 25
        }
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

function Get-Sha256([string]$Path) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $stream = New-Object System.IO.FileStream($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read,
                                              [IO.FileShare]::Read, 1048576)
    try {
        $hash = $sha.ComputeHash($stream)
    } finally {
        $stream.Dispose()
        $sha.Dispose()
    }
    return ([BitConverter]::ToString($hash) -replace "-", "").ToLowerInvariant()
}

# Downloads $Url to $Dest through "$Dest.part" (resumed with a Range request when it exists),
# checks the size then the SHA-256, and renames the .part. Updates $script:State while running.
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

    $have = [long]0
    if ([IO.File]::Exists($part)) { $have = (New-Object IO.FileInfo($part)).Length }
    if ($Size -gt 0 -and $have -gt $Size) { [IO.File]::Delete($part); $have = 0 }

    if (-not ($Size -gt 0 -and $have -eq $Size)) {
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
                if ($status -eq 416) { [IO.File]::Delete($part) }
                throw (New-EngineError (Get-Text "download_http" $name $status))
            }
            throw (New-EngineError (Get-Text "download_conn" $name $ex.Message))
        }
        try {
            if ($have -gt 0 -and [int]$response.StatusCode -ne 206) { $have = 0 }  # no resume: start over
            $mode = [IO.FileMode]::Create
            if ($have -gt 0) { $mode = [IO.FileMode]::Append }
            $total = $Size
            if ($total -le 0 -and $response.ContentLength -gt 0) { $total = $have + $response.ContentLength }
            $done = $have
            if ($state) {
                $state.file_done = $done; $state.file_total = $total; $state.speed = 0
                $state.all_done = $baseDone + $done
                Write-ProgressFile $state
            }
            $samples = New-Object System.Collections.Queue
            $clock = [Diagnostics.Stopwatch]::StartNew()
            $samples.Enqueue(@(0.0, $done))
            $lastWrite = 0.0
            $buffer = New-Object byte[] 1048576
            $out = New-Object System.IO.FileStream($part, $mode, [IO.FileAccess]::Write, [IO.FileShare]::Read)
            $in = $response.GetResponseStream()
            try {
                while ($true) {
                    try {
                        $n = $in.Read($buffer, 0, $buffer.Length)
                    } catch {
                        throw (New-EngineError (Get-Text "download_conn" $name (Get-InnerException $_.Exception).Message))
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
                        $state.all_done = $baseDone + $done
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
        $have = (New-Object IO.FileInfo($part)).Length
        if ($Size -gt 0 -and $have -lt $Size) {
            throw (New-EngineError (Get-Text "incomplete" $name $have $Size))
        }
    }

    if ($Size -gt 0 -and $have -ne $Size) {
        [IO.File]::Delete($part)
        throw (New-EngineError (Get-Text "bad_size" $name $have $Size))
    }
    if ($Sha) {
        if ($state) {
            $state.file = Get-Text "verifying"
            $state.file_done = $have; $state.speed = 0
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
    if ($state) { $state.all_done = $baseDone + $have; $state.file_done = $have }
    Write-Log "OK $Dest"
}

# ---------------------------------------------------------------- steps

function Install-FileComponent($Component) {
    $dest = Join-Path $script:RootPath $Component.dest
    $size = [long]$Component.size
    if ($size -gt 0 -and [IO.File]::Exists($dest) -and (New-Object IO.FileInfo($dest)).Length -eq $size) {
        Write-Log "present: $dest"
        $script:State.all_done = [long]$script:State.all_done + $size
        return
    }
    Save-Download $Component.url $dest $size ([string]$Component.sha256)
}

# kind -> handler; components of a kind without a handler are marked skipped.
$script:KindHandlers = @{
    file = { param($c) Install-FileComponent $c }
}

function Get-Field($Object, [string]$Name) {
    $p = $Object.PSObject.Properties[$Name]
    if ($null -eq $p) { return $null }
    return $p.Value
}

function Test-Skipped($Component, $SkipList) {
    if ($SkipList -contains [string]$Component.id) { return $true }
    $group = Get-Field $Component "optional"
    if ($group -and ($SkipList -contains [string]$group)) { return $true }
    if ($script:NoModelsFlag -and $Component.kind -eq "file" -and ([string]$Component.dest) -like "models\*") { return $true }
    return $false
}

function Invoke-Engine() {
    $script:State = New-EngineState ""
    if (-not $Root) { throw (New-EngineError (Get-Text "no_root")) }
    $script:RootPath = [IO.Path]::GetFullPath($Root)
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

    $skipList = @($Skip -split "[,;\s]+" | Where-Object { $_ })
    $plan = New-Object System.Collections.ArrayList
    foreach ($c in @($data.components)) {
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
        & $script:KindHandlers[[string]$c.kind] $c
        Set-ItemState $script:State $c.id "done"
        $script:State.speed = 0
        Write-ProgressFile $script:State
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
        $message = $ex.Message
        if (-not $ex.Data["engine"]) { $message = "$message ($($_.InvocationInfo.PositionMessage -replace '\s+', ' '))" }
        if ($null -eq $script:State) { $script:State = New-EngineState "" }
        Complete-Item "error"
        $script:State.state = "error"
        $script:State.speed = 0
        $script:State.message = $ex.Message
        Write-ProgressFile $script:State
        Write-Log "ERROR: $message"
        [Console]::Error.WriteLine($ex.Message)
        return 1
    }
}

# Dot-sourcing (". engine.ps1") only loads the functions.
if ($MyInvocation.InvocationName -ne ".") {
    $code = Main
    exit ([int]@($code)[-1])
}
