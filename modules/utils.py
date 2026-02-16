import os
import sys
import ctypes
from ctypes import windll, wintypes
import logging
import logging.handlers
import traceback
import winreg
from modules.config import LOG_FILE, ICON_SIZE

# --- Import Optional Dependencies ---
try:
    import win32gui
    import win32con
    import win32api
    import win32file
    from win32com.shell import shellcon
except ImportError:
    pass # Main app handles dependency checks

try:
    from PIL import Image, ImageTk
except ImportError:
    pass

# --- Global Logger Setup ---
def setup_logging(log_file_path, initial_level=logging.INFO):
    """Sets up and returns the logger object."""
    log_formatter = logging.Formatter('%(asctime)s [%(levelname)-8s] %(message)s (%(filename)s:%(lineno)d)')
    log_handler = logging.handlers.RotatingFileHandler(log_file_path, encoding='utf-8', maxBytes=1024*1024*5, backupCount=2, mode='a')
    log_handler.setFormatter(log_formatter)
    logger_obj = logging.getLogger("WindowManager")
    if logger_obj.hasHandlers(): logger_obj.handlers.clear()
    logger_obj.addHandler(log_handler)
    logger_obj.setLevel(initial_level)
    logger_obj.propagate = False
    return logger_obj

# Initialize temporary logger
try: script_dir = os.path.dirname(os.path.abspath(__file__))
except NameError: script_dir = os.getcwd()
# Go up one level from 'modules' to root
root_dir = os.path.dirname(script_dir)
log_file_full_path = os.path.join(root_dir, LOG_FILE)

logger = logging.getLogger("WindowManager")


# --- DPI Awareness Constants ---
DPI_AWARENESS_CONTEXT = wintypes.HANDLE
DPI_AWARENESS_CONTEXT_UNAWARE = wintypes.HANDLE(-1)
DPI_AWARENESS_CONTEXT_SYSTEM_AWARE = wintypes.HANDLE(-2)
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE = wintypes.HANDLE(-3)
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = wintypes.HANDLE(-4)
DPI_AWARENESS_CONTEXT_UNAWARE_GDISCALED = wintypes.HANDLE(-5)

# --- Structures for Icons ---
class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG),
        ('biHeight', wintypes.LONG), ('biPlanes', wintypes.WORD),
        ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
        ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', wintypes.LONG),
        ('biYPelsPerMeter', wintypes.LONG), ('biClrUsed', wintypes.DWORD),
        ('biClrImportant', wintypes.DWORD),
    ]

class BITMAPINFO(ctypes.Structure):
     _fields_ = [("bmiHeader", BITMAPINFOHEADER),
                 ("bmiColors", wintypes.DWORD * 1)]

# --- Theme Functions ---
def get_windows_theme():
    """
    Determines the Windows application theme (light or dark) via the registry.
    Returns 'light' or 'dark'. Defaults to 'light'.
    """
    try:
        key_path = r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize'
        value_name = 'AppsUseLightTheme'
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path)
        value, reg_type = winreg.QueryValueEx(key, value_name)
        winreg.CloseKey(key)
        if value == 0:
            logger.info("Detected system theme: dark")
            return 'dark'
        else:
            logger.info("Detected system theme: light")
            return 'light'
    except FileNotFoundError:
        logger.warning(f"Registry key/value for theme not found ({key_path}\{value_name}). Using 'light' theme.")
        return 'light'
    except Exception as e:
        logger.error(f"Error reading registry for theme: {e}. Using 'light' theme.")
        return 'light'

def set_title_bar_color(hwnd, dark_mode: bool):
    """
    Sets the Windows title bar color (dark or light).
    Requires Windows 10 1903+ / Windows 11.
    Returns True on success, False on error.
    """
    if not hwnd:
        logger.error("set_title_bar_color: Invalid HWND passed.")
        return False
    try:
        dwmapi = ctypes.windll.dwmapi
    except AttributeError:
        logger.warning("set_title_bar_color: dwmapi library not found. Dark title bar unavailable.")
        return False

    # Attributes for different Windows 10/11 versions
    DWMWA_USE_IMMERSIVE_DARK_MODE_MODERN = 20
    DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY = 19

    value = ctypes.c_int(1 if dark_mode else 0)
    set_value_func = lambda attr: dwmapi.DwmSetWindowAttribute(
        hwnd,
        attr,
        ctypes.byref(value),
        ctypes.sizeof(value)
    )

    # Try the newer attribute (20) first
    hr = set_value_func(DWMWA_USE_IMMERSIVE_DARK_MODE_MODERN)
    if hr == 0: # S_OK
        logger.info(f"Title bar color for HWND {hwnd} set to {'dark' if dark_mode else 'light'} (attribute {DWMWA_USE_IMMERSIVE_DARK_MODE_MODERN}).")
        return True
    else:
        # If it failed, try the older one (19)
        hr_legacy = set_value_func(DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY)
        if hr_legacy == 0:
            logger.info(f"Title bar color for HWND {hwnd} set to {'dark' if dark_mode else 'light'} (attribute {DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY}).")
            return True
        else:
            logger.error(f"Failed to set title bar color using attribute {DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY} either.")
            return False

