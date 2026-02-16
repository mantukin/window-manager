import json
import os
import logging
import logging.handlers

# --- Global Constants ---
CONFIG_FILE = "window_manager_config.json"
LOG_FILE = "window_manager.log"
MONITOR_CHECK_INTERVAL_MS = 3000
STATE_CHECK_INTERVAL_MS = 5000
UI_REFRESH_INTERVAL_MS = 6000
STATE_CHECK_TOLERANCE_PX = 5
ICON_PATH = "icon128.png"  # Updated to use the new PNG icon
APP_TITLE = "Window Manager v1.4"
MUTEX_NAME = "{BorderlessMover_App_Mutex_GUID_8A4B9C2D-F3E1-4B7A-8D0E-1C9F5A3B7D6E}"
ICON_SIZE = (18, 18)

logger = logging.getLogger("WindowManager")

def load_config():
    """Loads application settings and window configurations from the JSON file."""
    # Default settings
    app_settings = {
        "log_enabled": False
    }
    window_configs = {}

    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)

            # Load application settings
            loaded_app_settings = data.get("__app_settings__", {})

            # Load log_enabled
            if isinstance(loaded_app_settings.get("log_enabled"), bool):
                app_settings["log_enabled"] = loaded_app_settings["log_enabled"]
            else:
                logger.warning("Config key 'log_enabled' not found or invalid. Using default.")

            # Load window configurations
            for key, value in data.items():
                if key == "__app_settings__": continue # Skip app settings key

                # Validate basic window config structure
                if isinstance(value, dict) and \
                   isinstance(value.get("borderless"), bool) and \
                   isinstance(value.get("monitor_index"), int):

                    # Validate (but don't require) original_state
                    original_state = value.get("original_state")
                    valid_original_state = False
                    if isinstance(original_state, dict) and \
                       isinstance(original_state.get("style"), int) and \
                       isinstance(original_state.get("rect"), list) and \
                       len(original_state["rect"]) == 4 and \
                       all(isinstance(n, int) for n in original_state["rect"]):
                        valid_original_state = True
                    elif original_state is not None: # If original_state exists but is invalid
                        logger.warning(f"Invalid 'original_state' data in config for window '{key}'. It will be ignored.")
                        value.pop("original_state", None) # Remove invalid data

                    window_configs[key] = value # Add valid or cleaned entry
                    if valid_original_state:
                         logger.debug(f"Loaded original_state for '{key}'.")
                else:
                    logger.warning(f"Invalid main entry in config for window '{key}'.")

            logger.info(f"Config loaded. Settings: {app_settings}. Windows: {len(window_configs)}.")

        except json.JSONDecodeError:
            logger.error(f"JSON error in '{CONFIG_FILE}'. Using default settings.")
            app_settings = {"log_enabled": False}
            window_configs = {}
        except Exception:
            logger.exception(f"Error loading '{CONFIG_FILE}'. Using default settings.")
            app_settings = {"log_enabled": False}
            window_configs = {}
    else:
        logger.info(f"File '{CONFIG_FILE}' not found. Using default settings.")
        app_settings = {"log_enabled": False}
        window_configs = {}

    return app_settings, window_configs

def save_config(app_settings, window_configs):
    """Saves application settings and window configurations to the JSON file."""
    # Validate app_settings before saving
    validated_app_settings = {
        "log_enabled": app_settings.get("log_enabled", False)
    }
    if not isinstance(validated_app_settings["log_enabled"], bool):
        logger.warning("Invalid 'log_enabled' type in app_settings before saving. Using default False.")
        validated_app_settings["log_enabled"] = False

    data_to_save = {"__app_settings__": validated_app_settings}
    valid_window_configs = {}

    # Validate each window config before saving
    for key, value in window_configs.items():
        if isinstance(value, dict) and \
           isinstance(value.get("borderless"), bool) and \
           isinstance(value.get("monitor_index"), int):
            original_state = value.get("original_state")
            # If original_state is present, it must be valid
            if original_state is not None:
                if not (isinstance(original_state, dict) and \
                        isinstance(original_state.get("style"), int) and \
                        isinstance(original_state.get("rect"), list) and \
                        len(original_state["rect"]) == 4 and \
                        all(isinstance(n, int) for n in original_state["rect"])):
                    logger.warning(f"Detected invalid 'original_state' data for '{key}' before saving. It will NOT be saved.")
                    # Create a copy without original_state for saving
                    value_copy = value.copy()
                    value_copy.pop("original_state", None)
                    valid_window_configs[key] = value_copy
                else:
                    # original_state is valid, save as is
                    valid_window_configs[key] = value
            else:
                 # original_state is absent, save as is
                 valid_window_configs[key] = value
        else:
            # Entry doesn't match basic structure
            logger.warning(f"Detected invalid entry for '{key}' before saving. It will NOT be saved.")

    data_to_save.update(valid_window_configs)
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(data_to_save, f, indent=4, ensure_ascii=False)
        logger.info(f"Config saved ({len(valid_window_configs)} windows, settings: {validated_app_settings}).")
    except Exception:
        logger.exception(f"Error saving '{CONFIG_FILE}'.")
