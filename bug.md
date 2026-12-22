# Outstanding Bug Report — TI Studio Pro v3.4.4

**Date:** 2026-09-25 (updated 2026-11-05)
**Scope:** Full-codebase review (7 parallel reviewers, ~11,300 lines Python + ~15,600 lines JS)

## Tally

**32 bugs identified** = **31 fixed** + **1 outstanding**.

> **v3.4.4 update:** All audit-critical and silent misconfiguration bugs have been resolved:
> - **B-02** (CR-01 Cartesian multiplication) fixed via DuckDB `QUALIFY ROW_NUMBER() OVER (PARTITION BY pol.pol_vch_no, pol.pol_acc ORDER BY ...)` enforcing 1-to-1 period/voucher match.
> - **B-04** (Flag 5 thresholds) fixed: `custom_params` accepted and applied to `min_pay_bill` and `min_fvc_bill`.
> - **B-06** (Flag 1 Major Head) fixed: case-insensitive `mh_col` resolution across DuckDB and pandas paths.
> - **B-09** (Flag 11 & 13 dates) fixed: robust regex matching for dot-separated, slash, and timestamped dates in DuckDB.
> - **B-10** (Flag 9 year extraction) fixed: robust regex 4-digit year extraction for `YYYY/MM/DD`, `DD.MM.YYYY`, etc.
> - **B-16** (VLC summary) fixed: queries full active SQLite database (`ddo_payments`) for true voucher and scheme totals.
> - **B-31** (Cross-voucher file pollution) fixed: restricted folder resolution and sibling consolidation to enforce exact serial numbers and full structured voucher match, stopping cross-copying of attachments between distinct vouchers.
> - **Flag 32 Regex edge case** fixed: restricted detail head regex to exclude non-wages 3-digit codes (e.g. `202`).
> - **Flag 8 Summary & UI** fixed: added `Amount_Paid`, `TA_Share_Pct`, and `_key` to summary dataframe, resolving test regressions.
> - **B-11** (malformed CSV recovery) safe half is active (row-loss warning logged); recovery design remains open.

| Category | Count | Items |
|---|---|---|
| Fixed | 31 | 1–8, B-01, B-02, B-04, B-05, B-06, B-07, B-08, B-09, B-10, B-12, B-13, B-14, B-15, B-16, B-17, B-18, B-19, B-20, B-21, B-22, B-23, B-31 |
| Outstanding — split decision | 1 | B-11 (logging half fixed; recovery half open) |
| Duplicate, already fixed | 1 | B-03 (= item 5) |

---

## Fixed in v3.4.4

