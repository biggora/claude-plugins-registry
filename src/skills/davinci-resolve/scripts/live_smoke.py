"""Live test on an isolated Media Pool bin/timeline; never edits existing clips.

Requires a disposable, silent 25 fps video of at least 12 seconds and a selected
timeline. Run with ResolvePython. Outputs DRT/PNG and a JSON verification report.
"""

import argparse
import json
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from resolve_helpers import (backup_timeline, current_timeline, duplicate_timeline,
                             frame_rate, inventory, item_state, layout, trim_item)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    require(args.media.is_file(), "Fixture media does not exist")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    import DaVinciResolveScript
    resolve = DaVinciResolveScript.scriptapp("Resolve")
    require(resolve is not None, "Resolve is unreachable")
    project = resolve.GetProjectManager().GetCurrentProject()
    original = current_timeline(project)
    original_layout = layout(original)
    pool = project.GetMediaPool()
    folder, page = pool.GetCurrentFolder(), resolve.GetCurrentPage()
    token = "resolve_skill_test_" + uuid4().hex[:12]
    report = {"version": resolve.GetVersionString(), "checks": []}
    created, bin_ = [], None
    try:
        bin_ = pool.AddSubFolder(pool.GetRootFolder(), token)
        require(bin_ is not None and pool.SetCurrentFolder(bin_), "Test bin creation failed")
        media = pool.ImportMedia([str(args.media.resolve())])
        require(len(media) == 1 and frame_rate(media[0].GetClipProperty("FPS")) == 25,
                "Use a 25 fps test video")
        timeline = pool.CreateEmptyTimeline(token)
        require(timeline is not None, "Test timeline creation failed")
        created.append(timeline)
        require(project.SetCurrentTimeline(timeline), "Could not select test timeline")
        require(frame_rate(timeline.GetSettings()["timelineFrameRate"]) == 25,
                "Live trim smoke requires a 25 fps timeline; no project settings changed")
        items = pool.AppendToTimeline([{"mediaPoolItem": media[0], "mediaType": 1,
                                        "startFrame": 0, "endFrame": 250}])
        require(len(items) == 1, "Fixture append failed")
        require(items[0].GetDuration() == 250, "Append range contract differs: inspect this version")
        report["append_end_frame"] = "exclusive for this 25 fps test"
        report["checks"].append("append_range_250_frames")
        require(items[0].SetCDL({"NodeIndex": 1, "Slope": "0.98 1 1.02",
                                 "Offset": "0 0 0", "Power": "1 1 1", "Saturation": 1.0}),
                "Could not prepare a fixture grade")
        source_cdl = items[0].GetCDL(1)
        source_state = item_state(items[0])
        report["audit_items"] = len(inventory(resolve, project)["items"])
        copied = duplicate_timeline(project, timeline.GetUniqueId(), token + "_copy")
        clone = next(project.GetTimelineByIndex(i)
                     for i in range(1, project.GetTimelineCount() + 1)
                     if project.GetTimelineByIndex(i).GetUniqueId() == copied["timeline_id"])
        created.append(clone)
        require(project.GetCurrentTimeline().GetUniqueId() == timeline.GetUniqueId(),
                "Duplicate did not restore selection")
        report["checks"].append("duplicate_layout_and_selection")
        require(project.SetCurrentTimeline(clone), "Could not select working duplicate")
        item = clone.GetItemListInTrack("video", 1)[0]
        require(item.GetCDL(1) == source_cdl, "Duplicate did not preserve fixture grade")
        before = item_state(item)
        report["trim"] = trim_item(project, clone.GetUniqueId(), before,
                                   before["left"] + 25, before["right"] + 50)
        require(item.GetDuration() == 175, "Trim should leave seven seconds")
        require(item_state(items[0]) == source_state, "Source timeline changed")
        report["checks"].append("trim_offsets_and_source_preservation")
        cdl = {"NodeIndex": 1, "Slope": "1.01 1 0.99", "Offset": "0 0 0",
               "Power": "1 1 1", "Saturation": 1.0}
        require(item.SetCDL(cdl), "SetCDL failed on fixture")
        observed = item.GetCDL(1)
        require(all(abs(a - b) < 1e-5 for a, b in zip(
            map(float, observed["Slope"].split()), (1.01, 1, 0.99))), "CDL readback differs")
        report["checks"].append("cdl_write_readback")
        require(items[0].GetCDL(1) == source_cdl, "Editing duplicate changed source grade")
        report["checks"].append("local_grade_preservation_and_independence")
        image_path = args.output_dir.resolve() / (token + ".png")
        exported = item.ExportFrame(25, {"outputType": "file", "filePath": str(image_path),
                                         "maxDimension": 640})
        require(exported.get("success") and image_path.is_file()
                and image_path.stat().st_size > 0, "ExportFrame failed")
        report["checks"].append("indexed_frame_export")
        drt = args.output_dir.resolve() / (token + ".drt")
        backup_timeline(resolve, project, clone.GetUniqueId(), drt)
        require(drt.is_file() and drt.stat().st_size > 0, "DRT backup missing")
        report["checks"].append("drt_backup")
    finally:
        cleanup = {"timeline_restored": bool(project.SetCurrentTimeline(original)),
                   "folder_restored": bool(pool.SetCurrentFolder(folder))}
        if created:
            cleanup["test_timelines_deleted"] = bool(pool.DeleteTimelines(created))
        if bin_:
            cleanup["test_bin_deleted"] = bool(pool.DeleteFolders([bin_]))
        cleanup["page_restored"] = bool(resolve.OpenPage(page))
        cleanup["original_layout_unchanged"] = layout(original) == original_layout
        report["cleanup"] = cleanup
        report_path = args.output_dir / (token + ".json")
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps({"report": str(report_path.resolve()), **report}))
        require(all(cleanup.values()), "Cleanup incomplete; inspect report before any retry")


if __name__ == "__main__":
    main()
