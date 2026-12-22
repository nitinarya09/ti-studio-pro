# -*- coding: utf-8 -*-
"""
Desktop resolution helper for TI Studio Pro.
Handles Windows Desktop resolution across local user accounts and Microsoft accounts
with OneDrive Known Folder Move (KFM) folder redirection.
"""
import os
import sys

def get_real_desktop():
    """
    Returns the authoritative Windows Desktop directory.
    Properly detects if the Desktop has been relocated to OneDrive
    (standard behavior on Windows 10/11 when signed in with a Microsoft account).
    """
    if sys.platform != "win32":
        return os.path.join(os.path.expanduser("~"), "Desktop")

    # 1. Query Windows Shell Folders via Registry (Authoritative)
    import winreg
    for subkey in [
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"
    ]:
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey)
            val, _ = winreg.QueryValueEx(key, "Desktop")
            winreg.CloseKey(key)
            exp = os.path.expandvars(val)
            if os.path.exists(exp):
                return exp
        except Exception:
            pass

    # 2. Check OneDrive environment variables
    for env_var in ["OneDrive", "OneDriveConsumer", "OneDriveCommercial"]:
        od = os.environ.get(env_var)
        if od:
            p = os.path.join(od, "Desktop")
            if os.path.exists(p):
                return p

    # 3. Check known OneDrive subfolders under user profile
    home = os.path.expanduser("~")
    for od_name in ["OneDrive", "OneDrive - Personal", "OneDrive - Corporate"]:
        p = os.path.join(home, od_name, "Desktop")
        if os.path.exists(p):
            return p

    # 4. Standard local Desktop fallback
    return os.path.join(home, "Desktop")


def get_all_desktop_dirs():
    """
    Returns all existing Desktop directories on the machine
    (e.g., both OneDrive/Desktop and local profile Desktop).
    """
    candidates = []
    real = get_real_desktop()
    if real and os.path.exists(real):
        candidates.append(real)

    std = os.path.join(os.path.expanduser("~"), "Desktop")
    if std not in candidates and os.path.exists(std):
        candidates.append(std)

    home = os.path.expanduser("~")
    for od_name in ["OneDrive", "OneDrive - Personal"]:
        p = os.path.join(home, od_name, "Desktop")
        if p not in candidates and os.path.exists(p):
            candidates.append(p)

    return candidates
