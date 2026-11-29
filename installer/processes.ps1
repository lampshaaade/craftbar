# Process helper of the CraftBar uninstaller (Windows PowerShell 5.1), installed in <Root>\setup.
#   -Action photocraft : exit 1 if the PhotoCraft of this installation runs, else 0 (never closes it).
#   -Action stop       : stops the bar and ComfyUI of this installation (and their child processes).
# Only processes of <Root> are concerned, as in engine.ps1's Stop-AppProcesses.
param(
    [Parameter(Mandatory = $true)][string]$Root,
    [ValidateSet("photocraft", "stop")][string]$Action = "stop"
)

$ErrorActionPreference = "Stop"
$env:PSModulePath = "$PSHOME\Modules;" + $env:PSModulePath
$root = [IO.Path]::GetFullPath($Root).TrimEnd('\')

function Test-Under([string]$Path, [string]$Dir) {
    return $Path -and $Path.StartsWith($Dir.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)
}

function Test-MentionsPath([string]$Text, [string]$Path) {
    if (-not $Text) { return $false }
    return $Text -match ('(?i)' + [regex]::Escape($Path.TrimEnd('\')) + '(?=$|[\\/"\s])')
}

$all = @(Get-CimInstance Win32_Process)

if ($Action -eq "photocraft") {
    foreach ($p in $all) {
        if ([string]$p.Name -eq "photocraft.exe" -and (Test-Under ([string]$p.ExecutablePath) (Join-Path $root "PhotoCraft"))) { exit 1 }
    }
    exit 0
}

$comfy = Join-Path $root "ComfyUI"
$comfyMain = Join-Path $comfy "ComfyUI\main.py"
$targets = @{}
foreach ($p in $all) {
    if ($p.ProcessId -eq $PID) { continue }
    $cmd = [string]$p.CommandLine
    $exe = [string]$p.ExecutablePath
    $bar = (Test-Under $exe (Join-Path $root "CraftBar")) -or (Test-Under $exe (Join-Path $root ".uv")) -or
           (($cmd -match '(?i)craftbar\.(app|launch)\b') -and ((Test-MentionsPath $cmd $root) -or (Test-MentionsPath $exe $root)))
    $isComfy = (Test-Under $exe $comfy) -or (([string]$p.Name -like "python*.exe") -and (Test-MentionsPath $cmd $comfyMain))
    if ($bar -or $isComfy) { $targets[[int]$p.ProcessId] = $p }
}
# children of those (the venv's pythonw.exe is a launcher that starts the real interpreter)
do {
    $added = $false
    foreach ($p in $all) {
        if ($targets.ContainsKey([int]$p.ProcessId) -or -not $targets.ContainsKey([int]$p.ParentProcessId) -or $p.ProcessId -eq $PID) { continue }
        # a reused parent id is not a parent: the child must be younger
        if ($p.CreationDate -ge $targets[[int]$p.ParentProcessId].CreationDate) {
            $targets[[int]$p.ProcessId] = $p
            $added = $true
        }
    }
} while ($added)

foreach ($id in $targets.Keys) {
    try {
        $proc = [Diagnostics.Process]::GetProcessById($id)
        $proc.Kill()
        [void]$proc.WaitForExit(10000)
    } catch { }
}
exit 0
