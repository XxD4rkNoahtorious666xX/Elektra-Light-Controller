"""New player: compare read-only visual state with actual engine output."""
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
    from ui.player import timeline_state
    from storage import DATA, write_project_json, electrical_model
    import theme
    model=[dict(role='Dimmer',name='Dimmer',min=0,max=255,off=0,choices='')]
    fixture=dict(id='spot',name='Spot 1',model='Spot',universe=1,address=1)
    write_project_json(DATA,dict(models={'Spot':model},fixtures=[fixture]))
    app=QApplication([]);q.apply_theme(app)
    w=MainWindow();w.show();w.resize(1200,800)
    errors=[]
    sys.excepthook=lambda t,e,tb: (errors.append(e),sys.__excepthook__(t,e,tb))
    def spin(ms=100):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        app.processEvents()
        assert not errors,errors
    def shot(name):
        if os.environ.get('ELC_SCREENSHOTS'):
            w.grab().save(str(Path(os.environ['ELC_SCREENSHOTS'])/f'{name}.png'))
    spin(150)
    for name,value in [('Blå time',60),('Hvit',150),('Fest',210)]:
        w.set_channel(0,0,value);w.data['scenes'][name]=w.capture_scene()
    w.data['presets']['p']=dict(name='Maks lys',targets={'spot':dict(model=electrical_model(model),channel={'0':255},param={})})
    seq=dict(name='Fredagsshow',steps=[dict(scene='Blå time',seconds=10),dict(preset='p',seconds=30),dict(scene='Fest',seconds=20)],loop=True,color='#3487d8')
    take=dict(name='Finale',steps=[dict(scene='Hvit',seconds=20),dict(preset='p',seconds=10)],loop=False,sequence_takeover=True,color='#a83232')
    w.data['show_buttons']=[seq,take,dict(name='Flash',preset='p',mode='Flash',takeover=2,color='#df9a45')]
    data=copy.deepcopy(w.data)
    w.set_channel(0,0,33);w.show_page();spin(100)
    card=w.player_card
    baseline=card.height()
    assert w.player_artwork.state[0]=='sliders'
    assert w.player_progress_box.isHidden()
    shot('player_idle')
    assert w.start_playback(seq,raise_errors=True)
    # Force the actual runtime deadline for a deterministic halfway point.
    w.playback['deadline']=time.monotonic()+5
    spin(150)
    assert w.player_artwork.state[0]=='play'
    assert w.player_artwork.state[3:]==(1,3)
    assert .48<w.player_artwork.state[2]<.55
    assert w.player_progress.segments==(10.,30.,20.)
    assert 80<=w.player_progress.value()<=90
    assert w.player_next._full_text=='Neste: Maks lys'
    assert w.frames[1][0]==60
    shot('player_sequence')
    # Pass the deadline and let the real engine enter the second step.
    w.playback['deadline']=time.monotonic()-.1;spin(150)
    assert w.player_artwork.state[3:]==(2,3)
    assert w.player_next._full_text=='Neste: Fest'
    assert w.frames[1][0]==255
    # Last step previews the first scene when looping.
    w.playback['deadline']=time.monotonic()-.1;spin(150)
    assert w.player_next._full_text=='Neste runde: Blå time'
    assert w.frames[1][0]==210
    assert w.start_playback(take,raise_errors=True)
    w.sequence_takeover['deadline']=time.monotonic()+11
    spin(150)
    assert w.player_artwork.state[0]=='takeover'
    assert w.player_artwork.state[1]==theme.DANGER_SOFT
    assert w.player_progress.segments==(20.,10.)
    assert w.player_next._full_text=='Neste: Maks lys'
    assert 'I bakgrunnen: Fredagsshow' in w.player_under._full_text
    assert w.frames[1][0]==150
    shot('player_takeover')
    w.resize(850,600);spin(150)
    assert card.height()==baseline
    assert w.player_next.isVisible() and w.player_stop_btn.isVisible()
    shot('player_small')
    w.sequence_takeover['deadline']=time.monotonic()-.1;spin(150)
    assert w.player_next._full_text=='Avsluttes etter dette trinnet'
    w.sequence_takeover['deadline']=time.monotonic()-.1;spin(150)
    assert w.sequence_takeover is None and w.player_artwork.state[0]=='play'
    w.player_stop_btn.click();spin(150)
    assert w.playback is None and w.frames[1][0]==33
    w.scenes_page();spin(150)
    assert w.activate_scene('Fest');spin(480)
    assert w.player_artwork.state[0]=='scene'
    assert w.activate_scene('Fest');spin(150)
    assert not w.player_flip.isEnabled()
    flash=next(b for b in w.findChildren(q.Button) if q._valid(b) and b.isVisible() and b.text()=='Flash')
    QTest.mousePress(flash,Qt.MouseButton.LeftButton);spin(150)
    assert w.player_artwork.state[0]=='scene' and w.player_artwork.flash_state=='active' and not w.player_flip.isEnabled()
    assert w.player_flash._full_text.startswith('Flash aktiv')
    shot('player_flash_badge')
    QTest.mouseRelease(flash,Qt.MouseButton.LeftButton);spin(150)
    assert w.player_artwork.state[0]=='scene' and not w.player_artwork.flash_state and not w.player_flip.isEnabled()
    # Flash must not replace the sequence artwork, including when blocked.
    assert w.start_playback(seq,raise_errors=True);spin(480)
    assert w.start_preset_flash('test:flash','p',None,'#df9a45',2,raise_errors=True)
    spin(100)
    assert w.player_artwork.state[0]=='play' and w.player_artwork.flash_state=='active' and not w.player_flip.isEnabled()
    w.release_preset_flash('test:flash');spin(100)
    assert w.player_artwork.state[0]=='play' and not w.player_artwork.flash_state and not w.player_flip.isEnabled()
    assert w.start_playback(take,raise_errors=True);spin(480)
    assert w.start_preset_flash('test:flash','p',None,'#df9a45',2,raise_errors=True)
    spin(100)
    assert w.player_artwork.state[0]=='takeover' and w.player_artwork.flash_state=='blocked' and not w.player_flip.isEnabled()
    shot('player_flash_blocked')
    w.release_preset_flash('test:flash');spin(100)
    assert not w.player_artwork.flash_state and not w.player_flip.isEnabled()
    assert card.height()==baseline and data==w.data
    w.close_app();spin(150)
print('PASS: step ring, weighted timeline, next scene/macro, loop, takeover, flash, DMX restoration and fixed height')
