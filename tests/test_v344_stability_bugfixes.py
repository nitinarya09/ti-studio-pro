"""Regression tests covering critical v3.4.4 stabilization bugfixes."""

import os
import sys
import sqlite3
import pandas as pd

from services.epay_service import EpayService, extract_voucher_token
from services.payroll_downloader_service import PayrollDownloaderService
import services.payroll_downloader_service as pds_mod
import merge_logic
import flag_4


class _DummyWorkspace:
    def __init__(self, treasury_dir):
        self._treasury_dir = str(treasury_dir)

    def _get_treasury_dir(self, treasury_name=None):
        return self._treasury_dir


class _DummyEpayAPI:
    def __init__(self, storage_root, treasury_dir, base_dir):
        self._settings = {
            "storage_root": str(storage_root),
            "downloader_folder": str(storage_root),
            "current_user": "nitin",
            "current_treasury": "Bhopal",
        }
        self._current_treasury = "Bhopal"
        self.current_treasury = "Bhopal"
        self._window = None
        self._base_dir = str(base_dir)
        self._current_results = {}
        self.workspace = _DummyWorkspace(treasury_dir)

    def _push_call(self, fn_name, *args):
        return None


def test_open_epay_folder_step5_account_vch_token_fallback(tmp_path, monkeypatch):
    """Step 5 account fallback in open_epay_folder must compute vch_token cleanly without NameError."""
    storage_root = tmp_path / "storage"
    treasury_dir = storage_root / "nitin" / "050"
    fallback_dir = treasury_dir / "999_42"
    fallback_dir.mkdir(parents=True)

    # File contains clean_acc ("334455667788") and clean_amt ("12500"), while
    # folder name "999_42" intentionally skips Steps 1-4 ("5_" sr_val prefix).
    epay_file = fallback_dir / "epay_334455667788_12500.xlsx"
    epay_file.write_bytes(b"dummy")

    monkeypatch.setattr(merge_logic, "DB_NAME", str(tmp_path / "missing.db"))
    monkeypatch.setattr("services.epay_service.get_all_desktop_dirs", lambda: [])

    api = _DummyEpayAPI(storage_root, treasury_dir, tmp_path)
    svc = EpayService(api)

    opened_paths = []
    monkeypatch.setattr(svc, "_open_directory_in_os", lambda p: opened_paths.append(p))

    row_data = {
        "SrNo": "5",
        "Voucher_Number": "050_2024_0042",
        "Account_Number": "334455667788",
        "Amount_Paid": "12500",
    }
    assert extract_voucher_token("050_2024_0042".lower()) == extract_voucher_token("999_42")

    res = svc.open_epay_folder(row_data)
    assert res.get("success") is True, f"Expected Step 5 fallback open to succeed, got: {res}"
    assert opened_paths == [str(fallback_dir)]


