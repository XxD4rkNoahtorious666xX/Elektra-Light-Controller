"""Offscreen smoke/regression for visual tiles and persistent status strip."""
import os, sys, time, tempfile, copy
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

with tempfile.TemporaryDirectory() as temp:
    os.environ['ELC_DATA_DIR']=temp
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui.modern import PanelTile
    from storage import DATA, write_project_json, electrical_model
    import theme
    model=[dict(role='Dimmer',name='Dimmer',min=0,max=255,off=0,choices='')]
    fixture=dict(id='spot',name='Spot 1',model='Spot',universe=1,address=1)
    write_project_json(DATA,dict(models={'Spot':model},fixtures=[fixture]))
    app=QApplication([]);q.apply_theme(app)
    w=MainWindow();w.show();w.resize(1200,800)
    errors=[]
    sys.excepthook=lambda t,e,tb: errors.append(e)
    def spin(ms=100):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        app.processEvents()
        assert not errors,errors
    def tile(name):
        return next(b for b in w.findChildren(PanelTile) if q._valid(b) and b.isVisible() and b.text()==name)
    def shot(name):
        if os.environ.get('ELC_SCREENSHOTS'):
            w.grab().save(str(Path(os.environ['ELC_SCREENSHOTS'])/f'{name}.png'))
    spin(200)
    # Set up snapshots using the real engine.
    for name,value in [('Fest',180),('Hvit',255),('Chill',80),('Mørkt',0)]:
        w.set_channel(0,0,value);w.data['scenes'][name]=w.capture_scene()
    w.data['presets']['p']=dict(name='Full dimmer',targets={'spot':dict(model=electrical_model(model),channel={'0':255},param={})})
    seq=dict(name='Festshow',steps=[dict(scene='Fest',seconds=20)],loop=True,color='#3487d8')
    takeover=dict(name='Overraskelse',steps=[dict(scene='Chill',seconds=20)],loop=True,sequence_takeover=True,color='#f09056')
    w.data['show_buttons']=[
        dict(name='Maks',preset='p',mode='Trigger',color='#34a16b'),
        dict(name='Lysblink',preset='p',mode='Flash',takeover=2,color='#d4b05a'),seq,takeover]
    data=copy.deepcopy(w.data)
    footer=w.status_strip
    assert footer.isVisible()
    def bounds():
        pos=footer.mapTo(w,QPoint(0,0))
        assert pos.x()<30 and footer.width()>w.width()-45
        assert pos.y()+footer.height()<=w.height() and pos.y()>w.height()-65,(pos,footer.size(),w.size())
    bounds()
    assert w._nav_active=='Lysstyring'
    w.scenes_page();spin(200)
    assert footer is w.status_strip and w._nav_active=='Scener';bounds()
    assert tile('Maks').accent=='#34a16b'
    tile('Fest').click();spin(150)
    assert w.frames[1][0]==180 and tile('Fest').activity=='AKTIV'
    assert not tile('Chill').activity
    QTest.mousePress(tile('Lysblink'),Qt.MouseButton.LeftButton);spin(150)
    assert w.frames[1][0]==255 and tile('Lysblink').activity=='FLASH AKTIV'
    QTest.mouseRelease(tile('Lysblink'),Qt.MouseButton.LeftButton);spin(150)
    assert w.frames[1][0]==180 and not tile('Lysblink').activity
    shot('modern_scenes')
    tile('Maks').click();spin(150)
    assert tile('Maks').activity=='SIST AKTIVERT'
    w.show_page();spin(100)
    assert w._nav_active=='Sekvenser'
    tile('Festshow').click();spin(150)
    assert w.playback is not None and tile('Festshow').activity=='SPILLER'
    tile('Overraskelse').click();spin(150)
    assert w.sequence_takeover is not None and tile('Overraskelse').activity=='TAKEOVER AKTIV'
    assert tile('Festshow').activity=='I BAKGRUNN'
    shot('modern_takeover')
    w.stop_sequence_takeover();spin(150)
    assert tile('Festshow').activity=='SPILLER' and not tile('Overraskelse').activity
    w.stop_playback();spin(150)
    assert not tile('Festshow').activity
    w.dev_mode=True;w.rebuild_nav();w.show_page();spin(200)
    assert len(w._nav_buttons)>9 and footer.chips['mode'].value=='SIM · DEV'
    assert footer.chips['dmx'].value=='uDMX · SIM'
    assert footer.chips['rate'].value.endswith('Hz') and 'ikke bekreftet DMX' in footer.chips['rate'].detail
    shot('modern_dev')
    w.resize(850,600);spin(200);bounds()
    shot('modern_small')
    assert data==w.data
    w.close_app();spin(200)
print('PASS: icons, grouped navigation, full-width footer, actual scene/macro/flash/sequence/takeover state, narrow window, unchanged project')
