# Starts QFS with an empty configuration folder and waits until the setup wizard's page has
# loaded. Fails if it does not, or if WebView2 keeps its data in the folder of stock OrcaSlicer:
# the two programs then block each other's pages when their languages differ.
param(
    [Parameter(Mandatory)] [string] $Exe,
    [int] $TimeoutSeconds = 90
)
$ErrorActionPreference = 'Stop'
$expected = Join-Path $env:LOCALAPPDATA 'QualityFirstSlicer'
$dataDir = Join-Path ([IO.Path]::GetTempPath()) "qfs-start-check-$PID"
New-Item -ItemType Directory $dataDir | Out-Null
$Exe = (Resolve-Path -LiteralPath $Exe).Path

$qfs = Start-Process -FilePath $Exe -ArgumentList '--datadir', "`"$dataDir`"" -PassThru
try {
    $browser = $null
    $loaded = $false
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while (-not ($browser -and $loaded) -and (Get-Date) -lt $deadline) {
        Start-Sleep 2
        if ($qfs.HasExited) { throw "QFS ended by itself, exit code $($qfs.ExitCode)." }
        $browser = Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe' AND ParentProcessId=$($qfs.Id)" | Select-Object -First 1
        # The wizard logs this once its first page has loaded.
        $loaded = [bool](Get-ChildItem (Join-Path $dataDir 'log') -Filter '*.log*' -ErrorAction SilentlyContinue |
            Select-String -SimpleMatch 'GuideFrame::on_profile_loaded, finished' -List)
    }
    if (-not $browser) { throw "QFS started no WebView2 process within $TimeoutSeconds s." }
    $folder = [regex]::Match($browser.CommandLine, '--user-data-dir="?([^"]+?)"?(\s--|$)').Groups[1].Value
    "WebView2 data folder: $folder"
    if (-not $folder.StartsWith("$expected\", [StringComparison]::OrdinalIgnoreCase)) { throw "WebView2 must keep its data under $expected." }
    if (-not $loaded) { throw "The setup wizard's page did not load within $TimeoutSeconds s." }
    'WINDOWS-START-COMPLETE'
} finally {
    if (-not $qfs.HasExited) { Stop-Process -Id $qfs.Id -Force }
}
