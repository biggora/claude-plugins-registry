"""Session helpers: remember and restore the user's Resolve state, clean up test objects, render and verify.

Use inside an external ResolvePython script (see ext_run.py):

    exec(open(r"<...>\\tools\\resolve_session.py", encoding="utf-8").read())
    snap = snapshot(resolve, project, include_render=False)
    created = set()
    try:
        tl = new_test_timeline(project, unique_name, media, start, end)
        created.add(tl.GetUniqueId())
        ...  # save the ID outside the process before any operation that may time out
    finally:
        result = restore(resolve, project, snap)
        print(result)
        if created and result.get("timeline"):
            print(cleanup_tests(project, created_ids=created))
"""
import json
import os
import subprocess

FFPROBE = r"C:\Portable\ffmpeg\bin\ffprobe.exe"
TEST_PREFIXES = ("CLAUDE_T_",)


def _timelines(project):
    return [project.GetTimelineByIndex(i) for i in range(1, project.GetTimelineCount() + 1)]


def snapshot(resolve, project, *, include_render=True):
    """Capture navigation before any render queries that could switch Resolve to Deliver."""
    tl = project.GetCurrentTimeline()
    snap = {
        "project": project.GetName(),
        "project_id": project.GetUniqueId(),
        "timeline_id": tl.GetUniqueId() if tl else None,
        "timeline_name": tl.GetName() if tl else None,
        "timecode": tl.GetCurrentTimecode() if tl else None,
        "page": resolve.GetCurrentPage(),
    }
    if include_render:
        snap.update(job_ids=[j["JobId"] for j in project.GetRenderJobList()],
                    render_format=project.GetCurrentRenderFormatAndCodec(),
                    render_mode=project.GetCurrentRenderMode())
    return snap


def restore(resolve, project, snap, render_preset=None):
    """Restore navigation and, if supplied, a known previous preset. Never edit the job queue."""
    report = {}
    current = resolve.GetProjectManager().GetCurrentProject()
    project_id = snap.get("project_id")
    if not current or not project_id or current.GetUniqueId() != project_id or project.GetUniqueId() != project_id:
        return {"warning": "Original project is not active or snapshot lacks its ID"}
    tl = project.GetTimelineFromUniqueId(snap["timeline_id"]) if snap["timeline_id"] else None
    if snap["timeline_id"] and not tl:
        return {"warning": "Original timeline is missing"}
    if tl:
        if not project.SetCurrentTimeline(tl):
            return {"warning": "Could not select original timeline"}
        active = project.GetCurrentTimeline()
        if not active or active.GetUniqueId() != snap["timeline_id"]:
            return {"warning": "Timeline selection changed"}
        report["timeline"] = True
    if render_preset:
        report["render_preset"] = bool(project.LoadRenderPreset(render_preset))
    if snap["page"]:
        report["page"] = bool(resolve.OpenPage(snap["page"]))
        try:  # the page switch can finish a moment after the call returns (needs time; external scripts only)
            import time
            for _ in range(6):
                if resolve.GetCurrentPage() == snap["page"]:
                    break
                time.sleep(0.5)
        except ImportError:
            pass
    if tl and snap.get("timecode"):
        if tl.GetCurrentTimecode() != snap["timecode"]:
            tl.SetCurrentTimecode(snap["timecode"])
        report["timecode"] = tl.GetCurrentTimecode() == snap["timecode"]
    report["page_now"] = resolve.GetCurrentPage()
    return report


def cleanup_tests(project, *, created_ids):
    """Delete only the recorded test timelines and report anything still present."""
    ids = set(created_ids)
    if not all(isinstance(uid, str) and uid for uid in ids):
        raise ValueError("Missing test timeline ID")
    cur = project.GetCurrentTimeline()
    current_id = cur.GetUniqueId() if cur else None
    doomed = [t for t in _timelines(project) if current_id and t.GetUniqueId() in ids
              and t.GetUniqueId() != current_id and t.GetName().startswith(TEST_PREFIXES)]
    names = {t.GetUniqueId(): t.GetName() for t in doomed}
    if doomed:
        project.GetMediaPool().DeleteTimelines(doomed)
    remaining = ids.intersection(t.GetUniqueId() for t in _timelines(project))
    return {"deleted": [name for uid, name in names.items() if uid not in remaining],
            "remaining_ids": sorted(remaining), "ok": not remaining}


