"""Compile Qt Designer .ui files into Python modules using pyside6-uic."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
UI_DIR = ROOT_DIR / "ui"
COMPILED_DIR = ROOT_DIR / "app" / "ui" / "compiled"


def find_uic_executable() -> str:
    """Locate pyside6-uic in the active Python environment or PATH."""
    python_dir = Path(sys.executable).resolve().parent
    for candidate_name in ("pyside6-uic.exe", "pyside6-uic"):
        candidate = python_dir / candidate_name
        if candidate.exists():
            return str(candidate)

    which_uic = shutil.which("pyside6-uic")
    if which_uic:
        return which_uic

    raise FileNotFoundError(
        "pyside6-uic not found. Ensure PySide6 is installed in the active environment."
    )


def compile_all() -> list[Path]:
    """Compile every .ui file in ui/ to app/ui/compiled/ui_<stem>.py."""
    uic_bin = find_uic_executable()
    COMPILED_DIR.mkdir(parents=True, exist_ok=True)

    init_file = COMPILED_DIR / "__init__.py"
    if not init_file.exists():
        init_file.write_text('"""Auto-generated Qt Designer UI modules."""\n', encoding="utf-8")

    generated: list[Path] = []
    for ui_file in sorted(UI_DIR.glob("*.ui")):
        out_file = COMPILED_DIR / f"ui_{ui_file.stem}.py"
        subprocess.run([uic_bin, str(ui_file), "-o", str(out_file)], check=True)
        generated.append(out_file)
        print(f"Compiled {ui_file.name} -> {out_file.relative_to(ROOT_DIR)}")

    return generated


if __name__ == "__main__":
    compile_all()
