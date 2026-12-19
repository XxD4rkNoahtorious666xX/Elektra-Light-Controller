"""Classic pan/tilt plot, read-only in the armature inspector (Qt simulation)."""
import os,sys,tempfile,time,copy
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as temp:
    os.environ['ELC_DATA_DIR']=temp
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui.live_preview import PositionPlot,FixtureVisual,WLEDVisual
    from storage import DATA,write_project_json,electrical_model
    import theme
    ch=lambda role:dict(role=role,name=role,min=0,max=255,off=0,choices='',control='Slider')
    model=[ch(r) for r in ('Pan','Pan Fine','Tilt','Tilt Fine','Dimmer')]
    fixtures=[dict(id='head',name='Movinghead 1',model='Spot',universe=2,address=10,invert_pan=True),
              dict(id='pan',name='Pan only',model='PanOnly',universe=1,address=2),
              dict(id='tilt',name='Tilt only',model='TiltOnly',universe=1,address=3),
              dict(id='dimmer',name='Dimmer',model='Dimmer',universe=1,address=4),
              dict(id='hidden',name='Hidden preview',model='Spot',universe=1,address=20,visibility={'preview':'Skjult'})]
    led=dict(id='led',name='Tak',host='127.0.0.1',mac='001122334455')
    write_project_json(DATA,dict(models={'Spot':model,'PanOnly':[ch('Pan')],
                                        'TiltOnly':[ch('Tilt')],'Dimmer':[ch('Dimmer')]},
                                fixtures=fixtures,wled_devices=[led]))
    app=QApplication([]);q.apply_theme(app)
    w=MainWindow();w.show();w.resize(1400,900)
    errors=[]
    sys.excepthook=lambda t,e,tb:(errors.append(e),sys.__excepthook__(t,e,tb))
    def spin(ms=120):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        app.processEvents();assert not errors,errors
    def shot(name):
        if os.environ.get('ELC_SCREENSHOTS'):
            w.grab().save(str(Path(os.environ['ELC_SCREENSHOTS'])/(name+'.png')))
    def open_plot(key):
        w.open_fixture_inspector(key);spin(280)
        plots=w.fixture_inspector.findChildren(PositionPlot)
        assert len(plots)==1 and plots[0].isVisible()
        return plots[0]
    def matches(plot):
        start=fixtures[0]['address']-1;frame=w.frames[2]
        expected=((frame[start]*256+frame[start+1])/257,(frame[start+2]*256+frame[start+3])/257)
        assert (plot.sampled['pan'],plot.sampled['tilt'])==expected,(plot.sampled,expected)
    spin(350)
    w.head_param(0,'pan',64.25);w.head_param(0,'tilt',180.5);w.set_channel(0,4,175);spin(200)
    w.data['scenes']['Før']=w.capture_scene()
    baseline=copy.deepcopy(w.data);disk=DATA.read_bytes();frame=bytes(w.frames[2])
    card=w.control_cards['dmx:head'];visual=card.findChild(FixtureVisual)
    assert visual is not None and not card.findChildren(PositionPlot)
    QTest.mouseClick(visual,Qt.MouseButton.LeftButton,pos=visual.rect().center());spin(300)
    panel=w.fixture_inspector
    plot=panel.findChild(PositionPlot);assert plot and plot.isVisible()
    matches(plot)
    assert abs(plot.sampled['pan']-(255-64.25))<.01 and abs(plot.sampled['tilt']-180.5)<.01
    assert w.data==baseline and DATA.read_bytes()==disk and bytes(w.frames[2])==frame
    assert len(w.control_refresh)==0
    rect=plot.plot_rect();dot=plot.dot_position()
    assert rect.contains(dot) and dot.x()>rect.center().x() and dot.y()>rect.center().y()
    shot('01_classic')
    # Read-only: click and resize have no effect on lighting or data.
    QTest.mouseClick(plot,Qt.MouseButton.LeftButton,pos=plot.rect().center());spin()
    assert bytes(w.frames[2])==frame and w.data==baseline
    w.resize(850,600);spin()
    assert plot.isVisible() and panel.x()+panel.width()<=w.body.width()
    shot('02_small')
    w.resize(1400,900);spin()
    # Fine values and a live movement pattern update the actual plotted point.
    w.head_param(0,'pan',64.75);spin(180);matches(plot)
    assert abs(plot.sampled['pan']-(255-64.75))<.01
    w.head_param(0,'pattern','Sirkel');w.head_param(0,'speed',.5);spin(180)
    a=plot.sampled.copy();spin(330)
    assert plot.sampled!=a
    w.head_param(0,'pattern','Statisk');w.head_param(0,'pan',30);w.head_param(0,'tilt',30);spin(200)
    matches(plot)
    # Actual scene takeover, with background state edits allowed.
    seq=dict(name='Takeover',steps=[dict(scene='Før',seconds=10)],loop=False,sequence_takeover=True)
    assert w.start_playback(seq,raise_errors=True);spin(220);matches(plot)
    assert plot.sampled['source']=='TAKEOVER'
    assert abs(plot.sampled['tilt']-180.5)<.01
    w.head_param(0,'tilt',90);spin(180)
    assert abs(plot.sampled['tilt']-180.5)<.01
    shot('03_takeover')
    w.stop_sequence_takeover();spin(200);matches(plot)
    assert plot.sampled['source']=='DMX' and abs(plot.sampled['tilt']-90)<.01
    # Preset Flash overrides channels by priority without changing background.
    w.data['presets']['p']=dict(name='Posisjon',targets={'head':dict(model=electrical_model(model),channel={},param={'pan':100,'tilt':222})})
    assert w.start_preset_flash('test','p',None,theme.BUTTON,3,raise_errors=True);spin(200)
    matches(plot);assert plot.sampled['source']=='FLASH' and abs(plot.sampled['tilt']-222)<.01
    w.release_preset_flash('test');spin(180);matches(plot)
    assert abs(plot.sampled['tilt']-90)<.01
    w.dev_mode=True
    w.raw_channel(0,0,255);w.raw_channel(0,1,255);w.raw_channel(0,2,0);w.raw_channel(0,3,0);spin(200);matches(plot)
    assert (plot.sampled['pan'],plot.sampled['tilt'])==(255,0)
    assert plot.dot_position()==plot.plot_rect().topRight()
    w.release_raw(0);w.dev_mode=False;spin(160)
    # Switch armatures repeatedly. Single-axis fixtures do not invent axes.
    w.close_fixture_inspector(immediate=True);spin()
    assert not w.inspector_bindings and w.fixture_inspector is None
    assert not q._valid(plot) or not plot.isVisible()
    w.head_param(1,'pan',200);spin(160)
    plot=open_plot('dmx:pan')
    assert plot.sampled['tilt'] is None and plot.sampled['pan']==200
    assert plot.dot_position().y()==plot.plot_rect().center().y()
    w.head_param(2,'tilt',70);spin(160)
    plot=open_plot('dmx:tilt')
    assert plot.sampled['pan'] is None and plot.sampled['tilt']==70
    assert plot.dot_position().x()==plot.plot_rect().center().x()
    for key in ('dmx:dimmer','dmx:hidden','wled:led'):
        w.open_fixture_inspector(key);spin(220)
        assert not w.fixture_inspector.findChildren(PositionPlot)
    w.scenes_page();spin(220);assert w.fixture_inspector is None and not w.inspector_bindings
    w.control();spin(220)
    assert w.control_cards['dmx:head'].findChild(FixtureVisual) is visual
    assert not w.control_cards['dmx:head'].findChildren(PositionPlot)
    assert DATA.read_bytes()==disk
    w.close_app();spin(160)
print('PASS: classic position plot, fine values, inversion, final DMX, live movement, takeover, Flash, raw values, visibility, single axes, narrow viewport and safe close')
