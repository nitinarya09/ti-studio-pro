# TI Studio Pro — Workspace Rules

## MANDATORY: Backup Before Every Change

**Before making ANY code or configuration modification to this project**, you MUST first execute the backup script with a short description of what is being changed:

```powershell
& 'C:\Users\nitin\AppData\Local\Python\pythoncore-3.14-64\python.exe' 'back-up\do_backup.py' '<short_change_title>'
```

This creates a full timestamped snapshot of the project in `back-up/backup_YYYYMMDD_HHMMSS_<short_change_title>/` and creates a source zip `TI_Studio_Pro_v3.4.4_Source_Backup_YYYYMMDD_HHMMSS_<short_change_title>.zip` in `back-up/` and `D:\BUILDING and TESTING\00 BACKUP FILES\`.

### Rules:
1. **Always run the backup first** — even for small changes or single-line fixes. Include a descriptive `<short_change_title>` (e.g. `'raw_file_opening_fix'`).
2. **Do not skip this step** — the backup takes ~2 seconds and prevents data loss.
3. After the backup succeeds, proceed with code edits.
4. If backup fails, **stop and report the error** to the user before making any changes.
5. In every response where changes were made, mention the backup zip name so the user has immediate access to restore.

## MANDATORY: Do NOT Run Build Batch Files Automatically
- NEVER execute `build_exe.bat`, `build_installer.bat`, or build batch files unless the user explicitly asks to build or compile.
- Make all code modifications directly in the source code files.