def test_download_batch_http_recovers_local_session_without_unbound_error(tmp_path, monkeypatch):
    """_download_batch_http initializes local_session before loop and recovers cleanly on 302/login page."""
    monkeypatch.setattr(pds_mod.time, "sleep", lambda _s: None)

    class _MockResp:
        def __init__(self, status_code, text="", content=b""):
            self.status_code = status_code
            self.text = text
            self.content = content

    payload = b"%PDF-1.4\n" + (b"PAYBILL_DATA_" * 40)

    class _ExpiredSession:
        def get(self, url, **kwargs):
            return _MockResp(302, text="<html>j_username</html>")

    class _ValidSession:
        def get(self, url, **kwargs):
            if "generateReport" in url:
                return _MockResp(200, text="<html>Generated</html>")
            return _MockResp(200, content=payload)

    recover_calls = []
    monkeypatch.setattr(
        pds_mod.session_manager,
        "recover_session",
        lambda log_cb=None: recover_calls.append(1) or True,
    )
    monkeypatch.setattr(
        pds_mod.session_manager,
        "get_http_session",
        lambda max_workers=None: _ValidSession(),
    )

    class _DummyDownloaderAPI:
        def _push_call(self, *args, **kwargs):
            return None

    svc = PayrollDownloaderService(api=_DummyDownloaderAPI())

    target1 = tmp_path / "PayBill_2041_050_101_202506.xls"
    marker1 = tmp_path / "PayBill_2041_050_101_202506.xls.marker"
    target2 = tmp_path / "PayBill_2041_050_102_202506.xls"
    marker2 = tmp_path / "PayBill_2041_050_102_202506.xls.marker"

    tasks = [
        {"bill_no": "B101", "voucher_no": "101", "target_filepath": str(target1), "marker_file": str(marker1)},
        {"bill_no": "B102", "voucher_no": "102", "target_filepath": str(target2), "marker_file": str(marker2)},
    ]

    svc.stats["total"] = len(tasks)
    svc._download_batch_http(_ExpiredSession(), tasks[:1], max_workers=1, output_dir=str(tmp_path))
    svc._download_batch_http(_ValidSession(), tasks[1:], max_workers=1, output_dir=str(tmp_path))

    assert len(recover_calls) == 1
    assert target1.exists() and target1.read_bytes() == payload
    assert marker1.exists() and marker1.read_text(encoding="utf-8") == "DONE"
    assert target2.exists() and target2.read_bytes() == payload
    assert marker2.exists() and marker2.read_text(encoding="utf-8") == "DONE"
    assert svc.stats["success"] == 2
    assert svc.stats["failed"] == 0


def test_flag4_run_epay_analysis_fallback_db_no_nameerror(tmp_path, monkeypatch):
    """flag_4.run_epay_analysis falls back cleanly when merge_logic.DB_NAME is None (frozen & unfrozen)."""
    monkeypatch.setattr(merge_logic, "DB_NAME", None)

    df = pd.DataFrame([
        {
            "SrNo": "1",
            "Account_Number": "334455667788",
            "Amount_Paid": "5000",
            "UTR_Number": "UTR0001",
            "Date_Of_Payment": "15/06/2025",
            "IFSC_Code": "SBIN0001234",
        },
        {
            "SrNo": "2",
            "Account_Number": "334455667788",
            "Amount_Paid": "5000",
            "UTR_Number": "UTR0002",
            "Date_Of_Payment": "15/06/2025",
            "IFSC_Code": "SBIN0001234",
        },
    ])

    # Case A: Frozen app fallback path resolves payments.db beside sys.executable
    frozen_dir = tmp_path / "frozen_app"
    frozen_dir.mkdir(parents=True)
    fake_exe = frozen_dir / "TI_Studio.exe"
    epay_excel = frozen_dir / "334455667788_epay.xlsx"
    pd.DataFrame([
        {"UTR": "UTR0001", "Status": "Success", "Amount": 5000},
        {"UTR": "UTR0002", "Status": "Success", "Amount": 5000},
    ]).to_excel(epay_excel, index=False)

    db_file = frozen_dir / "payments.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE epay_downloads_metadata (SrNo TEXT PRIMARY KEY, FilePath TEXT)")
    conn.executemany(
        "INSERT INTO epay_downloads_metadata (SrNo, FilePath) VALUES (?, ?)",
        [("1", str(epay_excel)), ("2", str(epay_excel))],
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))

    res_frozen = flag_4.run_epay_analysis(df, "Flag 4")
    assert res_frozen["summary"]["total_groups"] == 1
    assert res_frozen["summary"]["verified_groups"] == 1
    assert len(res_frozen["verified_df"]) == 2
    assert (res_frozen["verified_df"]["E-Pay Status"] == "Potential Fraud").all()

    # Case B: Unfrozen fallback path resolves payments.db beside flag_4.__file__ without NameError
    unfrozen_dir = tmp_path / "unfrozen_dir"
    unfrozen_dir.mkdir(parents=True)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(flag_4, "__file__", str(unfrozen_dir / "flag_4.py"))

    res_unfrozen = flag_4.run_epay_analysis(df, "Flag 4")
    assert res_unfrozen["summary"]["total_groups"] == 0
    assert res_unfrozen["verified_df"].empty
