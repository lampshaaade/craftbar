# CraftBar-Setup bootstrap (Windows PowerShell 5.1), bundled in the installer next to engine.ps1.
# Downloads the latest release's component list (components.json: data only, never a script) into
# <Root>\downloads, checks that this installer is recent enough for it (min_installer), then runs the
# engine bundled next to this file with that list. Without a connection it reuses the list of a previous
# run if there is one; otherwise it reports the error in the progress file.
# Records in created.txt (next to this file) the top-level folders of <Root> that this installation
# created, never one that was there before: the uninstaller deletes only those.
# Exit codes: those of the engine (0 done, 1 error, 2 cancelled, 3 need_close_photocraft).
param(
    [string]$Root,
    [string]$ProgressFile,
    [string]$Skip = "",
    [switch]$NoModels,
    [string]$SevenZip,
    [string]$Uv,
    [string]$CodeDir,
    [ValidateSet("fr", "en")][string]$Lang = "fr",
    [ValidateSet("portable", "desktop")][string]$ComfyMode = "portable",   # desktop: use ComfyUI Desktop's install
    [string]$DesktopId = "",
    [ValidateSet("desktop", "craftbar")][string]$ModelsTo = "desktop",
    [string]$DesktopConfig = "",   # Desktop's settings folder (default %APPDATA%\Comfy Desktop)
    [string]$Detect = ""           # wizard: write the ComfyUI Desktop installs found to this file, and stop
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2
$env:PSModulePath = "$PSHOME\Modules;" + $env:PSModulePath
. (Join-Path $PSScriptRoot "desktop.ps1")
if (-not $DesktopConfig) { $DesktopConfig = Get-DefaultDesktopConfig }

# Wizard page "ComfyUI already installed": count=, one install=id|name|path|version|supported per install,
# models= (the first install's first model folder). No manifest, no network.
if ($Detect) {
    $installs = @(Get-DesktopInstalls $DesktopConfig)
    $lines = @("count=$($installs.Count)")
    foreach ($i in $installs) {
        $lines += "install=$($i.Id)|$($i.Name)|$($i.InstallPath)|$($i.Version)|$(if ($i.Supported) { 1 } else { 0 })"
    }
    if ($installs.Count) {
        $dirs = @(Get-DesktopModelDirs $DesktopConfig $installs[0])
        if ($dirs.Count) { $lines += "models=$($dirs[0])" }
    }
    [IO.File]::WriteAllText($Detect, (($lines -join "`r`n") + "`r`n"), (New-Object Text.UTF8Encoding $false))
    exit 0
}

# Version of the wizard; a manifest whose min_installer is higher needs a newer CraftBar-Setup.exe.
$INSTALLER_VERSION = 1
$SetupUrl = "https://github.com/lampshaaade/craftbar/releases/latest/download/CraftBar-Setup.exe"
$DefaultBase = "https://github.com/lampshaaade/craftbar/releases/latest/download"
$Final = @("done", "error", "cancelled", "need_close_photocraft")

$Messages = @{
    fr = @{
        checking  = "Recherche de la dernière version de CraftBar…"
        no_conn   = "Impossible de joindre GitHub pour télécharger la liste des composants de CraftBar (pas de connexion internet ?) : {0}"
        http      = "Impossible de télécharger la liste des composants de CraftBar depuis GitHub : erreur HTTP {0}."
        too_old   = "Cet installateur est trop ancien pour CraftBar {0}. Téléchargez le nouvel installateur : $SetupUrl"
        bad_man   = "La liste des composants téléchargée est illisible : {0}"
        crashed   = "Le moteur d'installation s'est arrêté de façon inattendue (code {0}). Détails dans {1}."
        no_root   = "Dossier d'installation non indiqué (-Root)."
        cancelled = "Installation annulée."
    }
    en = @{
        checking  = "Looking for the latest CraftBar version…"
        no_conn   = "Cannot reach GitHub to download the CraftBar component list (no internet connection?): {0}"
        http      = "Cannot download the CraftBar component list from GitHub: HTTP error {0}."
        too_old   = "This installer is too old for CraftBar {0}. Download the new installer: $SetupUrl"
        bad_man   = "The downloaded component list cannot be read: {0}"
        crashed   = "The install engine stopped unexpectedly (exit code {0}). Details in {1}."
        no_root   = "Installation folder not given (-Root)."
        cancelled = "Installation cancelled."
    }
}

function Get-Text([string]$Key) {
    $text = $Messages[$Lang][$Key]
    if ($args.Count) { $text = $text -f $args }
    return $text
}

function Write-Log([string]$Line) {
    if (-not $script:LogFile) { return }
    try {
        $stamp = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
        [IO.File]::AppendAllText($script:LogFile, "$stamp bootstrap: $Line`r`n", (New-Object System.Text.UTF8Encoding($false)))
    } catch { }
}

# Same format as the engine's progress file (UTF-8, CRLF, rewritten atomically).
function Write-ProgressState([string]$State, [string]$Message, [string]$Version = "") {
    if (-not $script:ProgressPath) { return }
    $lines = @("state=$State", "version=$Version", "step=", "file=", "file_done=0", "file_total=0", "speed=0",
               "all_done=0", "all_total=0", ("message=" + ($Message -replace "[\r\n]+", " ")), "pid=$PID")
    $tmp = "$($script:ProgressPath).tmp"
    for ($try = 0; $try -lt 20; $try++) {
        try {
            [IO.File]::WriteAllText($tmp, (($lines -join "`r`n") + "`r`n"), (New-Object System.Text.UTF8Encoding($false)))
            if ([IO.File]::Exists($script:ProgressPath)) { [IO.File]::Replace($tmp, $script:ProgressPath, [NullString]::Value) }
            else { [IO.File]::Move($tmp, $script:ProgressPath) }
            return
        } catch [System.IO.IOException], [System.UnauthorizedAccessException] {
            Start-Sleep -Milliseconds 25
        }
    }
}

function Read-ProgressState() {
    try {
        foreach ($line in [IO.File]::ReadAllLines($script:ProgressPath, [Text.Encoding]::UTF8)) {
            if ($line.StartsWith("state=")) { return $line.Substring(6) }
        }
    } catch { }
    return ""
}

# Top-level folders an installation may create under <Root>.
$script:Before = $null
$Owned = @("CraftBar", "ComfyUI", "PhotoCraft", "models", "downloads", "logs", "photocraft-bridge", "outputs", ".uv")

# Appends to created.txt the folders that exist now but did not when this run started.
function Save-Created() {
    if ($null -eq $script:Before) { return }
    try {
        $list = Join-Path $PSScriptRoot "created.txt"
        $known = @()
        if ([IO.File]::Exists($list)) { $known = @([IO.File]::ReadAllLines($list) | Where-Object { $_ }) }
        $new = @($Owned | Where-Object { ($script:Before -notcontains $_) -and ($known -notcontains $_) -and
                                         [IO.Directory]::Exists((Join-Path $script:RootPath $_)) })
        if ($new.Count) {
            [IO.File]::AppendAllText($list, (($new -join "`r`n") + "`r`n"), (New-Object System.Text.UTF8Encoding($false)))
        }
    } catch {
        Write-Log "could not update created.txt: $($_.Exception.Message)"
    }
}

function Fail([string]$Message) {
    Save-Created
    Write-Log "ERROR: $Message"
    Write-ProgressState "error" $Message
    [Console]::Error.WriteLine($Message)
    exit 1
}

function Get-InnerException($Exception) {
    $ex = $Exception
    while ($ex.InnerException -and -not ($ex -is [System.Net.WebException])) { $ex = $ex.InnerException }
    return $ex
}

# Downloads $Url to $Dest. Returns "" on success, "conn:<message>" when the server cannot be reached,
# "http:<status>" when it answers with an error.
function Get-Download([string]$Url, [string]$Dest) {
    try {
        $request = [System.Net.HttpWebRequest]::Create($Url)
        $request.Timeout = 30000
        $request.ReadWriteTimeout = 30000
        $request.UserAgent = "CraftBar-Setup"
        $response = $request.GetResponse()
        try {
            $in = $response.GetResponseStream()
            $out = [IO.File]::Create($Dest)
            try { $in.CopyTo($out) } finally { $out.Dispose(); $in.Dispose() }
        } finally { $response.Close() }
        return ""
    } catch {
        $ex = Get-InnerException $_.Exception
        if ($ex -is [System.Net.WebException] -and $null -ne $ex.Response) {
            return "http:" + [int]$ex.Response.StatusCode
        }
        return "conn:" + $ex.Message
    }
}

if (-not $Root) { [Console]::Error.WriteLine((Get-Text "no_root")); exit 1 }
$RootPath = [IO.Path]::GetFullPath($Root)
$script:RootPath = $RootPath
# what was already there (an earlier run of this installation has recorded its own folders already)
$script:Before = @($Owned | Where-Object { [IO.Directory]::Exists((Join-Path $RootPath $_)) })
$logs = Join-Path $RootPath "logs"
$downloads = Join-Path $RootPath "downloads"
[void][IO.Directory]::CreateDirectory($logs)
[void][IO.Directory]::CreateDirectory($downloads)
$script:LogFile = Join-Path $logs "install.log"
if ($ProgressFile) { $script:ProgressPath = [IO.Path]::GetFullPath($ProgressFile) }
else { $script:ProgressPath = Join-Path $logs "install-progress.txt" }
[void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($script:ProgressPath))
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

Write-ProgressState "running" (Get-Text "checking")
$base = $env:CRAFTBAR_RELEASE_BASE
if (-not $base) { $base = $DefaultBase }
$base = $base.TrimEnd("/")
Write-Log "installer $INSTALLER_VERSION, release $base"

# The component list (data). The previous run's list is replaced only once a new one has fully arrived.
$manifestPath = Join-Path $downloads "components.json"
$newManifest = "$manifestPath.new"
$failure = Get-Download "$base/components.json" $newManifest
if (-not $failure) {
    if ([IO.File]::Exists($manifestPath)) { [IO.File]::Delete($manifestPath) }
    [IO.File]::Move($newManifest, $manifestPath)
} else {
    if ([IO.File]::Exists($newManifest)) { [IO.File]::Delete($newManifest) }
    $null = $failure -match '^(conn|http):(.*)$'
    $kind, $detail = $Matches[1], $Matches[2]
    Write-Log "download of components.json failed: $kind $detail"
    if ($kind -eq "http") { Fail (Get-Text "http" $detail) }
    if (-not [IO.File]::Exists($manifestPath)) { Fail (Get-Text "no_conn" $detail) }
    Write-Log "offline: using the component list of the previous run ($manifestPath)"
}

try { $data = [IO.File]::ReadAllText($manifestPath, [Text.Encoding]::UTF8) | ConvertFrom-Json }
catch { Fail (Get-Text "bad_man" $_.Exception.Message) }
$minInstaller = 0
if ($data.PSObject.Properties.Name -contains "min_installer") { $minInstaller = [int]$data.min_installer }
if ($minInstaller -gt $INSTALLER_VERSION) { Fail (Get-Text "too_old" ([string]$data.version)) }

# Cancelled while the list was being fetched (the engine would drop a request older than itself).
$cancelFile = "$($script:ProgressPath).cancel"
if ([IO.File]::Exists($cancelFile)) {
    [IO.File]::Delete($cancelFile)
    Write-Log (Get-Text "cancelled")
    Write-ProgressState "cancelled" (Get-Text "cancelled") ([string]$data.version)
    Save-Created
    exit 2
}

# The engine bundled with this installer (it finds 7zr.exe and uv.exe next to itself).
$engine = Join-Path $PSScriptRoot "engine.ps1"
$arguments = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $engine, "-Root", $RootPath,
               "-Manifest", $manifestPath, "-ProgressFile", $script:ProgressPath, "-Lang", $Lang,
               "-OwnerPid", $PID)
if ($Skip) { $arguments += @("-Skip", $Skip) }
if ($NoModels) { $arguments += "-NoModels" }
if ($CodeDir) { $arguments += @("-CodeDir", $CodeDir) }
if ($SevenZip) { $arguments += @("-SevenZip", $SevenZip) }
if ($Uv) { $arguments += @("-Uv", $Uv) }
if ($ComfyMode -eq "desktop") {
    $arguments += @("-ComfyMode", "desktop", "-DesktopId", $DesktopId, "-ModelsTo", $ModelsTo, "-DesktopConfig", $DesktopConfig)
}

Write-Log "running $engine"
$powershell = Join-Path $PSHOME "powershell.exe"
$ErrorActionPreference = "Continue"   # the engine's error output must not stop this script
& $powershell @arguments
$code = $LASTEXITCODE
$ErrorActionPreference = "Stop"
Write-Log "engine exit code $code"
Save-Created

if ($Final -notcontains (Read-ProgressState)) {
    Fail (Get-Text "crashed" $code $script:LogFile)
}
exit $code
