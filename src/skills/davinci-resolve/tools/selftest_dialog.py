# ext_run: header
"""Self-test of the dialog watchdog. Run in the CLAUDE_SANDBOX project, current timeline SB_TIMELINE, which has a
Loader1 created with AddTool (a Loader imported from .comp text does not open the dialog):

    ResolvePython.exe tools/ext_run.py --script tools/selftest_dialog.py --timeout 40 --watchdog

Expected: ok true, watchdog_events with one 'loader_reset_trimming' entry (verified 2026-11-30 with the Win32 watchdog).
Without --watchdog the run times out. Before running: save the user's project, bring Resolve to the front and look at the screen.
"""
import os
library = os.environ["DAVINCI_FUSION_LIBRARY"]
assert project.GetName() == "CLAUDE_SANDBOX", "run the self-test in the sandbox project only"
tl = next(project.GetTimelineByIndex(i) for i in range(1, project.GetTimelineCount() + 1) if project.GetTimelineByIndex(i).GetName() == "SB_TIMELINE")
project.SetCurrentTimeline(tl)
ld = tl.GetItemListInTrack("video", 1)[0].GetFusionCompByIndex(1).FindTool("Loader1")
a = ld.SetInput("Clip", os.path.join(library, "single.png"))
b = ld.SetInput("Clip", os.path.join(library, "charging_seq", "charging_0001.png"))
print("set clip results:", a, b)
