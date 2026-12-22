#!/usr/bin/env python3
"""
Launcher controller for the IFMIS Voucher Downloader GUI.
Loads pywebview, binds the API wrapper interface, and spins up background scraper tasks.
"""

import os
import sys
import json
import threading
import webview

# Ensure the VouD directory is in python module search path
VOUD_DIR = os.path.dirname(os.path.abspath(__file__))
if VOUD_DIR not in sys.path:
    sys.path.insert(0, VOUD_DIR)

CONFIG_FILE = os.path.join(VOUD_DIR, "config.json")

class ScraperApi:
    def __init__(self):
        self.scraping_thread = None
        self.stop_event = threading.Event()

    def select_excel_file(self):
        """Native file selector dialog for choosing the input Excel spreadsheet."""
        active_win = webview.active_window()
        if not active_win:
            return None
        file_types = ('Excel Files (*.xlsx;*.xls)', 'CSV Files (*.csv)', 'All Files (*.*)')
        result = active_win.create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=False,
            file_types=file_types
        )
        return result[0] if result else None

    def select_download_dir(self):
        """Native folder dialog for selecting the target download directory."""
        active_win = webview.active_window()
        if not active_win:
            return None
        result = active_win.create_file_dialog(webview.FOLDER_DIALOG)
        return result[0] if result else None

    def load_saved_config(self):
        """Loads cached configuration and profile from config.json."""
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                print(f"Failed to read config cache: {e}")
        return None

    def save_config(self, config):
        """Caches user preferences to config.json, hiding the password."""
        try:
            cached_config = config.copy()
            # Do not persist the active password in plaintext
            if "password" in cached_config:
                del cached_config["password"]
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(cached_config, f, indent=4)
        except Exception as e:
            print(f"Failed to save configuration cache: {e}")

    def start_scraping(self, config):
        """Launches the playwright automation logic inside a daemon thread."""
        if self.scraping_thread and self.scraping_thread.is_alive():
            return False

        # Save config profile
        self.save_config(config)

        self.stop_event.clear()
        self.scraping_thread = threading.Thread(
            target=self._scraper_worker,
            args=(config,),
            daemon=True
        )
        self.scraping_thread.start()
        return True

    def start_automation(self, config):
        return self.start_scraping(config)

    def stop_scraping(self):
        """Instructs the active thread to cancel running requests gracefully."""
        self.stop_event.set()

    def stop_automation(self):
        return self.stop_scraping()

    def open_voucher_download_folder(self, custom_path=None):
        target = custom_path
        if not target:
            cfg = self.load_saved_config()
            target = cfg.get("output_dir")
        if not target or not os.path.exists(target):
            target = os.path.abspath(os.path.join(VOUD_DIR, "downloads"))
            try:
                os.makedirs(target, exist_ok=True)
            except Exception:
                pass
        try:
            os.startfile(target)
            return {"status": "opened", "path": target}
        except Exception as e:
            return {"error": str(e)}

    def _scraper_worker(self, config):
        active_win = webview.active_window()
        if not active_win:
            return

        try:
            import standalone_voucher_automation as scraper

            def log_callback(msg, tag):
                # Escape logs for safe eval inside javascript strings
                clean_msg = msg.replace('\\', '\\\\').replace("'", "\\'").replace('\n', ' ')
                active_win.evaluate_js(f"window.append_log('{clean_msg}', '{tag}')")

            def progress_callback(stats):
                active_win.evaluate_js(
                    f"window.update_progress({stats['current']}, {stats['total']}, {stats['success']}, {stats['fail']})"
                )

            # Invoke integrated automation logic
            scraper.run_scraper(
                config=config,
                log_callback=log_callback,
                progress_callback=progress_callback,
                stop_event=self.stop_event
            )

        except Exception as e:
            err_msg = str(e).replace('\\', '\\\\').replace("'", "\\'")
            active_win.evaluate_js(f"window.append_log('Critical error: {err_msg}', 'error')")
        finally:
            active_win.evaluate_js("window.set_running_state(false)")


# Expose alias for class name compatibility
AutomationApi = ScraperApi

def main():
    import multiprocessing
    multiprocessing.freeze_support()
    
    api = AutomationApi()
    
    # Establish local index path
    html_path = os.path.join(VOUD_DIR, "index.html")
    
    # Configure pywebview window options
    window = webview.create_window(
        title="IFMIS Voucher Downloader",
        url=html_path,
        js_api=api,
        width=1100,
        height=760,
        resizable=True,
        min_size=(900, 600)
    )
    
    # Launch GUI loop
    webview.start()

if __name__ == "__main__":
    main()
