import os
import time
import logging
import win32gui
import win32process
import win32api
import win32con
import psutil

logger = logging.getLogger("WindowManager")

def get_hwnds_for_pid(pid):
    hwnds = []
    def callback(hwnd, hwnds_list):
        if win32gui.IsWindow(hwnd):
            try:
                _, found_pid = win32process.GetWindowThreadProcessId(hwnd)
                if found_pid == pid:
                    if win32gui.GetWindowText(hwnd) and win32gui.GetParent(hwnd) == 0:
                         hwnds_list.append(hwnd)
            except Exception: logger.debug(f"Exception checking HWND {hwnd} for PID {pid}", exc_info=False)
        return True
    try: win32gui.EnumWindows(callback, hwnds)
    except Exception as e: logger.error(f"EnumWindows error: {e}")
    return hwnds

def get_window_info(hwnd):
    try:
        if not win32gui.IsWindow(hwnd): return None
        title = win32gui.GetWindowText(hwnd); class_name = win32gui.GetClassName(hwnd)
        thread_id, pid = win32process.GetWindowThreadProcessId(hwnd); exe_path = ""
        if pid:
            try: process = psutil.Process(pid); exe_path = process.exe()
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess): logger.debug(f"Access denied or process gone for PID {pid} (HWND {hwnd}).")
            except Exception as e: logger.warning(f"Psutil error for PID {pid}: {e}")
        return {"hwnd": hwnd, "title": title, "class": class_name, "pid": pid, "exe": exe_path}
    except Exception as e: logger.warning(f"Win32gui error for HWND {hwnd}: {e}"); return None

def get_visible_windows():
    windows = []; processed_display_keys = set()
    def callback(hwnd, windows_list):
        if win32gui.GetParent(hwnd) == 0 and win32gui.IsWindowVisible(hwnd):
            info = get_window_info(hwnd)
            if info and info.get("exe") and info.get("hwnd") and info.get("pid") and info.get("title"):
                display_key = (info.get("exe"), info.get("title"))
                if display_key not in processed_display_keys:
                    windows_list.append(info)
                    processed_display_keys.add(display_key)
        return True
    try: win32gui.EnumWindows(callback, windows)
    except Exception as e: logger.error(f"EnumWindows error in get_visible_windows: {e}")
    return windows

def get_monitors():
    monitors = []
    try:
        for i, monitor_info in enumerate(win32api.EnumDisplayMonitors()):
            hMonitor, _, rect = monitor_info
            monitor_data = win32api.GetMonitorInfo(hMonitor)
            logger.debug(f"Monitor {i}: Raw Rect={rect}, Work Rect={monitor_data['Work']}, Flags={monitor_data['Flags']}")
            monitors.append({
                "index": i, "rect": rect, "work_rect": monitor_data["Work"],
                "is_primary": monitor_data["Flags"] == win32con.MONITORINFOF_PRIMARY
            })
    except Exception as e: logger.critical(f"Error getting monitor info: {e}")
    return monitors

