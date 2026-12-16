"""Read-only checks against the running Resolve and Fusion registries."""
import os
from collections import Counter
from pathlib import Path


def _file_status(path):
    if not path or not Path(path).is_absolute():
        return "unresolved"
    try:
        with Path(path).open("rb") as stream:
            return "ok" if stream.read(1) else "empty"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable"


class DependencyAudit:
    def __init__(self, resolve, lut_dirs, include_paths):
        self.fu = resolve.Fusion()
        self.fonts = self.fu.FontManager.GetFontList()
        self.effects = resolve.GetEffectsList("video") + resolve.GetEffectsList("audio")
        self.roots = [Path(path).resolve() for path in lut_dirs]
        if os.getenv("PROGRAMDATA"):
            self.roots.append(Path(os.environ["PROGRAMDATA"]) / "Blackmagic Design/DaVinci Resolve/Support/LUT")
        self.include_paths = include_paths
        self.entries = {}
        self.registry = {}
        self.counts = Counter(color_nodes=0, graphs=0, compositions=0, pool_items=0)

    def record(self, kind, name, status, where, path=None):
        key = (kind, name, status, path)
        if key not in self.entries:
            row = dict(kind=kind, name=name, status=status, uses=0, locations=[])
            if self.include_paths and path:
                row["path"] = str(path)
            self.entries[key] = row
        row = self.entries[key]
        row["uses"] += 1
        if status != "ok" or kind not in ("fusion", "font") or not row["locations"]:
            row["locations"].append(where)

    def font(self, family, style, where):
        file = self.fonts.get(family, {}).get(style)
        status = _file_status(file) if file else "not_listed"
        self.record("font", f"{family} / {style}", status, where, file)

    def effect(self, kind, name, where, effect_id=None):
        matches = [e for e in self.effects if e["category"] == kind and
                   (e["id"] == effect_id if effect_id else e["name"] == name)]
        status = "ok" if len(matches) == 1 else "ambiguous" if matches else "not_listed"
        key = "fusion_effect" if kind == "fusion" else kind
        self.record(key, matches[0]["id"] if status == "ok" else effect_id or name, status, where)

    def lut(self, value, where):
        if not value:
            self.record("lut", "(unknown)", "unresolved", where)
            return
        path = Path(value)
        if not path.is_absolute():
            matches = {(root / path).resolve() for root in self.roots if (root / path).is_file()}
            if len(matches) != 1:
                self.record("lut", path.name, "ambiguous" if matches else "unresolved", where, path)
                return
            path = matches.pop()
        self.record("lut", path.name, _file_status(path), where, path)

    def graph(self, graph, where):
        if graph is None:
            self.record("graph", "(unknown)", "unresolved", where)
            return
        self.counts["graphs"] += 1
        for index in range(1, graph.GetNumNodes() + 1):
            self.counts["color_nodes"] += 1
            loc = f"{where} / node {index}"
            lut = graph.GetLUT(index)
            if lut:
                self.lut(lut, loc)
            for label in graph.GetToolsInNode(index):
                tag, sep, name = label.partition(":")
                if sep and tag == "OFX":
                    self.effect("ofx", name.strip(), loc)
                elif sep and tag == "LUT" and not lut:
                    self.lut(name.strip(), loc)

    def composition(self, comp, where):
        self.counts["compositions"] += 1
        for tool in comp.GetToolList(False).values():
            kind = tool.ID
            if kind not in self.registry:
                attrs = self.fu.GetRegAttrs(kind) or {}
                file = attrs.get("REGS_FileName")
                status = "ok" if attrs.get("REGS_ID") == kind else "not_listed"
                if status == "ok" and file:
                    status = _file_status(file)
                self.registry[kind] = status, file
            status, file = self.registry[kind]
            self.record("fusion", kind, status, where if status == "ok" else f"{where} / {tool.Name}", file)
            if kind in ("TextPlus", "Text3D"):
                self.font(tool.GetInput("Font"), tool.GetInput("Style"), f"{where} / {tool.Name}")
            if kind in ("FileLUT", "OCIOFileTransform"):
                value = (tool.GetInput("LUTFile") or tool.GetInput("Filename")
                         or tool.GetInput("File") or tool.GetInput("Source"))
                self.lut(comp.MapPath(value) if value else None, f"{where} / {tool.Name}")

    def project(self, project, report):
        folders = [project.GetMediaPool().GetRootFolder()]
        while folders:
            folder = folders.pop()
            folders.extend(folder.GetSubFolderList())
            for media in folder.GetClipList():
                self.counts["pool_items"] += 1
                lut = media.GetClipProperty("Input LUT")
                if lut:
                    self.lut(lut, f"Media Pool / {media.GetUniqueId()}")
        for group in project.GetColorGroupsList():
            self.graph(group.GetPreClipNodeGraph(), f"{group.GetName()} / pre")
            self.graph(group.GetPostClipNodeGraph(), f"{group.GetName()} / post")
        layers = int(project.GetSettings()["nodeStackLayers"])
        for tl in report["timelines"]:
            timeline = project.GetTimelineFromUniqueId(tl["timeline_id"])
            self.graph(timeline.GetNodeGraph(), tl["timeline"])
            rows = [i for i in tl["items"] if i["track_type"] in ("video", "audio")
                    and i["type"] != "transition"]
            if not rows:
                continue
            items = timeline.GetItemsByUniqueIds([i["id"] for i in rows])
            for row, item in zip(rows, items, strict=True):
                if not item or item.GetUniqueId() != row["id"]:
                    raise RuntimeError(f"Cannot verify item {row['id']}")
                where = f"{tl['timeline']} / {row['name']} / {row['id']}"
                video = row["track_type"] == "video"
                for kind in (("ofx", "fusion") if video else ("audio",)):
                    for effect in item.GetEffects(kind):
                        info = effect.GetInfo() or {}
                        self.effect(kind, info.get("name", "(unknown)"), where, info.get("id"))
                if video:
                    for layer in range(1, layers + 1):
                        self.graph(item.GetNodeGraph(layer), f"{where} / layer {layer}")
        if project.GetUniqueId() != report["project_id"] or self.counts["pool_items"] != len(report["pool"]):
            raise RuntimeError("Project changed during dependency audit")

    def result(self):
        rows = list(self.entries.values())
        uses = Counter(lut=0, font=0, ofx=0, audio=0, fusion=0, fusion_effect=0)
        for row in rows:
            uses[row["kind"]] += row["uses"]
        summary = dict(self.counts, issues=sum(x["status"] != "ok" for x in rows), uses=dict(uses))
        return {"summary": summary, "dependencies": rows}
