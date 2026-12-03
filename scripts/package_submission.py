#!/usr/bin/env python3
"""Create the three e-Campus deliverables after validation and document builds."""

import pathlib
import shutil
import zipfile


ROOT = pathlib.Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
REPORT = ROOT / "report" / "build" / "main.pdf"
SLIDES = ROOT / "presentation" / "build" / "main.pdf"
SOURCE_ZIP = DIST / "Smith_Waterman_Source.zip"

EXCLUDED_PARTS = {".git", "bin", "build", "dist", "__pycache__", "node_modules"}
EXCLUDED_SUFFIXES = {".pyc", ".o"}


def include(path):
    relative = path.relative_to(ROOT)
    if any(part in EXCLUDED_PARTS for part in relative.parts):
        return False
    if path.suffix in EXCLUDED_SUFFIXES:
        return False
    if relative.parts[:2] in {("report", "build"), ("presentation", "build")}:
        return False
    if relative == pathlib.Path("results/raw/quick.csv"):
        return False
    return True


def main():
    for required in (REPORT, SLIDES, ROOT / "results" / "processed" / "summary.csv"):
        if not required.exists():
            raise SystemExit(f"missing required artifact: {required}")

    DIST.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPORT, DIST / "Final_Report.pdf")
    shutil.copy2(SLIDES, DIST / "Presentation.pdf")
    with zipfile.ZipFile(SOURCE_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(ROOT.rglob("*")):
            if path.is_file() and include(path):
                archive.write(path, pathlib.Path("Smith_Waterman_Final_Project") / path.relative_to(ROOT))
    print(f"Created {DIST / 'Final_Report.pdf'}")
    print(f"Created {DIST / 'Presentation.pdf'}")
    print(f"Created {SOURCE_ZIP}")


if __name__ == "__main__":
    main()
