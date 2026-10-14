"""Prevent artifact checksum collection from following symlinks."""

import hashlib

import pytest

from agentguard_mcp.utils import collect_artifact_checksums


def test_checksum_collection_skips_self_referential_manifest(tmp_path):
    (tmp_path / "artifact.txt").write_bytes(b"evidence")
    (tmp_path / "artifact_checksums.json").write_text("{}", encoding="utf-8")
    observed = collect_artifact_checksums(tmp_path)
    assert observed == {"artifact.txt": hashlib.sha256(b"evidence").hexdigest()}


def test_checksum_collection_refuses_symlinked_file(tmp_path):
    external = tmp_path / "external.txt"
    external.write_text("outside", encoding="utf-8")
    root = tmp_path / "artifacts"
    root.mkdir()
    link = root / "linked.txt"
    try:
        link.symlink_to(external)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks unsupported in this test environment: {exc}")
    with pytest.raises(ValueError, match="symlink"):
        collect_artifact_checksums(root)
