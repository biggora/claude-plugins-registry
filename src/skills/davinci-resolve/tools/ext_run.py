"""Run a Resolve script as a separate, killable process, optionally with the dialog watchdog.

Why: an MCP call that opens a modal Resolve dialog blocks until the dialog is answered (the call itself
cannot be cancelled). An external process (official scripting API through ResolvePython) can be killed
on a timeout, and the watchdog answers known dialogs in the meantime. External scripts also may use
time.sleep(), so they can wait for renders.

    "C:\\Program Files\\Blackmagic Design\\DaVinci Resolve\\ResolvePython\\ResolvePython.exe" ext_run.py \
        --script my_script.py [--timeout 60] [--watchdog] [--open-file-path F:\\x.png] [-- script args]

Prints one JSON object: ok, exit_code, timed_out, stdout, stderr, watchdog_events.
The script runs with `resolve` and `project` available if it uses the helper header (see HEADER below):
write your own script as normal ResolvePython code, or put `# ext_run: header` on its first line to get it.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

RESOLVE_PYTHON = r"C:\Program Files\Blackmagic Design\DaVinci Resolve\ResolvePython\ResolvePython.exe"
HERE = os.path.dirname(os.path.abspath(__file__))
WATCHDOG = os.path.join(HERE, "dialog_watchdog.ps1")

HEADER = """import json, sys, time
import DaVinciResolveScript as dvr
resolve = dvr.scriptapp("Resolve")
if resolve is None:
    print(json.dumps({"error": "Resolve is not reachable"})); sys.exit(2)
project = resolve.GetProjectManager().GetCurrentProject()
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", required=True)
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument("--watchdog", action="store_true")
    ap.add_argument("--open-file-path", default="")
    ap.add_argument("script_args", nargs="*")
    a = ap.parse_args()

    script = a.script
    tmp = None
    first = open(script, encoding="utf-8").readline()
    if first.strip() == "# ext_run: header":
        tmp = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
        tmp.write(HEADER + open(script, encoding="utf-8").read())
        tmp.close()
        script = tmp.name

    wd_proc, wd_log = None, None
    if a.watchdog:
        wd_log = tempfile.NamedTemporaryFile(suffix=".jsonl", delete=False).name
        cmd = ["powershell", "-NoProfile", "-File", WATCHDOG, "-MaxSeconds", str(a.timeout + 10),
               "-LogFile", wd_log, "-PollMs", "300"]
        if a.open_file_path:
            cmd += ["-OpenFilePath", a.open_file_path]
        wd_proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.5)  # let the watchdog start polling

    result = {"ok": False, "timed_out": False, "exit_code": None, "stdout": "", "stderr": ""}
    try:
        proc = subprocess.run([RESOLVE_PYTHON, script] + a.script_args, capture_output=True, text=True,
                              timeout=a.timeout)
        result.update(ok=proc.returncode == 0, exit_code=proc.returncode, stdout=proc.stdout[-6000:],
                      stderr=proc.stderr[-3000:])
    except subprocess.TimeoutExpired as e:
        result.update(timed_out=True, stdout=(e.stdout or b"").decode("utf-8", "replace")[-3000:] if isinstance(e.stdout, bytes) else (e.stdout or "")[-3000:])
    finally:
        if wd_proc:
            time.sleep(0.5)
            wd_proc.terminate()
        if tmp:
            os.unlink(tmp.name)
    if wd_log and os.path.exists(wd_log):
        events = []
        for line in open(wd_log, encoding="utf-8-sig", errors="replace"):
            line = line.strip()
            if line:
                try:
                    ev = json.loads(line)
                    events.append({k: ev.get(k) for k in ("event", "rule", "how", "t") if ev.get(k)})
                except ValueError:
                    pass
        result["watchdog_events"] = events
        os.unlink(wd_log)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
