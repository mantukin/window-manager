import sys
import subprocess
import tkinter as tk
from tkinter import messagebox

# --- Dependency Check ---
required_packages = {
    "win32gui": "pywin32",
    "win32event": "pywin32",
    "win32api": "pywin32",
    "win32con": "pywin32",
    "psutil": "psutil",
    "pystray": "pystray",
    "PIL": "Pillow",
    "sv_ttk": "sv_ttk"
}

missing_packages = []

for import_name, install_name in required_packages.items():
    try:
        __import__(import_name)
    except ImportError:
        if install_name not in missing_packages:
            missing_packages.append(install_name)

if missing_packages:
    packages_str = " ".join(missing_packages)
    command = f"{sys.executable} -m pip install {packages_str}"
    
    # Try to install automatically if user agrees (simple CLI interaction)
    print(f"Missing required libraries: {', '.join(missing_packages)}")
    print(f"Please run: pip install {packages_str}")
    
    # Also show GUI error if possible
    try:
        root = tk.Tk()
        root.withdraw()
        msg = (
            f"Missing required libraries:\n{', '.join(missing_packages)}\n\n"
            f"Please run the following command in your terminal:\n"
            f"pip install {packages_str}"
        )
        messagebox.showerror("Missing Dependencies", msg)
        root.destroy()
    except Exception:
        pass
    
    sys.exit(1)

# --- Main Application Imports ---
import logging
import ctypes
from ctypes import windll
import win32event
import win32api
import win32con
import win32gui
import winerror

from modules.config import APP_TITLE, MUTEX_NAME, load_config
from modules.utils import setup_logging, is_admin, request_admin_rights, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
from modules.ui import WindowManagerApp

# Setup logging early
logger = logging.getLogger("WindowManager")

if __name__ == "__main__":
    # --- Set DPI Awareness ---
    try:
        # Try Per-Monitor V2 first
        windll.user32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
    except Exception:
        try:
            windll.shcore.SetProcessDpiAwareness(2) # PROCESS_PER_MONITOR_DPI_AWARE
        except Exception:
            try:
                windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    logger.info("="*10 + f" Starting application ({APP_TITLE}) " + "="*10)

    # --- Mutex Check ---
    mutex = None
    try:
        mutex = win32event.CreateMutex(None, False, MUTEX_NAME)
        last_error = win32api.GetLastError()
        if last_error == winerror.ERROR_ALREADY_EXISTS:
            logger.warning("Another instance is running.")
            hwnd = win32gui.FindWindow(None, APP_TITLE)
            if hwnd:
                try:
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                    win32gui.SetForegroundWindow(hwnd)
                except Exception: pass
            else:
                messagebox.showwarning("Already Running", f"{APP_TITLE} is already running.")
            sys.exit(0)
    except Exception as e:
        logger.error(f"Mutex error: {e}")
        sys.exit(1)

    # --- Admin Rights Check ---
    if not is_admin():
        logger.warning("Running without admin rights. Requesting restart...")
        if request_admin_rights():
            if mutex: win32api.CloseHandle(mutex)
            sys.exit(0)
        else:
            logger.error("Failed to obtain admin rights.")
            root = tk.Tk(); root.withdraw()
            messagebox.showwarning("No Admin Rights", "Application launched without admin rights. Some features may not work.")
            root.destroy()
    
    # --- Launch App ---
    try:
        app = WindowManagerApp(mutex)
        app.mainloop()
    except Exception as e:
        logger.exception("Critical application error:")
        messagebox.showerror("Critical Error", f"An unexpected error occurred:\n{e}")
    finally:
        if mutex:
            win32api.CloseHandle(mutex)
