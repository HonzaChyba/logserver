#!/usr/bin/env python3
"""
Simple helper to update the .env file with the current Git commit hash.
This can be run as a pre-start script or a git hook.
"""
import subprocess
import os
import re

def get_git_revision_short_hash() -> str:
    try:
        return subprocess.check_output(['git', 'rev-parse', '--short', 'HEAD']).decode('ascii').strip()
    except Exception:
        return "unknown"

def update_env_file(project_root: str):
    env_path = os.path.join(project_root, ".env")
    version = get_git_revision_short_hash()
    
    if not os.path.exists(env_path):
        with open(env_path, "w") as f:
            f.write(f"PROGRAM_VERSION={version}\n")
        print(f"Created .env with PROGRAM_VERSION={version}")
        return

    with open(env_path, "r") as f:
        lines = f.readlines()

    updated = False
    new_lines = []
    for line in lines:
        if line.startswith("PROGRAM_VERSION="):
            new_lines.append(f"PROGRAM_VERSION={version}\n")
            updated = True
        else:
            new_lines.append(line)

    if not updated:
        new_lines.append(f"\n# Auto-updated version\nPROGRAM_VERSION={version}\n")

    with open(env_path, "w") as f:
        f.writelines(new_lines)
    
    print(f"Updated .env: PROGRAM_VERSION={version}")

if __name__ == "__main__":
    # Assume we are in /scripts and project root is one level up
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    update_env_file(root)
