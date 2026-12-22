"""Color-wheel preview and popup-only DMX/WLED controls."""
import sys,os,tempfile,time,copy
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as temp:
    os.environ['ELC_DATA_DIR']=temp
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui.wheel_colors import resolve_wheel,valid_map
    from ui.live_preview import FixtureVisual,WLEDVisual
    from storage import DATA,write_project_json,load,electrical_model
    import theme
    def channel(role,**kwargs):
        base=dict(role=role,name=role,min=0,max=255,off=0,choices='',effect_category='Bevegelse' if role in ('Pan','Tilt') else 'Lys',
                  controls=[dict(id='c',control='Slider',label=role,visibility='Alltid synlig',color=theme.BUTTON,restore=True)])
        base.update(kwargs);return base
    model=[channel('Pan'),channel('Tilt'),channel('Dimmer'),channel('Fargehjul',choices='Hvit:0-9;Rød:10-19;Grønn:20-29;Rotasjon:100-255')]
    fixture=dict(id='a',name='A',model='Spot',universe=1,address=1)
    device=dict(id='led',name='Tak',host='127.0.0.1',mac='001122334455')
    write_project_json(DATA,dict(models={'Spot':model},fixtures=[fixture],wled_devices=[device]))
    app=QApplication([]);q.apply_theme(app)
    w=MainWindow();w.show();w.resize(1050,700)
    errors=[]
    sys.excepthook=lambda t,e,tb:(errors.append(e),sys.__excepthook__(t,e,tb))
    def spin(ms=100):
        deadline=time.monotonic()+ms/1000
        while time.monotonic()<deadline:app.processEvents();time.sleep(.003)
        app.processEvents();assert not errors,errors
    def button(text,parent=None):
        return next(b for b in (parent or w).findChildren(q.Button) if q._valid(b) and b.isVisible() and b.text()==text)
    def shot(name):
        if os.environ.get('ELC_SCREENSHOTS'):w.grab().save(str(Path(os.environ['ELC_SCREENSHOTS'])/f'{name}.png'))
    spin(300)
    visual=w.control_cards['dmx:a'].findChild(FixtureVisual)
    assert not any(c.findChildren(q.Slider) or c.findChildren(q.OptionMenu) for c in w.control_cards.values())
    assert len(w.control_refresh)==0
    w.set_channel(0,2,255);w.set_channel(0,3,15);spin(150)
    assert visual.sampled['wheel_rgb']==(255,0,0)
    w.data['scenes']['Rød']=w.capture_scene()
    shot('compact')
    w.set_channel(0,3,25);spin(150)
    assert visual.sampled['wheel_rgb']==(0,255,0)
    w.data['scenes']['Grønn']=w.capture_scene()
    # Exact choice matches, ranges, configured override and unknown rotation.
    assert resolve_wheel(model[3],19)[0]==(255,0,0)
    assert resolve_wheel(model[3],100)==(None,None)
    assert resolve_wheel(dict(model[3],wheel_colors=[dict(lo=10,hi=19,color='#123456')]),15)[0]==(18,52,86)
    assert resolve_wheel(dict(role='Fargehjul',choices='',controls=[dict(control='Verdi',label='Blå',button_on=45)]),45)[0]==(0,0,255)
    try:valid_map([dict(lo=0,hi=10,color='#ffffff'),dict(lo=10,hi=20,color='#ff0000')])
    except ValueError:pass
    else:raise AssertionError('Overlap accepted')
    # Popup remains accessible in user mode, settings are functional.
    QTest.mouseClick(visual,Qt.MouseButton.LeftButton,pos=visual.rect().center());spin(260)
    panel=w.fixture_inspector
    assert panel.fixture_key=='dmx:a' and panel.findChildren(q.Slider)
    shot('popup')
    w.close_fixture_inspector(immediate=True);spin(100)
    assert not w.control_cards['dmx:a'].findChildren(q.Slider)
    # Actual final sequence output controls the graphic, not underlying manual value.
    seq=dict(name='Takeover',steps=[dict(scene='Rød',seconds=15)],loop=False,sequence_takeover=True)
    assert w.start_playback(seq,raise_errors=True);spin(220)
    assert visual.sampled['source']=='TAKEOVER' and visual.sampled['wheel_rgb']==(255,0,0)
    w.stop_sequence_takeover();spin(200)
    assert visual.sampled['wheel_rgb']==(0,255,0)
    # Model editor: save a color map using its row widgets and color picker.
    w.dev_mode=True;w.rebuild_nav();w.model_editor('Spot');spin(200)
    button('+ Legg til fargeområde').click();spin(100)
    a=next(e for e in w.findChildren(q.Entry) if e.isVisible() and e.placeholderText()=='Fra')
    b=next(e for e in w.findChildren(q.Entry) if e.isVisible() and e.placeholderText()=='Til')
    a.setText('20');b.setText('29')
    from ui.widgets import colorchooser
    orig=colorchooser.askcolor;colorchooser.askcolor=lambda **kw:((18,52,86),'#123456')
    button('#FFFFFF').click()
    colorchooser.askcolor=orig;spin(120);shot('mapping')
    previous=copy.deepcopy(w.data['scenes']);state=w.states
    button('Lagre DMX-profil').click();spin(250)
    assert w.current_page=='Armaturmodeller',w.current_page
    assert load()['models']['Spot'][3]['wheel_colors']==[dict(lo=20,hi=29,color='#123456')]
    assert w.data['scenes']==previous and w.states is state
    w.control();spin(200)
    visual=w.control_cards['dmx:a'].findChild(FixtureVisual)
    assert visual.sampled['wheel_rgb']==(18,52,86)
    w.close_app();spin(100)
print('PASS: independent color maps, named ranges/buttons, unknown rotation, popups, live takeover color, saved mapping with unchanged scene and output')
