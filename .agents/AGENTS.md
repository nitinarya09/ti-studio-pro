# TI Studio Pro — Agent Rules

## MANDATORY: Backup Before Every Change

**Before making ANY code modification to this project**, you MUST first run the backup script with a short description of what is being changed:

```powershell
& 'C:\Users\nitin\AppData\Local\Python\pythoncore-3.14-64\python.exe' 'back-up\do_backup.py' '<short_change_title>'
```

This creates a full timestamped snapshot in `back-up/backup_YYYYMMDD_HHMMSS_<short_change_title>/` and zip archive `TI_Studio_Pro_v3.4.4_Source_Backup_YYYYMMDD_HHMMSS_<short_change_title>.zip` in `back-up/` and `D:\BUILDING and TESTING\00 BACKUP FILES\`.

### Rules:
1. **Always run the backup first** — even for small changes. Include a descriptive `<short_change_title>` (e.g. `'raw_file_opening_fix'`).
2. **Do not skip this step** — the backup takes ~2 seconds and prevents data loss.
3. After backup succeeds, proceed with code edits.
4. If backup fails, **stop and report the error** to the user before making any changes.
5. When telling the user what backup was created, mention the zip name (e.g. `TI_Studio_Pro_v3.4.2_Source_Backup_YYYYMMDD_HHMMSS_raw_file_opening_fix.zip`) so they can restore it if needed.

### Files covered by backup:
- All `.py`, `.js`, `.html`, `.css` source files and configuration assets
- All subdirectories except `__pycache__`, `.git`, `back-up`, `build`, `dist`, `Output`, `USER_DATA`, `chrome_profile`, `html_dumps`
- Database files (`.db`, `.sqlite`, `.sqlite3`, `-journal`, `.db-wal`, `.db-shm`) are excluded

### Restore from backup:
To restore a backup, copy the contents of the desired `back-up\backup_YYYYMMDD_HHMMSS\` folder back into `D:\BUILDING and TESTING\TI Studio Pro Development\TI Studio Pro v3.4.4 (Developer Edition)\`.

> **Version note:** Consolidated `3.4.4.a` fixes into `TI Studio Pro v3.4.4 (Developer Edition)` (`APP_VERSION = "3.4.4"`).

## MANDATORY: Do NOT Run Build Batch Files Automatically

**NEVER execute `build_exe.bat` or any build/compilation batch files in this project unless the user explicitly asks you to build or compile the executable.**
- Make all code modifications, bug fixes, and feature updates directly in the source code (`.py`, `.js`, `.html`, `.css`).
- Only run `build_exe.bat` when the user gives explicit, affirmative instructions to do so.

