"""Small Resolve API helpers; no connection, filesystem access, or writes on import."""

from fractions import Fraction
import math


def frame_rate(value):
    """Interpret Resolve's rounded NTSC display rates as their rational rates."""
    rate = Fraction(str(value).strip())
    aliases = {Fraction("23.976"): Fraction(24000, 1001),
               Fraction("29.97"): Fraction(30000, 1001),
               Fraction("59.94"): Fraction(60000, 1001),
               Fraction("119.88"): Fraction(120000, 1001)}
    rate = aliases.get(rate, rate)
    if rate <= 0:
        raise ValueError("Frame rate must be positive")
    return rate


def duration_status(frames, fps, minimum=None, maximum=None):
    seconds = Fraction(str(frames)) / frame_rate(fps)
    low = None if minimum is None else Fraction(str(minimum))
    high = None if maximum is None else Fraction(str(maximum))
    if (low is not None and low < 0) or (high is not None and high <= 0):
        raise ValueError("Invalid duration limits")
    if low is not None and high is not None and low > high:
        raise ValueError("Minimum exceeds maximum")
    if seconds < 0:
        raise ValueError("Negative duration")
    return {"seconds": float(seconds), "status": (
        "short" if low is not None and seconds < low else
        "long" if high is not None and seconds > high else
        "within_limits" if low is not None or high is not None else "unrestricted")}


def current_timeline(project, expected_id=None):
    if project is None:
        raise RuntimeError("No project is open")
    timeline = project.GetCurrentTimeline()
    if timeline is None:
        raise RuntimeError("No timeline is selected")
    if expected_id is not None and timeline.GetUniqueId() != expected_id:
        raise RuntimeError("Timeline changed; inspect again before writing")
    return timeline


def item_state(item):
    media = item.GetMediaPoolItem()
    return {"id": item.GetUniqueId(), "name": item.GetName(),
            "type": item.GetType(), "media_id": media.GetUniqueId() if media else None,
            "start": item.GetStart(), "end": item.GetEnd(),
            "duration": item.GetDuration(), "left": item.GetLeftOffset(),
            "right": item.GetRightOffset()}


def inventory(resolve, project, minimum=None, maximum=None, include_paths=False):
    """Read all tracks of the current timeline only."""
    return _timeline_inventory(resolve, project, current_timeline(project),
                               minimum, maximum, include_paths, include_enabled=False)


def project_inventory(resolve, project, minimum=None, maximum=None, include_paths=False):
    """List timeline usages and Media Pool entries without switching timelines."""
    if project is None:
        raise RuntimeError("No project is open")
    timelines = []
    for index in range(1, project.GetTimelineCount() + 1):
        timeline = project.GetTimelineByIndex(index)
        if timeline is None:
            raise RuntimeError(f"Cannot read timeline {index}")
        timelines.append(_timeline_inventory(resolve, project, timeline,
                                             minimum, maximum, include_paths, include_enabled=True))
    pool = []
    folders = [project.GetMediaPool().GetRootFolder()]
    while folders:
        folder = folders.pop()
        folders.extend(folder.GetSubFolderList())
        for media in folder.GetClipList():
            entry = {"media_id": media.GetUniqueId(), "name": media.GetName()}
            if include_paths:
                entry["path"] = media.GetClipProperty("File Path")
            pool.append(entry)
    return {"schema": 1, "project": project.GetName(), "project_id": project.GetUniqueId(),
            "timelines": timelines, "pool": pool}


def _timeline_inventory(resolve, project, timeline, minimum, maximum, include_paths, include_enabled):
    fps = frame_rate(timeline.GetSettings()["timelineFrameRate"])
    # Validate limits even when the timeline is empty.
    duration_status(0, fps, minimum, maximum)
    rows = []
    for kind in ("video", "audio", "subtitle"):
        for track in range(1, timeline.GetTrackCount(kind) + 1):
            items = timeline.GetItemListInTrack(kind, track)
            if include_enabled and items is None:
                raise RuntimeError(f"Cannot read {timeline.GetName()} {kind} track {track}")
            if include_enabled and kind == "video":
                enabled = timeline.GetIsTrackEnabled(kind, track)
            for item in items or []:
                row = item_state(item)
                row.update(track_type=kind, track=track)
                if kind == "video" and row["type"] == "video":
                    if include_enabled:
                        row.update(track_enabled=enabled, clip_enabled=item.GetClipEnabled())
                    row.update(duration_status(row["duration"], fps, minimum, maximum))
                    row.update(source_start_frame=item.GetSourceStartFrame(),
                               source_end_frame=item.GetSourceEndFrame(),
                               source_start_time=item.GetSourceStartTime(),
                               source_end_time=item.GetSourceEndTime())
                media = item.GetMediaPoolItem()
                if media:
                    row["source_fps"] = media.GetClipProperty("FPS")
                    if include_paths:
                        row["path"] = media.GetClipProperty("File Path")
                rows.append(row)
    return {"schema": 1, "version": resolve.GetVersionString(),
            "project": project.GetName(), "project_id": project.GetUniqueId(),
            "timeline": timeline.GetName(), "timeline_id": timeline.GetUniqueId(),
            "fps": str(fps), "limits": {"minimum": minimum, "maximum": maximum},
            "items": rows}


