<div align="center">
  <img src="icon128.png" alt="App Icon" width="128" height="128" />

  <h1>Window Manager</h1>
  
  **A utility for managing application windows, monitors, and borderless mode.**
  
  [![Python](https://img.shields.io/badge/Python-3.10+-blue?style=flat&logo=python&logoColor=white)](https://www.python.org/)
  [![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?style=flat&logo=windows&logoColor=white)](https://www.microsoft.com/windows)
  [![License](https://img.shields.io/badge/License-MIT-green?style=flat)](LICENSE)
</div>

---

<br>

<div align="center">
  <img src="showcase/screenshot.jpg" alt="Window Manager Interface" width="800" />
</div>

## 🚀 Description

**Window Manager** (formerly Borderless Mover) is a powerful tool for automatically managing application and game windows on Windows. It allows you to remove window borders (Borderless Windowed Mode), automatically move windows to a specific monitor, and remember these settings for each application.

## ✨ Features

*   🖥️ **Monitor Management:** Automatically moves application windows to a selected monitor upon launch.
*   🖼️ **Borderless Mode:** Forces borderless windowed mode for games and applications.
*   💾 **Auto-Save:** Remembers settings for each EXE file (position, monitor, window style).
*   🔄 **Background Monitoring:** Automatically applies saved settings as soon as the application starts.
*   🔙 **State Restoration:** Can restore the original window state when the application is closed or settings are deleted.
*   📥 **System Tray:** Runs in the background and minimizes to the system tray (notification area).
*   🎨 **Modern UI:** Clean and modern interface with dark/light theme support (using `sv_ttk`).
*   📝 **Logging:** Detailed logging capability for troubleshooting and debugging.

## 🛠️ Installation

### Option 1: Standalone EXE (Recommended)
Download the latest `BorderlessManager.exe` from the [Releases](https://github.com/mantukin/window-manager/releases) section.
Just run the executable; no installation is required.

### Option 2: Run from Source
You will need [Python 3.10+](https://www.python.org/downloads/) installed.

1.  Clone the repository:
    ```bash
    git clone https://github.com/mantukin/window-manager.git
    cd window-manager
    ```

2.  Install dependencies:
    ```bash
    pip install -r requirements.txt
    ```

3.  Run the application:
    ```bash
    python main.py
    ```

## 📦 Building executable

If you want to build the EXE yourself, use `PyInstaller`:

```bash
pyinstaller --noconfirm --clean --onefile --windowed --name "BorderlessManager" --icon "icon128.png" --add-data "icon128.png;." --collect-all "sv_ttk" main.py
```

## 🤝 Contributing

Contributions are welcome! Feel free to open issues or submit pull requests.

## 📜 License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.
