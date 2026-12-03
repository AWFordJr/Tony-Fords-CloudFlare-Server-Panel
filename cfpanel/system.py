"""Windows bits: start with Windows, keep the PC awake (dedicated mode), and run quietly (side mode)."""
import os
import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "TonyFordsCFServerPanel"

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def exe_path():
    return sys.executable if getattr(sys, "frozen", False) else None


def startup_enabled():
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


def set_startup(on: bool):
    """Start when I sign in to Windows (this Windows user only). Starts minimized to the tray."""
    if sys.platform != "win32":
        raise OSError("Only on Windows.")
    import winreg
    exe = exe_path()
    if on and not exe:
        raise OSError("Start with Windows works from the .exe version.")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, f'"{exe}" --minimized')
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass


def keep_awake(on: bool):
    """Dedicated-server mode: asks Windows not to sleep while the panel runs (the screen can still turn off)."""
    if sys.platform != "win32":
        return False
    import ctypes
    flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)
    return bool(ctypes.windll.kernel32.SetThreadExecutionState(flags))


def quiet_priority(on: bool):
    """Side-service mode: the panel and its sites use 'below normal' priority so games and work come first."""
    try:
        import psutil
        p = psutil.Process(os.getpid())
        if sys.platform == "win32":
            p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if on else psutil.NORMAL_PRIORITY_CLASS)
        else:
            p.nice(10 if on else 0)
        return True
    except Exception:
        return False


def is_admin():
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False