# --- Icon Functions ---
icon_cache = {}
default_icon_photo = None
_photo_images_ref = []

def hicon_to_photoimage(hicon, size):
    if not hicon: return None
    hbmColor = 0; hbmMask = 0; memdc = 0; mask_dc = 0; pil_image = None
    try:
        try:
            icon_info = win32gui.GetIconInfo(hicon)
            if not icon_info or len(icon_info) != 5: raise ValueError("GetIconInfo failed or returned invalid data")
            fIcon, xHotspot, yHotspot, hbmMask, hbmColor = icon_info
        except win32api.error as e: logger.warning(f"GetIconInfo failed for HICON {hicon}: {e}"); return None
        if not hbmColor:
            if hbmMask:
                try: win32gui.DeleteObject(hbmMask)
                except win32api.error: pass
            logger.debug(f"No color bitmap (hbmColor=0) for HICON {hicon}")
            return None
        width, height = 0, 0
        try:
            try: bmp_info = win32gui.GetObject(hbmColor); width, height = bmp_info.bmWidth, bmp_info.bmHeight
            except Exception as e: raise RuntimeError(f"GetObject(hbmColor={hbmColor}) failed: {e}")
            if width <= 0 or height <= 0: raise ValueError(f"Invalid color bitmap dimensions: {width}x{height}")
            hdc = win32gui.GetDC(0);
            if not hdc: raise RuntimeError("GetDC(0) failed")
            memdc = win32gui.CreateCompatibleDC(hdc); win32gui.ReleaseDC(0, hdc)
            if not memdc: raise RuntimeError("CreateCompatibleDC(hdc) failed")
            old_bmp = win32gui.SelectObject(memdc, hbmColor)
            if not old_bmp: raise RuntimeError(f"SelectObject(memdc, hbmColor={hbmColor}) failed.")
            try:
                bmi = BITMAPINFO(); bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER); bmi.bmiHeader.biWidth = width; bmi.bmiHeader.biHeight = -height; bmi.bmiHeader.biPlanes = 1; bmi.bmiHeader.biBitCount = 32; bmi.bmiHeader.biCompression = win32con.BI_RGB
                buffer_size = width * height * 4; buffer = ctypes.create_string_buffer(buffer_size)
                bits_copied = ctypes.windll.gdi32.GetDIBits(memdc, int(hbmColor), 0, height, buffer, ctypes.byref(bmi), win32con.DIB_RGB_COLORS)
                if bits_copied == 0: raise RuntimeError(f"GetDIBits(hbmColor) failed (copied 0 bits).")
                pil_image = Image.frombuffer("RGBA", (width, height), buffer.raw, "raw", "BGRA", 0, 1)
            finally:
                if old_bmp: win32gui.SelectObject(memdc, old_bmp)
        finally:
            if memdc: win32gui.DeleteDC(memdc); memdc = 0
        if hbmMask and pil_image:
            has_alpha = False
            if pil_image.mode == 'RGBA':
                try:
                    alpha_channel = pil_image.getchannel('A')
                    if any(p < 255 for p in alpha_channel.getdata(0)): has_alpha = True
                except IndexError: pass
            if not has_alpha:
                try:
                    mask_info = win32gui.GetObject(hbmMask); mask_width, mask_height = mask_info.bmWidth, mask_info.bmHeight
                    if mask_width == width and mask_height == height:
                        mask_dc = win32gui.CreateCompatibleDC(0)
                        if not mask_dc: raise RuntimeError("CreateCompatibleDC for mask failed")
                        old_mask_bmp = win32gui.SelectObject(mask_dc, hbmMask)
                        if not old_mask_bmp: raise RuntimeError(f"SelectObject(mask_dc, hbmMask={hbmMask}) failed.")
                        try:
                            mask_bmi = BITMAPINFO(); mask_bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER); mask_bmi.bmiHeader.biWidth = width; mask_bmi.bmiHeader.biHeight = -height; mask_bmi.bmiHeader.biPlanes = 1; mask_bmi.bmiHeader.biBitCount = 1; mask_bmi.bmiHeader.biCompression = win32con.BI_RGB
                            mask_stride = ((width + 31) // 32) * 4; mask_buffer_size = mask_stride * height; mask_buffer = ctypes.create_string_buffer(mask_buffer_size)
                            bits_copied_mask = ctypes.windll.gdi32.GetDIBits(mask_dc, int(hbmMask), 0, height, mask_buffer, ctypes.byref(mask_bmi), win32con.DIB_RGB_COLORS)
                            if bits_copied_mask > 0:
                                mask_image_raw = Image.frombuffer("1", (width, height), mask_buffer.raw, "raw", "1", mask_stride, 1)
                                mask_image_L = mask_image_raw.convert('L'); alpha_mask = Image.eval(mask_image_L, lambda p: 255 if p == 0 else 0)
                                pil_image.putalpha(alpha_mask)
                        finally:
                            if old_mask_bmp: win32gui.SelectObject(mask_dc, old_mask_bmp)
                except Exception as mask_e: logger.warning(f"Could not process/apply mask for HICON {hicon}: {type(mask_e).__name__} - {mask_e}")
                finally:
                    if mask_dc: win32gui.DeleteDC(mask_dc); mask_dc = 0
        if pil_image:
            pil_image = pil_image.resize(size, Image.Resampling.LANCZOS)
            photo_image = ImageTk.PhotoImage(pil_image)
            return photo_image
        else: return None
    except Exception as e:
        logger.error(f"ERROR converting HICON {hicon} to PhotoImage: {type(e).__name__} - {e}", exc_info=True)
        return None
    finally:
        if hbmColor:
            try: win32gui.DeleteObject(hbmColor)
            except win32api.error: pass
        if hbmMask:
            try: win32gui.DeleteObject(hbmMask)
            except win32api.error: pass

def create_default_icon(size=ICON_SIZE):
    global default_icon_photo, _photo_images_ref
    if default_icon_photo: return default_icon_photo
    hicon = 0; temp_photo = None
    try:
        flags = shellcon.SHGFI_ICON | shellcon.SHGFI_SMALLICON | shellcon.SHGFI_USEFILEATTRIBUTES
        file_path = "dummy.file"; file_attributes = win32file.FILE_ATTRIBUTE_NORMAL
        result = win32gui.SHGetFileInfo(file_path, file_attributes, flags)
        if result and result[0]:
            hicon = result[0]; temp_photo = hicon_to_photoimage(hicon, size)
            if not temp_photo: logger.error("Failed to convert default HICON (SHGetFileInfo) to PhotoImage.")
            hicon = 0
        else: logger.error("SHGetFileInfo failed to get default icon handle.")
    except Exception as e: logger.error(f"Error creating default icon via SHGetFileInfo: {type(e).__name__} - {e}")
    if not temp_photo:
        logger.debug("Falling back to LoadIcon(IDI_APPLICATION) for default icon.")
        hicon_fallback = 0
        try:
            hicon_fallback = win32gui.LoadIcon(0, win32con.IDI_APPLICATION)
            if hicon_fallback:
                temp_photo = hicon_to_photoimage(hicon_fallback, size)
                win32gui.DestroyIcon(hicon_fallback); hicon_fallback = 0
        except Exception: pass
    if not temp_photo:
        try: img = Image.new('RGBA', size, (200, 200, 200, 150)); temp_photo = ImageTk.PhotoImage(img)
        except Exception: pass
    if temp_photo: default_icon_photo = temp_photo; _photo_images_ref.append(default_icon_photo)
    else: default_icon_photo = None
    return default_icon_photo

def get_icon_for_executable(exe_path, size=ICON_SIZE):
    global icon_cache, _photo_images_ref, default_icon_photo
    if not exe_path or not os.path.exists(exe_path) or not os.path.isfile(exe_path): return default_icon_photo
    if exe_path in icon_cache: return icon_cache[exe_path]
    hicon = 0; photo_image = None; icons_to_destroy = []
    try:
        large_icons, small_icons = win32gui.ExtractIconEx(exe_path, 0, 1)
        valid_small_icons = [ico for ico in small_icons if ico]; valid_large_icons = [ico for ico in large_icons if ico]
        if valid_small_icons: hicon = valid_small_icons[0]; icons_to_destroy = valid_small_icons[1:] + valid_large_icons
        elif valid_large_icons: hicon = valid_large_icons[0]; icons_to_destroy = valid_large_icons[1:]
        else: icon_cache[exe_path] = default_icon_photo; return default_icon_photo
        if hicon:
            photo_image = hicon_to_photoimage(hicon, size)
            if photo_image:
                if photo_image not in _photo_images_ref: _photo_images_ref.append(photo_image)
                icon_cache[exe_path] = photo_image
            else: icon_cache[exe_path] = default_icon_photo; photo_image = default_icon_photo
        else: icon_cache[exe_path] = default_icon_photo; photo_image = default_icon_photo
        return photo_image
    except Exception: icon_cache[exe_path] = default_icon_photo; return default_icon_photo
    finally:
        if hicon:
            try: win32gui.DestroyIcon(hicon)
            except win32api.error: pass
        for ico in icons_to_destroy:
            try: win32gui.DestroyIcon(ico)
            except win32api.error: pass

# --- Admin Rights ---
def is_admin():
    try: return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception: logger.error("Error checking admin rights.", exc_info=True); return False

def request_admin_rights():
    logger.info("Requesting admin rights for restart...")
    try:
        result = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, " ".join(sys.argv), None, 1)
        if result > 32: logger.info(f"ShellExecuteW requested rights (code: {result})."); return True
        else: logger.error(f"ShellExecuteW did not request rights (code: {result})."); return False
    except Exception: logger.exception("ShellExecuteW error."); return False
