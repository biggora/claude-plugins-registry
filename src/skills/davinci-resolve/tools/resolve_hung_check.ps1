# Is Resolve alive? Prints Responding and, with -Windows, every visible window of the process with its hung flag.
# Uses plain Win32 calls only (no accessibility traffic into the Qt app), so it is safe to run on a busy or hung Resolve.
#   powershell -NoProfile -File resolve_hung_check.ps1 [-Windows]
param([switch]$Windows)
$p = Get-Process Resolve -ErrorAction SilentlyContinue
if (-not $p) { "Resolve is not running"; exit 1 }
$before = $p.CPU; Start-Sleep -Seconds 4; $p.Refresh()
"Responding=$($p.Responding) cpu_delta_4s=$([math]::Round($p.CPU - $before, 2)) threads=$($p.Threads.Count)"
if ($Windows) {
Add-Type @"
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public static class HC {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc p, IntPtr l);
  [DllImport("user32.dll")] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsHungAppWindow(IntPtr h);
  public static List<string> List(uint pid) {
    var rows = new List<string>();
    EnumWindows((h, l) => {
      uint p; GetWindowThreadProcessId(h, out p);
      if (p == pid && IsWindowVisible(h)) {
        var c = new StringBuilder(128); GetClassName(h, c, 128); var t = new StringBuilder(256); GetWindowText(h, t, 256);
        rows.Add(h + " class=" + c + " title='" + t + "' hung=" + IsHungAppWindow(h));
      }
      return true; }, IntPtr.Zero);
    return rows;
  }
}
"@
    [HC]::List([uint32]$p.Id) | ForEach-Object { $_ }
}
