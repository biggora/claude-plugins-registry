# Dump top-level windows of Resolve and their UI Automation children (names, types, classes).
# Usage: powershell -NoProfile -File uia_dump.ps1 [-Depth 3] [-ProcessName Resolve]
param([int]$Depth = 3, [string]$ProcessName = "Resolve")
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$procs = Get-Process -Name $ProcessName -ErrorAction SilentlyContinue
if (-not $procs) { Write-Output "process not found: $ProcessName"; exit 1 }
$ids = @($procs | ForEach-Object { $_.Id })
$root = [System.Windows.Automation.AutomationElement]::RootElement
$cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ProcessIdProperty, $ids[0])
$wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $cond)
function Dump($el, $level, $max) {
    if ($level -gt $max) { return }
    $c = $el.Current
    $pad = ("  " * $level)
    "{0}[{1}] name='{2}' class='{3}' auto='{4}' rect={5}" -f $pad, $c.ControlType.ProgrammaticName.Replace("ControlType.", ""), $c.Name, $c.ClassName, $c.AutomationId, $c.BoundingRectangle
    $kids = $el.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($k in $kids) { Dump $k ($level + 1) $max }
}
foreach ($w in $wins) { Dump $w 0 $Depth }
