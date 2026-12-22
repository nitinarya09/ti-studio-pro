# -*- coding: utf-8 -*-
"""
TI Studio Pro — pywebview Entry Point
Launches the application in a native window with HTML/CSS/JS frontend.
"""
import os
import sys
import json
import shutil
import warnings

# Suppress noisy openpyxl style warnings (e.g. Invalid ifmt value)
warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")

if getattr(sys, 'frozen', False):
    BASE_DIR = sys._MEIPASS
    EXE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    
    # Safe stdout/stderr fallback for PyInstaller windowed mode
    class _SafeStream:
        def __init__(self, log_file=None):
            self._log_file = log_file

        def write(self, text):
            if not text:
                return
            if self._log_file:
                try:
                    with open(self._log_file, "a", encoding="utf-8", errors="replace") as f:
                        f.write(text)
                except Exception:
                    pass

        def flush(self):
            pass

    _log_path = os.path.join(EXE_DIR, "ti_studio_pro.log")
    if sys.stdout is None or not hasattr(sys.stdout, "write"):
        sys.stdout = _SafeStream(_log_path)
    if sys.stderr is None or not hasattr(sys.stderr, "write"):
        sys.stderr = _SafeStream(_log_path)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    EXE_DIR = BASE_DIR

SETTINGS_FILE = os.path.join(EXE_DIR, "settings.json")
WEB_DIR = os.path.join(BASE_DIR, "web")


def load_settings():
    defaults = {
        "theme": "Dark",
        "username": "",
        "downloader_folder": "",
    }
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            merged = {**defaults, **data}
            
            # Sanitize alien Windows user profile paths
            if sys.platform == "win32":
                user_prof = os.path.normpath(os.environ.get("USERPROFILE", os.path.expanduser("~"))).lower()
                sys_users = os.path.normpath(os.path.join(os.environ.get("SystemDrive", "C:"), os.sep, "Users")).lower()
                for k in ["downloader_folder", "storage_root"]:
                    val = str(merged.get(k, "") or "").strip()
                    if val:
                        norm_v = os.path.normpath(val).lower()
                        if norm_v.startswith(sys_users) and not norm_v.startswith(user_prof):
                            merged[k] = ""
                            
            return merged
        except Exception as e:
            try:
                backup = SETTINGS_FILE + ".corrupt"
                shutil.copy2(SETTINGS_FILE, backup)
                print(f"[WARNING] settings.json could not be read ({e}). "
                      f"A copy was saved to {backup}. Default settings are being used.")
            except Exception as backup_err:
                print(f"[WARNING] settings.json could not be read ({e}) and could not be backed up "
                      f"({backup_err}). Default settings are being used.")
            try:
                with open(SETTINGS_FILE + ".load_error.txt", "w", encoding="utf-8") as ef:
                    ef.write(str(e))
            except Exception:
                pass
    return defaults


def save_settings(data):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
    except Exception as e:
        print(f"Error saving settings: {e}")


def main():
    # Setup paths & heavy imports (source/dev mode only; frozen builds use PYZ.pyz)
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, BASE_DIR)
        sys.path.insert(0, os.path.join(BASE_DIR, "POL Analyser"))
        sys.path.insert(0, os.path.join(BASE_DIR, "POL Downloader"))
        sys.path.insert(0, os.path.join(BASE_DIR, "PayRoll Analyser"))

    if getattr(sys, 'frozen', False):
        bundled_pw = os.path.join(sys._MEIPASS, 'ms-playwright')
        if os.path.exists(bundled_pw):
            os.environ['PLAYWRIGHT_BROWSERS_PATH'] = bundled_pw

    import webview
    from api import TIStudioAPI

    settings = load_settings()
    api = TIStudioAPI(settings, BASE_DIR)

    icon_path = os.path.join(BASE_DIR, "Icon.ico")
    if not os.path.exists(icon_path):
        icon_path = os.path.join(EXE_DIR, "Icon.ico")

    window = webview.create_window(
        "TI Studio Pro v3.5.2",
        url=os.path.join(WEB_DIR, "index.html"),
        js_api=api,
        width=1200,
        height=680,
        min_size=(900, 520),
        confirm_close=True,
    )

    def on_loaded():
        api.set_window(window)
        window.maximize()
        window.evaluate_js(
            f"if(typeof onSettingsLoaded==='function')onSettingsLoaded({json.dumps(settings)})"
        )

    window.events.loaded += on_loaded

    _shutdown_done = [False]

    def on_closed():
        if _shutdown_done[0]:
            return
        _shutdown_done[0] = True
        try:
            from services.voucher_session_manager import cleanup_active_sessions_on_exit
            cleanup_active_sessions_on_exit(getattr(api, "pol", None), getattr(api, "epay", None))
        except Exception:
            pass

    window.events.closed += on_closed

    try:
        webview.start(debug=False, http_server=True, icon=icon_path if os.path.exists(icon_path) else None)
    finally:
        on_closed()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    main()
