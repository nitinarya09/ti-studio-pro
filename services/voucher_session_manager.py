# -*- coding: utf-8 -*-
"""
TI Studio Pro v3.4 — Voucher & Portal Session Manager
Provides:
1. Singleton browser & context lifecycle management across download batches.
2. Background Heartbeat daemon (keeps JSESSIONID and client timers alive on IFMIS server).
3. Persistent session storage (USER_DATA/browser_state.json) to bypass CAPTCHA & login.
4. Auto session recovery on large batches with thread-safe synchronization.
5. Proper safe logout (sends actionFlag=logout to IFMIS) to avoid 5-minute "User already logged in" error.
"""

import os
import sys
import time
import json
import socket
import urllib.request
import threading
import subprocess
import requests
from typing import Optional, Tuple, Dict, Any

from services.common import BASE_DIR, EXE_DIR, resolve_configured_storage_root, resolve_user_data_dir

# Determine persistent user data directory for browser state (routes under storage_root when configured)
USER_DATA_DIR = resolve_user_data_dir(legacy_base=EXE_DIR, create=True)
STATE_FILE_PATH = os.path.join(USER_DATA_DIR, "browser_state.json")
PORTAL_BASE_URL = "https://ifmisprod.mptreasury.gov.in/IFMS/"
LOGOUT_URL = "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=logout"


