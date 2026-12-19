"""Check icon loading, bundled path resolution and shortcut identity."""
import ctypes
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtCore import QSize
import main as launcher

class IconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_original_ico_resolutions(self):
        with Image.open(ROOT / launcher.ICON_NAME) as icon:
            self.assertEqual(icon.format,'ICO')
            sizes=icon.ico.sizes()
            for n in (16,24,32,48,64,128,256):
                self.assertIn((n,n),sizes)
                icon.ico.getimage((n,n)).load()

    def test_qt_application_and_window_icon(self):
        launcher.set_application_icon(self.app)
        icon=self.app.windowIcon()
        self.assertFalse(icon.isNull())
        for n in (16,32,48,256):
            self.assertFalse(icon.pixmap(QSize(n,n)).isNull())
        window=QWidget()
        self.assertFalse(window.windowIcon().pixmap(32,32).isNull())

    def test_packaged_and_installed_icon_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            internal=root/'_internal'; internal.mkdir()
            with patch.object(sys,'frozen',True,create=True), patch.object(sys,'_MEIPASS',str(internal),create=True), patch.object(sys,'executable',str(root/'ELC.exe')):
                self.assertIsNone(launcher.application_icon_path())
                shutil.copyfile(ROOT/launcher.ICON_NAME,root/launcher.ICON_NAME)
                self.assertEqual(launcher.application_icon_path(),root/launcher.ICON_NAME)
                shutil.copyfile(ROOT/launcher.ICON_NAME,internal/launcher.ICON_NAME)
                self.assertEqual(launcher.application_icon_path(),internal/launcher.ICON_NAME)

    def test_taskbar_id_matches_installer_shortcuts(self):
        setter=Mock(return_value=0)
        shell32=SimpleNamespace(SetCurrentProcessExplicitAppUserModelID=setter)
        with patch.object(sys,'platform','win32'), patch.object(ctypes,'windll',SimpleNamespace(shell32=shell32),create=True):
            launcher.set_windows_app_id()
        setter.assert_called_once_with(launcher.WINDOWS_APP_ID)
        installer=(ROOT/'installer.iss').read_text()
        self.assertIn(f'#define MyAppModelId "{launcher.WINDOWS_APP_ID}"',installer)
        icons=installer.split('[Icons]',1)[1].split('[Run]',1)[0]
        self.assertEqual(icons.count('AppUserModelID: "{#MyAppModelId}"'),2)
        self.assertEqual(icons.count('IconFilename: "{app}\\ELC+.ico"'),2)

    def test_build_embeds_and_distributes_the_ico(self):
        build=(ROOT/'build_installer.bat').read_text()
        self.assertIn('--icon="ELC+.ico"',build)
        self.assertIn('--add-data "ELC+.ico;."',build)
        self.assertIn('if not exist "ELC+.ico"',build)
        installer=(ROOT/'installer.iss').read_text()
        self.assertIn('SetupIconFile=ELC+.ico',installer)
        self.assertIn('Source: "ELC+.ico"; DestDir: "{app}"',installer)

if __name__ == '__main__':
    unittest.main()