def new_test_timeline(project, name, media_pool_item, start_frame, end_frame):
    """Create a test timeline from a source range (end frame is exclusive)."""
    if not name.startswith(TEST_PREFIXES):
        raise ValueError("test timelines must start with one of %s" % (TEST_PREFIXES,))
    if any(t.GetName() == name for t in _timelines(project)):
        raise ValueError("timeline already exists: " + name)
    return project.GetMediaPool().CreateTimelineFromClips(
        name, [{"mediaPoolItem": media_pool_item, "startFrame": start_frame, "endFrame": end_frame}])


def ffprobe_summary(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries",
                          "format=duration,size,bit_rate:stream=codec_type,codec_name,profile,width,height,r_frame_rate,pix_fmt",
                          "-of", "json", path], capture_output=True, text=True).stdout
    return json.loads(out)


def render_clip(resolve, project, timeline, mark_in, mark_out, target_dir, custom_name,
                preset="STOCK", timeout=900):
    """Render [mark_in, mark_out] (inclusive, timeline frames) with a saved preset; wait; verify with ffprobe.

    Only the job created here is started and deleted afterwards (other jobs in the queue are never started).
    Needs time.sleep, so call it from an external script.
    """
    import time
    os.makedirs(target_dir, exist_ok=True)
    before = {j["JobId"] for j in project.GetRenderJobList()}
    project.SetCurrentTimeline(timeline)
    if not project.LoadRenderPreset(preset):
        raise RuntimeError("render preset not found: " + preset)
    project.SetRenderSettings({"TargetDir": target_dir, "CustomName": custom_name, "SelectAllFrames": False,
                               "MarkIn": mark_in, "MarkOut": mark_out})
    jid = project.AddRenderJob()
    info = [j for j in project.GetRenderJobList() if j["JobId"] == jid][0]
    # the file name previewed in the job list has a different trailing number than the real file:
    # find the real one in the folder by the fixed prefix of the name template
    prefix = custom_name.split("%")[0]
    existing = set(os.listdir(target_dir))
    result = {"job": jid[:8], "previewed_name": info["OutputFilename"]}
    if not project.StartRendering([jid], False):
        project.DeleteRenderJob(jid)
        raise RuntimeError("StartRendering failed")
    deadline = time.time() + timeout
    status = {}
    while time.time() < deadline:
        status = project.GetRenderJobStatus(jid)
        if status.get("JobStatus") in ("Complete", "Failed", "Cancelled"):
            break
        time.sleep(2)
    result["status"] = status
    if status.get("JobStatus") == "Complete":
        new = [f for f in os.listdir(target_dir) if f not in existing and f.startswith(prefix)]
        if new:
            out_path = os.path.join(target_dir, max(new, key=lambda f: os.path.getmtime(os.path.join(target_dir, f))))
            result["file"] = out_path
            result["ffprobe"] = ffprobe_summary(out_path)
        else:
            result["warning"] = "no new file with prefix %r in %s" % (prefix, target_dir)
    project.DeleteRenderJob(jid)
    assert {j["JobId"] for j in project.GetRenderJobList()} >= before, "a job that was already queued disappeared"
    return result


def export_frames(item, offsets, out_dir, max_dimension=0, prefix="f", roi=None):
    """Export frames (offsets from the item start) as PNG. roi=(x, y, w, h) as fractions of the frame."""
    os.makedirs(out_dir, exist_ok=True)
    paths = {}
    for off in offsets:
        path = os.path.join(out_dir, "%s_%04d.png" % (prefix, off))
        opts = {"outputType": "file", "filePath": path}
        if max_dimension:
            opts["maxDimension"] = max_dimension
        if roi:
            opts.update(roiX=roi[0], roiY=roi[1], roiWidth=roi[2], roiHeight=roi[3])
        res = item.ExportFrame(off, opts)
        paths[off] = path if res.get("success") else None
    return paths
