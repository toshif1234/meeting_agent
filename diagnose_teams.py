"""
Diagnostic script — dumps the Teams UI tree to find actual control names.
Run this WHILE you are in a meeting.
"""
import sys
import time

try:
    from pywinauto import Desktop
    from pywinauto.application import Application
except ImportError:
    print("pywinauto not installed")
    sys.exit(1)

print("Scanning for Teams windows...\n")

desktop = Desktop(backend="uia")

# Find all Teams windows
teams_windows = []
for pattern in [".*Microsoft Teams.*", ".*Teams.*"]:
    try:
        wins = desktop.windows(title_re=pattern)
        for w in wins:
            title = w.window_text()
            if "Microsoft Teams" in title:
                teams_windows.append(w)
                print(f"[WINDOW] {title}")
                rect = w.rectangle()
                print(f"  Size: {rect.right - rect.left}x{rect.bottom - rect.top}")
                print()
    except Exception as e:
        print(f"Error: {e}")

if not teams_windows:
    print("No Teams windows found!")
    sys.exit(1)

# Pick the largest window
main_win = max(teams_windows, key=lambda w: (w.rectangle().right - w.rectangle().left) * (w.rectangle().bottom - w.rectangle().top))
print(f"=== Inspecting main window: {main_win.window_text()} ===\n")

# Strategy 1: Search for specific button names (broad search, no control_type filter)
search_names = ["Leave", "Hang up", "Mute", "Unmute", "Camera", "Share", "More actions",
                "Turn camera on", "Turn camera off", "Raise", "React", "Chat", "People",
                "Leave call", "End call", "Participants", "Toggle mute", "More"]

print("--- Strategy 1: Direct name search (no control_type filter) ---")
for name in search_names:
    try:
        ctrl = main_win.child_window(title=name)
        if ctrl.exists(timeout=0.5):
            info = ctrl.element_info
            print(f"  FOUND: '{name}' (type={info.control_type}, auto_id={info.automation_id})")
    except Exception:
        pass

print()

# Strategy 2: Search by control_type="Button"
print("--- Strategy 2: All Buttons in window ---")
try:
    buttons = main_win.children(control_type="Button")
    for b in buttons[:30]:
        try:
            print(f"  Button: '{b.window_text()}' (auto_id={b.element_info.automation_id})")
        except:
            pass
except Exception as e:
    print(f"  Error: {e}")

print()

# Strategy 3: Dump top-level children
print("--- Strategy 3: Top-level children (depth=1) ---")
try:
    for child in main_win.children():
        try:
            ctype = child.element_info.control_type
            cname = child.window_text()
            cid = child.element_info.automation_id
            if cname or cid:
                print(f"  [{ctype}] name='{cname}' auto_id='{cid}'")
        except:
            pass
except Exception as e:
    print(f"  Error: {e}")

print()

# Strategy 4: Deep search — recurse 3 levels
print("--- Strategy 4: Deep search (3 levels, buttons & toolbars only) ---")
def dump_tree(element, depth=0, max_depth=3):
    if depth > max_depth:
        return
    try:
        for child in element.children():
            try:
                ctype = child.element_info.control_type
                cname = child.window_text()
                cid = child.element_info.automation_id
                if ctype in ("Button", "ToolBar", "MenuItem", "SplitButton", "ToggleButton") or \
                   any(kw in (cname or "").lower() for kw in ["leave", "mute", "camera", "hang", "call", "share"]):
                    indent = "  " * (depth + 1)
                    print(f"{indent}[{ctype}] name='{cname}' auto_id='{cid}'")
                dump_tree(child, depth + 1, max_depth)
            except:
                continue
    except:
        pass

dump_tree(main_win)

print()

# Strategy 5: Check ALL windows (meeting toolbar might be a separate window)
print("--- Strategy 5: Check ALL top-level windows for meeting controls ---")
for win in desktop.windows():
    try:
        title = win.window_text()
        if not title:
            continue
        # Check for small popup/toolbar windows
        rect = win.rectangle()
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w < 50 or h < 50:
            continue

        for name in ["Leave", "Hang up", "Mute", "Unmute"]:
            try:
                ctrl = win.child_window(title=name)
                if ctrl.exists(timeout=0.2):
                    print(f"  FOUND '{name}' in window: '{title}' ({w}x{h})")
            except:
                pass
    except:
        pass

print("\n=== Diagnostic complete ===")