class VoucherSessionManager:
    """
    Centralized singleton managing IFMIS browser instance, authentication state,
    continuous heartbeat ping, and graceful logout.
    """
    _instance = None
    _lock = threading.Lock()

    @classmethod
    def get_instance(cls):
        return cls()

    def __new__(cls, *args, **kwargs):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(VoucherSessionManager, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        self._initialized = True

        self._cdp_proc: Optional[subprocess.Popen] = None
        self._cdp_port: Optional[int] = None
        self._cdp_url: Optional[str] = None
        self._cdp_temp_dir: Optional[str] = None

        self._playwright = None
        self._browser = None
        self._context = None
        self._page = None

        self._http_session: Optional[requests.Session] = None

        self._heartbeat_thread: Optional[threading.Thread] = None
        self._heartbeat_stop_event = threading.Event()
        self._heartbeat_interval = 40.0  # seconds
        self._heartbeat_http_only = False

        self._reauth_lock = threading.Lock()
        self._last_reauth_time = 0.0

        self._session_status = "idle"  # idle | active | reauthenticating | expired | logged_out
        self._status_listeners = []
        self._last_user: str = ""
        self._last_pass: str = ""

        self._bound_settings = None
        self.user_data_dir = USER_DATA_DIR
        self.state_file_path = STATE_FILE_PATH

        # Attempt to load saved state on startup
        self._load_saved_credentials()

    def _ensure_synced(self) -> str:
        """Keep self.user_data_dir aligned with the active storage_root setting."""
        active_settings = getattr(self, "_bound_settings", None)
        target_dir = resolve_user_data_dir(settings=active_settings, legacy_base=EXE_DIR, create=False)
        curr_dir = getattr(self, "user_data_dir", USER_DATA_DIR)
        try:
            if not curr_dir or os.path.normcase(os.path.abspath(curr_dir)) != os.path.normcase(os.path.abspath(target_dir)):
                return self.sync_storage_paths(active_settings)
        except Exception:
            return self.sync_storage_paths(active_settings)
        return curr_dir

    def sync_storage_paths(self, settings=None) -> str:
        """Align session USER_DATA directory and state files with the active storage_root setting."""
        global USER_DATA_DIR, STATE_FILE_PATH
        if isinstance(settings, dict):
            self._bound_settings = settings
        active_settings = settings if isinstance(settings, dict) else getattr(self, "_bound_settings", None)

        old_dir = getattr(self, "user_data_dir", USER_DATA_DIR)
        new_dir = resolve_user_data_dir(settings=active_settings, legacy_base=EXE_DIR, create=True)
        new_state = os.path.join(new_dir, "browser_state.json")
        new_norm = os.path.normcase(os.path.abspath(new_dir))

        candidate_sources = [old_dir, os.path.join(EXE_DIR, "USER_DATA")]
        if resolve_configured_storage_root(active_settings):
            try:
                from services.common import get_all_desktop_dirs
                for d in get_all_desktop_dirs():
                    if d:
                        candidate_sources.append(os.path.join(d, "TI Studio", "USER_DATA"))
            except Exception:
                pass

        try:
            import shutil
            for src_dir in candidate_sources:
                if not src_dir or not os.path.isdir(src_dir):
                    continue
                if os.path.normcase(os.path.abspath(src_dir)) == new_norm:
                    continue
                for fname in ("credentials.json", "browser_state.json"):
                    src = os.path.join(src_dir, fname)
                    dst = os.path.join(new_dir, fname)
                    if os.path.isfile(src) and not os.path.exists(dst):
                        shutil.copy2(src, dst)
        except Exception:
            pass

        self.user_data_dir = new_dir
        self.state_file_path = new_state
        USER_DATA_DIR = new_dir
        STATE_FILE_PATH = new_state
        if not self._last_user:
            self._load_saved_credentials()
        return new_dir

    def _load_saved_credentials(self):
        try:
            cred_file = os.path.join(self.user_data_dir, "credentials.json")
            if os.path.exists(cred_file):
                with open(cred_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self._last_user = data.get("username", "")
                    self._last_pass = data.get("password", "")
        except Exception:
            pass

    def save_credentials(self, username: str, password: str):
        self._ensure_synced()
        self._last_user = username
        self._last_pass = password
        try:
            os.makedirs(self.user_data_dir, exist_ok=True)
            cred_file = os.path.join(self.user_data_dir, "credentials.json")
            with open(cred_file, "w", encoding="utf-8") as f:
                json.dump({"username": username, "password": password}, f)
        except Exception:
            pass

    def add_status_listener(self, callback):
        if callback not in self._status_listeners:
            self._status_listeners.append(callback)

    def _set_status(self, status: str, message: str = ""):
        self._session_status = status
        for cb in list(self._status_listeners):
            try:
                cb(status, message)
            except Exception:
                pass

    def get_status(self) -> Dict[str, Any]:
        self._ensure_synced()
        return {
            "status": self._session_status,
            "browser_alive": self.is_browser_alive(),
            "heartbeat_running": self._heartbeat_thread is not None and self._heartbeat_thread.is_alive(),
            "has_state_file": os.path.exists(self.state_file_path),
            "state_file_path": self.state_file_path,
            "cdp_url": self._cdp_url,
            "last_user": self._last_user
        }

    def is_browser_alive(self) -> bool:
        if self._cdp_proc and self._cdp_proc.poll() is None:
            return True
        if self._browser:
            try:
                return self._browser.is_connected()
            except Exception:
                return False
        return False

    def is_session_active(self) -> bool:
        if not self.is_browser_alive():
            return False
        if self._page and not self._page.is_closed():
            try:
                url = self._page.url.lower()
                if "login" in url or "logout" in url:
                    return False
                # Quick DOM check
                content = self._page.content().lower()
                if "invalid session" in content or "session expired" in content:
                    return False
                return True
            except Exception:
                return False
        return False

    # ── Heartbeat Mechanism ───────────────────────────────────────────────
    def _start_heartbeat(self, http_only: bool = False):
        self._heartbeat_http_only = bool(http_only)
        if self._heartbeat_thread and self._heartbeat_thread.is_alive():
            return
        self._heartbeat_stop_event.clear()

        def heartbeat_worker():
            while not self._heartbeat_stop_event.is_set():
                try:
                    if not getattr(self, "_heartbeat_http_only", False) and self._page and not self._page.is_closed() and self.is_browser_alive():
                        # Execute client-side keepalive and timer resets on Playwright page only when dedicated thread owns it
                        self._page.evaluate("""() => {
                            try { if (typeof resetTimer === 'function') resetTimer(); } catch(e){}
                            try { if (typeof extendSession === 'function') extendSession(); } catch(e){}
                            try { if (typeof keepAlive === 'function') keepAlive(); } catch(e){}
                            try {
                                fetch('ifms.htm?actionFlag=getHomePage', { method: 'GET', cache: 'no-store' }).catch(() => {});
                            } catch(e){}
                        }""")
                        self._set_status("active", "Heartbeat tick successful")
                    elif self._http_session:
                        # HTTP keep-alive ping (safe alongside multi-threaded Playwright loops)
                        try:
                            self._http_session.get(f"{PORTAL_BASE_URL}ifms.htm?actionFlag=getHomePage", timeout=6, verify=False)
                            self._set_status("active", "HTTP Heartbeat tick successful")
                        except Exception:
                            pass
                except Exception:
                    pass

                self._heartbeat_stop_event.wait(self._heartbeat_interval)

        self._heartbeat_thread = threading.Thread(target=heartbeat_worker, daemon=True, name="IFMIS_Heartbeat")
        self._heartbeat_thread.start()

    def _stop_heartbeat(self):
        self._heartbeat_stop_event.set()
        if self._heartbeat_thread:
            try:
                self._heartbeat_thread.join(timeout=1.0)
            except Exception:
                pass
            self._heartbeat_thread = None

    # ── Browser Launcher & CDP Management ─────────────────────────────────
    def _find_free_port(self) -> int:
        s = socket.socket()
        s.bind(('', 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def _locate_chrome(self) -> str:
        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")
        ]
        for p in candidates:
            if os.path.exists(p):
                return p
        return "chrome"

    def get_or_launch_cdp_browser(self, headful: bool = True, log_cb=None) -> Tuple[Optional[str], Optional[subprocess.Popen], Optional[str]]:
        """
        Returns existing running CDP browser URL and process, or launches a new one.
        Ensures browser stays open across download runs.
        """
        if self._cdp_proc and self._cdp_proc.poll() is None and self._cdp_url:
            # Verify port is still responding
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self._cdp_port}/json/version", timeout=1.5) as conn:
                    if conn.getcode() == 200:
                        if log_cb:
                            log_cb(f"Reusing existing active Chrome browser on port {self._cdp_port}.", "info")
                        return self._cdp_url, self._cdp_proc, self._cdp_temp_dir
            except Exception:
                pass

        # Need to launch a new Chrome CDP instance
        self._cdp_port = self._find_free_port()
        chrome_exe = self._locate_chrome()

        import tempfile
        self._cdp_temp_dir = tempfile.mkdtemp(prefix="voud_shared_cdp_")

        # Configure Chrome Preferences (allow popups, disable download prompts)
        try:
            default_dir = os.path.join(self._cdp_temp_dir, "Default")
            os.makedirs(default_dir, exist_ok=True)
            prefs = {
                "profile": {
                    "default_content_setting_values": {"popups": 1}
                },
                "download": {
                    "prompt_for_download": False,
                    "directory_upgrade": True
                }
            }
            with open(os.path.join(default_dir, "Preferences"), "w", encoding="utf-8") as f:
                json.dump(prefs, f)
        except Exception:
            pass

        args = [
            chrome_exe,
            f"--remote-debugging-port={self._cdp_port}",
            f"--user-data-dir={self._cdp_temp_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-popup-blocking",
            "--disable-gpu",
            "--disable-extensions",
            "--mute-audio"
        ]
        if not headful:
            args.extend(["--headless=new", "--window-position=-2400,-2400", "--window-size=10,10"])
        else:
            args.append("--start-maximized")

        msg = f"Launching persistent IFMIS Chrome instance on CDP port {self._cdp_port}..."
        if log_cb: log_cb(msg, "info")

        try:
            self._cdp_proc = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
            time.sleep(1.5)

            for _ in range(12):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{self._cdp_port}/json/version", timeout=2) as conn:
                        data = json.loads(conn.read().decode('utf-8'))
                        self._cdp_url = data.get("webSocketDebuggerUrl")
                        if self._cdp_url:
                            if log_cb: log_cb(f"Shared Chrome running at: {self._cdp_url}", "success")
                            return self._cdp_url, self._cdp_proc, self._cdp_temp_dir
                except Exception:
                    time.sleep(0.8)
        except Exception as e:
            if log_cb: log_cb(f"Failed to launch Chrome CDP browser: {e}", "error")

        return None, None, None

    # ── Session State Persistence & Validation ───────────────────────────
    def save_storage_state(self, context=None):
        self._ensure_synced()
        ctx = context or self._context
        if ctx:
            self._context = ctx
            try:
                os.makedirs(self.user_data_dir, exist_ok=True)
                ctx.storage_state(path=self.state_file_path)
                # Also save copy in web/voud only when no dedicated external storage_root is configured
                if not resolve_configured_storage_root(getattr(self, "_bound_settings", None)):
                    web_voud_state = os.path.join(BASE_DIR, "web", "voud", "browser_state.json")
                    try:
                        os.makedirs(os.path.dirname(web_voud_state), exist_ok=True)
                        ctx.storage_state(path=web_voud_state)
                    except Exception:
                        pass
                return True
            except Exception as e:
                print(f"[VoucherSessionManager] Warning saving storage state: {e}")
        return False

    def get_valid_storage_state(self) -> Optional[str]:
        self._ensure_synced()
        if os.path.exists(self.state_file_path):
            try:
                with open(self.state_file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if data.get("cookies") and len(data["cookies"]) > 0:
                        return self.state_file_path
            except Exception:
                pass
        return None

    def get_http_session(self, max_workers: int = 5) -> requests.Session:
        """
        Creates or returns cached requests.Session with current browser cookies loaded.
        Uses a custom SSL context (SECLEVEL=1 + OP_LEGACY_SERVER_CONNECT) for IFMIS compatibility.
        """
        if self._http_session is None:
            import ssl
            import urllib3
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

            class _IFMISLegacySSLAdapter(requests.adapters.HTTPAdapter):
                def init_poolmanager(self, *args, **kwargs):
                    ctx = ssl.create_default_context()
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                    ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
                    ctx.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)
                    kwargs["ssl_context"] = ctx
                    return super().init_poolmanager(*args, **kwargs)

            self._http_session = requests.Session()
            self._http_session.verify = False
            adapter = _IFMISLegacySSLAdapter(
                pool_connections=max_workers * 2,
                pool_maxsize=max_workers * 4,
                max_retries=requests.adapters.Retry(total=3, backoff_factor=0.3)
            )
            self._http_session.mount("https://", adapter)
            self._http_session.mount("http://", adapter)
        else:
            self._http_session.verify = False

        # Sync cookies from state file or browser context
        self.sync_cookies_to_http()
        return self._http_session

    def sync_cookies_to_http(self):
        self._ensure_synced()
        if not self._http_session:
            return
        cookies_list = []
        if self._context:
            try:
                cookies_list = self._context.cookies()
            except Exception:
                pass
        if not cookies_list and os.path.exists(self.state_file_path):
            try:
                with open(self.state_file_path, "r", encoding="utf-8") as f:
                    cookies_list = json.load(f).get("cookies", [])
            except Exception:
                pass

        if cookies_list:
            self._http_session.cookies.clear()
            for c in cookies_list:
                self._http_session.cookies.set(
                    c["name"],
                    c["value"],
                    domain=c.get("domain", "ifmisprod.mptreasury.gov.in"),
                    path=c.get("path", "/")
                )

    # ── Auto Session Recovery ─────────────────────────────────────────────
    def recover_session(self, username: Optional[str] = None, password: Optional[str] = None, log_cb=None) -> bool:
        """
        Auto session recovery on large batches:
        If portal expires, safely synchronizes worker re-authentication so only ONE thread
        re-authenticates and updates cookies for all threads.
        """
        with self._reauth_lock:
            self._ensure_synced()
            # If session was already recovered within the last 30s, simply sync and return
            if time.time() - self._last_reauth_time < 30.0:
                self.sync_cookies_to_http()
                if log_cb: log_cb("Session already renewed by another worker recently. Resuming...", "info")
                return True

            self._set_status("reauthenticating", "Automated re-authentication in progress")
            if log_cb: log_cb("🔑 Portal session expired. Initiating automated re-authentication...", "warning")

            u = username or self._last_user
            p = password or self._last_pass

            if not u or not p:
                self._load_saved_credentials()
                u = self._last_user
                p = self._last_pass

            if not u or not p:
                if log_cb: log_cb("❌ Cannot auto-recover session: Missing stored credentials.", "error")
                self._set_status("expired", "Missing credentials for auto-recovery")
                return False

            try:
                from playwright.sync_api import sync_playwright
                from services.common import load_voud_scraper
                login_portal = load_voud_scraper().login_portal

                cdp_url, _, _ = self.get_or_launch_cdp_browser(headful=True, log_cb=log_cb)
                if not cdp_url:
                    return False

                with sync_playwright() as pw:
                    browser = pw.chromium.connect_over_cdp(cdp_url)
                    context = browser.new_context(accept_downloads=True, no_viewport=True)
                    page = context.new_page()
                    page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined}); if (!window.opener) { try { Object.defineProperty(window, 'opener', {get: () => window, configurable: true}); } catch(e) {} }")

                    active_page = login_portal(page, u, p, log_cb=log_cb)
                    if active_page:
                        try:
                            if "rnd-toapprovedbillstreasurywise" not in (active_page.url or "").lower():
                                active_page.goto(
                                    "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-toApprovedBillsTreasuryWise&elementId=10072358",
                                    timeout=30000,
                                    wait_until="domcontentloaded"
                                )
                                time.sleep(1.0)
                        except Exception:
                            pass
                        self.save_storage_state(context)
                        self.sync_cookies_to_http()
                        self._last_reauth_time = time.time()
                        self._set_status("active", "Session recovered successfully")
                        if log_cb: log_cb("✅ [Auto-Recovery] Fresh session authenticated! Resuming downloads...", "success")
                        context.close()
                        browser.close()
                        return True
                    else:
                        context.close()
                        browser.close()
                        self._set_status("expired", "Automated re-authentication failed")
                        return False
            except Exception as e:
                if log_cb: log_cb(f"❌ Re-authentication error: {e}", "error")
                self._set_status("expired", f"Error: {e}")
                return False

    # ── Proper Safe Logout ────────────────────────────────────────────────
    def safe_logout(self, log_cb=None, silent: bool = False) -> bool:
        """
        Properly logs out the session from MP IFMIS server.
        Sends removeSessionIdFromMap, actionFlag=logout, and j_spring_security_logout via HTTP and active page.
        Deletes stored session cookies and closes browser cleanly so user lock is immediately cleared!
        """
        if not silent and log_cb:
            log_cb("🚪 Performing clean portal logout on IFMIS server...", "info")

        self._ensure_synced()

        # 1. Stop background heartbeat
        self._stop_heartbeat()

        # 2. Send HTTP logout sequence to release server-side lock
        try:
            http_sess = self.get_http_session()
            for l_url in [
                "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=removeSessionIdFromMap",
                LOGOUT_URL,
                "https://ifmisprod.mptreasury.gov.in/IFMS/j_spring_security_logout"
            ]:
                try:
                    http_sess.get(l_url, timeout=4, verify=False)
                except Exception:
                    pass
            if not silent and log_cb:
                log_cb("✅ IFMIS server-side logout request dispatched.", "info")
        except Exception:
            pass

        # 3. If browser page is alive, evaluate logout fetch
        try:
            if self._page and not self._page.is_closed():
                self._page.evaluate("""() => {
                    try { fetch('ifms.htm?actionFlag=removeSessionIdFromMap').catch(() => {}); } catch(e){}
                    try { fetch('ifms.htm?actionFlag=logout').catch(() => {}); } catch(e){}
                    try { fetch('j_spring_security_logout').catch(() => {}); } catch(e){}
                }""")
                time.sleep(0.3)
        except Exception:
            pass

        # 4. Remove saved session state file
        try:
            if os.path.exists(self.state_file_path):
                os.remove(self.state_file_path)
            web_voud_state = os.path.join(BASE_DIR, "web", "voud", "browser_state.json")
            if os.path.exists(web_voud_state):
                os.remove(web_voud_state)
        except Exception:
            pass

        # 5. Close Playwright objects
        try:
            if self._page:
                try: self._page.close()
                except Exception: pass
                self._page = None
            if self._context:
                try: self._context.close()
                except Exception: pass
                self._context = None
            if self._browser:
                try: self._browser.close()
                except Exception: pass
                self._browser = None
        except Exception:
            pass

        # 6. Terminate Chrome CDP process
        if self._cdp_proc:
            try:
                self._cdp_proc.terminate()
                self._cdp_proc.wait(timeout=2)
            except Exception:
                pass
            self._cdp_proc = None

        if self._cdp_temp_dir and os.path.exists(self._cdp_temp_dir):
            try:
                import shutil
                shutil.rmtree(self._cdp_temp_dir, ignore_errors=True)
            except Exception:
                pass
            self._cdp_temp_dir = None

        self._cdp_url = None
        self._cdp_port = None
        self._http_session = None

        self._set_status("logged_out", "Session safely logged out and browser closed")
        if not silent and log_cb:
            log_cb("✅ Session successfully closed. Portal user lock released.", "success")

        return True

    def on_batch_finished(self, keep_alive: bool = True, log_cb=None):
        """
        Called when a download batch finishes.
        If keep_alive is True, does NOT terminate browser, maintains session & starts heartbeat.
        If keep_alive is False, safely logs out.
        """
        if keep_alive:
            self._start_heartbeat()
            self._set_status("active", "Heartbeat ON — Session kept active for next batch")
            if log_cb:
                log_cb("🟢 Batch complete! Browser and session kept alive with heartbeat for subsequent downloads.", "success")
        else:
            self.safe_logout(log_cb=log_cb, silent=False)


# Global singleton instance
session_manager = VoucherSessionManager()


def cleanup_active_sessions_on_exit(pol_service=None, epay_service=None):
    """Best-effort clean IFMIS logout on app/server exit to avoid leaving a 5-minute portal lock."""
    try:
        if pol_service is not None:
            try:
                runner = getattr(pol_service, "_downloader_runner", None)
                if runner is not None:
                    runner.keep_alive = False
                pol_service.stop_pol_download()
            except Exception:
                pass
        if epay_service is not None:
            try:
                epay_service.stop_scraping()
            except Exception:
                pass
        st = session_manager.get_status()
        has_active = (
            st.get("status") in ("active", "reauthenticating")
            or bool(st.get("browser_alive"))
            or bool(st.get("has_state_file"))
        )
        if has_active:
            session_manager.safe_logout(silent=True)
    except Exception:
        pass
