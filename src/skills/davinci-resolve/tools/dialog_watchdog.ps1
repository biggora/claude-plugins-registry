# Auto-answers known modal dialogs of DaVinci Resolve so that API calls that opened them do not hang.
# Uses Windows UI Automation (Resolve is a Qt app and exposes its dialogs and buttons by name).
#
#   powershell -NoProfile -File dialog_watchdog.ps1 [-RulesFile dialog_rules.json] [-LogFile log.jsonl]
#       [-PollMs 400] [-MaxSeconds 900] [-StopFile stop.flag] [-OpenFilePath C:\path\file.png] [-Once]
#
# -Once      handle the dialogs that are open right now and exit (use it to unblock a hung call)
# -StopFile  the watchdog exits when this file appears
# Unknown dialogs are never touched; they are written to the log with their text (event "unknown").
param(
    [string]$RulesFile = "$PSScriptRoot\dialog_rules.json",
    [string]$LogFile = "",
    [int]$PollMs = 400,
    [int]$MaxSeconds = 900,
    [string]$StopFile = "",
    [string]$OpenFilePath = "",
    [switch]$Once,
    [string]$ProcessName = "Resolve"
)
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class WdNative {
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint dx, uint dy, uint d, UIntPtr e);
  [DllImport("user32.dll")] public static extern IntPtr SendMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
}
"@
$AE = [System.Windows.Automation.AutomationElement]
$TS = [System.Windows.Automation.TreeScope]
$rules = (Get-Content -Raw -Path $RulesFile | ConvertFrom-Json).rules

function Log($obj) {
    $obj | Add-Member -NotePropertyName t -NotePropertyValue (Get-Date).ToString("s") -Force
    $line = $obj | ConvertTo-Json -Compress
    # not Write-Output: the pipeline output of functions is captured by the callers
    if ($LogFile) { Add-Content -Path $LogFile -Value $line } else { [Console]::WriteLine($line) }
}

function Get-DialogText($win) {
    $texts = $win.FindAll($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)))
    ($texts | ForEach-Object { $_.Current.Name }) -join " | "
}

function Find-Button($win, $name) {
    $cond = New-Object System.Windows.Automation.PropertyCondition($AE::NameProperty, $name)
    foreach ($el in $win.FindAll($TS::Descendants, $cond)) {
        $cls = $el.Current.ClassName
        if ($cls -eq "QPushButton" -or $cls -eq "Button" -or $el.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button) { return $el }
    }
    return $null
}

function Click-El($el) {
    try {
        $p = $el.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
        $p.Invoke(); return "invoke"
    } catch {}
    # classic Win32 buttons (the Open File dialog): BM_CLICK straight to the window handle, no focus or mouse needed
    $h = $el.Current.NativeWindowHandle
    if ($h -ne 0) { [WdNative]::SendMessage([IntPtr]$h, 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero) | Out-Null; return "bm_click" }
    $r = $el.Current.BoundingRectangle
    [WdNative]::SetCursorPos([int]($r.X + $r.Width / 2), [int]($r.Y + $r.Height / 2)) | Out-Null
    Start-Sleep -Milliseconds 80
    [WdNative]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero); [WdNative]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
    return "mouse"
}

function Set-FileName($win, $path) {
    # the "File name" box is the Edit inside the ComboBoxEx32 (AutomationId 1148); the address bar is another Edit
    $cond = New-Object System.Windows.Automation.PropertyCondition($AE::AutomationIdProperty, "1148")
    $edit = $null
    foreach ($el in $win.FindAll($TS::Descendants, $cond)) { if ($el.Current.ClassName -eq "Edit") { $edit = $el } }
    if (-not $edit) { return $false }
    try {
        $vp = $edit.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
        $vp.SetValue($path); return $true
    } catch { return $false }
}

