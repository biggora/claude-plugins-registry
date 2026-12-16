"""Read Fusion MediaIn/Loader references and check local files outside the MCP sandbox."""
import re
import zlib
from collections import Counter
from pathlib import Path


def _files(path, length):
    """Expand Resolve ranges and numbered Loader sequences, retaining zero padding."""
    match = re.search(r"\[(\d+)-(\d+)\](?=\.[^.]+$)", path.name)
    if match:
        first, last = map(int, match.groups())
        if last < first or (length and last - first + 1 != length):
            raise ValueError("range_mismatch")
    elif path.suffix.lower() in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".dpx", ".tga", ".bmp"} and length > 1:
        match = re.search(r"(\d+)(?=\.[^.]+$)", path.name)
        if not match:
            raise ValueError("unresolved_sequence")
        first = int(match[1])
        last = first + length - 1
    else:
        yield None, path
        return
    for n in range(first, last + 1):
        name = path.name[:match.start()] + str(n).zfill(len(match[1])) + path.name[match.end():]
        yield n, path.with_name(name)


def _valid_png(stream):
    """Check chunk boundaries and CRCs without decoding pixel data."""
    seen = set()
    while True:
        header = stream.read(8)
        if len(header) != 8:
            return False
        size, tag = int.from_bytes(header[:4], "big"), header[4:]
        if not seen and (tag != b"IHDR" or size != 13):
            return False
        crc = zlib.crc32(tag)
        while size:
            block = stream.read(min(size, 1024 * 1024))
            if not block:
                return False
            crc = zlib.crc32(block, crc)
            size -= len(block)
        if stream.read(4) != crc.to_bytes(4, "big"):
            return False
        if tag == b"IEND":
            return b"IDAT" in seen and header[:4] == bytes(4)
        seen.add(tag)


def _problem(path):
    try:
        with path.open("rb") as stream:
            head = stream.read(8)
            if not head:
                return "empty"
            if path.suffix.lower() == ".png":
                if head != b"\x89PNG\r\n\x1a\n" or not _valid_png(stream):
                    return "invalid_png"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable"


def _sources(comp):
    for kind in ("MediaIn", "Loader"):
        tools = comp.GetToolList(False, kind)
        if tools is None:
            raise RuntimeError(f"Cannot enumerate {kind} nodes")
        for tool in tools.values():
            attrs = tool.GetAttrs()
            if kind == "MediaIn":
                yield kind, tool.Name, 1, attrs.get("TOOLS_Clip_Path"), attrs.get("TOOLI_Clip_Length")
            else:
                clips = attrs.get("TOOLST_Clip_Name") or {1: tool.GetInput("Clip")}
                lengths = attrs.get("TOOLIT_Clip_Length") or {}
                for slot, path in clips.items():
                    yield kind, tool.Name, slot, path, lengths.get(slot)
                for slot, path in (attrs.get("TOOLST_AltClip_Name") or {}).items():
                    if path:
                        length = (attrs.get("TOOLIT_AltClip_Length") or {}).get(slot)
                        yield kind, tool.Name, f"alt:{slot}", path, length


def audit_fusion(project, report, include_paths=False, inspect_comp=None):
    """Check all versions and disabled video items. Never change selection or load a comp into the UI."""
    if project.GetUniqueId() != report["project_id"]:
        raise RuntimeError("Project changed during audit")
    checked = {}
    refs = []
    compositions = 0
    for tl in report["timelines"]:
        timeline = project.GetTimelineFromUniqueId(tl["timeline_id"])
        rows = [i for i in tl["items"] if i["track_type"] == "video" and i["type"] != "transition"]
        if not rows:
            continue
        items = timeline.GetItemsByUniqueIds([i["id"] for i in rows])
        for row, item in zip(rows, items, strict=True):
            if item is None or item.GetUniqueId() != row["id"]:
                raise RuntimeError(f"Cannot verify item {row['id']}")
            for idx in range(1, item.GetFusionCompCount() + 1):
                comp = item.GetFusionCompByIndex(idx)
                if comp is None:
                    raise RuntimeError(f"Cannot inspect {row['id']} composition {idx}")
                compositions += 1
                if inspect_comp:
                    inspect_comp(comp, f"{tl['timeline']} / {row['name']} / {row['id']} / comp {idx}")
                for kind, node, slot, raw, length in _sources(comp):
                    issues = {}
                    ref = dict(timeline_id=tl["timeline_id"], item_id=row["id"], comp=idx,
                               kind=kind, node=node, slot=slot, files=0, issues=issues)
                    refs.append(ref)
                    path = raw
                    if raw and not Path(raw).is_absolute():
                        path = comp.MapPath(raw)
                    if include_paths:
                        ref["path"] = path
                    if not path or not Path(path).is_absolute():
                        issues["unresolved"] = []
                        continue
                    ref["name"] = Path(path).name
                    try:
                        for frame, file in _files(Path(path), int(length or 0)):
                            if file not in checked:
                                checked[file] = _problem(file)
                            ref["files"] += 1
                            if checked[file]:
                                issues.setdefault(checked[file], []).append(frame)
                    except ValueError as exc:
                        reason = str(exc)
                        issues[reason if reason in ("range_mismatch", "unresolved_sequence") else "unresolved"] = []
    summary = dict(compositions=compositions, references=len(refs), files=len(checked),
                   affected_references=sum(bool(r["issues"]) for r in refs),
                   file_problems=dict(Counter(v for v in checked.values() if v)))
    return {"summary": summary, "references": refs}
