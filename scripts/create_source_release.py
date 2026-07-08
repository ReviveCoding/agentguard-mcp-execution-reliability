#!/usr/bin/env python3
"""Create and verify a source-only AgentGuard release archive.

The runnable release must never contain virtual environments, generated artifacts, caches,
coverage data, package metadata directories, or its own output archive.  This script uses only
the standard library so it can run before project dependencies are installed.
"""

from __future__ import annotations

import argparse
import stat
import zipfile
from pathlib import Path, PurePosixPath

EXCLUDED_DIRECTORY_NAMES = {
    ".git",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "artifacts",
    "build",
    "dist",
    "htmlcov",
    "__pycache__",
}
EXCLUDED_FILE_NAMES = {".coverage", "coverage.xml"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo"}
ARCHIVE_TIMESTAMP = (2020, 1, 1, 0, 0, 0)


def is_release_path(path: Path, root: Path) -> bool:
    """Return whether a regular file belongs in a source-only release archive."""

    relative = path.relative_to(root)
    if not path.is_file() or path.is_symlink():
        return False
    if any(
        part in EXCLUDED_DIRECTORY_NAMES or part.endswith(".egg-info") for part in relative.parts
    ):
        return False
    if path.name in EXCLUDED_FILE_NAMES or path.name.startswith(".coverage."):
        return False
    return path.suffix not in EXCLUDED_SUFFIXES


def iter_release_files(root: Path) -> list[Path]:
    """List source files in deterministic archive order."""

    return sorted(
        (path for path in root.rglob("*") if is_release_path(path, root)),
        key=lambda path: path.relative_to(root).as_posix(),
    )


def build_release_archive(root: Path, output: Path) -> list[str]:
    """Write a deterministic source-only ZIP and return its member names."""

    root = root.resolve()
    output = output.resolve()
    if output.is_relative_to(root):
        relative_output = output.relative_to(root)
        output_is_excluded = (
            any(
                part in EXCLUDED_DIRECTORY_NAMES or part.endswith(".egg-info")
                for part in relative_output.parts
            )
            or output.name in EXCLUDED_FILE_NAMES
            or output.name.startswith(".coverage.")
        )
        if not output_is_excluded:
            raise ValueError(
                "release output must live under an excluded build directory or outside source root"
            )
    output.parent.mkdir(parents=True, exist_ok=True)
    prefix = root.name
    members: list[str] = []
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for source in iter_release_files(root):
            member = f"{prefix}/{source.relative_to(root).as_posix()}"
            info = zipfile.ZipInfo(member, date_time=ARCHIVE_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            mode = stat.S_IMODE(source.stat().st_mode)
            if source.suffix == ".sh":
                mode |= 0o111
            info.external_attr = (mode | stat.S_IFREG) << 16
            archive.writestr(info, source.read_bytes())
            members.append(member)
    return members


def verify_release_archive(archive_path: Path) -> list[str]:
    """Fail closed if a release ZIP is corrupt or contains generated content."""

    with zipfile.ZipFile(archive_path) as archive:
        corrupt_member = archive.testzip()
        if corrupt_member is not None:
            raise ValueError(f"release archive has corrupt member: {corrupt_member}")
        members = archive.namelist()
    if not members:
        raise ValueError("release archive is empty")
    roots = {PurePosixPath(member).parts[0] for member in members if PurePosixPath(member).parts}
    if len(roots) != 1:
        raise ValueError("release archive must contain exactly one top-level directory")
    root_name = next(iter(roots))
    if f"{root_name}/pyproject.toml" not in members:
        raise ValueError(
            "release archive must place pyproject.toml directly under its top-level directory"
        )
    forbidden = [
        member
        for member in members
        if any(
            part in EXCLUDED_DIRECTORY_NAMES or part.endswith(".egg-info")
            for part in Path(member).parts
        )
        or Path(member).name in EXCLUDED_FILE_NAMES
        or Path(member).name.startswith(".coverage.")
        or Path(member).suffix in EXCLUDED_SUFFIXES
    ]
    if forbidden:
        raise ValueError(f"release archive contains generated files: {forbidden}")
    return members


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()

    members = build_release_archive(args.root, args.output)
    if args.verify:
        members = verify_release_archive(args.output)
    print(f"SOURCE_RELEASE_OK={args.output.resolve()}")
    print(f"SOURCE_RELEASE_MEMBER_COUNT={len(members)}")


if __name__ == "__main__":
    main()
