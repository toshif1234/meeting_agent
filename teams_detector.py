"""
Teams Detector
===============
Detects whether the user is currently in an active Microsoft Teams meeting
by inspecting the Teams UI via Microsoft's UI Automation framework.

Two strategies are used:
  1. (Primary)   Look for meeting-control buttons (Leave, Mute, Camera …)
  2. (Fallback)  Check process existence + window title heuristics
"""

import logging
import re
import enum
import time
from typing import Optional, List, Dict

import psutil

try:
    from pywinauto import Desktop
    from pywinauto.application import Application
    from pywinauto.findwindows import ElementNotFoundError
    from pywinauto.timings import TimeoutError as PywinautoTimeout
    HAS_PYWINAUTO = True
except ImportError:
    HAS_PYWINAUTO = False

import config

logger = logging.getLogger("teams_detector")


class MeetingState(enum.Enum):
    """Possible meeting states."""
    IDLE = "idle"
    IN_MEETING = "in_meeting"


class TeamsDetector:
    """Monitors Microsoft Teams to detect active meetings."""

    def __init__(self):
        self._state = MeetingState.IDLE
        self._cached_window = None
        self._consecutive_failures = 0
        self._max_failures_before_reset = 5

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def state(self) -> MeetingState:
        return self._state

    def check_meeting_status(self) -> MeetingState:
        """
        Check whether a Teams meeting is currently active.
        Returns the current MeetingState.
        """
        try:
            in_meeting = self._detect_via_ui_controls()
            if in_meeting is None:
                # UI Automation unavailable — fall back
                in_meeting = self._detect_via_process_heuristics()

            previous = self._state
            self._state = MeetingState.IN_MEETING if in_meeting else MeetingState.IDLE
            self._consecutive_failures = 0

            if previous != self._state:
                logger.info("State changed: %s → %s", previous.value, self._state.value)

            return self._state

        except Exception as exc:
            self._consecutive_failures += 1
            logger.warning(
                "Detection failed (%d/%d): %s",
                self._consecutive_failures,
                self._max_failures_before_reset,
                exc,
            )
            if self._consecutive_failures >= self._max_failures_before_reset:
                logger.error("Too many consecutive failures — resetting to IDLE")
                self._state = MeetingState.IDLE
                self._cached_window = None
                self._consecutive_failures = 0
            return self._state

    # ------------------------------------------------------------------
    # Strategy 1 — UI Automation (primary)
    # ------------------------------------------------------------------

    def _detect_via_ui_controls(self) -> Optional[bool]:
        """
        Use pywinauto's UIA backend to search for meeting-control buttons or status.
        Returns True if meeting controls/status are found, False if not,
        or None if pywinauto is unavailable / Teams window not found.
        """
        if not HAS_PYWINAUTO:
            logger.debug("pywinauto not available — skipping UI strategy")
            return None

        if not self._is_teams_running():
            self._cached_window = None
            return False

        windows = self._get_teams_windows()
        if not windows:
            return None

        for window in windows:
            try:
                # Convert UIAWrapper to WindowSpecification so child_window searches succeed
                win_spec = self._get_window_spec(window)

                # 1. Check user status from profile button (available in main window)
                if self._detect_via_profile_status(win_spec):
                    return True

                # 2. Search for primary meeting controls (Leave / Hang up)
                found_primary = self._find_controls(win_spec, config.MEETING_PRIMARY_CONTROLS)
                if found_primary:
                    logger.debug("Primary meeting controls found in '%s': %s", window.window_text(), found_primary)
                    self._cached_window = window
                    return True

                # 3. If no primary controls, also check secondary as a group signal
                found_secondary = self._find_controls(win_spec, config.MEETING_SECONDARY_CONTROLS)
                # If we find 3+ secondary controls, treat it as a meeting
                if len(found_secondary) >= 3:
                    logger.debug("Multiple secondary controls found in '%s': %s", window.window_text(), found_secondary)
                    self._cached_window = window
                    return True
            except Exception as exc:
                logger.debug("Error checking window '%s': %s", window.window_text() if hasattr(window, 'window_text') else 'unknown', exc)
                continue

        return False

    def _get_window_spec(self, window):
        """Convert a UIAWrapper window to a WindowSpecification."""
        if not HAS_PYWINAUTO:
            return window
        try:
            from pywinauto.application import WindowSpecification
            if isinstance(window, WindowSpecification):
                return window
            # Connect using the wrapper's handle
            app = Application(backend="uia").connect(handle=window.handle)
            return app.window(handle=window.handle)
        except Exception as exc:
            logger.debug("Failed to connect to window handle: %s", exc)
            return window

    def _detect_via_profile_status(self, win_spec) -> bool:
        """
        Check the user's status from the profile button on the main Teams window.
        Returns True if status is 'In a meeting', 'In a call', or 'Presenting'.
        """
        try:
            profile_btn = win_spec.child_window(auto_id="idna-me-control-avatar-trigger")
            if profile_btn.exists(timeout=0.2):
                name = profile_btn.window_text()
                # Example: "Your profile, status Busy for toshif.patil@stellium.com ..."
                match = re.search(r'status\s+([^for]+)\s+for', name, re.IGNORECASE)
                if match:
                    status = match.group(1).strip()
                    logger.debug("Extracted Teams status: '%s'", status)
                    for meeting_status in config.MEETING_STATUS_TEXTS:
                        if meeting_status.lower() in status.lower():
                            logger.info("Meeting detected via profile status: '%s'", status)
                            return True
        except Exception as exc:
            logger.debug("Failed to check profile status: %s", exc)
        return False

    def _get_teams_windows(self) -> List:
        """Get all matching Teams windows."""
        # Try cached window first to see if it still has controls
        if self._cached_window is not None:
            try:
                if self._cached_window.exists():
                    # Return it first so it's checked first
                    return [self._cached_window]
            except Exception:
                pass
            self._cached_window = None

        # Log all open window titles on the desktop for debugging
        try:
            desktop = Desktop(backend="uia")
            all_wins = desktop.windows()
            logger.info("=== Scanning desktop windows (total %d) ===", len(all_wins))
            for w in all_wins:
                try:
                    title = w.window_text()
                    if title:
                        # Log if it contains any of these keywords
                        if any(kw in title.lower() for kw in ["teams", "meeting", "call", "chat", "calendar", "test-"]):
                            logger.info("  [MATCHING DESKTOP WINDOW] title='%s' process_id=%s", title, w.element_info.process_id)
                except Exception:
                    continue
            logger.info("==========================================")
        except Exception as exc:
            logger.debug("Failed to list desktop windows: %s", exc)

        found_windows = []
        try:
            desktop = Desktop(backend="uia")
            for pattern in config.TEAMS_WINDOW_PATTERNS:
                try:
                    windows = desktop.windows(title_re=pattern)
                    for w in windows:
                        if w not in found_windows:
                            found_windows.append(w)
                except Exception:
                    continue
        except Exception as exc:
            logger.debug("Desktop enumeration failed: %s", exc)

        # Sort windows so that suspected meeting windows are checked first
        # Meeting windows usually don't start with standard tabs like Chat, Calendar, Activity, etc.
        def sort_key(w):
            try:
                title = w.window_text()
                # Check if it starts with a standard non-meeting tab name
                for tab in ["chat", "calendar", "activity", "teams", "calls", "files"]:
                    if title.lower().startswith(tab):
                        return 1  # Lower priority
                return 0  # Higher priority (potential meeting or pop-out window)
            except Exception:
                return 2

        try:
            found_windows.sort(key=sort_key)
        except Exception:
            pass

        # Proactively dump UI tree of the highest priority window if not done recently
        if found_windows:
            self._maybe_dump_ui_tree(found_windows)

        return found_windows

    def _maybe_dump_ui_tree(self, windows):
        """Dump UI tree of all open Teams windows for debugging, at most once per 2 minutes."""
        import os
        import re
        
        # Rate limit checks using a class variable or check file timestamp
        rate_limit_file = os.path.join(config.LOG_DIR, ".last_dump_time")
        if os.path.exists(rate_limit_file):
            try:
                mtime = os.path.getmtime(rate_limit_file)
                if time.time() - mtime < 120:  # 2 minutes
                    return
            except Exception:
                pass

        try:
            # Create/touch the rate limit file
            with open(rate_limit_file, "w") as f:
                f.write(str(time.time()))
        except Exception:
            pass

        logger.info("Dumping UI trees of %d Teams windows ...", len(windows))
        
        for window in windows:
            try:
                title = window.window_text()
                # Sanitize title for filename
                safe_title = re.sub(r'[^a-zA-Z0-9_\-]', '_', title)[:50]
                dump_file = os.path.join(config.LOG_DIR, f"teams_ui_tree_{safe_title}.txt")
                
                logger.info("Dumping window '%s' to %s ...", title, dump_file)
                with open(dump_file, "w", encoding="utf-8") as f:
                    f.write(f"Teams Window: {title}\n")
                    f.write(f"Rectangle: {window.rectangle()}\n")
                    f.write("=" * 80 + "\n")
                    
                    def walk_element(element, depth=0):
                        if depth > 40:  # limit depth to keep file size reasonable
                            return
                        try:
                            children = element.children()
                            for child in children:
                                try:
                                    name = child.window_text()
                                    ctype = child.element_info.control_type
                                    aid = child.element_info.automation_id
                                    indent = "  " * depth
                                    f.write(f"{indent}[{ctype}] name='{name}' auto_id='{aid}'\n")
                                    walk_element(child, depth + 1)
                                except Exception:
                                    continue
                        except Exception:
                            pass
                    
                    walk_element(window)
            except Exception as exc:
                logger.error("Failed to dump UI tree for a window: %s", exc)
        logger.info("Teams UI trees dumped successfully")

    def _find_controls(self, window, control_names: List[str]) -> List[str]:
        """
        Search for named controls (buttons) within the given window.
        Returns a list of control names that were found.
        """
        found = []
        for name in control_names:
            try:
                # Try finding without control_type limitation first, as it might be exposed as Custom/etc.
                ctrl = window.child_window(title=name)
                if ctrl.exists(timeout=0.3):
                    found.append(name)
                    continue
            except Exception:
                pass
            
            try:
                # Fallback to Button search
                ctrl = window.child_window(title=name, control_type="Button")
                if ctrl.exists(timeout=0.2):
                    found.append(name)
            except Exception:
                continue
        return found

    # ------------------------------------------------------------------
    # Strategy 2 — Process + Title Heuristics (fallback)
    # ------------------------------------------------------------------

    def _detect_via_process_heuristics(self) -> bool:
        """
        Fallback: check if Teams is running and if any window title
        contains meeting-related text.
        """
        if not self._is_teams_running():
            return False

        try:
            desktop = Desktop(backend="uia") if HAS_PYWINAUTO else None
            if desktop is None:
                return False

            for win in desktop.windows():
                try:
                    title = win.window_text()
                    for status_text in config.MEETING_STATUS_TEXTS:
                        if status_text.lower() in title.lower():
                            logger.debug("Meeting status found in title: %s", title)
                            return True
                except Exception:
                    continue
        except Exception:
            pass

        return False

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _is_teams_running(self) -> bool:
        """Check if any Teams process is currently running."""
        for proc in psutil.process_iter(["name"]):
            try:
                if proc.info["name"] and proc.info["name"].lower() in [
                    n.lower() for n in config.TEAMS_PROCESS_NAMES
                ]:
                    return True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return False

    def log_ui_tree(self):
        """
        Debug utility: log the top-level UI element tree of the Teams window.
        Useful for discovering control names after a Teams update.
        """
        if not HAS_PYWINAUTO:
            logger.warning("pywinauto not available — cannot dump UI tree")
            return

        window = self._get_teams_window()
        if window is None:
            logger.warning("Teams window not found — cannot dump UI tree")
            return

        try:
            logger.info("=== Teams UI Tree (top 2 levels) ===")
            for child in window.children():
                try:
                    ctype = child.element_info.control_type
                    cname = child.window_text()
                    logger.info("  [%s] %s", ctype, cname)
                    for grandchild in child.children():
                        try:
                            gctype = grandchild.element_info.control_type
                            gcname = grandchild.window_text()
                            logger.info("    [%s] %s", gctype, gcname)
                        except Exception:
                            continue
                except Exception:
                    continue
            logger.info("=== End UI Tree ===")
        except Exception as exc:
            logger.error("Failed to dump UI tree: %s", exc)


def _window_area(window) -> int:
    """Calculate window area for sorting."""
    try:
        rect = window.rectangle()
        return (rect.right - rect.left) * (rect.bottom - rect.top)
    except Exception:
        return 0