def apply_window_settings(hwnd, borderless, monitor_rect, exe_path, config_dict):
    """
    Applies settings to a window.
    Returns: (success (bool), config_changed (bool))
    """
    if not win32gui.IsWindow(hwnd):
        logger.warning(f"Window {hwnd} no longer exists (apply).")
        return False, False
    if not exe_path:
        logger.error(f"No exe_path provided for HWND {hwnd}. Cannot save original state.")
        return False, False

    config_changed = False
    # Check if entry exists in config and lacks original_state
    if exe_path in config_dict and "original_state" not in config_dict[exe_path]:
        try:
            original_style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
            original_rect = win32gui.GetWindowRect(hwnd)
            config_dict[exe_path]["original_state"] = {
                "style": original_style,
                "rect": list(original_rect)
            }
            logger.info(f"Saved initial state for '{os.path.basename(exe_path)}' (HWND {hwnd}) to config.")
            config_changed = True
        except Exception as e_get_state:
            logger.error(f"Failed to get/save initial state for '{os.path.basename(exe_path)}' (HWND {hwnd}): {e_get_state}")
    
    try:
        current_style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
        new_style = current_style
        style_changed = False

        if borderless:
            if current_style & (win32con.WS_CAPTION | win32con.WS_THICKFRAME):
                new_style &= ~(win32con.WS_CAPTION | win32con.WS_THICKFRAME | win32con.WS_SYSMENU | win32con.WS_MAXIMIZEBOX | win32con.WS_MINIMIZEBOX | win32con.WS_BORDER | win32con.WS_DLGFRAME)
                new_style |= win32con.WS_POPUP
                style_changed = True
            elif not (current_style & win32con.WS_POPUP):
                 new_style |= win32con.WS_POPUP
                 style_changed = True
        else: # Restore border
            if not (current_style & win32con.WS_CAPTION) and (current_style & win32con.WS_POPUP):
                 new_style &= ~win32con.WS_POPUP
                 new_style |= (win32con.WS_CAPTION | win32con.WS_SYSMENU | win32con.WS_THICKFRAME | win32con.WS_MINIMIZEBOX | win32con.WS_MAXIMIZEBOX | win32con.WS_BORDER)
                 style_changed = True
            elif not (current_style & win32con.WS_CAPTION) and not (current_style & win32con.WS_POPUP):
                 new_style |= (win32con.WS_CAPTION | win32con.WS_SYSMENU | win32con.WS_THICKFRAME | win32con.WS_MINIMIZEBOX | win32con.WS_MAXIMIZEBOX | win32con.WS_BORDER)
                 style_changed = True

        if style_changed:
            win32gui.SetWindowLong(hwnd, win32con.GWL_STYLE, new_style)
            win32gui.SetWindowPos(hwnd, 0, 0, 0, 0, 0, win32con.SWP_FRAMECHANGED | win32con.SWP_NOZORDER | win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)
            time.sleep(0.05)

        left, top, right, bottom = monitor_rect
        width = right - left
        height = bottom - top
        win32gui.SetWindowPos(hwnd, 0, left, top, width, height, win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE | win32con.SWP_ASYNCWINDOWPOS)

        logger.info(f"Settings successfully applied to HWND {hwnd} ('{os.path.basename(exe_path)}').")
        return True, config_changed
    except win32gui.error as e:
        if e.winerror == 1400: logger.warning(f"Error applying to HWND {hwnd}: Window no longer exists.")
        else: logger.exception(f"Win32gui exception applying settings to HWND {hwnd}:")
        return False, config_changed
    except Exception as e:
        logger.exception(f"Unexpected exception applying settings to HWND {hwnd}:")
        return False, config_changed

def restore_original_state(hwnd, original_state_dict):
    if not original_state_dict or "style" not in original_state_dict or "rect" not in original_state_dict:
        logger.error(f"Invalid original_state_dict for HWND {hwnd}.")
        return False
    if not win32gui.IsWindow(hwnd):
        logger.warning(f"Window HWND {hwnd} no longer exists. Cannot restore.")
        return False

    original_style = original_state_dict["style"]
    original_rect = tuple(original_state_dict["rect"])

    try:
        current_style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
        if current_style != original_style:
            win32gui.SetWindowLong(hwnd, win32con.GWL_STYLE, original_style)
            win32gui.SetWindowPos(hwnd, 0, 0, 0, 0, 0, win32con.SWP_FRAMECHANGED | win32con.SWP_NOZORDER | win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)
            time.sleep(0.05)

        left, top, right, bottom = original_rect
        width = right - left; height = bottom - top
        current_rect = win32gui.GetWindowRect(hwnd)
        if current_rect != original_rect:
             win32gui.SetWindowPos(hwnd, 0, left, top, width, height, win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE | win32con.SWP_ASYNCWINDOWPOS)
        
        logger.info(f"Original state for HWND {hwnd} restored.")
        return True
    except Exception as e:
        logger.exception(f"Error restoring state for HWND {hwnd}:")
        return False
