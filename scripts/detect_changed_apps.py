#!/usr/bin/env python3

import subprocess
import sys

APPS = ["fleet_core", "trip_core", "pay_core"]


def detect_changed_apps(before, after):
    paths = subprocess.check_output([
        "git", "diff", "--no-renames",
        "--name-only", "-z",
        before, after, "--"
    ]).split(b"\0")

    return [
        app for app in APPS
        if any(
            path.startswith(f"apps/{app}/".encode())
            for path in paths
        )
    ]


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(
            "Usage: detect_changed_apps.py BEFORE AFTER",
            file=sys.stderr
        )
        sys.exit(1)

    apps = detect_changed_apps(sys.argv[1], sys.argv[2])

    for app in apps:
        print(app)
