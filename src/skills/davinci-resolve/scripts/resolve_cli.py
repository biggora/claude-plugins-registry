"""Local fallback using the official DaVinciResolveScript module, not UI automation."""

import argparse
import json
import sys
from pathlib import Path

# ResolvePython uses an isolated search path, excluding the script's directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from resolve_helpers import backup_timeline, duplicate_timeline, inventory, project_inventory
from fusion_audit import audit_fusion
from dependency_audit import DependencyAudit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    audit = sub.add_parser("audit")
    audit.add_argument("--project", action="store_true", help="Check all timelines, bins, Fusion media, effects, fonts and LUTs")
    audit.add_argument("--lut-dir", type=Path, action="append", default=[],
                       help="Additional Resolve LUT root for --project (repeatable)")
    audit.add_argument("--minimum", type=float)
    audit.add_argument("--maximum", type=float)
    audit.add_argument("--preset", type=Path, help="Explicit optional JSON duration preset")
    audit.add_argument("--include-paths", action="store_true")
    audit.add_argument("--output", type=Path)
    duplicate = sub.add_parser("duplicate")
    duplicate.add_argument("--timeline-id", required=True)
    duplicate.add_argument("--name", required=True)
    backup = sub.add_parser("backup")
    backup.add_argument("--timeline-id", required=True)
    backup.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "audit" and args.lut_dir and not args.project:
        parser.error("--lut-dir requires --project")
    if args.command == "audit" and args.output and args.output.exists():
        parser.error("Choose a new audit output path")
    if args.command == "backup" and (args.output.exists() or args.output.suffix.lower() != ".drt"):
        parser.error("Choose a new .drt output path")
    import DaVinciResolveScript
    resolve = DaVinciResolveScript.scriptapp("Resolve")
    if resolve is None:
        raise RuntimeError("Resolve is unreachable; check application and scripting settings")
    project = resolve.GetProjectManager().GetCurrentProject()
    if args.command == "audit":
        minimum, maximum = args.minimum, args.maximum
        if args.preset:
            preset = json.loads(args.preset.read_text(encoding="utf-8"))
            minimum = preset["minimum_seconds"] if minimum is None else minimum
            maximum = preset["maximum_seconds"] if maximum is None else maximum
        inspect = project_inventory if args.project else inventory
        result = inspect(resolve, project, minimum, maximum, args.include_paths)
        if args.project:
            checks = DependencyAudit(resolve, args.lut_dir, args.include_paths)
            result["fusion"] = audit_fusion(project, result, args.include_paths, checks.composition)
            checks.project(project, result)
            result["resources"] = checks.result()
        if args.output:
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, ensure_ascii=False, indent=2)
            summary = {"output": str(args.output.resolve())}
            if args.project:
                summary.update(fusion=result["fusion"]["summary"],
                               resources=result["resources"]["summary"],
                               timelines=len(result["timelines"]), pool=len(result["pool"]),
                               items=sum(len(t["items"]) for t in result["timelines"]))
            else:
                summary["items"] = len(result["items"])
            print(json.dumps(summary))
            return
    elif args.command == "duplicate":
        result = duplicate_timeline(project, args.timeline_id, args.name)
    else:
        result = backup_timeline(resolve, project, args.timeline_id, args.output.resolve())
        if not args.output.is_file() or args.output.stat().st_size == 0:
            raise RuntimeError("Export returned success but no nonempty backup was found")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
