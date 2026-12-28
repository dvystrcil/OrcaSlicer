# QFS must leave the file types and the orcaslicer:// links of stock OrcaSlicer alone (dvystrcil/OrcaSlicer#39).
# Starts QFS with the registry in different states, and compares what is there before and after.
#
# It changes HKCU\Software\Classes of the user who runs it, so it runs only on a CI runner.
param(
    [Parameter(Mandatory)] [string] $Exe
)
$ErrorActionPreference = 'Stop'
if (-not $env:GITHUB_ACTIONS) { throw 'This check changes file associations. Run it only on a CI runner.' }

$classes = 'HKCU:\Software\Classes'
$types = '.3mf', '.stl', '.step', '.stp'
$stockId = ' Orca.Slicer.1'   # with the space, as stock OrcaSlicer writes it
$Exe = (Resolve-Path -LiteralPath $Exe).Path
$work = Join-Path ([IO.Path]::GetTempPath()) "qfs-associations-$PID"
$stockExe = Join-Path $work 'stock\orca-slicer.exe'
New-Item -ItemType Directory (Split-Path $stockExe) | Out-Null
Set-Content $stockExe 'stands for stock OrcaSlicer'

function Set-Default([string] $Key, [string] $Value) {
    New-Item -Path "$classes\$Key" -Force | Out-Null
    Set-Item -LiteralPath "$classes\$Key" -Value $Value
}
function Get-Default([string] $Key) {
    if (Test-Path -LiteralPath "$classes\$Key") { [string](Get-Item -LiteralPath "$classes\$Key").GetValue('') } else { '(none)' }
}
function Clear-All {
    foreach ($key in $types + $stockId, 'QualityFirstSlicer.1', 'orcaslicer') {
        if (Test-Path -LiteralPath "$classes\$key") { Remove-Item -LiteralPath "$classes\$key" -Recurse -Force }
    }
}
function Set-Link([string] $Command) {
    Set-Default 'orcaslicer\shell\open\command' $Command
    New-ItemProperty -LiteralPath "$classes\orcaslicer" -Name 'URL Protocol' -Value '' -Force | Out-Null
}
function Set-Stock {
    foreach ($type in $types) { Set-Default $type $stockId }
    Set-Default "$stockId\Shell\Open\Command" "`"$stockExe`" `"%1`""
    Set-Link "`"$stockExe`" `"%1`""
}
function Get-State {
    foreach ($key in $types + "$stockId\Shell\Open\Command", 'orcaslicer\shell\open\command') { "$key = $(Get-Default $key)" }
}

$script:failed = 0
function Test-Start([string] $Name, [scriptblock] $Before, [string] $Config, [scriptblock] $Expected) {
    Clear-All
    & $Before
    $want = @(& $Expected)
    $dataDir = Join-Path $work ($Name -replace '\W', '-')
    New-Item -ItemType Directory $dataDir | Out-Null
    if ($Config) { Set-Content (Join-Path $dataDir 'OrcaSlicer.conf') $Config }
    & (Join-Path $PSScriptRoot 'check_windows_start.ps1') -Exe $Exe -DataDir $dataDir | Out-Null
    $diff = Compare-Object $want @(Get-State)
    if ($diff) {
        $script:failed++
        "FAIL $Name"
        $diff | ForEach-Object { "  $(if ($_.SideIndicator -eq '<=') { 'expected' } else { 'found   ' }) $($_.InputObject)" }
    } else { "PASS $Name" }
}

$ours = "`"$Exe`" `"%1`""
$linkIsOurs = { Get-State | ForEach-Object { if ($_ -like 'orcaslicer\*') { "orcaslicer\shell\open\command = $ours" } else { $_ } } }

try {
    Test-Start 'stock has the files and links, first start of QFS' { Set-Stock } '' { Get-State }
    Test-Start 'stock has the files and links, QFS had them before' { Set-Stock } `
        '{"app":{"associate_3mf":"true","associate_stl":"true","associate_step":"true"}}' { Get-State }
    Test-Start 'nobody has the links' { } '' $linkIsOurs
    Test-Start 'the program that had the links is gone' { Set-Link "`"$work\gone.exe`" `"%1`"" } '' $linkIsOurs
    Test-Start 'the user turned the links off' { Set-Link '' } '' { Get-State }
} finally { Clear-All }
if ($script:failed) { throw "$($script:failed) of 5 association checks failed." }
'WINDOWS-ASSOCIATIONS-COMPLETE 5 checks'
