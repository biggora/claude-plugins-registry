# ext_run: header
"""Resolve side of the stabilize-then-overlay composition (run through tools/ext_run.py --watchdog; resolve/project/json are injected).

    set STAB_JOB=path\\to\\job.json
    python -I tools\\ext_run.py --script library\\fusion\\phone_screen_overlay\\tools\\apply_stab_overlay.py --timeout 400 --watchdog

job.json:
  {"timeline": "SOLAR_FUSION_PHONE_V2",          # created from the clips below; a test timeline must start with CLAUDE_T_
   "source_timeline": "SOLAR_FUSION_PHONE_BATCH", # where the clips (source range) are taken from, never modified
   "overlay_png": "F:/.../charging_0001.png",     # first frame of the PNG sequence
   "tools_dir": ".../tools", "data_dir": ".../resolve-skill/tools",   # folders with stab_overlay.py and resolve_session.py
   "clips": [{"name": "XH2S2996", "prep": ".../XH2S2996_prep.json"}],
   "export": {"offsets": [0, 250, 499], "dir": "F:/.../frames"},       # optional: ExportFrame of these item offsets
   "delete_after": false}                          # true for CLAUDE_T_ test timelines

The plate is corrected by a CornerPositioner on MediaIn (keys from stab_prepare.py), so the stabilization happens BEFORE the overlay;
Resolve's own TimelineItem.Stabilize() acts AFTER Fusion and cannot be used for that. Restores the user's timeline and page.
"""
import os
import sys

JOB = json.load(open(os.environ["STAB_JOB"], encoding="utf-8"))
sys.path.insert(0, JOB["tools_dir"])
sys.path.insert(0, JOB["data_dir"])
import resolve_session as rs  # noqa: E402
import stab_overlay as so  # noqa: E402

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
        text = so.make_comp_text(open(base, encoding="utf-8").read(), prep["overlay"], prep["stab"],
                                 JOB["overlay_png"].replace("/", "\\"), prep["mask"].replace("/", "\\"), frames, prep["zoom"])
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