def layout(timeline):
    """Structural comparison only; this is not a full grade/effect checksum."""
    rows = []
    for kind in ("video", "audio", "subtitle"):
        for track in range(1, timeline.GetTrackCount(kind) + 1):
            for item in timeline.GetItemListInTrack(kind, track) or []:
                state = item_state(item)
                rows.append((kind, track, *(state[key] for key in (
                    "type", "media_id", "start", "end", "duration", "left", "right"))))
    return rows


def duplicate_timeline(project, expected_id, name):
    """Duplicate the selected timeline without rebuilding clips; restore selection."""
    if not expected_id:
        raise ValueError("Expected timeline ID is required")
    source = current_timeline(project, expected_id)
    if not name or not name.strip():
        raise ValueError("Provide a new timeline name")
    names = [project.GetTimelineByIndex(i).GetName()
             for i in range(1, project.GetTimelineCount() + 1)]
    if name in names:
        raise ValueError("Timeline name already exists")
    before = layout(source)
    clone = None
    try:
        clone = source.DuplicateTimeline(name)
        if clone is None:
            raise RuntimeError("DuplicateTimeline failed; inspect timeline list before retrying")
        if clone.GetUniqueId() == source.GetUniqueId() or layout(clone) != before:
            raise RuntimeError("Duplicate layout differs; inspect the named duplicate before editing")
        return {"timeline": clone.GetName(), "timeline_id": clone.GetUniqueId(),
                "source_id": expected_id, "layout_verified": True}
    finally:
        if not project.SetCurrentTimeline(source):
            raise RuntimeError("Could not restore source timeline selection")


def backup_timeline(resolve, project, expected_id, path):
    """Export DRT. Caller must choose a new path and verify the output file."""
    if not expected_id:
        raise ValueError("Expected timeline ID is required")
    timeline = current_timeline(project, expected_id)
    if not timeline.Export(str(path), resolve.EXPORT_DRT, resolve.EXPORT_NONE):
        raise RuntimeError("DRT export failed")
    return {"timeline_id": expected_id, "path": str(path), "exported": True}


def trim_item(project, expected_timeline_id, expected_item, left, right):
    """Trim inward using absolute handle offsets; preserve gaps and clip attributes.

    Use on a working duplicate, after inspecting retimes/animation/transitions.
    One clip per call provides a readback checkpoint. Never retries a failed write.
    """
    if not expected_timeline_id:
        raise ValueError("Expected timeline ID is required")
    timeline = current_timeline(project, expected_timeline_id)
    matches = []
    for track in range(1, timeline.GetTrackCount("video") + 1):
        items = timeline.GetItemListInTrack("video", track) or []
        if any(item.GetType() == "transition" for item in items):
            raise ValueError("Transitions require a task-specific trim plan")
        matches.extend(item for item in items if item.GetUniqueId() == expected_item["id"])
    if len(matches) != 1:
        raise ValueError("Expected exactly one matching video item")
    item = matches[0]
    before = item_state(item)
    if before != expected_item:
        raise RuntimeError("Clip changed; refresh the edit plan")
    if (before["type"] != "video" or before["media_id"] is None
            or item.GetLinkedItems() or item.GetFusionCompCount()
            or float(item.GetSpeed().get("Percentage", 0)) != 100):
        raise ValueError("Only unlinked, straight 100% video without Fusion is supported")
    if any(isinstance(v, bool) or not isinstance(v, (int, float))
           or not math.isfinite(v) or v != int(v) for v in (left, right)):
        raise ValueError("Use finite whole-frame offsets")
    delta_left, delta_right = left - before["left"], right - before["right"]
    if delta_left < 0 or delta_right < 0 or delta_left + delta_right >= before["duration"]:
        raise ValueError("Only inward trims leaving at least one frame are supported")
    if delta_right and not item.SetRightOffset(right, False, False):
        raise RuntimeError("Right edit failed; read current state before continuing")
    if delta_left and not item.SetLeftOffset(left, False, False):
        raise RuntimeError("Left edit failed; right edit may already have completed")
    after = item_state(item)
    expected = dict(before, left=left, right=right,
                    start=before["start"] + delta_left,
                    end=before["end"] - delta_right,
                    duration=before["duration"] - delta_left - delta_right)
    if after != expected:
        raise RuntimeError("Trim readback differs; stop and inspect the working duplicate")
    return {"before": before, "after": after, "verified": True}
