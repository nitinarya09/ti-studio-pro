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

## GitHub Repository & Release Publishing Workflow

Our TI Studio Pro project is published on GitHub (Public, for code + official Releases):
- **GitHub Repo:** `https://github.com/nitinarya09/ti-studio-pro`
- **Local Git Folder:** `D:\BUILDING and TESTING\GITHUB REPOS\ti-studio`
- **Auto-Sync Script:** `D:\BUILDING and TESTING\GITHUB REPOS\sync_from_backup_zips.ps1`
- **GitHub CLI:** `C:\Program Files\GitHub CLI\gh.exe` (already authenticated as `nitinarya09`)

Whenever the user asks to update GitHub or publish a release for TI Studio Pro, follow this workflow:
1. Run the mandatory project backup script first (if any source changes were made).
2. Sync the latest TI Studio Pro source backup ZIP into the GitHub repo and push:
   ```powershell
   & "D:\BUILDING and TESTING\GITHUB REPOS\sync_from_backup_zips.ps1" -Project ti-studio
   ```
   *(This preserves `.gitignore` and `README.md` automatically.)*
3. Update `D:\BUILDING and TESTING\GITHUB REPOS\ti-studio\README.md` whenever version numbers, modules, or major features change, then commit and push.
4. When the user explicitly asks to upload/publish a release, attach the built `.exe` / portable files via:
   ```powershell
   & "C:\Program Files\GitHub CLI\gh.exe" release create v<VERSION> "<FILE_1>" "<FILE_2>" --repo nitinarya09/ti-studio-pro --title "TI Studio Pro v<VERSION>" --generate-notes
   ```
5. **Single Unified Installer Naming (from next build onward):**
   - `setup.iss` outputs a single versioned installer `TI_Studio_Pro_Setup_v<VERSION>.exe` (handles both fresh install and in-place upgrade). No separate patch EXE is produced.
6. **Safety Rules:**
   - Never run build `.bat` files unless the user explicitly asks.
   - Never commit secrets, `.env`, `*.key`, `USER_DATA/`, `*.db`, `*.zip`, or `*.exe` to Git history (only attach built binaries to GitHub Releases).
   - Before pushing, double-check that no real user credentials or sensitive files are staged since this repo is **Public**.
