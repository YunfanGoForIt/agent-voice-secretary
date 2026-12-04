#!/usr/bin/env python3

import argparse
import json
import os
import select
import signal
import subprocess
import sys
from pathlib import Path


def run_jxa(script: Path, action: str, identifiers: list) -> dict:
    result = subprocess.run(
        ["/usr/bin/osascript", "-l", "JavaScript", str(script), action, *identifiers],
        capture_output=True,
        text=True,
        timeout=6,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("media_control_failed")
    return json.loads(result.stdout)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apps", default="")
    parser.add_argument("--max-hold", type=int, default=900)
    args = parser.parse_args()
    identifiers = [value.strip() for value in args.apps.split(",") if value.strip()]
    script = Path(__file__).resolve().with_name("media-control.jxa")
    paused = []
    try:
        result = run_jxa(script, "pause", identifiers)
        paused = result.get("paused") or []
        print(json.dumps({"status": "ready", "paused": len(paused), "sources": paused}), flush=True)
        if paused:
            ready, _, _ = select.select([sys.stdin], [], [], max(10, args.max_hold))
            if ready:
                line = sys.stdin.readline()
                if line and "release" not in line:
                    sys.stdin.read()
    except Exception as error:
        print(json.dumps({"status": "error", "reason": type(error).__name__}), flush=True)
        return 1
    finally:
        if paused:
            try:
                run_jxa(script, "resume", paused)
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