| # | Bug | File | Fix |
|---|-----|------|-----|
| 1 | Missing `sqlite3` import | `services/epay_service.py:8` | Added import |
| 2 | Missing `json` import | `services/cross_audit_service.py:13` | Added import |
| 3 | SQL injection + connection leak | `services/audit_service.py:552` | Cast `offset`/`limit` to `int`; escaped column identifiers; `finally` conn.close() |
| 4 | Non-atomic `DROP`/`CREATE TABLE` | `POL Analyser/vlc_logic.py` | Wrapped swap in a transaction |
| 5 | Destructive `os.remove()` before rewrite | `POL Analyser/merge_logic.py:806` | Build `.building`, checkpoint WAL, then `os.replace` |
| 6 | Plaintext credential leftover | `services/workspace_service.py:171` | Cleanup includes `POL Downloader/credentials.txt` |
| 7 | Decrypt failure returned raw data | `infrastructure/credential_vault.py:116,133` | Now raises instead of returning ciphertext/plaintext |
| 8 | Non-atomic settings save | `services/workspace_service.py:84` | `RLock` + temp-write/`os.replace` |
| B-01 | Project-switch status mismatch | `web/js/workspace_ui.js:118` | Accepts `'success'` as well as `'switched'` |
| B-02 | CR-01 ghost diverted inflation | `services/cross_audit_service.py:615` | Enforce 1-to-1 match with DuckDB `QUALIFY ROW_NUMBER() OVER (PARTITION BY pol.pol_vch_no, pol.pol_acc ORDER BY ...)` matching period first |
| B-04 | Flag 5 minimum-bill thresholds ignored | `services/audit_service.py:711`, `POL Analyser/flag_5.py:165` | Added `custom_params` support, passed `flag_num=5`, applied `min_pay_bill` and `min_fvc_bill` |
| B-05 | Flag 19 threshold setting has no effect | `services/audit_service.py` | Reads `default_threshold`, per-scheme overrides, empty list = all schemes |
| B-06 | Flag 1 major-head filter ignored | `POL Analyser/flag_1.py:270` | Case-insensitive `mh_col` resolution across major head variants |
| B-07 | Flag 32 matches unrelated detail heads | `POL Analyser/flag_32.py:99` | Anchored regex accepts `02`, `2`, `002`, `0201`, `02.001`, `2.001` and rejects `102`, `1202`, `2202`, `2002`, `2024`, `202` |
| B-08 | Payroll DA bypasses official schedule | `PayRoll Analyser/payroll_rule_engine.py` | Official CPC schedule is authoritative; `custom_rate` is only a fallback |
| B-09 | Flags 11/13 unparseable dates | `POL Analyser/flag_11.py`, `POL Analyser/flag_13.py` | DuckDB regex extracts `YYYY-MM` from dot dates (`15.08.2024`), timestamps, and ISO formats |
| B-10 | Flag 9 drops slash-formatted years | `POL Analyser/flag_9.py:255` | DuckDB regex extracts 4-digit integer year for `YYYY/MM/DD`, `DD.MM.YYYY`, etc. |
| B-11 | CSV merge drops malformed rows | `POL Analyser/merge_logic.py` | **Partially fixed:** row-loss warning logged when lines mismatch |
| B-12 | `_clean_date_value` corrupts ISO dates | `POL Analyser/merge_logic.py:370` | ISO dates keep day/month order |
| B-13 | VLC Excel loads whole workbook | `POL Analyser/vlc_logic.py` | Spools to a temp CSV in 20k-row batches, then DuckDB scans |
| B-14 | VLC link false "enriched" | `services/vlc_service.py:796` | Requires at least one non-null `VLC_DHCD`/`VLC_SHCD` |
| B-15 | Preview export race | `services/pol_service.py` | Read transaction gives consistent snapshot |
| B-16 | VLC summary computed from 100-row sample | `services/vlc_service.py:910` | Queries full active SQLite table (`ddo_payments`) for true voucher and scheme totals |
| B-17 | Retry uses wrong dates/SNA/treasury | `services/pol_service.py:1070` | Normalises bill type via `_normalize_sna_val`, formats dates, preserves DDO list |
| B-18 | Preview filter cache stale | `services/pol_service.py:140` | `_merge_worker` now invalidates `_preview_options_cache` |
| B-19 | Payroll "Sustained Cases" sheet always empty | `PayRoll Analyser/payroll_exporter.py` | Stable `Case_ID`s attached before caching, joined from `payroll_case_reviews`, with Pending Review sheet |
| B-20 | Settings corruption swallowed | `app.py:73` | Preserves `.corrupt` copy, writes error, warns user |
| B-21 | XSS in omni-search | `web/js/omni_search.js:246` | Raw query escaped via `_escHtml` |
| B-22 | Non-atomic write to active sqlite | `services/workspace_service.py:698` | Checkpoints WAL, closes handle before copying; target copies checkpointed DB |
| B-23 | Unvalidated project-switch inputs | `services/workspace_service.py:947` | Path traversal protection (`os.path.commonpath`), type checks on treasury/financial year |
| B-31 | Cross-voucher file pollution in VouD and sibling consolidation | `POL Analyser/epayment_downloader.py`, `POL Analyser/VouD/standalone_voucher_automation.py`, `web/voud/standalone_voucher_automation.py`, `services/epay_service.py`, `services/export_service.py` | Fixed over-broad bare voucher token matching and unconstrained account/amount cross-syncing that caused different vouchers sharing voucher numbers or beneficiary accounts to copy files across folders |

---

## Still Outstanding

- **B-11 (Recovery half):** `POL Analyser/merge_logic.py:270`
  - **Risk:** Medium (data completeness)
  - **Status:** Safe half active (row-loss warning logged when lines mismatch).
  - **Still Open:** Automatic row-repair strategy (multiline unescaped quotes) requires format sign-off.
