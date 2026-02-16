import tkinter as tk
from tkinter import ttk, messagebox, font
import os
import time
import threading
import ctypes
import logging
import subprocess
import win32gui
import win32con
import win32api
import psutil
import pystray
from PIL import Image, ImageTk
import sv_ttk

from modules.config import (
    CONFIG_FILE, LOG_FILE, MONITOR_CHECK_INTERVAL_MS, STATE_CHECK_INTERVAL_MS,
    UI_REFRESH_INTERVAL_MS, STATE_CHECK_TOLERANCE_PX, ICON_PATH, APP_TITLE,
    ICON_SIZE, load_config, save_config
)
from modules.utils import (
    setup_logging, get_windows_theme, set_title_bar_color, create_default_icon,
    get_icon_for_executable, default_icon_photo
)
from modules.window_logic import (
    get_hwnds_for_pid, get_visible_windows, get_monitors,
    apply_window_settings, restore_original_state
)

# Get logger (setup in utils/main)
logger = logging.getLogger("WindowManager")

try: script_dir = os.path.dirname(os.path.abspath(__file__))
except NameError: script_dir = os.getcwd()
# Adjust script_dir to point to root if we are in modules
if os.path.basename(script_dir) == "modules":
    script_dir = os.path.dirname(script_dir)


