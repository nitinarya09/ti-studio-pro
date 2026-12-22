# -*- coding: utf-8 -*-
"""Hermetic tests for High-Risk Beneficiary Radar, Check 32/33, and server-side flag search."""
import os
import sqlite3
import tempfile
import unittest
import openpyxl

import merge_logic
from api import TIStudioAPI


class TestRadarAndChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._orig_db = getattr(merge_logic, "DB_NAME", None)
        cls._orig_table = getattr(merge_logic, "TABLE_NAME", "ddo_payments")
        cls._tmp_dir = tempfile.TemporaryDirectory()
        cls.db_path = os.path.join(cls._tmp_dir.name, "payments.db")

        conn = sqlite3.connect(cls.db_path)
        conn.execute(
            """
            CREATE TABLE ddo_payments (
                DDO_Code TEXT,
                Major_Head TEXT,
                Bill_Type TEXT,
                Voucher_Number TEXT,
                Date_Of_Payment TEXT,
                Account_Number TEXT,
                Party_Name TEXT,
                Amount_Paid REAL,
                Narration TEXT,
                VLC_VOU_NO TEXT,
                VLC_AMOUNT REAL,
                VLC_DHCD TEXT,
                VLC_SHCD TEXT,
                VLC_GHCD TEXT,
                VLC_SEC_MHCD TEXT,
                VLC_DDO_CD TEXT,
                VLC_MONTH TEXT,
                VLC_YEAR TEXT
            )
            """
        )
        pol_rows = [
            ("DDO1", "2055", "FVC Bill", "VCH101", "15/01/2026", "11243310403", "APEX TRADERS", 600000.0, "Daily labour mazdoor wages", "VCH101", 600000.0, "02", "0101", "101", "2055", "DDO1", "01", "2026"),
            ("DDO1", "2245", "FVC Bill", "VCH102", "20/01/2026", "11243310403", "APEX TRADERS", 550000.0, "Aapda disaster relief", "VCH102", 550000.0, "50", "0102", "102", "2245", "DDO1", "01", "2026"),
            ("DDO2", "2245", "FVC Bill", "VCH103", "25/01/2026", "2233445566", "BETA BUILDERS", 350000.0, "Emergency flood relief", "VCH103", 350000.0, "50", "0102", "102", "2245", "DDO2", "01", "2026"),
            ("DDO2", "2055", "FVC Bill", "VCH104", "02/02/2026", "3344556677", "GAMMA SERVICES", 125000.0, "Contingency manpower", "VCH104", 125000.0, "02", "0101", "101", "2055", "DDO2", "02", "2026"),
        ]
        conn.executemany(
            f"INSERT INTO ddo_payments VALUES ({','.join(['?'] * 18)})",
            pol_rows,
        )

        # Populate overlapping summary tables so Radar has CRITICAL (6 checks), HIGH (4 checks), and ELEVATED (2 checks)
        entities_by_flag = {
            1: [
                ("11243310403", "APEX TRADERS", 650000.0, "DDO1", 1, 1),
                ("2233445566", "BETA BUILDERS", 350000.0, "DDO2", 2, 2),
                ("3344556677", "GAMMA SERVICES", 125000.0, "DDO2", 3, 3),
            ],
            2: [
                ("11243310403", "APEX TRADERS", 600000.0, "DDO1", 1, 1),
                ("2233445566", "BETA BUILDERS", 300000.0, "DDO2", 2, 2),
                ("3344556677", "GAMMA SERVICES", 100000.0, "DDO2", 3, 3),
            ],
            3: [
                ("11243310403", "APEX TRADERS", 550000.0, "DDO1", 1, 1),
                ("2233445566", "BETA BUILDERS", 250000.0, "DDO2", 2, 2),
            ],
            4: [
                ("11243310403", "APEX TRADERS", 500000.0, "DDO1", 1, 1),
                ("2233445566", "BETA BUILDERS", 200000.0, "DDO2", 2, 2),
            ],
            5: [("11243310403", "APEX TRADERS", 450000.0, "DDO1", 1, 1)],
            6: [("11243310403", "APEX TRADERS", 400000.0, "DDO1", 1, 1)],
        }
        for flag_id, ents in entities_by_flag.items():
            conn.execute(
                f"""
                CREATE TABLE flag_{flag_id}_summary (
                    Account_Number TEXT,
                    Party_Name TEXT,
                    Total_Amount REAL,
                    DDO_Code TEXT,
                    _rank INTEGER,
                    _sort_rank INTEGER
                )
                """
            )
            conn.executemany(
                f"INSERT INTO flag_{flag_id}_summary VALUES (?, ?, ?, ?, ?, ?)",
                ents,
            )

        conn.execute(
            """
            CREATE TABLE flag_1_detail (
                Account_Number TEXT,
                Party_Name TEXT,
                Amount_Paid REAL,
                Voucher_Number TEXT,
                Date_Of_Payment TEXT,
                DDO_Code TEXT,
                _rank INTEGER,
                _sort_rank INTEGER
            )
            """
        )
        conn.executemany(
            "INSERT INTO flag_1_detail VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("11243310403", "APEX TRADERS", 350000.0, "VCH101", "10/01/2026", "DDO1", 1, 0),
                ("11243310403", "APEX TRADERS", 300000.0, "VCH102", "20/01/2026", "DDO1", 1, 0),
                ("2233445566", "BETA BUILDERS", 350000.0, "VCH103", "25/01/2026", "DDO2", 2, 1),
            ],
        )
        conn.commit()
        conn.close()

        merge_logic.DB_NAME = cls.db_path
        merge_logic.TABLE_NAME = "ddo_payments"

        cls.api = TIStudioAPI({"storage_root": os.path.join(cls._tmp_dir.name, "storage")}, cls._tmp_dir.name)
        cls.api.pol.db_path = cls.db_path

    @classmethod
    def tearDownClass(cls):
        merge_logic.DB_NAME = cls._orig_db
        merge_logic.TABLE_NAME = cls._orig_table
        cls._tmp_dir.cleanup()

    def test_01_get_high_risk_beneficiary_radar_kpis_and_rows(self):
        """Verify High-Risk Beneficiary Radar calculates KPIs and cross-checks entities accurately."""
        res = self.api.audit.get_high_risk_beneficiary_radar(min_checks=2, page=1, page_size=20)
        self.assertNotIn("error", res, f"Radar failed with error: {res.get('error')}")
        kpis = res.get("kpis", {})
        self.assertEqual(kpis.get("total_multi_flagged"), 3)
        self.assertGreater(kpis.get("critical_entities", 0), 0, "Expected critical entities")
        self.assertGreater(kpis.get("high_risk_entities", 0), 0, "Expected high-risk entities")
        self.assertGreater(len(res.get("rows", [])), 0)

    def test_02_radar_risk_tier_filter(self):
        """Verify risk tier filter isolates CRITICAL, HIGH, and ELEVATED entities accurately."""
        crit = self.api.audit.get_high_risk_beneficiary_radar(min_checks=2, risk_tier="CRITICAL")
        high = self.api.audit.get_high_risk_beneficiary_radar(min_checks=2, risk_tier="HIGH")
        elev = self.api.audit.get_high_risk_beneficiary_radar(min_checks=2, risk_tier="ELEVATED")
        self.assertEqual([r["account"] for r in crit["rows"]], ["11243310403"])
        self.assertEqual([r["account"] for r in high["rows"]], ["2233445566"])
        self.assertEqual([r["account"] for r in elev["rows"]], ["3344556677"])

    def test_03_radar_search_filter(self):
        """Verify radar search filters accurately by account number and party name."""
        res_acc = self.api.audit.get_high_risk_beneficiary_radar(min_checks=2, search="11243310403")
        self.assertEqual(len(res_acc["rows"]), 1)
        self.assertEqual(res_acc["rows"][0]["account"], "11243310403")

        res_name = self.api.audit.get_high_risk_beneficiary_radar(min_checks=2, search="beta builders")
        self.assertEqual(len(res_name["rows"]), 1)
        self.assertEqual(res_name["rows"][0]["account"], "2233445566")

    def test_04_export_high_risk_radar(self):
        """Verify Radar Excel export produces a valid workbook in temporary storage."""
        out_path = os.path.join(self._tmp_dir.name, "radar_export.xlsx")
        orig_dialog = self.api.save_file_dialog
        self.api.save_file_dialog = lambda def_name="": out_path
        try:
            res = self.api.audit.export_high_risk_radar(min_checks=2)
        finally:
            self.api.save_file_dialog = orig_dialog

        self.assertEqual(res.get("status"), "success")
        self.assertTrue(os.path.exists(out_path))
        wb = openpyxl.load_workbook(out_path, read_only=True)
        self.assertIn("High-Risk Beneficiary Radar", wb.sheetnames)
        wb.close()

    def test_05_check_32_and_33_execution(self):
        """Verify Check 32 (FVC Labour) and Check 33 (MH 2245 Aapda) execute cleanly on synthetic DB."""
        res32 = self.api.audit._run_flag_function(32, self.db_path, "ddo_payments")
        res33 = self.api.audit._run_flag_function(33, self.db_path, "ddo_payments")
        self.assertIsNone(res32.get("error"))
        self.assertIsNone(res33.get("error"))
        self.assertGreater(len(res32.get("flagged_df", [])), 0)
        self.assertGreater(len(res33.get("flagged_df", [])), 0)

    def test_06_radar_sorting_options(self):
        """Verify sorting by checks, amount, and party name."""
        by_checks = self.api.audit.get_high_risk_beneficiary_radar(min_checks=2, sort_by="checks")
        by_amount = self.api.audit.get_high_risk_beneficiary_radar(min_checks=2, sort_by="amount")
        by_party = self.api.audit.get_high_risk_beneficiary_radar(min_checks=2, sort_by="party")
        self.assertEqual([r["account"] for r in by_checks["rows"]], ["11243310403", "2233445566", "3344556677"])
        self.assertEqual([r["account"] for r in by_amount["rows"]], ["11243310403", "2233445566", "3344556677"])
        self.assertEqual([r["party_name"] for r in by_party["rows"]], ["APEX TRADERS", "BETA BUILDERS", "GAMMA SERVICES"])

    def test_07_server_page_search_specific_account(self):
        """Verify searching for account 11243310403 returns matching summary and detail rows via get_flag_page."""
        res_summary = self.api.audit.get_flag_page(1, view_type="flagged", offset=0, limit=50, search="11243310403")
        self.assertEqual(res_summary.get("status"), "success")
        self.assertEqual(res_summary.get("total"), 1)
        self.assertEqual(res_summary["rows"][0]["Account_Number"], "11243310403")

        res_detail = self.api.audit.get_flag_page(1, view_type="detail", offset=0, limit=50, search="11243310403")
        self.assertEqual(res_detail.get("status"), "success")
        self.assertEqual(res_detail.get("total"), 2)
        self.assertTrue(all(r["Account_Number"] == "11243310403" for r in res_detail["rows"]))


if __name__ == "__main__":
    unittest.main()
