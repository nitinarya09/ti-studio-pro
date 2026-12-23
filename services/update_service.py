# -*- coding: utf-8 -*-
"""
TI Studio Pro — Online Auto-Update Service
Checks for remote updates, downloads patch or setup packages with real-time
progress notifications, and executes installers with clean process termination.
"""

import os
import sys
import re
import json
import time
import hashlib
import tempfile
import threading
import urllib.request
import subprocess

from services.common import APP_NAME, APP_VERSION, DEFAULT_UPDATE_CONFIG_URL


def _get_ssl_context(use_certifi=False):
    """Creates a verified SSL context preferring the OS trust store (supports enterprise root CAs)."""
    import ssl
    if use_certifi:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    try:
        return ssl.create_default_context()
    except Exception:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())


def _safe_urlopen(req, timeout=30):
    """
    Executes urllib.request.urlopen with verified TLS:
    1. Tries OS default trust store (supports Windows enterprise root CAs).
    2. Retries with certifi CA bundle if local issuer validation fails.
    Never downgrades to unverified TLS unless TI_ALLOW_INSECURE_TLS=1 is explicitly set.
    """
    import ssl
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=_get_ssl_context(use_certifi=False))
    except urllib.error.URLError as e:
        err_str = str(e).lower()
        if "certificate_verify_failed" in err_str or "unable to get local issuer certificate" in err_str or "ssl" in err_str:
            try:
                return urllib.request.urlopen(req, timeout=timeout, context=_get_ssl_context(use_certifi=True))
            except Exception:
                if os.environ.get("TI_ALLOW_INSECURE_TLS") == "1":
                    return urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context())
        raise
    except Exception as e:
        err_str = str(e).lower()
        if "certificate_verify_failed" in err_str or "unable to get local issuer certificate" in err_str or "ssl" in err_str:
            try:
                return urllib.request.urlopen(req, timeout=timeout, context=_get_ssl_context(use_certifi=True))
            except Exception:
                if os.environ.get("TI_ALLOW_INSECURE_TLS") == "1":
                    return urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context())
        raise


