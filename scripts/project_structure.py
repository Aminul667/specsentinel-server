"""Regenerate project-structure.ini: `uv run poe structure`.

Run it after adding, moving or removing files or folders.
"""

from datetime import date
from pathlib import Path

ROOT = Path.cwd()
OUTPUT = ROOT / "project-structure.ini"
EXCLUDED = {
    ".git",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".pyright",
    "htmlcov",
    "build",
    "dist",
    "openapi.json",
}

HEADER = f"""; ============================================================
; SpecSentinel — server project structure
; REST API for authoring NONMEM dataset specifications
; Generated: {date.today().isoformat()} (regenerate with `uv run poe structure`)
; Excluded: {", ".join(sorted(EXCLUDED))}
; ============================================================

[project]
name = specsentinel-server
role = Backend API (api.specsentinel.com/v1); used by specsentinel-client (specsentinel.com)
stack = Python 3.13 + FastAPI + Pydantic v2 + SQLAlchemy 2.0 (async) + Alembic + PostgreSQL + Redis
package_manager = uv (tasks: poethepoet)

[tree]
; specsentinel-server/"""


def _sort_key(path: Path) -> str:
    return path.name.lower()


def walk(directory: Path, prefix: str) -> list[str]:
    entries = [entry for entry in directory.iterdir() if entry.name not in EXCLUDED]
    dirs = sorted((e for e in entries if e.is_dir()), key=_sort_key)
    files = sorted((e for e in entries if not e.is_dir()), key=_sort_key)
    ordered = [*dirs, *files]
    lines: list[str] = []
    for index, entry in enumerate(ordered):
        last = index == len(ordered) - 1
        name = f"{entry.name}/" if entry.is_dir() else entry.name
        lines.append(f"; {prefix}{'└── ' if last else '├── '}{name}")
        if entry.is_dir():
            lines.extend(walk(entry, prefix + ("    " if last else "│   ")))
    return lines


def main() -> None:
    OUTPUT.write_text(HEADER + "\n" + "\n".join(walk(ROOT, "")) + "\n", encoding="utf-8")
    print(f"Wrote {OUTPUT.name}")


if __name__ == "__main__":
    main()