class WindowManagerApp(tk.Tk):
    def __init__(self, mutex_handle):
        super().__init__()
        self.mutex_handle = mutex_handle
        self.app_settings, self.config = load_config()
        
        self.title(APP_TITLE)
        self.current_theme = get_windows_theme()
        
        # Logging setup
        self.logging_enabled = tk.BooleanVar(value=self.app_settings.get("log_enabled", False))
        logger.setLevel(logging.INFO if self.logging_enabled.get() else logging.CRITICAL + 1)
        
        logger.info("="*20 + f" Initializing application ({APP_TITLE}) " + "="*20)
        logger.info(f"Theme: {self.current_theme}")

        # Set Window Icon (PNG support) with high-quality resampling
        try:
            icon_full_path = os.path.join(script_dir, ICON_PATH)
            if os.path.exists(icon_full_path):
                # Use PIL to load and resize for better quality
                original_image = Image.open(icon_full_path)
                icon_images = []
                # Create icons in standard Windows sizes
                for size in (16, 32, 48, 64, 128):
                    # Use LANCZOS for high-quality downscaling
                    resampled = original_image.resize((size, size), Image.Resampling.LANCZOS)
                    icon_images.append(ImageTk.PhotoImage(resampled))
                
                # Pass all sizes so Windows picks the best one for title bar, taskbar, etc.
                self.iconphoto(True, *icon_images)
                
                # Keep references to prevent garbage collection
                self._app_icons = icon_images 
                logger.info(f"Window icon set: {icon_full_path}")
            else:
                logger.warning(f"Window icon file not found: {icon_full_path}")
        except Exception as e:
             logger.exception(f"Error setting window icon: {e}")

        create_default_icon(ICON_SIZE)

        # State variables
        self.windows_list_cache = {}
        self.recent_pids = set()
        self.monitors = get_monitors()
        
        if not self.monitors:
            logger.critical("Monitors not found!")
            messagebox.showerror("Critical Error", "Monitors not found.")
            self._cleanup_and_exit()
            return

        self.selected_tree = None
        self.selected_identifier = None
        self.selected_hwnd = None
        self._current_selected_exe_path = None
        self.monitoring_enabled = tk.BooleanVar(value=True)
        self.monitor_thread = None
        self.stop_monitor_event = threading.Event()
        self.previous_pids_in_monitor = set()
        self.tray_icon = None
        self.icon_thread = None
        self._is_quitting = False
        self._last_state_check_time = 0
        self._ui_refresh_job_id = None
        self._sort_state = {}

        self.default_font = font.nametofont("TkDefaultFont")

        # Grid setup
        self.configure(padx=10, pady=10)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1) # Saved Apps
        self.rowconfigure(1, weight=1) # Notebook
        self.rowconfigure(3, weight=0) # Settings
        self.rowconfigure(5, weight=0) # Monitoring
        self.rowconfigure(6, weight=0) # Status

        icon_col_width = 70

        # --- UI Construction ---
        
        # 1. Saved Apps
        saved_frame = ttk.LabelFrame(self, text=" Saved Application Settings (All) ", padding=(10, 5, 10, 10))
        saved_frame.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        saved_frame.columnconfigure(0, weight=1); saved_frame.rowconfigure(0, weight=1)
        
        saved_cols = ("status", "exe", "borderless", "monitor")
        self.saved_apps_tree = ttk.Treeview(saved_frame, columns=saved_cols, show="headings tree", selectmode='browse', height=5)
        self.saved_apps_tree.heading("#0", text="*", anchor='center'); self.saved_apps_tree.column("#0", width=icon_col_width, minwidth=icon_col_width, anchor='center', stretch=tk.NO)
        self.saved_apps_tree.heading("status", text="Status", command=lambda: self.sort_treeview_column(self.saved_apps_tree, "status")); self.saved_apps_tree.column("status", width=120, anchor='center', stretch=tk.NO)
        self.saved_apps_tree.heading("exe", text="EXE", command=lambda: self.sort_treeview_column(self.saved_apps_tree, "exe")); self.saved_apps_tree.column("exe", width=200)
        self.saved_apps_tree.heading("borderless", text="Borderless", command=lambda: self.sort_treeview_column(self.saved_apps_tree, "borderless")); self.saved_apps_tree.column("borderless", width=90, anchor='center', stretch=tk.NO)
        self.saved_apps_tree.heading("monitor", text="Monitor", command=lambda: self.sort_treeview_column(self.saved_apps_tree, "monitor")); self.saved_apps_tree.column("monitor", width=180, anchor='center', stretch=tk.NO)
        self.saved_apps_tree.grid(row=0, column=0, sticky="nsew")
        
        saved_scrollbar = ttk.Scrollbar(saved_frame, orient=tk.VERTICAL, command=self.saved_apps_tree.yview)
        saved_scrollbar.grid(row=0, column=1, sticky="ns")
        self.saved_apps_tree.configure(yscrollcommand=saved_scrollbar.set)
        self.saved_apps_tree.bind("<<TreeviewSelect>>", lambda e: self.on_item_select(e, 'saved'))

        not_running_fg = 'gray75' if self.current_theme == 'dark' else 'gray50'
        running_fg = '#40c040' if self.current_theme == 'dark' else 'green'
        self.saved_apps_tree.tag_configure('running', foreground=running_fg)
        self.saved_apps_tree.tag_configure('not_running', foreground=not_running_fg)

        # 2. Notebook
        self.app_tabs_notebook = ttk.Notebook(self)
        self.app_tabs_notebook.grid(row=1, column=0, sticky="nsew", pady=(0, 8))
        
        recent_tab_frame = ttk.Frame(self.app_tabs_notebook, padding=(10, 5, 10, 10))
        recent_tab_frame.columnconfigure(0, weight=1); recent_tab_frame.rowconfigure(0, weight=1)
        self.app_tabs_notebook.add(recent_tab_frame, text=" Recently Launched (No Settings) ")
        
        recent_cols = ("title", "exe")
        self.recent_apps_tree = ttk.Treeview(recent_tab_frame, columns=recent_cols, show="headings tree", selectmode='browse', height=5)
        self.recent_apps_tree.heading("#0", text="*", anchor='center'); self.recent_apps_tree.column("#0", width=icon_col_width, minwidth=icon_col_width, anchor='center', stretch=tk.NO)
        self.recent_apps_tree.heading("title", text="Window Title", command=lambda: self.sort_treeview_column(self.recent_apps_tree, "title")); self.recent_apps_tree.column("title", width=450)
        self.recent_apps_tree.heading("exe", text="EXE", command=lambda: self.sort_treeview_column(self.recent_apps_tree, "exe")); self.recent_apps_tree.column("exe", width=150)
        self.recent_apps_tree.grid(row=0, column=0, sticky="nsew")
        
        recent_scrollbar = ttk.Scrollbar(recent_tab_frame, orient=tk.VERTICAL, command=self.recent_apps_tree.yview)
        recent_scrollbar.grid(row=0, column=1, sticky="ns")
        self.recent_apps_tree.configure(yscrollcommand=recent_scrollbar.set)
        self.recent_apps_tree.bind("<<TreeviewSelect>>", lambda e: self.on_item_select(e, 'recent'))

        running_tab_frame = ttk.Frame(self.app_tabs_notebook, padding=(10, 5, 10, 10))
        running_tab_frame.columnconfigure(0, weight=1); running_tab_frame.rowconfigure(0, weight=1)
        self.app_tabs_notebook.add(running_tab_frame, text=" Other Running (No Settings) ")
        
        self.running_apps_tree = ttk.Treeview(running_tab_frame, columns=recent_cols, show="headings tree", selectmode='browse', height=5)
        self.running_apps_tree.heading("#0", text="*", anchor='center'); self.running_apps_tree.column("#0", width=icon_col_width, minwidth=icon_col_width, anchor='center', stretch=tk.NO)
        self.running_apps_tree.heading("title", text="Window Title", command=lambda: self.sort_treeview_column(self.running_apps_tree, "title")); self.running_apps_tree.column("title", width=450)
        self.running_apps_tree.heading("exe", text="EXE", command=lambda: self.sort_treeview_column(self.running_apps_tree, "exe")); self.running_apps_tree.column("exe", width=150)
        self.running_apps_tree.grid(row=0, column=0, sticky="nsew")
        
        running_scrollbar = ttk.Scrollbar(running_tab_frame, orient=tk.VERTICAL, command=self.running_apps_tree.yview)
        running_scrollbar.grid(row=0, column=1, sticky="ns")
        self.running_apps_tree.configure(yscrollcommand=running_scrollbar.set)
        self.running_apps_tree.bind("<<TreeviewSelect>>", lambda e: self.on_item_select(e, 'running'))

        # 3. Settings
        settings_frame = ttk.LabelFrame(self, text=" Settings for Selected Application ", padding=(7, 10, 10, 10))
        settings_frame.grid(row=3, column=0, sticky="ew", pady=(0, 8)); settings_frame.columnconfigure(1, weight=1)

        text_container_height = int(self.default_font.metrics('linespace') * 5)
        text_container_frame = tk.Frame(settings_frame, height=text_container_height)
        text_container_frame.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(5, 8))
        text_container_frame.pack_propagate(False)

        self.selected_app_label = tk.Text(text_container_frame, wrap=tk.WORD, font=self.default_font, height=4, borderwidth=0, highlightthickness=0, state=tk.DISABLED)
        self.selected_app_label.pack(fill="both", expand=True, padx=5, pady=5)

        self.borderless_var = tk.BooleanVar()
        self.borderless_check = ttk.Checkbutton(settings_frame, text="Make window borderless", variable=self.borderless_var, state=tk.DISABLED, command=self.on_setting_change)
        self.borderless_check.grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 8))
        
        monitor_label = ttk.Label(settings_frame, text="Move to monitor:")
        monitor_label.grid(row=2, column=0, sticky="w", padx=(5, 5), pady=(5, 5))
        
        self.monitor_names = self.get_monitor_names()
        self.monitor_combobox = ttk.Combobox(settings_frame, values=self.monitor_names, state=tk.DISABLED, width=45)
        self.monitor_combobox.grid(row=2, column=1, sticky="ew", pady=(5, 5), padx=(0,10))
        if not self.monitors: self.monitor_combobox.current(0)
        self.monitor_combobox.bind("<<ComboboxSelected>>", self.on_setting_change)
        
        self.delete_button = ttk.Button(settings_frame, text="Delete Settings", command=self.delete_saved_setting, state=tk.DISABLED)
        self.delete_button.grid(row=2, column=2, sticky="e", pady=(5,5), padx=(0,0))

        # 4. Automation & Status
        monitor_log_frame = ttk.LabelFrame(self, text=" Automation & Settings ", padding=(7, 10, 10, 10))
        monitor_log_frame.grid(row=5, column=0, sticky="ew", pady=(0, 8))
        monitor_log_frame.columnconfigure(4, weight=1)

        self.monitor_check = ttk.Checkbutton(monitor_log_frame, text="Enable background monitoring", variable=self.monitoring_enabled, command=self.toggle_monitoring)
        self.monitor_check.pack(side=tk.LEFT, anchor='w', padx=(0, 15))

        self.log_check = ttk.Checkbutton(monitor_log_frame, text="Enable logging", variable=self.logging_enabled, command=self.toggle_logging)
        self.log_check.pack(side=tk.LEFT, anchor='w', padx=(0, 25))

        self.status_label = ttk.Label(self, text="Ready.", anchor='w', padding=(10, 5))
        self.status_label.grid(row=6, column=0, sticky="ew")

        # --- Initialization ---
        self.refresh_windows_list()
        if self.monitoring_enabled.get(): self.start_monitoring()
        self.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        self.setup_tray_icon()
        self.start_auto_refresh_ui()

        # --- Styles & Tags ---
        link_color = '#80CFFF' if self.current_theme == 'dark' else '#0066CC'
        link_font = self.default_font.copy(); link_font.configure(underline=True)
        self.selected_app_label.tag_configure("path_link", foreground=link_color, font=link_font)
        self.selected_app_label.tag_bind("path_link", "<Enter>", lambda e: self.selected_app_label.config(cursor="hand2"))
        self.selected_app_label.tag_bind("path_link", "<Leave>", lambda e: self.selected_app_label.config(cursor=""))
        self.selected_app_label.tag_bind("path_link", "<Button-1>", self._open_explorer_path)
        self.selected_app_label.tag_configure("normal", font=self.default_font)

        try:
            sv_ttk.set_theme(self.current_theme)
            style = ttk.Style(self)
            new_row_height = ICON_SIZE[1] + 16
            style.configure("Treeview", rowheight=new_row_height)
            self.after(50, self._apply_initial_title_bar)
        except Exception as e:
            logger.error(f"Failed to apply theme: {e}")

        self.clear_settings_panel()

    def get_monitor_names(self):
        names = []
        if self.monitors:
            for m in self.monitors:
                name = f"Monitor {m['index'] + 1} ({m['rect'][2]-m['rect'][0]}x{m['rect'][3]-m['rect'][1]})"
                if m['is_primary']: name += " (Primary)"
                names.append(name)
        else:
            names.append("No monitors found")
        return names

    def _apply_initial_title_bar(self):
        if self.current_theme == 'dark':
            hwnd = self.winfo_id()
            try:
                # 2 = GA_ROOT
                root_hwnd = ctypes.windll.user32.GetAncestor(hwnd, 2) 
                set_title_bar_color(root_hwnd if root_hwnd else hwnd, True)
            except Exception: pass

    def sort_treeview_column(self, tree, col_name, preserve_direction=False):
        if self._is_quitting: return
        tree_id = str(tree)
        current_sort_col, current_reverse = self._sort_state.get(tree_id, (None, False))
        reverse = current_reverse
        if not preserve_direction:
            if current_sort_col == col_name: reverse = not current_reverse
            else: reverse = False
        try:
            items = tree.get_children('')
            if not items: return
            data_list = []
            try: col_index = tree['columns'].index(col_name)
            except ValueError: return
            
            for item_id in items:
                values = tree.item(item_id, 'values')
                if col_name == "status":
                    sort_key = 0 if values[col_index] == "Running" else 1
                elif col_index < len(values):
                    sort_key = values[col_index]
                    if isinstance(sort_key, str): sort_key = sort_key.lower()
                else: continue
                data_list.append((sort_key, item_id))
            
            data_list.sort(key=lambda x: x[0], reverse=reverse)
            for index, (sort_key, item_id) in enumerate(data_list): tree.move(item_id, '', index)
            self._sort_state[tree_id] = (col_name, reverse)
            
            for c in tree['columns']:
                current_text = tree.heading(c, 'text').replace(' \u25B2', '').replace(' \u25BC', '')
                if c == col_name:
                    arrow = ' \u25BC' if reverse else ' \u25B2'
                    tree.heading(c, text=current_text + arrow)
                else:
                    tree.heading(c, text=current_text)
        except Exception: pass

    def toggle_logging(self):
        new_state = self.logging_enabled.get()
        self.app_settings["log_enabled"] = new_state
        if new_state:
            logger.setLevel(logging.INFO); self.update_status("Logging enabled.")
        else:
            self.update_status("Logging disabled."); logger.setLevel(logging.CRITICAL + 1)
        save_config(self.app_settings, self.config)

    def update_status(self, text):
        if not self._is_quitting:
            logger.info(f"Status: {text}")
            if hasattr(self, 'status_label') and self.status_label.winfo_exists():
                try: self.status_label.config(text=text)
                except tk.TclError: pass

    def hide_to_tray(self):
        if self._is_quitting: return
        if self.tray_icon and self.tray_icon.visible:
            self.withdraw(); self.update_status("Minimized to tray.")
        else:
            self.quit_application()

    def show_from_tray(self):
        if self._is_quitting: return
        self.update_status("Restored from tray.")
        self.after(0, self.deiconify); self.after(100, self.lift); self.after(200, self.focus_force)

    def toggle_window(self, icon=None, item=None):
        if self._is_quitting: return
        self.after(0, self._check_and_toggle_window_state)

    def _check_and_toggle_window_state(self):
        if self.state() == 'withdrawn': self.show_from_tray()
        else: self.hide_to_tray()

    def quit_application(self, icon=None, item=None):
        if self._is_quitting: return
        self._is_quitting = True
        self.update_status("Exiting...")
        self.stop_auto_refresh_ui()
        if self.tray_icon:
            try: self.tray_icon.stop()
            except Exception: pass
        self.after(50, self._perform_safe_quit)

    def _perform_safe_quit(self):
        self.stop_monitoring()
        if self.monitor_thread and self.monitor_thread.is_alive():
            self.monitor_thread.join(0.5)
        save_config(self.app_settings, self.config)
        
        if self.mutex_handle:
            try: win32api.CloseHandle(self.mutex_handle)
            except Exception: pass
        try: self.destroy()
        except tk.TclError: pass

    def setup_tray_icon(self):
        try:
            icon_full_path = os.path.join(script_dir, ICON_PATH)
            if not os.path.exists(icon_full_path):
                raise FileNotFoundError(f"Icon not found: {icon_full_path}")
            icon_image = Image.open(icon_full_path)
        except Exception as e:
            logger.error(f"Error loading tray icon: {e}")
            self.tray_icon = None; return

        menu = (
            pystray.MenuItem("Show / Hide", self.toggle_window, default=True),
            pystray.MenuItem("Exit", self.quit_application)
        )
        self.tray_icon = pystray.Icon("window_manager", icon_image, APP_TITLE, menu)

        def run_icon(icon_obj):
            try: icon_obj.run()
            except Exception as e: logger.error(f"Tray error: {e}")

        self.icon_thread = threading.Thread(target=run_icon, args=(self.tray_icon,), daemon=True)
        self.icon_thread.start()
        self.update_status("Tray icon active.")

    def start_auto_refresh_ui(self):
        self.stop_auto_refresh_ui()
        self.auto_refresh_ui()

    def stop_auto_refresh_ui(self):
        if self._ui_refresh_job_id:
            self.after_cancel(self._ui_refresh_job_id)
            self._ui_refresh_job_id = None

    def auto_refresh_ui(self):
        if self._is_quitting: return
        self.refresh_windows_list()
        
        # Re-apply sorting
        for tree_widget in [self.saved_apps_tree, self.recent_apps_tree, self.running_apps_tree]:
            tree_id = str(tree_widget)
            if tree_id in self._sort_state:
                col, rev = self._sort_state[tree_id]
                self.sort_treeview_column(tree_widget, col, preserve_direction=True)
                
        self._ui_refresh_job_id = self.after(UI_REFRESH_INTERVAL_MS, self.auto_refresh_ui)

    def refresh_windows_list(self):
        if self._is_quitting: return
        if self.state() == 'withdrawn': return

        current_selection_id = self.selected_identifier
        current_selection_tree = self.selected_tree
        
        running_windows_list = get_visible_windows()
        self.windows_list_cache = {win['hwnd']: win for win in running_windows_list}
        running_exe_paths = {win['exe'] for win in running_windows_list if win.get('exe')}

        # Saved Apps Tree
        if self.saved_apps_tree.winfo_exists():
            current_saved_ids = set(self.saved_apps_tree.get_children())
            config_exe_paths = set(self.config.keys())
            
            ids_to_remove = current_saved_ids - config_exe_paths
            ids_to_add = config_exe_paths - current_saved_ids
            ids_to_update = current_saved_ids & config_exe_paths

            for exe_path in ids_to_remove:
                try: self.saved_apps_tree.delete(exe_path)
                except tk.TclError: pass
            
            def get_item_values(exe_path):
                settings = self.config[exe_path]
                is_running = exe_path in running_exe_paths
                status_str = "Running" if is_running else "Not Running"
                tag = 'running' if is_running else 'not_running'
                borderless_str = "+" if settings.get("borderless", False) else ""
                monitor_index = settings.get("monitor_index", -1)
                if 0 <= monitor_index < len(self.monitors):
                    m = self.monitors[monitor_index]
                    monitor_str = f"Monitor {monitor_index + 1} ({m['rect'][2]-m['rect'][0]}x{m['rect'][3]-m['rect'][1]})"
                else:
                    monitor_str = f"Unknown ({monitor_index})"
                return (status_str, os.path.basename(exe_path), borderless_str, monitor_str), tag

            for exe_path in ids_to_add:
                values, tag = get_item_values(exe_path)
                app_icon = get_icon_for_executable(exe_path, ICON_SIZE)
                try: self.saved_apps_tree.insert("", tk.END, text='', iid=exe_path, image=app_icon, values=values, tags=(tag,))
                except tk.TclError: pass
            
            for exe_path in ids_to_update:
                values, tag = get_item_values(exe_path)
                app_icon = get_icon_for_executable(exe_path, ICON_SIZE)
                try: self.saved_apps_tree.item(exe_path, image=app_icon, values=values, tags=(tag,))
                except tk.TclError: pass

        # Recent/Running Trees
        target_recent_hwnds = set()
        target_running_hwnds = set()
        
        for hwnd, win_info in self.windows_list_cache.items():
            exe_path = win_info.get('exe')
            pid = win_info.get('pid')
            if not exe_path or pid is None: continue
            if exe_path not in self.config:
                if pid in self.recent_pids: target_recent_hwnds.add(hwnd)
                else: target_running_hwnds.add(hwnd)

        def update_simple_tree(tree, target_hwnds):
            if not tree.winfo_exists(): return
            current_hwnds = set(int(iid) for iid in tree.get_children() if iid.isdigit())
            to_remove = current_hwnds - target_hwnds
            to_add = target_hwnds - current_hwnds
            
            for hwnd in to_remove:
                try: tree.delete(str(hwnd))
                except tk.TclError: pass
            
            for hwnd in to_add:
                win_info = self.windows_list_cache.get(hwnd)
                if win_info:
                    values = (win_info.get('title', "No Title"), os.path.basename(win_info.get('exe', '')))
                    app_icon = get_icon_for_executable(win_info.get('exe'), ICON_SIZE)
                    try: tree.insert("", tk.END, text='', iid=str(hwnd), image=app_icon, values=values)
                    except tk.TclError: pass

        update_simple_tree(self.recent_apps_tree, target_recent_hwnds)
        update_simple_tree(self.running_apps_tree, target_running_hwnds)
        
        # Restore selection
        if current_selection_id and current_selection_tree:
             restore_target = None
             if current_selection_tree == 'saved': restore_target = self.saved_apps_tree
             elif current_selection_tree == 'recent': restore_target = self.recent_apps_tree
             elif current_selection_tree == 'running': restore_target = self.running_apps_tree
             
             if restore_target and restore_target.exists(current_selection_id):
                 try: restore_target.selection_set(current_selection_id); restore_target.focus(current_selection_id)
                 except Exception: pass

    def on_item_select(self, event=None, tree_identifier=None):
        if self._is_quitting: return
        trees = {'saved': self.saved_apps_tree, 'recent': self.recent_apps_tree, 'running': self.running_apps_tree}
        selected_tree_widget = trees.get(tree_identifier)
        
        if not selected_tree_widget:
            return

        for id, tree in trees.items():
            if id != tree_identifier and tree.winfo_exists():
                if tree.selection(): tree.selection_remove(tree.selection())

        selection = selected_tree_widget.selection()
        if selection:
            selected_iid = selection[0]
            if self.selected_identifier != selected_iid or self.selected_tree != tree_identifier:
                self.selected_tree = tree_identifier
                self.selected_identifier = selected_iid
                self.selected_hwnd = None
                self._current_selected_exe_path = None
                
                exe_path = None
                title = "N/A"
                is_saved = (tree_identifier == 'saved')
                is_running = False

                if is_saved:
                    exe_path = selected_iid
                    for hwnd, info in self.windows_list_cache.items():
                        if info.get('exe') == exe_path:
                            title = info.get('title', os.path.basename(exe_path))
                            self.selected_hwnd = hwnd
                            is_running = True; break
                    if not is_running: title = os.path.basename(exe_path)
                else:
                    try: self.selected_hwnd = int(selected_iid)
                    except ValueError: return
                    info = self.windows_list_cache.get(self.selected_hwnd)
                    if not info: return
                    exe_path = info.get('exe')
                    title = info.get('title', "No Title")
                    is_running = True

                self._update_settings_panel(exe_path, title, is_saved, is_running)

    def clear_settings_panel(self):
        self.selected_tree = None; self.selected_identifier = None; self.selected_hwnd = None; self._current_selected_exe_path = None
        if hasattr(self, 'selected_app_label') and self.selected_app_label.winfo_exists():
            self.selected_app_label.config(state=tk.NORMAL, cursor="")
            self.selected_app_label.delete('1.0', tk.END)
            self.selected_app_label.insert('1.0', "Application: not selected", "normal")
            self.selected_app_label.config(state=tk.DISABLED)
        
        self.borderless_check.config(state=tk.DISABLED); self.borderless_var.set(False)
        self.monitor_combobox.config(state=tk.DISABLED); self.monitor_combobox.set('')
        self.delete_button.config(state=tk.DISABLED)

    def _update_settings_panel(self, exe_path, title, is_saved, is_running):
        self._current_selected_exe_path = exe_path
        if hasattr(self, 'selected_app_label') and self.selected_app_label.winfo_exists():
            self.selected_app_label.config(state=tk.NORMAL, cursor="")
            self.selected_app_label.delete('1.0', tk.END)
            
            if exe_path:
                status = "(running)" if is_running else "(not running)"
                self.selected_app_label.insert(tk.END, f"Application: {os.path.basename(exe_path)} {status}\n", "normal")
                self.selected_app_label.insert(tk.END, f"Title: {title}\n\n", "normal")
                self.selected_app_label.insert(tk.END, f"Path: {exe_path}", "path_link")
            else:
                 self.selected_app_label.insert(tk.END, f"Application: {title} (No EXE info)\n", "normal")
            self.selected_app_label.config(state=tk.DISABLED)

        self.borderless_check.config(state=tk.NORMAL)
        self.monitor_names = self.get_monitor_names()
        self.monitor_combobox.config(values=self.monitor_names, state="readonly")
        
        if exe_path and exe_path in self.config:
            self.borderless_var.set(self.config[exe_path].get("borderless", False))
            idx = self.config[exe_path].get("monitor_index", -1)
            if 0 <= idx < len(self.monitor_names): self.monitor_combobox.current(idx)
            else: self.monitor_combobox.set('')
        else:
            self.borderless_var.set(False); self.monitor_combobox.set('')
            
        self.delete_button.config(state=tk.NORMAL if is_saved else tk.DISABLED)

    def _open_explorer_path(self, event=None):
        if self._is_quitting or not self._current_selected_exe_path: return
        exe = self._current_selected_exe_path
        if not os.path.isfile(exe): return
        try: subprocess.Popen(f'explorer /select,"{exe}"')
        except Exception: pass

    def on_setting_change(self, event=None):
        if self._is_quitting or not self.selected_identifier: return
        
        can_apply = self.monitor_combobox.current() != -1
        self.delete_button.config(state=tk.NORMAL if self.selected_tree == 'saved' else tk.DISABLED)

        if can_apply:
            exe_path = self._current_selected_exe_path
            if not exe_path: return
            
            saved = self._auto_save_current_settings(exe_path)
            if saved and self.selected_hwnd and win32gui.IsWindow(self.selected_hwnd):
                conf = self.config[exe_path]
                monitor_idx = conf.get("monitor_index", -1)
                if 0 <= monitor_idx < len(self.monitors):
                    rect = self.monitors[monitor_idx]['rect']
                    success, changed = apply_window_settings(
                        self.selected_hwnd, conf.get("borderless", False), 
                        rect, exe_path, self.config
                    )
                    if changed: save_config(self.app_settings, self.config)
                    
                    if success: self.update_status(f"Settings applied to {os.path.basename(exe_path)}")
                    else: messagebox.showerror("Error", f"Could not apply settings to {os.path.basename(exe_path)}")

    def _auto_save_current_settings(self, exe_path):
        monitor_index = self.monitor_combobox.current()
        if monitor_index == -1: return False
        
        new_settings = {
            "borderless": self.borderless_var.get(),
            "monitor_index": monitor_index
        }
        
        current_entry = self.config.get(exe_path, {})
        # Only compare relevant keys
        existing_settings = {k: v for k, v in current_entry.items() if k in new_settings}
        
        if existing_settings == new_settings: return True
        
        current_entry.update(new_settings)
        
        # Save initial state if new entry and window is active
        if "original_state" not in current_entry and self.selected_hwnd and win32gui.IsWindow(self.selected_hwnd):
            try:
                style = win32gui.GetWindowLong(self.selected_hwnd, win32con.GWL_STYLE)
                rect = win32gui.GetWindowRect(self.selected_hwnd)
                current_entry["original_state"] = {"style": style, "rect": list(rect)}
            except Exception: pass

        self.config[exe_path] = current_entry
        save_config(self.app_settings, self.config)
        self.update_status(f"Settings saved for {os.path.basename(exe_path)}")
        self.after(150, self.refresh_windows_list)
        return True

    def delete_saved_setting(self):
        if self._is_quitting or self.selected_tree != 'saved': return
        exe_path = self.selected_identifier
        if not exe_path: return
        
        msg = f"Delete settings for {os.path.basename(exe_path)}?"
        if messagebox.askyesno("Confirm Deletion", msg):
            hwnd_to_restore = None
            for hwnd, info in self.windows_list_cache.items():
                if info.get('exe') == exe_path: hwnd_to_restore = hwnd; break
            
            if hwnd_to_restore:
                orig = self.config[exe_path].get("original_state")
                if orig: restore_original_state(hwnd_to_restore, orig)
            
            del self.config[exe_path]
            save_config(self.app_settings, self.config)
            self.update_status(f"Deleted settings for {os.path.basename(exe_path)}")
            self.clear_settings_panel()
            self.after(150, self.refresh_windows_list)

    def toggle_monitoring(self):
        if self.monitoring_enabled.get(): self.start_monitoring()
        else: self.stop_monitoring()

    def start_monitoring(self):
        if self.monitor_thread and self.monitor_thread.is_alive(): return
        self.stop_monitor_event.clear()
        self._last_state_check_time = 0
        
        # Initialize previous_pids with current processes to avoid marking everything as 'new'
        try:
            self.previous_pids_in_monitor = set(p.info['pid'] for p in psutil.process_iter(['pid']) if p.info['pid'] is not None)
        except Exception as e:
            logger.error(f"Error initializing PIDs: {e}")
            self.previous_pids_in_monitor = set()
            
        self.recent_pids = set() # Reset recent list on start

        self.monitor_thread = threading.Thread(target=self.monitor_loop, daemon=True)
        self.monitor_thread.start()
        self.update_status("Background monitoring started.")

    def stop_monitoring(self):
        if self.monitor_thread and self.monitor_thread.is_alive():
            self.stop_monitor_event.set()
            self.update_status("Stopping monitoring...")

    def monitor_loop(self):
        applied_session_pids = set()
        while not self.stop_monitor_event.is_set():
            start_time = time.time()
            check_state = (start_time - self._last_state_check_time) * 1000 >= STATE_CHECK_INTERVAL_MS
            if check_state: self._last_state_check_time = start_time
            
            try:
                current_pids = set(); pid_map = {}
                for proc in psutil.process_iter(['pid', 'exe']):
                    try:
                        if proc.info['exe']:
                            pid = proc.info['pid']
                            current_pids.add(pid)
                            pid_map[pid] = proc.info['exe']
                    except (psutil.NoSuchProcess, psutil.AccessDenied): continue
                
                new_pids = current_pids - self.previous_pids_in_monitor
                if new_pids: self.recent_pids.update(new_pids)

                for pid in current_pids:
                    if self.stop_monitor_event.is_set(): break
                    exe = pid_map.get(pid)
                    if exe and exe in self.config:
                        conf = self.config[exe]
                        monitor_idx = conf.get("monitor_index", -1)
                        if not (0 <= monitor_idx < len(self.monitors)): continue
                        
                        rect = self.monitors[monitor_idx]['rect']
                        borderless = conf.get("borderless", False)
                        
                        # Initial Apply
                        if pid not in applied_session_pids:
                            time.sleep(0.5)
                            hwnds = get_hwnds_for_pid(pid)
                            for h in hwnds:
                                if win32gui.IsWindowVisible(h):
                                    success, changed = apply_window_settings(h, borderless, rect, exe, self.config)
                                    if changed: save_config(self.app_settings, self.config)
                                    if success: 
                                        self.after(0, self.update_status, f"Auto-applied to {os.path.basename(exe)}")
                                        break
                            applied_session_pids.add(pid)
                        
                        # State Check
                        if check_state:
                            hwnds = get_hwnds_for_pid(pid)
                            if not hwnds: continue
                            h = hwnds[0]
                            if not win32gui.IsWindowVisible(h): continue
                            
                            try:
                                style = win32gui.GetWindowLong(h, win32con.GWL_STYLE)
                                cur_rect = win32gui.GetWindowRect(h)
                                
                                is_borderless = (style & win32con.WS_POPUP) and not (style & win32con.WS_CAPTION)
                                style_ok = (borderless == is_borderless)
                                
                                pos_ok = all(abs(cur_rect[i] - rect[i]) <= STATE_CHECK_TOLERANCE_PX for i in range(4))
                                
                                if not style_ok or not pos_ok:
                                    success, changed = apply_window_settings(h, borderless, rect, exe, self.config)
                                    if changed: save_config(self.app_settings, self.config)
                                    if success: self.after(0, self.update_status, f"State restored for {os.path.basename(exe)}")
                            except Exception: pass
                            
            except Exception as e: logger.error(f"Monitor loop error: {e}")
            
            self.previous_pids_in_monitor = current_pids
            elapsed = (time.time() - start_time) * 1000
            wait = max(0, MONITOR_CHECK_INTERVAL_MS - elapsed) / 1000.0
            self.stop_monitor_event.wait(wait)

    def _cleanup_and_exit(self):
        self.quit_application()
