"""Player card transitions and independent axis traces from rendered DMX."""
import os, sys, time, tempfile, copy
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

with tempfile.TemporaryDirectory() as temp:
    os.environ['ELC_DATA_DIR']=temp
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QPoint,Qt
    from PySide6.QtTest import QTest
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui.live_preview import FixtureVisual, dmx_visual_state
    from storage import DATA, write_project_json, electrical_model
    import theme
    model=[dict(role=r,name=r,min=0,max=255,off=0,choices='') for r in ('Pan','Pan Fine','Tilt','Tilt Fine','Dimmer')]
    model[4]['controls']=[dict(id='d',control='Slider',label='Dimmer',visibility='Alltid synlig'),
                          dict(id='f',control='Flash',label='Kanalflash',visibility='Alltid synlig',button_on=255,button_off=0,restore=True)]
    fixture=dict(id='head',name='Movinghead 1',model='Movinghead',universe=1,address=1)
    write_project_json(DATA,dict(models={'Movinghead':model},fixtures=[fixture]))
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
    def snapshot_axis():
        return {kind:val for kind,name,j,ch,val in dmx_visual_state(w,0,fixture,model)['tracks']}
    spin(180)
    w.head_param(0,'pan',64.25);w.head_param(0,'tilt',180.5)
    w.set_channel(0,4,80);spin(150)
    w.data['scenes']['Blå time']=w.capture_scene()
    w.set_channel(0,4,220);spin(140)
    w.data['scenes']['Fest']=w.capture_scene()
    w.scenes_page();spin(150)
    card=w.player_card;flip=w.player_flip
    assert card.graphicsEffect() is None and w.player_artwork.graphicsEffect() is flip
    baseline=(card.geometry(),w.scroll_page.mapTo(w,QPoint()).y())
    assert w.activate_scene('Blå time')
    spin(70)
    assert flip.isEnabled() and flip.phase<.5 and not flip.front.isNull()
    assert w.frames[1][4]==80
    flip.animation.pause();flip.animation.setCurrentTime(110);spin(30);shot('flip_front')
    assert (card.geometry(),w.scroll_page.mapTo(w,QPoint()).y())==baseline
    flip.animation.setCurrentTime(209);spin(30);shot('flip_edge')
    flip.animation.setCurrentTime(300);spin(30);shot('flip_back')
    assert w.player_title._full_text=='Blå time'
    flip.animation.resume();spin(180)
    assert not flip.isEnabled()
    shot('flip_finished')
    # Multiple updates during the front half replace the back without queuing.
    w.activate_scene('Fest');spin(50)
    assert flip.isEnabled() and flip.phase<.5
    first=flip.front.cacheKey()
    w.activate_scene('Blå time');spin(40)
    assert flip.isEnabled() and flip.front.cacheKey()==first
    spin(450);assert not flip.isEnabled() and w.player_title._full_text=='Blå time'
    # Only a new sequence flips; its steps transition in the text slots.
    seq=dict(name='Testshow',steps=[dict(scene='Blå time',seconds=10),dict(scene='Fest',seconds=10)],loop=False,color='#347ead')
    w.start_playback(seq,raise_errors=True);spin(520)
    assert not flip.isEnabled() and w.frames[1][4]==80
    spin(150);assert not flip.isEnabled()
    w.playback['deadline']=time.monotonic()-.1;spin(100)
    assert not flip.isEnabled() and w.frames[1][4]==220
    assert w.player_detail.text_animation.state().name=='Running'
    w.player_stop_btn.click();spin(550)
    assert w.playback is None and not flip.isEnabled()
    # Navigate away in the middle of a flip; no stale face on return.
    w.activate_scene('Fest');spin(70)
    w.control();spin(120)
    assert not flip.isEnabled() and w.player_title._full_text=='Fest'
    theme.UI_ANIMATIONS=False
    w.activate_scene('Blå time');spin(100)
    assert not flip.isEnabled() and w.player_title._full_text=='Blå time'
    theme.UI_ANIMATIONS=True
    # A direct channel Flash can stop a normal sequence, but the Flash itself
    # still must not create a flip, even with the underlying title changing.
    w.start_playback(seq,raise_errors=True);spin(500)
    w.open_fixture_inspector('dmx:head');spin(260)
    flash=next(x for x in w.fixture_inspector.findChildren(q.Button) if x.text()=='Kanalflash · FLASH')
    QTest.mousePress(flash,Qt.MouseButton.LeftButton);spin(120)
    assert not w.playback and w.frames[1][4]==255 and flip.isEnabled()==False
    assert w.player_artwork.flash_state=='active'
    QTest.mouseRelease(flash,Qt.MouseButton.LeftButton);spin(120)
    assert not w.player_artwork.flash_state and not flip.isEnabled()
    w.close_fixture_inspector(immediate=True);spin(100)
    # Both axes remain visible even if the current pattern moves only one.
    visual=w.control_cards['dmx:head'].findChild(FixtureVisual)
    assert set(visual.lanes)=={'Pan','Tilt','Lys'}
    w.head_param(0,'pattern','Horisontalt sveip');w.head_param(0,'speed',1.5);spin(750)
    pan=next(hist for key,hist in visual.history.items() if key[0]=='Pan')
    tilt=next(hist for key,hist in visual.history.items() if key[0]=='Tilt')
    assert len(pan)>3 and max(pan)-min(pan)>10
    assert len(tilt)>3 and max(tilt)-min(tilt)<.01
    actual=snapshot_axis()
    assert abs(actual['Tilt']-180.5)<.01,actual
    assert abs(actual['Tilt']-(w.frames[1][2]*256+w.frames[1][3])/257)<1e-9
    w.head_param(0,'pattern','Vertikalt sveip');spin(750)
    tilt=next(hist for key,hist in visual.history.items() if key[0]=='Tilt')
    pan=next(hist for key,hist in visual.history.items() if key[0]=='Pan')
    assert max(tilt)-min(tilt)>10 and max(list(pan)[-4:])-min(list(pan)[-4:])<.01
    w.head_param(0,'pattern','Sirkel');spin(750)
    for role in ('Pan','Tilt'):
        hist=next(hist for key,hist in visual.history.items() if key[0]==role)
        assert max(hist)-min(hist)>10
    shot('curves_circle')
    def track(phase):return dict(wave='Sinus',lo=0,hi=255,hz=1.5,phase=phase,points=[0,1],invert=False)
    w.select_effect(0,'movement_effect',dict(name='Dobbel',kind='Bevegelse',model_name='Movinghead',model=electrical_model(model),tracks={'0':track(0),'2':track(90)}))
    spin(750)
    for role in ('Pan','Tilt'):
        hist=next(hist for key,hist in visual.history.items() if key[:2]==(role,'Dobbel'))
        assert max(hist)-min(hist)>10
    shot('curves_custom')
    w.close_app();spin(80)
print('PASS: lifted flip, live controls, sequence step, countdown, navigation, opt-out, Pan/Tilt including fine, horizontal/vertical/circle and custom effects')