def _sha256_file(path, chunk_size=1024 * 1024):
    """Returns the hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with open(path, "rb") as fp:
        for block in iter(lambda: fp.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def _verify_authenticode(path):
    """
    Reads the Windows Authenticode signature of a downloaded installer.

    Returns a dict: {"status": <Status string>, "thumbprint": <signer thumbprint>}.
    On non-Windows platforms verification is reported as "Skipped".
    """
    if sys.platform != "win32":
        return {"status": "Skipped", "thumbprint": ""}

    safe_path = str(path).replace("'", "''")
    script = (
        f"$s = Get-AuthenticodeSignature -LiteralPath '{safe_path}'; "
        "if ($s -eq $null) { Write-Output 'NoSignature|' } else { "
        "$t = ''; if ($s.SignerCertificate) { $t = $s.SignerCertificate.Thumbprint }; "
        "Write-Output ($s.Status.ToString() + '|' + $t) }"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        raw = (proc.stdout or "").strip().splitlines()
        if not raw:
            return {"status": "UnknownError", "thumbprint": ""}
        status, _, thumb = raw[-1].partition("|")
        return {"status": status.strip() or "UnknownError", "thumbprint": thumb.strip().upper()}
    except Exception as exc:
        return {"status": f"VerificationError: {exc}", "thumbprint": ""}


def parse_version(ver_str):
    """Safely parses version strings like '3.1.0', 'v3.2', '3.1.0b' into a numeric tuple."""
    try:
        m = re.search(r'(\d+(?:\.\d+)*)', str(ver_str))
        if m:
            return tuple(int(x) for x in m.group(1).split('.'))
    except Exception:
        pass
    return (0,)


def sanitize_update_url(url):
    """
    Cleans and normalizes update download URLs.
    Handles accidental spaces, invalid control characters, and converts
    spaces in GitHub repository paths to hyphens (as GitHub repos do automatically).
    """
    if not url:
        return ""
    url = str(url).strip()

    # Handle GitHub repository names with spaces or %20 (e.g. 'TI Studio Pro Setup /releases/download/3.4/...')
    github_match = re.match(r'^(https?://github\.com/[^/]+)/([^/]+)/(releases/.*)$', url)
    if github_match:
        base = github_match.group(1)
        repo = github_match.group(2)
        rest = github_match.group(3)
        if ' ' in repo or '%20' in repo:
            cleaned_repo = repo.replace('%20', ' ').replace(' ', '-')
            url = f"{base}/{cleaned_repo}/{rest}"

    import urllib.parse
    url = urllib.parse.quote(url, safe=':/?&=#+%@')
    return url


class UpdateService:
    """Manages update checks, download progress callbacks, and installer execution."""

    def __init__(self, api_bridge):
        self.api = api_bridge
        self._download_thread = None
        self._cancel_requested = False
        self._download_in_progress = False

    def get_current_version(self):
        """Returns the current application version string."""
        return APP_VERSION

    def check_for_updates(self, manual=False):
        """
        Fetches the remote update configuration JSON and checks if a newer version is available.
        Runs safely with short timeout (5 seconds). Never blocks application startup.
        """
        config_url = None
        if hasattr(self.api, '_settings') and isinstance(self.api._settings, dict):
            config_url = self.api._settings.get("update_config_url")
        if not config_url:
            config_url = DEFAULT_UPDATE_CONFIG_URL

        if not config_url:
            return {
                "status": "not_configured",
                "update_available": False,
                "current_version": APP_VERSION,
                "manual": manual,
                "message": "Update server URL has not been configured yet."
            }

        try:
            sep = '&' if '?' in config_url else '?'
            cache_busted_url = f"{config_url}{sep}_t={int(time.time())}"
            req = urllib.request.Request(
                cache_busted_url,
                headers={
                    'User-Agent': f'{APP_NAME}-Updater/{APP_VERSION}',
                    'Cache-Control': 'no-cache, no-store, must-revalidate',
                    'Pragma': 'no-cache',
                    'Expires': '0'
                }
            )
            with _safe_urlopen(req, timeout=5) as response:
                payload = response.read().decode('utf-8')
                config = json.loads(payload)

            # Clean, standard configuration schema for TI Studio Pro
            latest_ver_str = (
                config.get("latest_version")
                or config.get("version")
            )
            update_url = sanitize_update_url(config.get("update_url") or config.get("setup_url"))
            release_notes = (
                config.get("release_notes")
                or "A new version of TI Studio Pro is available with improvements and fixes."
            )
            mandatory = bool(config.get("mandatory", False))
            expected_sha = str(
                config.get("sha256") or config.get("update_sha256") or ""
            ).strip().lower()
            # Ignore a malformed digest rather than failing every update check.
            if expected_sha and not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
                expected_sha = ""
            require_signature = bool(config.get("require_signature", False))
            signer_thumbprint = str(config.get("signer_thumbprint") or "").strip().upper()

            if not latest_ver_str:
                return {
                    "status": "ok",
                    "update_available": False,
                    "current_version": APP_VERSION,
                    "manual": manual,
                    "message": "No version information found in update descriptor."
                }

            current_tuple = parse_version(APP_VERSION)
            latest_tuple = parse_version(latest_ver_str)

            is_newer = latest_tuple > current_tuple
            last_sha = ""
            if hasattr(self.api, "_settings") and isinstance(self.api._settings, dict):
                last_sha = str(self.api._settings.get("last_update_sha256") or "").strip().lower()
            same_version_rebuild = bool(
                not is_newer
                and latest_tuple == current_tuple
                and update_url
                and expected_sha
                and last_sha
                and expected_sha != last_sha
            )

            return {
                "status": "ok",
                "update_available": is_newer,
                "same_version_rebuild": same_version_rebuild,
                "can_reinstall": bool(update_url),
                "current_version": APP_VERSION,
                "latest_version": str(latest_ver_str),
                "update_url": update_url or "",
                "sha256": expected_sha,
                "require_signature": require_signature,
                "signer_thumbprint": signer_thumbprint,
                "release_notes": release_notes,
                "mandatory": mandatory,
                "manual": manual
            }

        except Exception as e:
            err_msg = str(e)
            is_offline = "timed out" in err_msg.lower() or "getaddrinfo failed" in err_msg.lower()
            return {
                "status": "offline" if is_offline else "error",
                "update_available": False,
                "current_version": APP_VERSION,
                "manual": manual,
                "message": "Could not connect to update server. Please check your internet connection." if is_offline else err_msg
            }

    def download_and_install_update(self, update_url=None, expected_sha256=None,
                                    require_signature=None, signer_thumbprint=None, force=False):
        """
        Starts an asynchronous background download of the setup/update installer.
        Emits progress directly into the web frontend via `onUpdateDownloadProgress`.

        When `force=True` (Reinstall / Repair Latest Build), allows downloading the
        published installer even when `latest_version == current_version`.

        Verification metadata (SHA-256 / signer thumbprint) is read from the update
        descriptor when the caller does not supply it. A downloaded package is never
        executed unless it passes the configured checks.
        """
        if self._download_in_progress:
            return {"status": "error", "message": "A download is already in progress."}

        expected_sha256 = str(expected_sha256 or "").strip().lower()
        signer_thumbprint = str(signer_thumbprint or "").strip().upper()

        if not update_url or not expected_sha256:
            check_res = self.check_for_updates(manual=True)
            if not update_url:
                allowed = bool(check_res.get("update_available") or check_res.get("same_version_rebuild") or force)
                if not allowed or not check_res.get("update_url"):
                    return {"status": "error", "message": "No update package URL found."}
                update_url = check_res.get("update_url")
            # Only trust the descriptor's hash when it describes the same package.
            descriptor_url = sanitize_update_url(check_res.get("update_url") or "")
            if not expected_sha256 and descriptor_url == sanitize_update_url(update_url):
                expected_sha256 = str(check_res.get("sha256") or "").strip().lower()
            if require_signature is None:
                require_signature = bool(check_res.get("require_signature", False))
            if not signer_thumbprint and descriptor_url == sanitize_update_url(update_url):
                signer_thumbprint = str(check_res.get("signer_thumbprint") or "").strip().upper()

        self._cancel_requested = False
        self._download_in_progress = True

        self._download_thread = threading.Thread(
            target=self._run_download_and_install,
            args=(update_url, expected_sha256, bool(require_signature), signer_thumbprint),
            daemon=True
        )
        self._download_thread.start()
        return {"status": "started", "update_url": update_url}

    def cancel_download(self):
        """Cancels an ongoing download."""
        if self._download_in_progress:
            self._cancel_requested = True
            return {"status": "cancelling"}
        return {"status": "not_running"}

    def _emit_progress(self, percent, status_text, completed=False, error=None):
        """Safely evaluates JavaScript callback inside the webview window."""
        def _call_js():
            try:
                js_code = (
                    f"if (typeof onUpdateDownloadProgress === 'function') {{ "
                    f"  onUpdateDownloadProgress({int(percent)}, {json.dumps(status_text)}, "
                    f"  {json.dumps(bool(completed))}, {json.dumps(error)}); "
                    f"}}"
                )
                self.api.evaluate_js(js_code)
            except Exception:
                pass

        threading.Thread(target=_call_js, daemon=True).start()

    def _run_download_and_install(self, update_url, expected_sha256="",
                                  require_signature=False, signer_thumbprint=""):
        try:
            self._emit_progress(0, "Connecting to update server...")
            update_url = sanitize_update_url(update_url)

            from urllib.parse import urlparse

            def _assert_secure(candidate_url):
                parsed = urlparse(candidate_url)
                if parsed.scheme != "https" and parsed.hostname not in ("localhost", "127.0.0.1"):
                    raise RuntimeError(
                        "Refusing to download an update over an insecure connection. "
                        "The update URL must use HTTPS."
                    )

            _assert_secure(update_url)

            # Attempt connection; if 404, auto-recover by re-checking remote config with cache-busting
            resp = None
            try:
                req = urllib.request.Request(
                    update_url,
                    headers={'User-Agent': f'{APP_NAME}-Updater/{APP_VERSION}'}
                )
                resp = _safe_urlopen(req, timeout=30)
            except urllib.error.HTTPError as he:
                if he.code == 404:
                    self._emit_progress(0, "Re-checking update server for updated link...")
                    fresh_check = self.check_for_updates(manual=True)
                    fresh_url = sanitize_update_url(fresh_check.get("update_url"))
                    if fresh_url and fresh_url != update_url:
                        # The replacement package may be different, so re-validate the
                        # scheme and refresh the verification metadata from the
                        # descriptor that described it.
                        _assert_secure(fresh_url)
                        update_url = fresh_url
                        expected_sha256 = str(fresh_check.get("sha256") or "").strip().lower()
                        require_signature = bool(fresh_check.get("require_signature", False))
                        signer_thumbprint = str(fresh_check.get("signer_thumbprint") or "").strip().upper()
                        req = urllib.request.Request(
                            update_url,
                            headers={'User-Agent': f'{APP_NAME}-Updater/{APP_VERSION}'}
                        )
                        resp = _safe_urlopen(req, timeout=30)
                    else:
                        raise
                else:
                    raise

            with resp:
                total_size = int(resp.info().get('Content-Length', 0))
                filename = os.path.basename(urlparse(update_url).path) or f"TI_Studio_Pro_Setup_v{APP_VERSION}.exe"
                filename = re.sub(r'[^A-Za-z0-9._-]', '_', filename)
                if not filename.lower().endswith('.exe'):
                    filename += ".exe"

                temp_dir = tempfile.gettempdir()
                dest_path = os.path.join(temp_dir, filename)

                self._emit_progress(5, "Downloading update package...")

                chunk_size = 65536  # 64 KB
                downloaded = 0
                last_emit_time = 0

                with open(dest_path, 'wb') as fp:
                    while True:
                        if self._cancel_requested:
                            self._download_in_progress = False
                            self._emit_progress(0, "Download cancelled.", error="Download cancelled by user.")
                            try:
                                fp.close()
                                if os.path.exists(dest_path):
                                    os.remove(dest_path)
                            except Exception:
                                pass
                            return

                        chunk = resp.read(chunk_size)
                        if not chunk:
                            break
                        fp.write(chunk)
                        downloaded += len(chunk)

                        now = time.time()
                        if total_size > 0 and (now - last_emit_time > 0.15 or downloaded == total_size):
                            percent = min(98, int((downloaded / total_size) * 100))
                            dl_mb = downloaded / (1024 * 1024)
                            total_mb = total_size / (1024 * 1024)
                            self._emit_progress(
                                percent,
                                f"Downloading update: {dl_mb:.1f} MB / {total_mb:.1f} MB ({percent}%)"
                            )
                            last_emit_time = now

            # ── Integrity verification (must pass before the installer is executed) ──
            self._emit_progress(99, "Verifying update package integrity...")

            def _reject(reason):
                try:
                    if os.path.exists(dest_path):
                        os.remove(dest_path)
                except Exception:
                    pass
                self._download_in_progress = False
                msg = f"Update verification failed: {reason} The file was deleted and was not run."
                self._emit_progress(0, msg, error=msg)

            actual_sha = _sha256_file(dest_path)
            sha_verified = False
            if expected_sha256:
                if actual_sha != expected_sha256.lower():
                    _reject("the downloaded package does not match the published SHA-256 checksum.")
                    return
                sha_verified = True

            sig = _verify_authenticode(dest_path)
            sig_status = str(sig.get("status") or "")
            sig_verified = sig_status == "Valid"
            if signer_thumbprint:
                if not sig_verified or str(sig.get("thumbprint") or "").upper() != signer_thumbprint:
                    _reject("the installer is not signed by the expected publisher certificate.")
                    return
            elif require_signature and not sig_verified:
                _reject(f"the installer signature is not valid (status: {sig_status}).")
                return
            elif sig_status in ("HashMismatch", "UnknownError"):
                _reject(f"the installer signature check reported '{sig_status}'.")
                return

            if not sha_verified and not sig_verified:
                _reject("no verified SHA-256 checksum or valid digital signature was available for the update package.")
                return

            # Persist verified build digest so future same-version rebuilds are detected automatically.
            if actual_sha and hasattr(self.api, "_settings") and isinstance(self.api._settings, dict):
                try:
                    self.api._settings["last_update_sha256"] = actual_sha.lower()
                    if hasattr(self.api, "workspace") and hasattr(self.api.workspace, "save_settings"):
                        self.api.workspace.save_settings(self.api._settings)
                except Exception:
                    pass

            self._download_in_progress = False
            self._emit_progress(100, "Download complete. Starting updater...", completed=True)

            # Give the UI 500ms to render the completed status before spawning installer and exiting
            time.sleep(0.6)

            # Spawn installer detached
            subprocess.Popen([dest_path], close_fds=True)

            # Clean exit to release file locks
            time.sleep(0.3)
            os._exit(0)

        except Exception as e:
            self._download_in_progress = False
            err_str = str(e)
            self._emit_progress(0, f"Update failed: {err_str}", error=err_str)
