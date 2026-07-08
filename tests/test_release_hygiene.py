from __future__ import annotations

from pathlib import Path

from scripts.create_source_release import build_release_archive, verify_release_archive

ROOT = Path(__file__).resolve().parents[1]


def test_source_release_excludes_generated_content(tmp_path):
    archive = tmp_path / "agentguard-source.zip"
    members = build_release_archive(ROOT, archive)
    verified_members = verify_release_archive(archive)

    assert members == verified_members
    assert any(member.endswith("/pyproject.toml") for member in members)
    assert any(member.endswith("/src/agentguard_mcp/cli.py") for member in members)
    forbidden_fragments = (
        "/.venv/",
        "/artifacts/",
        "/build/",
        "/dist/",
        "/__pycache__/",
        "/.pytest_cache/",
        "/.ruff_cache/",
        "/.coverage",
        "/coverage.xml",
        ".egg-info/",
    )
    assert not any(fragment in member for fragment in forbidden_fragments for member in members)


def test_source_release_refuses_an_output_inside_included_source_tree(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "pyproject.toml").write_text("[build-system]\n", encoding="utf-8")

    import pytest

    with pytest.raises(ValueError, match="excluded build directory"):
        build_release_archive(source, source / "release.zip")


def test_source_release_rejects_nested_repository_root(tmp_path):
    import zipfile

    archive = tmp_path / "nested-root.zip"
    with zipfile.ZipFile(archive, "w") as bundled:
        bundled.writestr("outer/inner/pyproject.toml", "[build-system]\n")
        bundled.writestr("outer/inner/src/example.py", "x = 1\n")

    import pytest

    with pytest.raises(ValueError, match="pyproject.toml directly"):
        verify_release_archive(archive)


def test_source_release_marks_shell_launchers_executable(tmp_path):
    import stat
    import zipfile

    archive = tmp_path / "source.zip"
    build_release_archive(ROOT, archive)
    with zipfile.ZipFile(archive) as bundled:
        for suffix in ("scripts/run_local.sh", "scripts/run_full_validation.sh"):
            member = next(name for name in bundled.namelist() if name.endswith(suffix))
            mode = (bundled.getinfo(member).external_attr >> 16) & 0o777
            assert mode & stat.S_IXUSR
