"""Start the native Qt version of ELC+."""
import argparse
import os
import sys
import traceback
from pathlib import Path

# Match AppUserModelID in installer.iss, without changing the install AppId.
WINDOWS_APP_ID = "Elektra.LightController.Qt"
ICON_NAME = "ELC+.ico"

def set_windows_app_id():
    """Give the application its own Windows taskbar identity before UI startup."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        set_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        set_id.argtypes = [ctypes.c_wchar_p]
        set_id.restype = ctypes.c_long
        hr = set_id(WINDOWS_APP_ID)
        if hr < 0:
            raise OSError(f"SetCurrentProcessExplicitAppUserModelID: 0x{hr & 0xffffffff:08x}")
    except (OSError, AttributeError) as exc:
        if sys.stderr is not None:
            print(f"Kunne ikke sette Windows-ID for ELC+: {exc}", file=sys.stderr)

def application_icon_path():
    """Resolve the bundled icon in source and in the PyInstaller application."""
    bundled = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / ICON_NAME
    if bundled.is_file():
        return bundled
    if getattr(sys, "frozen", False):
        installed = Path(sys.executable).resolve().parent / ICON_NAME
        if installed.is_file():
            return installed
    return None

def set_application_icon(app):
    from PySide6.QtGui import QIcon
    path = application_icon_path()
    if path is None:
        return
    icon = QIcon(str(path))
    if not icon.isNull():
        app.setWindowIcon(icon)

def main(argv=None):
    parser=argparse.ArgumentParser(description="Elektra Light Controller – PySide6")
    parser.add_argument("--simulate","--simuler",action="store_true",help="No physical USB or WLED output; use separate test project by default")
    parser.add_argument("--data-dir",type=Path,help="Separate directory containing data.json and optional configs")
    args=parser.parse_args(argv)
    if args.simulate: os.environ["ELC_SIMULATE"]="1"
    if args.data_dir: os.environ["ELC_DATA_DIR"]=str(args.data_dir.resolve())
    set_windows_app_id()
    from PySide6.QtWidgets import QApplication, QMessageBox
    from ui.widgets import apply_theme
    app=QApplication(sys.argv[:1])
    app.setApplicationName("Elektra Light Controller Qt")
    app.setOrganizationName("Elektra")
    set_application_icon(app)
    apply_theme(app)
    try:
        from ui.main_window import MainWindow
        window=MainWindow()
    except Exception:
        detail=traceback.format_exc()
        sys.stderr and sys.stderr.write(detail)
        QMessageBox.critical(None,"Kunne ikke starte ELC+",detail)
        return 1
    if not app.windowIcon().isNull():
        window.setWindowIcon(app.windowIcon())
    window.show_fitted()
    return app.exec()

if __name__=="__main__":
    raise SystemExit(main())
