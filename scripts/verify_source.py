#!/usr/bin/env python3

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT.parent / "frappe-bench"

APPS = ["fleet_core", "trip_core", "pay_core"]

EXCLUDED = {
    ".git",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}


def excluded(path):
    return any(
        part in EXCLUDED
        or part.endswith((".pyc", ".egg-info"))
        or part.startswith(".env")
        for part in path.parts
    )


def verify_app(app, commit):
    source = BENCH / "apps" / app

    if not source.is_dir():
        raise RuntimeError(f"Missing Bench application: {app}")

    output = subprocess.check_output([
        "git", "ls-tree", "-r", "-z",
        commit, "--", f"apps/{app}/"
    ], cwd=ROOT)

    tracked = set()
    valid = True

    for entry in output.split(b"\0"):
        if not entry:
            continue

        metadata, filename = entry.split(b"\t", 1)
        mode, kind, blob = metadata.split()

        relative = Path(os.fsdecode(filename)).relative_to(Path("apps") / app)

        tracked.add(relative)
        file = source / relative

        if kind != b"blob" or mode == b"120000":
            print(f"Unsupported file: {app}/{relative}")
            valid = False
            continue

        if not file.is_file() or file.is_symlink():
            print(f"Missing file: {app}/{relative}")
            valid = False
            continue

        committed = subprocess.check_output([
            "git", "cat-file", "blob", blob.decode()
        ], cwd=ROOT)

        if file.read_bytes() != committed:
            print(f"Content mismatch: {app}/{relative}")
            valid = False

    if not tracked:
        print(f"No committed files found for {app}")
        return False

    for directory, folders, files in os.walk(source):
        folders[:] = [
            folder for folder in folders
            if not excluded(Path(folder))
        ]

        for filename in files:
            relative = (
                Path(directory) / filename
            ).relative_to(source)

            if excluded(relative):
                continue

            if relative not in tracked:
                print(f"Extra Bench file: {app}/{relative}")
                valid = False

    if valid:
        print(f"Source verified: {app}")

    return valid


if __name__ == "__main__":
    commit = sys.argv[1]

    results = [
        verify_app(app, commit)
        for app in APPS
    ]

    sys.exit(0 if all(results) else 1)
