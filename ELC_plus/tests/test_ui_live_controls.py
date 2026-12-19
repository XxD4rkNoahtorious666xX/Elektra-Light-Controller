"""Simulated Qt: live output, inspector, drag timeline, animation and existing data."""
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
    from ui.live_preview import FixtureVisual, WLEDVisual
    from storage import DATA, write_project_json, electrical_model, load
    import theme
    def channel(role,**kw):return dict(role=role,name=role,min=0,max=255,off=0,choices='',**kw)
    model=[channel(r) for r in ('Pan','Pan Fine','Tilt','Tilt Fine','Dimmer','Rød','Grønn','Blå')]
    fixture=dict(id='spot',name='Movinghead 1',model='Spot',universe=1,address=1,visibility={'5':'Skjult','6':'Sammenleggbar'})
    led=dict(id='led',name='Tak',host='127.0.0.1',mac='001122334455')
    write_project_json(DATA,dict(models={'Spot':model},fixtures=[fixture],wled_devices=[led]))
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
        if os.environ.get('ELC_SCREENSHOTS'):w.grab().save(str(Path(os.environ['ELC_SCREENSHOTS'])/f'{name}.png'))
    def button(text,root=None):
        return next(b for b in (root or w).findChildren(q.Button) if q._valid(b) and b.isVisible() and b.text()==text)
    spin(350)
    w.head_param(0,'pan',64.25);w.head_param(0,'tilt',180.5)
    w.set_channel(0,4,200);w.set_channel(0,5,255);w.set_channel(0,6,100);w.set_channel(0,7,40)
    w.wled_change('wled:led',lambda st:st.update(on=True,bri=200))
    spin(200)
    visual=w.control_cards['dmx:spot'].findChild(FixtureVisual)
    wled=w.control_cards['wled:led'].findChild(WLEDVisual)
    assert visual.sampled['pan']>64 and visual.sampled['tilt']>180
    assert visual.sampled['rgb']==(200,78,31)
    assert wled.sampled[1][0][2]==78
    w.data['scenes']['Intro']=w.capture_scene()
    w.set_channel(0,4,100);spin(100)
    w.data['scenes']['Fest']=w.capture_scene()
    w.data['presets']['p']=dict(name='Hvit',targets={'spot':dict(model=electrical_model(model),channel={'4':255},param={})})
    effect=dict(name='Puls',kind='Lys',model_name='Spot',model=electrical_model(model),tracks={'4':dict(wave='Sinus',lo=10,hi=240,hz=1,phase=0,points=[0,1],invert=False)})
    w.select_effect(0,'light_effect',effect);w.head_param(0,'pattern','Horisontalt sveip')
    spin(700)
    assert {t[0] for t in visual.sampled['tracks']}=={'Pan','Tilt','Lys'}
    assert len(visual.history)>0 and all(len(hist)>2 for hist in visual.history.values())
    shot('live')
    # Preview click opens the existing controls as a right-side animated overlay.
    lights=copy.deepcopy(w.data)
    QTest.mouseClick(visual,Qt.MouseButton.LeftButton,pos=visual.rect().center());spin(250)
    panel=w.fixture_inspector
    assert q._valid(panel) and panel.isVisible() and panel.progress==1.0
    assert panel.x()+panel.width()<=w.body.width()
    assert not any(x.text().startswith('Rød') for x in panel.findChildren(q.Label) if q._valid(x))
    assert any(x.text().startswith('Grønn') for x in panel.findChildren(q.Label) if q._valid(x))
    assert lights==w.data
    shot('inspector')
    w.resize(850,600);spin(180);assert panel.x()+panel.width()<=w.body.width()
    shot('inspector_small')
    button('✕',panel).click();spin(250)
    assert w.fixture_inspector is None
    # WLED mirrors original controls, retaining the identity checks.
    w.open_fixture_inspector('wled:led');spin(230)
    panel=w.fixture_inspector;power=next(b for b in panel.findChildren(q.Button) if b.isVisible() and b.text().startswith('WLED '))
    before=w.states['wled:led']['on'];power.click();spin(180);assert w.states['wled:led']['on']!=before
    w.scenes_page();spin(180);assert w.fixture_inspector is None
    # Verify takeover preview reads the rendered frame, not the manual sliders.
    seq=dict(name='Test',steps=[dict(scene='Intro',seconds=5),dict(scene='Fest',seconds=9),dict(preset='p',seconds=12)],loop=True,color='#347ead')
    takeover=dict(name='Overta',steps=[dict(scene='Intro',seconds=30)],sequence_takeover=True,loop=True,color='#af4141')
    w.data['show_buttons']=[seq,takeover]
    w.control();spin(100)
    visual=w.control_cards['dmx:spot'].findChild(FixtureVisual)
    assert w.start_playback(takeover,raise_errors=True);spin(200)
    assert visual.sampled['source']=='TAKEOVER' and visual.sampled['brightness']==200/255
    w.stop_sequence_takeover();spin(150)
    # Timeline edits sync bidirectionally, with no save until explicit action.
    w.dev_mode=True;w.rebuild_nav();w.resize(1200,800);w.show_editor(0);spin(300)
    tl=w.sequence_timeline;canvas=tl.canvas
    assert [x[2] for x in canvas.items]==[5,9,12]
    shot('timeline')
    # Drag actual canvas from first block to third block, including pointer release.
    a=canvas.rects[0].center().toPoint();b=canvas.rects[2].center().toPoint()
    QTest.mousePress(canvas,Qt.MouseButton.LeftButton,pos=a);QTest.mouseMove(canvas,b,delay=35);QTest.mouseRelease(canvas,Qt.MouseButton.LeftButton,pos=b);spin(120)
    assert [x[2] for x in canvas.items]==[9,12,5],canvas.items
    # Drag the right edge of first block to enlarge its duration.
    first=canvas.rects[0];start=QPoint(round(first.right()-5),round(first.center().y()));end=start+QPoint(35,0)
    QTest.mousePress(canvas,Qt.MouseButton.LeftButton,pos=start);QTest.mouseMove(canvas,end,delay=35);QTest.mouseRelease(canvas,Qt.MouseButton.LeftButton,pos=end);spin(120)
    assert canvas.items[0][2]>9,canvas.items
    assert w.data['show_buttons'][0]==seq
    # Editing the exact duration directly is reflected visually.
    entry=next(e for e in w.findChildren(q.Entry) if e.isVisible() and e.get()=='12')
    entry.setText('13,5');spin(100)
    assert canvas.items[1][2]==13.5
    shot('timeline_edit')
    button('Lagre knapp').click();spin(180)
    stored=load()['show_buttons'][0]
    assert [list(s.keys())[0] for s in stored['steps']]==['scene','preset','scene']
    assert stored['steps'][0]['scene']=='Fest' and stored['steps'][1]['seconds']==13.5
    # Existing play semantics and card animations use immediate activity text.
    w.start_playback(stored,raise_errors=True);spin(75)
    tile=next(b for b in w.findChildren(q.Button) if b.isVisible() and b.text()=='Test')
    assert tile.activity=='SPILLER'
    spin(220);assert tile._strength==1.
    w.stop_playback();spin(220);assert tile._strength==0.
    w.close_app();spin(150)
print('PASS: live DMX and WLED, curves, animated inspector, hidden controls, takeover, timeline drag/resize/edit/save, animated state and restoration')
