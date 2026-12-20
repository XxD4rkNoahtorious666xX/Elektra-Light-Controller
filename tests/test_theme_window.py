"""Verify centralized colors and fit on a small desktop without hardware."""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as directory:
    os.environ['ELC_DATA_DIR']=directory
    import theme
    import web_server
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtWidgets import QApplication
    from ui import widgets as q
    from ui.main_window import MainWindow
    from storage import DATA, write_project_json, load
    from core import DMX_ADDRESS_COLORS, DMX_FREE_COLOR

    app=QApplication([])
    q.apply_theme(app)
    assert theme.BACKGROUND in app.styleSheet()
    assert theme.ACCENT in app.styleSheet()
    assert theme.PANEL in app.styleSheet()
    assert theme.BUTTON in app.styleSheet()
    assert theme.WEB_BACKGROUND in web_server.STYLE
    assert web_server.WEB_MANIFEST['theme_color']==theme.WEB_BACKGROUND
    assert theme.WEB_BACKGROUND in web_server.WEB_HEAD
    assert DMX_ADDRESS_COLORS==theme.DMX_ADDRESS_COLORS and DMX_FREE_COLOR==theme.DMX_FREE
    assert '${' not in web_server.STYLE and '${' not in app.styleSheet()

    model=[dict(role='Dimmer',name='Dimmer',min=0,max=255,off=0,choices='')]
    project=dict(models={'Spot':model},fixtures=[dict(id='f',name='Spot',model='Spot',universe=1,address=1)])
    write_project_json(DATA,project)
    w=MainWindow()
    w.show_fitted()
    errors=[]
    sys.excepthook=lambda t,e,tb: errors.append(e)
    def spin(ms=150):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents()
            time.sleep(.003)
        app.processEvents()
        assert not errors, errors
    spin()
    available=w.screen().availableGeometry()
    assert available.contains(w.frameGeometry()),(available,w.frameGeometry())
    # A window resize or restore must not let its titlebar/bottom escape.
    w.move(available.right()-100,available.bottom()-150)
    w.resize(1500,1500)
    spin()
    assert available.contains(w.frameGeometry()),(available,w.frameGeometry())
    assert w.nav.cget('fg_color')==theme.PANEL
    assert w.window_content.cget('fg_color')==theme.BACKGROUND
    assert w.blackout_button.cget('fg_color')==theme.DANGER
    assert theme.NAV_BUTTON in next(b.styleSheet() for b in w.findChildren(q.Button) if q._valid(b) and b.text()=='Lysstyring')
    # Very long status text must not cause window growth.
    w.dev_mode=True; w.rebuild_nav()
    spin()
    before=w.size()
    bad='Pipe error: '+('Lang feilmelding '*150)
    w.dmx_output.get_status=lambda:bad
    w.api_error=bad; w.web_error=bad
    spin(300)
    assert w.size()==before
    assert available.contains(w.frameGeometry())
    assert 'Pipe error' in w.dmx_status.toolTip()
    assert w.dmx_status.height()==w.dmx_status.maximumHeight()
    assert w.api_nav_status.height()==w.api_nav_status.maximumHeight()
    assert w.blackout_button.mapTo(w,QPoint(0,0)).y()+w.blackout_button.height()<=w.height()
    # Page colors, user-defined colors and actual project data are independent.
    w.models(); spin()
    model_card=next(b for b in w.findChildren(q.Frame) if q._valid(b) and b.cget('fg_color')==theme.PANEL and b.isVisible())
    assert theme.PANEL in model_card.styleSheet()
    w.connections_page(); spin()
    assert available.contains(w.frameGeometry())
    custom=q.Button(w.scroll_page,text='Egendefinert knapp',fg_color='#F0DF12')
    custom.pack(); spin()
    assert '#f0df12' in custom.styleSheet()
    assert theme.ON_LIGHT.lower() in custom.styleSheet()
    assert load()['models']==w.data['models']
    w.close_app(); spin()
print('PASS: central desktop/web theme, user button colors, screen bounds, and stable long status text')
