"""Build the Agensi skill zip.

Usage:
  python build_zip.py [output.zip] [--layout root|folder]

Default layout "root" puts SKILL.md at the zip root, as described in the Agensi
listing email. "folder" wraps the files in a streaming-chat-backend/ folder, the
layout described in the Agensi creator checklist. build_zip.py itself is not
included in the zip.
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
SKILL_NAME = "streaming-chat-backend"
EXCLUDED = {"build_zip.py"}


def main() -> int:
    args = sys.argv[1:]
    layout = "root"
    if "--layout" in args:
        i = args.index("--layout")
        layout = args[i + 1]
        del args[i : i + 2]
    if layout not in {"root", "folder"}:
        print("--layout must be root or folder", file=sys.stderr)
        return 2
    output = Path(args[0]) if args else SKILL_DIR.parent / "ai-chat-service-skill.zip"

    files = sorted(
        p for p in SKILL_DIR.rglob("*")
        if p.is_file()
        and p.name not in EXCLUDED
        and "__pycache__" not in p.parts
        and p.name not in {".DS_Store", "Thumbs.db"}
    )
    prefix = "" if layout == "root" else SKILL_NAME + "/"
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            arcname = prefix + path.relative_to(SKILL_DIR).as_posix()
            info = zipfile.ZipInfo.from_file(path, arcname)
            if path.suffix == ".sh":
                info.external_attr = 0o755 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())
    print(f"Wrote {output} ({len(files)} files, layout={layout})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
