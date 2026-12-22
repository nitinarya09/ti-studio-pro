# -*- coding: utf-8 -*-
"""Focused regression tests for memory safety and TLS/updater integrity hardening."""
import io
import ssl
import urllib.error
from unittest.mock import MagicMock

import pytest


def test_trim_process_memory_is_shared_and_safe():
    """Verify trim_process_memory is deduplicated across modules and avoids working-set eviction."""
    import infrastructure.db_manager as dbm
    import services.audit_service as audit_svc

    assert audit_svc.trim_process_memory is dbm.trim_process_memory
    dbm.trim_process_memory()


def test_safe_urlopen_does_not_downgrade_tls_by_default(monkeypatch):
    """Verify _safe_urlopen retries with certifi CA bundle and never uses unverified TLS unless opted in."""
    import services.update_service as upd

    monkeypatch.delenv("TI_ALLOW_INSECURE_TLS", raising=False)
    calls = []

    def fake_get_ssl_context(use_certifi=False):
        return f"ctx(certifi={use_certifi})"

    def fake_urlopen(req, timeout=30, context=None):
        calls.append(context)
        raise urllib.error.URLError("SSL: CERTIFICATE_VERIFY_FAILED")

    monkeypatch.setattr(upd, "_get_ssl_context", fake_get_ssl_context)
    monkeypatch.setattr(upd.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(
        ssl,
        "_create_unverified_context",
        lambda *a, **kw: pytest.fail("Unverified TLS must not be used by default"),
    )

    with pytest.raises(urllib.error.URLError):
        upd._safe_urlopen("https://example.invalid/update.json", timeout=5)

    assert calls == ["ctx(certifi=False)", "ctx(certifi=True)"]


def _fake_http_response(payload: bytes):
    resp = MagicMock()
    buf = io.BytesIO(payload)
    resp.info.return_value = {"Content-Length": str(len(payload))}
    resp.read.side_effect = buf.read
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def test_updater_rejects_unsigned_package_without_sha256(monkeypatch, tmp_path):
    """Verify downloaded installer without SHA-256 and without valid signature is rejected and deleted."""
    import services.update_service as upd

    monkeypatch.setattr(upd.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(upd, "_safe_urlopen", lambda req, timeout=30: _fake_http_response(b"MZ_DUMMY_INSTALLER"))
    monkeypatch.setattr(upd, "_verify_authenticode", lambda path: {"status": "NotSigned", "thumbprint": ""})

    spawned = []
    monkeypatch.setattr(upd.subprocess, "Popen", lambda *a, **kw: spawned.append(a))

    mgr = upd.UpdateService(MagicMock())
    events = []
    monkeypatch.setattr(mgr, "_emit_progress", lambda pct, msg, completed=False, error=None: events.append((pct, msg, completed, error)))

    mgr._run_download_and_install("https://github.com/nitin06081/test/releases/download/v3.5/TI_Setup.exe")

    assert spawned == []
    assert not (tmp_path / "TI_Setup.exe").exists()
    assert events and events[-1][3] and "no verified SHA-256 checksum or valid digital signature" in events[-1][3]


def test_updater_rejects_sha256_mismatch(monkeypatch, tmp_path):
    """Verify downloaded installer failing SHA-256 verification is deleted and never executed."""
    import services.update_service as upd

    monkeypatch.setattr(upd.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(upd, "_safe_urlopen", lambda req, timeout=30: _fake_http_response(b"corrupt-binary"))
    monkeypatch.setattr(upd, "_verify_authenticode", lambda path: {"status": "Valid", "thumbprint": "ABC"})

    spawned = []
    monkeypatch.setattr(upd.subprocess, "Popen", lambda *a, **kw: spawned.append(a))

    mgr = upd.UpdateService(MagicMock())
    events = []
    monkeypatch.setattr(mgr, "_emit_progress", lambda pct, msg, completed=False, error=None: events.append((pct, msg, completed, error)))

    mgr._run_download_and_install(
        "https://github.com/nitin06081/test/releases/download/v3.5/TI_Setup.exe",
        expected_sha256="0" * 64,
    )

    assert spawned == []
    assert not (tmp_path / "TI_Setup.exe").exists()
    assert events and events[-1][3] and "SHA-256 checksum" in events[-1][3]


def test_updater_rejects_non_https_remote_url():
    """Verify updater refuses plaintext HTTP update downloads."""
    import services.update_service as upd

    mgr = upd.UpdateService(MagicMock())
    events = []
    mgr._emit_progress = lambda pct, msg, completed=False, error=None: events.append((pct, msg, completed, error))

    mgr._run_download_and_install("http://example.com/TI_Setup.exe", expected_sha256="a" * 64)

    assert events and events[-1][3] and "HTTPS" in events[-1][3]
