#!/usr/bin/env python3
"""Fail closed when a wheel smoke command imports AgentGuard from the source checkout."""

from __future__ import annotations

import argparse
from pathlib import Path

import agentguard_mcp


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", required=True)
    args = parser.parse_args()

    source_root = Path(args.source_root).resolve()
    source_package = source_root / "src" / "agentguard_mcp"
    module_path = Path(agentguard_mcp.__file__).resolve()
    if module_path.is_relative_to(source_package):
        raise SystemExit(f"installed-wheel validation imported from source checkout: {module_path}")
    if not any(part in {"site-packages", "dist-packages"} for part in module_path.parts):
        raise SystemExit(f"installed-wheel validation imported from unexpected path: {module_path}")
    print(f"INSTALLED_PACKAGE_IMPORT_OK={module_path}")


if __name__ == "__main__":
    main()
