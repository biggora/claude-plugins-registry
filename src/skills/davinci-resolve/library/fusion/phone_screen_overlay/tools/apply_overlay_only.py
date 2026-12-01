# ext_run: header
"""Resolve side of the overlay compositions (overlay-only, or stabilized when prep.json says mode=stab) (run through tools/ext_run.py --watchdog; resolve/project/json are injected).

    set STAB_JOB=path\\to\\job.json
    python -I tools\\ext_run.py --script library\\fusion\\phone_screen_overlay\\tools\\apply_overlay_only.py --timeout 400 --watchdog

job.json: same fields as apply_stab_overlay.py (timeline, source_timeline, overlay_png, tools_dir, data_dir, clips[{name, prep}], export,
delete_after) plus optional (job-wide, or per entry of clips) "apply_mode" ("Screen" default | "Normal"), "alpha_gain" (Normal only), "motion_blur" (bool), "shutter" (deg), "charge" ({"percent": 63, "time_minutes": null}: the PNG sequence is then the BASE layer and the percent is live).
prep.json (written by stab_prepare.py --mode overlay-only): frames, mask, overlay (keys of the RAW tracked quad). The plate is not touched.
Never starts Planar Tracker tracking from here: SetInput("TrackToEnd") crashed Resolve. Restores the user's timeline and page.
"""
import os
import sys

JOB = json.load(open(os.environ["STAB_JOB"], encoding="utf-8"))
sys.path.insert(0, JOB["tools_dir"])
sys.path.insert(0, JOB["data_dir"])
import resolve_session as rs  # noqa: E402
import overlay_only as oo  # noqa: E402
import stab_overlay as so  # noqa: E402

CL = {c["name"]: c for c in JOB["clips"]}  # per-clip overrides: apply_mode, alpha_gain, motion_blur, shutter
snap = rs.snapshot(resolve, project)
orig = project.GetCurrentTimeline()
tls = {project.GetTimelineByIndex(i).GetName(): project.GetTimelineByIndex(i) for i in range(1, project.GetTimelineCount() + 1)}
src_tl = tls[JOB["source_timeline"]]
pool = project.GetMediaPool()
TN = JOB["timeline"]
if TN in tls:
    if orig.GetName() == TN:
        project.SetCurrentTimeline(src_tl)
    pool.DeleteTimelines([tls[TN]])
res = {}
try:
    ranges, preps = [], {}
    for c in JOB["clips"]:
        it = next(i for i in src_tl.GetItemListInTrack("video", 1) if i.GetName().startswith(c["name"]))
        prep = json.load(open(c["prep"]))
        preps[c["name"]] = prep
        s0 = it.GetSourceStartFrame()
        ranges.append({"mediaPoolItem": it.GetMediaPoolItem(), "startFrame": s0, "endFrame": s0 + prep["frames"]})
    tl = pool.CreateTimelineFromClips(TN, ranges)
    project.SetCurrentTimeline(tl)
    for it in tl.GetItemListInTrack("video", 1):
        nm = it.GetName()[:8]
        prep = preps[nm]
        frames = prep["frames"]
        it.AddFusionComp()
        names = it.GetFusionCompNameList()
        empty = names[-1]
        base = os.path.join(os.path.dirname(JOB["clips"][0]["prep"]), nm + "_base.comp")
        assert it.ExportFusionComp(base, len(names)), "export base comp " + nm
        kw = dict(apply_mode=CL[nm].get("apply_mode", JOB.get("apply_mode", "Screen")), alpha_gain=CL[nm].get("alpha_gain", JOB.get("alpha_gain")),
                  motion_blur=bool(CL[nm].get("motion_blur", JOB.get("motion_blur"))), shutter=CL[nm].get("shutter", JOB.get("shutter", 35.0)),
                  charge=CL[nm].get("charge", JOB.get("charge")))
        png, mask = JOB["overlay_png"].replace("/", "\\"), prep["mask"].replace("/", "\\")
        base_text = open(base, encoding="utf-8").read()
        if prep.get("mode") == "stab":   # camera shake is a defect of this clip (stab_prepare.py rule): plate corrected first
            text = so.make_comp_text(base_text, prep["overlay"], prep["stab"], png, mask, frames, prep["zoom"], **kw)
        else:
            text = oo.make_comp_text(base_text, prep["overlay"], png, mask, frames, **kw)
        out = os.path.join(os.path.dirname(base), nm + ".comp")
        open(out, "w", encoding="utf-8").write(text)
        ok = bool(it.ImportFusionComp(out))
        it.DeleteFusionCompByName(empty)
        fc = it.GetFusionCompByIndex(1)
        pin = all(fc.FindTool(n).SetInput("GlobalIn", 0) and fc.FindTool(n).SetInput("GlobalOut", frames - 1) for n in ("Loader1", "MaskLd"))
        ld = fc.FindTool("Loader1")
        pin = bool(ld.SetInput("ClipTimeStart", 0) and ld.SetInput("ClipTimeEnd", frames - 1) and pin)
        res[nm] = {"imported": ok, "pinned": pin, "comp": out}
        if JOB.get("export"):
            p = rs.export_frames(it, JOB["export"]["offsets"], JOB["export"]["dir"], max_dimension=1920, prefix=nm)
            res[nm]["exported"] = sum(1 for v in p.values() if v)
finally:
    project.SetCurrentTimeline(orig)
    if JOB.get("delete_after"):
        pool.DeleteTimelines([t for t in (project.GetTimelineByIndex(i) for i in range(1, project.GetTimelineCount() + 1)) if t.GetName() == TN])
    res["restore"] = rs.restore(resolve, project, snap)
print(json.dumps(res))
