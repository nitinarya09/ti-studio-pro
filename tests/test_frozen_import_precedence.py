# -*- coding: utf-8 -*-
"""Regression tests for frozen PYZ import precedence and VLC SQLite index creation."""

import inspect
import os
import sqlite3
import sys

from services import common
import flag_5
import vlc_logic


def test_ensure_app_paths_strips_and_blocks_frozen_subdirs(monkeypatch, tmp_path):
    """Frozen builds must never put _internal subdirs on sys.path ahead of PYZ.pyz."""
    fake_base = tmp_path / "_internal"
    fake_analyser = fake_base / "POL Analyser"
    fake_downloader = fake_base / "POL Downloader"
    fake_payroll = fake_base / "PayRoll Analyser"
    fake_voud = fake_analyser / "VouD"
    for d in (fake_analyser, fake_downloader, fake_payroll, fake_voud):
        d.mkdir(parents=True)

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(common, "BASE_DIR", str(fake_base))
    monkeypatch.setattr(common, "ANALYSER_DIR", str(fake_analyser))
    monkeypatch.setattr(common, "DOWNLOADER_DIR", str(fake_downloader))
    monkeypatch.setattr(common, "PAYROLL_DIR", str(fake_payroll))

    monkeypatch.setattr(
        sys,
        "path",
        [str(fake_analyser), str(fake_downloader), str(fake_payroll), str(fake_voud), str(fake_base)],
    )

    common.ensure_app_paths()
    assert str(fake_base) in sys.path
    assert str(fake_analyser) not in sys.path
    assert str(fake_downloader) not in sys.path
    assert str(fake_payroll) not in sys.path

    common.ensure_app_paths([str(fake_voud), str(fake_analyser)])
    assert str(fake_voud) not in sys.path
    assert str(fake_analyser) not in sys.path


def test_ensure_app_paths_adds_existing_dirs_in_dev_mode(monkeypatch, tmp_path):
    """Source/dev mode should expose existing subpackage directories on sys.path."""
    dev_analyser = tmp_path / "POL Analyser"
    dev_downloader = tmp_path / "POL Downloader"
    dev_payroll = tmp_path / "PayRoll Analyser"
    for d in (dev_analyser, dev_downloader, dev_payroll):
        d.mkdir(parents=True)

    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(common, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(common, "ANALYSER_DIR", str(dev_analyser))
    monkeypatch.setattr(common, "DOWNLOADER_DIR", str(dev_downloader))
    monkeypatch.setattr(common, "PAYROLL_DIR", str(dev_payroll))
    monkeypatch.setattr(sys, "path", [str(tmp_path)])

    common.ensure_app_paths()
    assert str(dev_analyser) in sys.path
    assert str(dev_downloader) in sys.path
    assert str(dev_payroll) in sys.path

    # Calling again must not duplicate entries
    common.ensure_app_paths([str(dev_analyser)])
    assert sys.path.count(str(dev_analyser)) == 1


def test_flag5_accepts_custom_params():
    """Guard against loading stale flag_5 lacking custom_params."""
    sig = inspect.signature(flag_5.run_analysis)
    assert "custom_params" in sig.parameters


def test_vlc_recreate_sqlite_indexes_creates_indexes_cleanly(tmp_path, capsys):
    """_recreate_sqlite_indexes must create native SQLite indexes without DuckDB syntax errors."""
    db_file = tmp_path / "test_vlc.db"
    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute(
            'CREATE TABLE "ddo_payments" ('
            '"DDO_Code" TEXT, "Amount_Paid" REAL, "Voucher_No" TEXT, "Extra_Col" TEXT)'
        )
        conn.execute(
            'INSERT INTO "ddo_payments" VALUES ("1234", 500.0, "V001", "x")'
        )
        conn.commit()
    finally:
        conn.close()

    vlc_logic._recreate_sqlite_indexes(str(db_file), "ddo_payments")
    captured = capsys.readouterr()
    assert "index recreation:" not in captured.out

    check_conn = sqlite3.connect(str(db_file))
    try:
        indexes = {
            row[0]
            for row in check_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='ddo_payments'"
            ).fetchall()
        }
    finally:
        check_conn.close()

    assert indexes == {
        "idx_ddo_payments_ddo_code",
        "idx_ddo_payments_amount_paid",
        "idx_ddo_payments_voucher_no",
    }


def test_voud_packaging_paths_and_hygiene_guard():
    """Verify standalone_voucher_automation is in PyInstaller pathex and hygiene PYZ guard."""
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    spec_text = open(os.path.join(root, "TI_Studio_Pro.spec"), encoding="utf-8").read()
    bat_text = open(os.path.join(root, "build_portable_exe.bat"), encoding="utf-8").read()
    assert "web\\\\voud" in spec_text
    assert ('--paths="web\\voud"' in bat_text or '"TI_Studio_Pro.spec"' in bat_text)
    assert "standalone_voucher_automation" in spec_text

    sys.path.insert(0, os.path.join(root, "tools"))
    import verify_build_hygiene
    assert "standalone_voucher_automation" in verify_build_hygiene.REQUIRED_PYZ_MODULES

    voud_dir = os.path.join(root, "web", "voud")
    common.ensure_app_paths([voud_dir])
    import standalone_voucher_automation
    assert callable(standalone_voucher_automation.run_scraper)