function Handle-Window($win, $rules) {
    $c = $win.Current
    $text = Get-DialogText $win
    foreach ($r in $rules) {
        $m = $r.match
        if ($m.class -and $c.ClassName -ne $m.class) { continue }
        if ($m.title_regex -and ($c.Name -notmatch $m.title_regex)) { continue }
        if ($m.text_regex -and ($text -notmatch $m.text_regex)) { continue }
        $act = $r.action
        $result = @{event = "handled"; rule = $r.id; title = $c.Name; text = $text}
        if ($act.set_filename -eq "{OpenFilePath}" -and $OpenFilePath) {
            $result.filename_set = Set-FileName $win $OpenFilePath
            $btn = Find-Button $win "Open"
        } elseif ($act.set_filename -eq "{OpenFilePath}") {
            $btn = Find-Button $win $act.fallback_click
            $result.fallback = $act.fallback_click
        } else {
            $btn = Find-Button $win $act.click
        }
        if ($btn) { $result.how = Click-El $btn } else { $result.how = "button not found" }
        Log $result
        return $true
    }
    Log @{event = "unknown"; class = $c.ClassName; title = $c.Name; text = $text}
    return $false
}

Add-Type @"
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public static class WdWin {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc p, IntPtr l);
  [DllImport("user32.dll")] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  // visible windows of the process that look like dialogs: Qt dialogs (class Qt5152QWindow, not the main window,
  // not popups or tooltips) and classic #32770 dialogs such as Open File
  public static List<long> Dialogs(uint pid) {
    var found = new List<long>();
    EnumWindows((h, l) => {
      uint p; GetWindowThreadProcessId(h, out p);
      if (p != pid || !IsWindowVisible(h)) return true;
      var c = new StringBuilder(128); GetClassName(h, c, 128);
      var t = new StringBuilder(256); GetWindowText(h, t, 256);
      RECT r; GetWindowRect(h, out r);
      int w = r.R - r.L, hh = r.B - r.T;
      string cls = c.ToString(), title = t.ToString();
      if (title.StartsWith("DaVinci Resolve")) return true;
      if (cls == "#32770" || (cls == "Qt5152QWindow" && w > 200 && hh > 100)) found.Add(h.ToInt64());
      return true;
    }, IntPtr.Zero);
    return found;
  }
}
"@
function Get-DialogHandles($procId) {
    $script:currentHandles = @{}
    foreach ($h in [WdWin]::Dialogs([uint32]$procId)) { $script:currentHandles[[string]$h] = $true; [IntPtr]$h }
}

$deadline = (Get-Date).AddSeconds($MaxSeconds)
$firstSeen = @{}
$lastSeen = @{}
do {
    $procs = Get-Process -Name $ProcessName -ErrorAction SilentlyContinue
    if ($procs) {
        $cond = New-Object System.Windows.Automation.PropertyCondition($AE::ProcessIdProperty, $procs[0].Id)
        # Find dialogs with plain Win32 calls (no accessibility traffic into the Qt app); touch UI Automation
        # only for a dialog window that has been visible for a moment, never for the main window's tree.
        foreach ($hwnd in (Get-DialogHandles $procs[0].Id)) {
            $key = [string]$hwnd
            if ($lastSeen.ContainsKey($key) -and ((Get-Date) - $lastSeen[$key]).TotalSeconds -lt 2) { continue }
            if (-not $firstSeen.ContainsKey($key)) { $firstSeen[$key] = Get-Date; if (-not $Once) { continue } }   # settle one poll
            $lastSeen[$key] = Get-Date
            try { $w = $AE::FromHandle($hwnd) } catch { continue }
            [void](Handle-Window $w $rules)
        }
        # forget windows that are gone
        foreach ($k in @($firstSeen.Keys)) { if (-not $script:currentHandles.ContainsKey($k)) { $firstSeen.Remove($k); $lastSeen.Remove($k) } }
    }
    if ($Once) { break }
    if ($StopFile -and (Test-Path $StopFile)) { Log @{event = "stop file"}; break }
    Start-Sleep -Milliseconds $PollMs
} while ((Get-Date) -lt $deadline)
Log @{event = "exit"}
