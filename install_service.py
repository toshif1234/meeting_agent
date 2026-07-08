"""
Install Service
================
Creates / removes a Windows Task Scheduler task so the Meeting Agent
runs automatically at user logon — silently in the background.

Usage:
    python install_service.py --install      Create the scheduled task
    python install_service.py --uninstall    Remove the scheduled task
    python install_service.py --status       Check task status
"""

import argparse
import os
import subprocess
import sys

TASK_NAME = "MeetingAgentService"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MONITOR_SCRIPT = os.path.join(BASE_DIR, "monitor.py")


def _find_pythonw() -> str:
    """Locate pythonw.exe next to the current Python interpreter."""
    python_dir = os.path.dirname(sys.executable)
    pythonw = os.path.join(python_dir, "pythonw.exe")
    if os.path.exists(pythonw):
        return pythonw
    # Fallback — maybe it's on PATH
    return "pythonw.exe"


def install():
    """Create a Windows Task Scheduler task that runs at logon."""
    pythonw = _find_pythonw()

    print(f"Task name      : {TASK_NAME}")
    print(f"Python          : {pythonw}")
    print(f"Script          : {MONITOR_SCRIPT}")
    print(f"Working dir     : {BASE_DIR}")
    print()

    # Build the schtasks command
    # /SC ONLOGON  — trigger: when the user logs on
    # /RL HIGHEST  — run with highest privileges (helps with UI Automation)
    # /F           — force overwrite if task exists
    cmd = [
        "schtasks", "/Create",
        "/TN", TASK_NAME,
        "/TR", f'"{pythonw}" "{MONITOR_SCRIPT}"',
        "/SC", "ONLOGON",
        "/RL", "HIGHEST",
        "/F",
    ]

    print("Running:", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode == 0:
        print()
        print("[OK] Task created successfully!")
        print(f"    The Meeting Agent will start automatically at next logon.")
        print()
        print("    To start it NOW without rebooting, run:")
        print(f'    schtasks /Run /TN "{TASK_NAME}"')
        print()
        print("    Or simply run:  python monitor.py")
    else:
        print()
        print("[FAIL] Failed to create task:")
        print(result.stderr or result.stdout)
        print()
        print("    Try running this script as Administrator.")
        sys.exit(1)


def uninstall():
    """Remove the scheduled task."""
    cmd = ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"]
    print("Running:", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode == 0:
        print("[OK] Task removed successfully")
    else:
        print("[FAIL] Failed to remove task (may not exist):")
        print(result.stderr or result.stdout)


def status():
    """Check whether the scheduled task exists and its current state."""
    cmd = ["schtasks", "/Query", "/TN", TASK_NAME, "/V", "/FO", "LIST"]
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode == 0:
        print(f"[OK] Task '{TASK_NAME}' exists:\n")
        # Parse and display key fields
        for line in result.stdout.splitlines():
            line = line.strip()
            if any(
                line.startswith(prefix)
                for prefix in ["TaskName", "Status", "Next Run Time", "Last Run Time",
                               "Last Result", "Author", "Task To Run"]
            ):
                print(f"    {line}")
    else:
        print(f"[FAIL] Task '{TASK_NAME}' not found")
        print("    Run:  python install_service.py --install")


def main():
    parser = argparse.ArgumentParser(
        description="Manage the Meeting Agent Windows scheduled task"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", action="store_true", help="Create the scheduled task")
    group.add_argument("--uninstall", action="store_true", help="Remove the scheduled task")
    group.add_argument("--status", action="store_true", help="Check task status")

    args = parser.parse_args()

    if args.install:
        install()
    elif args.uninstall:
        uninstall()
    elif args.status:
        status()


if __name__ == "__main__":
    main()
