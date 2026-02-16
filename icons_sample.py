import tkinter as tk
from tkinter import ttk, messagebox
from PIL import Image, ImageTk
import psutil
import win32gui
import win32process
import win32api
import win32con
import win32file # Для SHGetFileInfo
from win32com.shell import shellcon # <--- ДОБАВЛЕН ИМПОРТ
import os
import platform
import ctypes
from ctypes import wintypes
import traceback

# --- Глобальные переменные ---
icon_cache = {}
photo_images_ref = []
ICON_SIZE = (16, 16)
default_icon_photo = None

# --- Структуры ctypes ---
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

# --- Функции ---

def hicon_to_photoimage(hicon, size):
    """Конвертирует HICON в PhotoImage заданного размера."""
    if not hicon:
        return None

    hbmColor = 0
    hbmMask = 0
    memdc = 0
    mask_dc = 0
    pil_image = None

    try:
        try:
            icon_info = win32gui.GetIconInfo(hicon)
            if not icon_info or len(icon_info) != 5:
                 raise ValueError("GetIconInfo failed or returned invalid data")
            fIcon, xHotspot, yHotspot, hbmMask, hbmColor = icon_info
        except win32api.error as e:
            return None

        if not hbmColor:
            if hbmMask:
                try: win32gui.DeleteObject(hbmMask)
                except win32api.error: pass
            return None

        width, height = 0, 0
        try:
            try:
                bmp_info = win32gui.GetObject(hbmColor)
                width, height = bmp_info.bmWidth, bmp_info.bmHeight
            except Exception as e:
                raise RuntimeError(f"GetObject(hbmColor={hbmColor}) failed: {e}")

            if width <= 0 or height <= 0:
                raise ValueError(f"Invalid color bitmap dimensions: {width}x{height}")

            hdc = win32gui.GetDC(0)
            if not hdc: raise RuntimeError("GetDC(0) failed")
            memdc = win32gui.CreateCompatibleDC(hdc)
            win32gui.ReleaseDC(0, hdc)
            if not memdc: raise RuntimeError("CreateCompatibleDC(hdc) failed")

            old_bmp = win32gui.SelectObject(memdc, hbmColor)
            if not old_bmp:
                win_error = ctypes.windll.kernel32.GetLastError()
                raise RuntimeError(f"SelectObject(memdc, hbmColor={hbmColor}) failed. LastError: {win_error}")

            try:
                bmi = BITMAPINFO()
                bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                bmi.bmiHeader.biWidth = width
                bmi.bmiHeader.biHeight = -height
                bmi.bmiHeader.biPlanes = 1
                bmi.bmiHeader.biBitCount = 32
                bmi.bmiHeader.biCompression = win32con.BI_RGB

                buffer_size = width * height * 4
                buffer = ctypes.create_string_buffer(buffer_size)

                bits_copied = ctypes.windll.gdi32.GetDIBits(
                    memdc, int(hbmColor), 0, height, buffer, ctypes.byref(bmi), win32con.DIB_RGB_COLORS
                )

                if bits_copied == 0:
                    win_error = ctypes.windll.kernel32.GetLastError()
                    raise RuntimeError(f"GetDIBits(hbmColor) failed (copied 0 bits). LastError: {win_error}")

                pil_image = Image.frombuffer("RGBA", (width, height), buffer.raw, "raw", "BGRA", 0, 1)

            finally:
                if old_bmp: win32gui.SelectObject(memdc, old_bmp)

        finally:
            if memdc: win32gui.DeleteDC(memdc); memdc = 0

        if hbmMask and pil_image:
            try:
                has_alpha = False
                if pil_image.mode == 'RGBA':
                    try:
                        alpha_channel = pil_image.getchannel('A')
                        if any(p < 255 for p in alpha_channel.getdata(0)):
                             has_alpha = True
                    except IndexError: pass

                if not has_alpha:
                    try:
                        mask_info = win32gui.GetObject(hbmMask)
                        mask_width, mask_height = mask_info.bmWidth, mask_info.bmHeight
                    except Exception as e:
                        raise RuntimeError(f"GetObject(hbmMask={hbmMask}) failed: {e}")

                    if mask_width == width and mask_height == height:
                        mask_dc = win32gui.CreateCompatibleDC(0)
                        if not mask_dc: raise RuntimeError("CreateCompatibleDC for mask failed")

                        old_mask_bmp = win32gui.SelectObject(mask_dc, hbmMask)
                        if not old_mask_bmp:
                            win_error = ctypes.windll.kernel32.GetLastError()
                            raise RuntimeError(f"SelectObject(mask_dc, hbmMask={hbmMask}) failed. LastError: {win_error}")

                        try:
                            mask_bmi = BITMAPINFO()
                            mask_bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                            mask_bmi.bmiHeader.biWidth = width
                            mask_bmi.bmiHeader.biHeight = -height
                            mask_bmi.bmiHeader.biPlanes = 1
                            mask_bmi.bmiHeader.biBitCount = 1
                            mask_bmi.bmiHeader.biCompression = win32con.BI_RGB

                            mask_stride = ((width + 31) // 32) * 4
                            mask_buffer_size = mask_stride * height
                            mask_buffer = ctypes.create_string_buffer(mask_buffer_size)

                            bits_copied_mask = ctypes.windll.gdi32.GetDIBits(
                                mask_dc, int(hbmMask), 0, height, mask_buffer, ctypes.byref(mask_bmi), win32con.DIB_RGB_COLORS
                            )

                            if bits_copied_mask > 0:
                                mask_image_raw = Image.frombuffer("1", (width, height), mask_buffer.raw, "raw", "1", mask_stride, 1)
                                mask_image_L = mask_image_raw.convert('L')
                                alpha_mask = Image.eval(mask_image_L, lambda p: 255 if p == 0 else 0)
                                pil_image.putalpha(alpha_mask)

                        finally:
                            if old_mask_bmp: win32gui.SelectObject(mask_dc, old_mask_bmp)
            except Exception as mask_e:
                print(f"Warning: Could not process/apply mask for HICON {hicon}: {type(mask_e).__name__} - {mask_e}")
            finally:
                if mask_dc: win32gui.DeleteDC(mask_dc); mask_dc = 0

        if pil_image:
            pil_image = pil_image.resize(size, Image.Resampling.LANCZOS)
            photo_image = ImageTk.PhotoImage(pil_image)
            return photo_image
        else:
            return None

    except Exception as e:
        print(f"ERROR converting HICON {hicon} to PhotoImage: {type(e).__name__} - {e}")
        return None
    finally:
        if hbmColor:
            try: win32gui.DeleteObject(hbmColor)
            except win32api.error: pass
        if hbmMask:
            try: win32gui.DeleteObject(hbmMask)
            except win32api.error: pass

# --- ИСПРАВЛЕННАЯ ФУНКЦИЯ ---
def create_default_icon(size=ICON_SIZE):
    """Создает PhotoImage из стандартной иконки Windows."""
    global default_icon_photo
    if default_icon_photo:
        return default_icon_photo

    hicon = 0
    try:
        # Пробуем через SHGetFileInfo
        flags = shellcon.SHGFI_ICON | shellcon.SHGFI_SMALLICON | shellcon.SHGFI_USEFILEATTRIBUTES
        file_path = "dummy.file"
        file_attributes = win32file.FILE_ATTRIBUTE_NORMAL
        result = win32gui.SHGetFileInfo(file_path, file_attributes, flags)

        if result and result[0]:
            hicon = result[0]
            temp_photo = hicon_to_photoimage(hicon, size)
            if temp_photo:
                default_icon_photo = temp_photo
                photo_images_ref.append(default_icon_photo)
                print(f"DEBUG: Default icon created via SHGetFileInfo: {default_icon_photo}")
            else:
                print("ERROR: Failed to convert default HICON (SHGetFileInfo) to PhotoImage.")
                default_icon_photo = None
            # HICON из SHGetFileInfo НЕ удаляем
        else:
             print("ERROR: SHGetFileInfo failed to get default icon handle.")
             default_icon_photo = None

    except AttributeError as ae:
         print(f"ERROR creating default icon: Missing constant? {ae}")
         print("Ensure 'pywin32' is installed correctly (pip install pywin32).")
         default_icon_photo = None
    except Exception as e:
        print(f"ERROR creating default icon via SHGetFileInfo: {type(e).__name__} - {e}")
        default_icon_photo = None

    # --- Фоллбэк на LoadIcon ---
    if not default_icon_photo:
        print("DEBUG: Falling back to LoadIcon(IDI_APPLICATION) for default icon.")
        hicon_fallback = 0
        try:
            hicon_fallback = win32gui.LoadIcon(0, win32con.IDI_APPLICATION)
            if hicon_fallback:
                temp_photo_fallback = hicon_to_photoimage(hicon_fallback, size)
                if temp_photo_fallback:
                    default_icon_photo = temp_photo_fallback
                    photo_images_ref.append(default_icon_photo)
                    print(f"DEBUG: Default icon created (fallback LoadIcon): {default_icon_photo}")
                else:
                    print("ERROR: Failed to convert fallback HICON (LoadIcon) to PhotoImage.")
                win32gui.DestroyIcon(hicon_fallback) # HICON из LoadIcon НУЖНО удалять
            else:
                 print("ERROR: LoadIcon(IDI_APPLICATION) failed.")
        except Exception as fallback_e:
            print(f"ERROR during fallback default icon creation (LoadIcon): {fallback_e}")
            if hicon_fallback:
                 try: win32gui.DestroyIcon(hicon_fallback)
                 except: pass

    # --- Фоллбэк на Pillow ---
    if not default_icon_photo:
        print("WARNING: Default icon creation failed completely. Creating Pillow fallback.")
        try:
            img = Image.new('RGBA', size, (200, 200, 200, 150)) # Серый квадрат
            default_icon_photo = ImageTk.PhotoImage(img)
            photo_images_ref.append(default_icon_photo)
        except Exception as pillow_e:
            print(f"ERROR creating Pillow fallback icon: {pillow_e}")
            default_icon_photo = None

    return default_icon_photo
# --- КОНЕЦ ИСПРАВЛЕННОЙ ФУНКЦИИ ---

def get_icon_for_executable(exe_path, size=ICON_SIZE):
    """Извлекает иконку из исполняемого файла и конвертирует в PhotoImage."""
    if not exe_path or not os.path.exists(exe_path):
        return None

    cached_icon = icon_cache.get(exe_path)
    if cached_icon is not None: return cached_icon
    if exe_path in icon_cache and cached_icon is None: return None

    hicon = 0
    photo_image = None

    try:
        large_icons, small_icons = win32gui.ExtractIconEx(exe_path, 0, 1)
        valid_small_icons = [ico for ico in small_icons if ico]
        valid_large_icons = [ico for ico in large_icons if ico]
        icons_to_destroy = []

        if valid_small_icons:
            hicon = valid_small_icons[0]
            icons_to_destroy = valid_small_icons[1:] + valid_large_icons
        elif valid_large_icons:
            hicon = valid_large_icons[0]
            icons_to_destroy = valid_large_icons[1:]
        else:
             icon_cache[exe_path] = None
             return None

        for ico in icons_to_destroy:
            try: win32gui.DestroyIcon(ico)
            except win32api.error: pass

        if not hicon:
            icon_cache[exe_path] = None
            return None

        photo_image = hicon_to_photoimage(hicon, size)

        if photo_image:
            icon_cache[exe_path] = photo_image
            return photo_image
        else:
            icon_cache[exe_path] = None
            return None

    except Exception as e:
        print(f"ERROR getting icon for {os.path.basename(exe_path)} ({exe_path}): {type(e).__name__} - {e}")
        icon_cache[exe_path] = None
        return None
    finally:
        if hicon:
            try: win32gui.DestroyIcon(hicon)
            except win32api.error: pass

def get_running_applications():
    """Возвращает список словарей с информацией о запущенных приложениях (окнах)."""
    apps = {}
    pids_processed = set()

    def enum_windows_callback(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd) or win32gui.GetWindowTextLength(hwnd) == 0:
            return True
        title = win32gui.GetWindowText(hwnd)
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == 0 or pid in pids_processed: return True
            process = psutil.Process(pid)
            if not process.is_running(): return True
            exe_path = None
            try: exe_path = process.exe()
            except (psutil.AccessDenied, FileNotFoundError): return True
            except Exception as pe:
                 print(f"Warning: Error getting process info for PID {pid}: {pe}")
                 return True
            if exe_path and pid not in apps:
                 apps[pid] = {'pid': pid, 'title': title, 'exe_path': exe_path}
                 pids_processed.add(pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied): pass
        except Exception as e:
             print(f"Error processing window (HWND: {hwnd}, Title: '{title}'): {type(e).__name__} - {e}")
        return True

    win32gui.EnumWindows(enum_windows_callback, None)
    return list(apps.values())

# --- Класс GUI приложения ---
class AppManager(tk.Tk):
    def __init__(self):
        super().__init__()
        if platform.system() != "Windows":
            self.withdraw(); messagebox.showerror("OS Error", "This script requires Windows.")
            self.destroy(); raise OSError("This script requires Windows.")
        self.title("Running Applications Monitor (Windows)")
        self.geometry("700x600")
        create_default_icon(ICON_SIZE) # Создаем дефолтную иконку
        self.setup_ui()
        self.after(100, self.refresh_list)

    def setup_ui(self):
        style = ttk.Style(); style.configure("Treeview", rowheight=ICON_SIZE[1] + 6)
        top_frame = ttk.Frame(self); top_frame.pack(pady=5, padx=10, fill='x')
        self.status_label = ttk.Label(top_frame, text="Loading...")
        self.status_label.pack(side=tk.LEFT, padx=(0, 10))
        refresh_button = ttk.Button(top_frame, text="Refresh List", command=self.refresh_list)
        refresh_button.pack(side=tk.RIGHT)
        self.tree = ttk.Treeview(self, columns=("name", "path"), show="tree headings")
        self.tree.heading("#0", text="Icon")
        self.tree.heading("name", text="Application Name / Window Title")
        self.tree.heading("path", text="Executable Path")
        self.tree.column("#0", width=ICON_SIZE[0] + 14, minwidth=ICON_SIZE[0] + 10, stretch=tk.NO, anchor='center')
        self.tree.column("name", width=300, anchor='w')
        self.tree.column("path", width=350, anchor='w')
        scrollbar_y = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scrollbar_x = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=scrollbar_y.set, xscrollcommand=scrollbar_x.set)
        scrollbar_y.pack(side="right", fill="y")
        scrollbar_x.pack(side="bottom", fill="x")
        self.tree.pack(expand=True, fill="both", padx=5, pady=(0, 0))

    def refresh_list(self):
        global photo_images_ref
        self.status_label.config(text="Refreshing..."); self.update_idletasks()
        for item in self.tree.get_children(): self.tree.delete(item)
        photo_images_ref = [p for p in photo_images_ref if p == default_icon_photo]
        try: apps = get_running_applications()
        except Exception as e:
             self.status_label.config(text=f"Error getting app list: {e}"); print(f"ERROR: {e}"); return
        apps.sort(key=lambda x: x['title'].lower())
        count = 0
        if not default_icon_photo: print("WARNING: Default icon is None!")
        for app_info in apps:
            exe_path = app_info['exe_path']; title = app_info['title']
            base_name = os.path.basename(exe_path)
            app_icon = get_icon_for_executable(exe_path, ICON_SIZE)
            final_icon = app_icon if app_icon else default_icon_photo
            if app_icon and app_icon != default_icon_photo:
                if app_icon not in photo_images_ref: photo_images_ref.append(app_icon)
            try:
                if final_icon: self.tree.insert("", tk.END, text='', image=final_icon, values=(title, exe_path))
                else: self.tree.insert("", tk.END, text='', values=(title, exe_path)) # Вставка без иконки
                count += 1
            except tk.TclError as e: print(f"ERROR inserting: {e}"); traceback.print_exc()
        self.status_label.config(text=f"Displayed {count} applications.")

# --- Запуск ---
if __name__ == "__main__":
    missing_deps = []
    try: import PIL
    except ImportError: missing_deps.append("Pillow")
    try: import psutil
    except ImportError: missing_deps.append("psutil")
    try: import win32gui; import win32file; from win32com.shell import shellcon
    except ImportError: missing_deps.append("pywin32")
    missing_deps = list(set(missing_deps))
    if missing_deps:
        msg = "Error: Missing libraries.\npip install " + " ".join(missing_deps)
        try: root = tk.Tk(); root.withdraw(); messagebox.showerror("Error", msg); root.destroy()
        except: print(msg)
        exit()
    try: app = AppManager(); app.mainloop()
    except OSError as e: print(f"OS Error: {e}")
    except Exception as e:
        print(f"Unexpected error: {type(e).__name__} - {e}"); traceback.print_exc()
        try: root = tk.Tk(); root.withdraw(); messagebox.showerror("Error", f"{e}"); root.destroy()
        except: pass