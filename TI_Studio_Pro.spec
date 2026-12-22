# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('POL Downloader\\ddo.txt', 'POL Downloader'), ('POL Downloader\\try.txt', 'POL Downloader'), ('POL Downloader\\logo.ico', '.'), ('POL Downloader\\logo.png', '.'), ('POL Downloader\\cag logo.png', '.'), ('tools\\vlc_bridge', 'tools\\vlc_bridge'), ('lib\\ojdbc11.jar', 'lib'), ('data\\accounting_directory.json', 'data'), ('web\\index.html', 'web'), ('web\\login.html', 'web'), ('web\\admin.html', 'web'), ('web\\manifest.json', 'web'), ('web\\assets', 'web\\assets'), ('web\\css', 'web\\css'), ('web\\js', 'web\\js'), ('web\\lib', 'web\\lib'), ('web\\voud\\app.js', 'web\\voud'), ('web\\voud\\config.json', 'web\\voud'), ('web\\voud\\index.html', 'web\\voud'), ('web\\voud\\style.css', 'web\\voud'), ('web\\voud\\vouchers_to_download.xlsx', 'web\\voud'), ('telemetry_dashboard.html', '.'), ('Icon.png', '.'), ('Icon.ico', '.'), ('cag logo.png', '.'), ('cag logo_1.png', '.'), ('custom_rules.json', '.'), ('chart.svg', '.'), ('database.svg', '.'), ('download.svg', '.'), ('folder.svg', '.'), ('moon.svg', '.'), ('sun.svg', '.'), ('user.svg', '.')]
binaries = []
hiddenimports = ['api', 'services', 'services.common', 'services.workspace_service', 'services.user_workspace_manager', 'services.privacy_masker', 'services.pol_service', 'services.epay_service', 'services.audit_service', 'services.vlc_service', 'services.export_service', 'services.payroll_service', 'services.payroll_exporter', 'services.payroll_downloader_service', 'services.voucher_session_manager', 'services.update_service', 'services.cross_audit_service', 'services.project_manager', 'services.search_service', 'services.treasury_helper', 'services.license_service', 'services.license_generator', 'services.security_service', 'services.telemetry_service', 'services.bug_report_service', 'services.feedback_engine', 'analytics_service', 'desktop_helper', 'exclusion_helper', 'ddo_helper', 'cryptography', 'cryptography.hazmat.primitives.asymmetric.ec', 'cryptography.hazmat.primitives.asymmetric.utils', 'cryptography.hazmat.primitives.serialization', 'cryptography.hazmat.primitives.hashes', 'infrastructure', 'infrastructure.auth_manager', 'infrastructure.credential_vault', 'infrastructure.db_manager', 'core', 'core.gateway', 'core.gateway.ipc_bridge', 'core.gateway.web_ipc_bridge', 'indic_name_normalizer', 'duckdb', 'n5', 'merge_logic', 'export_helper', 'db_writer', 'downloader_service', 'epayment_downloader', 'epay_analyser_flag_4', 'duplicate_detector', 'settings_manager', 'custom_rules_manager', 'threshold_config', 'sheet_filter', 'flag_bill_type_base', 'flag_1', 'flag_2', 'flag_3', 'flag_4', 'flag_5', 'flag_6', 'flag_7', 'flag_8', 'flag_9', 'flag_10', 'flag_11', 'flag_12', 'flag_13', 'flag_14', 'flag_15', 'flag_16', 'flag_17', 'vlc_logic', 'vlc_flag_18', 'vlc_flag_19', 'vlc_flag_20', 'flag_21_march_rush', 'flag_23', 'flag_32', 'flag_33', 'flag_34', 'dashboard', 'settings_dialog', 'payroll_api', 'payroll_flag_1', 'payroll_flag_2', 'payroll_flag_3', 'payroll_flag_4', 'payroll_flag_5', 'payroll_flag_6', 'payroll_normalizer', 'payroll_rule_engine', 'payroll_case_manager', 'payroll_exporter', 'payroll_uc1', 'payroll_uc2', 'payroll_uc3a', 'payroll_uc3b', 'payroll_uc4', 'payroll_uc5', 'payroll_uc6', 'payroll_uc7', 'payroll_uc8', 'payroll_uc9', 'payroll_uc10', 'payroll_merge_logic', 'payroll_settings_manager', 'standalone_voucher_automation', 'webview', 'webview.platforms.winforms', 'webview.platforms.edgechromium', 'clr', 'clr_loader', 'pythonnet', 'PySide6', 'PySide6.QtCore', 'PySide6.QtGui', 'PySide6.QtWidgets', 'pandas', 'numpy', 'polars', 'openpyxl', 'xlsxwriter', 'xlrd', 'fastexcel', 'python_calamine', 'rapidfuzz', 'playwright', 'playwright.sync_api', 'playwright.async_api', 'requests', 'urllib3', 'bs4', 'PIL', 'PIL.Image', 'cv2', 'pdfplumber', 'pypdf', 'sqlite3', 'pyarrow', 'pyarrow.parquet', 'ujson']
tmp_ret = collect_all('webview')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('playwright')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('rapidfuzz')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('fastexcel')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('python_calamine')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('duckdb')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('polars')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pyarrow')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('ujson')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('cryptography')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('openpyxl')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('xlsxwriter')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['app.py'],
    pathex=['.', 'POL Downloader', 'POL Analyser', 'PayRoll Analyser', 'services', 'infrastructure', 'core', 'web\\voud'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PySide6.Qt3DCore', 'PySide6.Qt3DAnimation', 'PySide6.Qt3DRender', 'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtMultimedia', 'PySide6.QtMultimediaWidgets', 'PySide6.QtQuick', 'PySide6.QtQuickWidgets', 'PySide6.QtQml', 'PySide6.QtDesigner', 'PySide6.QtHelp', 'PySide6.QtTest', 'PySide6.QtSensors', 'PySide6.QtSerialPort', 'PySide6.QtSql', 'PySide6.QtSvg', 'PySide6.QtSvgWidgets', 'PySide6.QtCharts', 'PySide6.QtDataVisualization', 'PySide6.QtBluetooth', 'PySide6.QtNfc', 'PySide6.QtSpatialAudio', 'PySide6.QtPdf', 'PySide6.QtPdfWidgets', 'PySide6.QtUiTools', 'matplotlib', 'scipy', 'torch', 'torchvision', 'notebook', 'jupyter', 'IPython', 'tkinter.test', 'unittest'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='TI_Studio_Pro',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['Icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='TI_Studio_Pro',
)
