# Downloads the two programs bundled in CraftBar-Setup.exe into installer\bin (git-ignored):
#   uv.exe   from a pinned uv release (zip checked against its SHA-256)
#   7zr.exe  from a pinned 7-Zip release on GitHub (the standalone extractor, checked against its SHA-256)
# Used before building the installer, on the dev machine and in CI (Windows PowerShell 5.1).
param(
    [string]$Bin = (Join-Path $PSScriptRoot "bin"),
    [switch]$Force   # download again even if the files are there
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$UvVersion = "0.11.21"
$UvUrl = "https://github.com/astral-sh/uv/releases/download/$UvVersion/uv-x86_64-pc-windows-msvc.zip"
$UvSha256 = "ace861f360c6de2babedc1607d0f454b6b09a820dbc8182dc15af927e4df9589"
$SevenZipVersion = "26.04"
$SevenZipUrl = "https://github.com/ip7z/7zip/releases/download/$SevenZipVersion/7zr.exe"
$SevenZipSha256 = "256feca8e274e5da655e2a284fabafd9f554365eb164862089dacd4e8276d282"

function Get-Sha256([string]$Path) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($Path)
    try { return (($sha.ComputeHash($stream) | ForEach-Object { $_.ToString("x2") }) -join "") }
    finally { $stream.Dispose(); $sha.Dispose() }
}

function Save-Url([string]$Url, [string]$Dest) {
    Write-Host "downloading $Url"
    $client = New-Object System.Net.WebClient
    try { $client.DownloadFile($Url, $Dest) } finally { $client.Dispose() }
}

[void][IO.Directory]::CreateDirectory($Bin)

$uvExe = Join-Path $Bin "uv.exe"
if ($Force -or -not (Test-Path $uvExe)) {
    $zip = Join-Path $Bin "uv.zip"
    $tmp = Join-Path $Bin "uv-extract"
    Save-Url $UvUrl $zip
    $actual = Get-Sha256 $zip
    if ($actual -ne $UvSha256) {
        Remove-Item $zip -Force
        throw "uv $UvVersion : wrong SHA-256 ($actual instead of $UvSha256)"
    }
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($zip, $tmp)
    $found = Get-ChildItem $tmp -Recurse -Filter "uv.exe" | Select-Object -First 1
    if (-not $found) { throw "uv.exe not found in $UvUrl" }
    Copy-Item $found.FullName $uvExe -Force
    Remove-Item $tmp -Recurse -Force
    Remove-Item $zip -Force
}

$sevenZip = Join-Path $Bin "7zr.exe"
if ($Force -or -not (Test-Path $sevenZip)) {
    Save-Url $SevenZipUrl "$sevenZip.tmp"
    $actual = Get-Sha256 "$sevenZip.tmp"
    if ($actual -ne $SevenZipSha256) {
        Remove-Item "$sevenZip.tmp" -Force
        throw "7zr.exe $SevenZipVersion : wrong SHA-256 ($actual instead of $SevenZipSha256)"
    }
    Move-Item "$sevenZip.tmp" $sevenZip -Force
}

foreach ($exe in @($uvExe, $sevenZip)) {
    Write-Host ("{0}  {1} bytes  sha256 {2}" -f $exe, (Get-Item $exe).Length, (Get-Sha256 $exe))
}
