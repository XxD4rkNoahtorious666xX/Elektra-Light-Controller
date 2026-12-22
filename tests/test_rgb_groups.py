"""Multiple RGB/RGBW zones, safe model metadata and live preview regression."""
import os,sys,time,copy,tempfile
from pathlib import Path
from types import SimpleNamespace
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as directory:
    os.environ['ELC_DATA_DIR']=directory
    from PySide6.QtWidgets import QApplication
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui.live_preview import FixtureVisual,dmx_visual_state
    from storage import DATA,write_project_json,load,electrical_model,rgb_groups,display_items,scene_model_compatible,preset_model_compatible,effect_compatible
    import theme
    def channel(role,**kw):
        return dict(role=role,name=role,min=0,max=255,off=0,choices='',effect_category='Lys',
                    controls=[dict(id='slider',control='Slider',label=role,visibility='Alltid synlig',color=theme.BUTTON,restore=True)],**kw)
    model=[channel(r) for r in ('Dimmer','Rød','Grønn','Blå','Rød','Grønn','Blå')]
    assert [g['channels'] for g in rgb_groups(model)]==[{'Rød':1,'Grønn':2,'Blå':3},{'Rød':4,'Grønn':5,'Blå':6}]
    assert [k for k,_,_ in display_items(model) if k.endswith(':rgb-picker')]==['1:rgb-picker','4:rgb-picker']
    grouped=[channel('Dimmer'),channel('Rød',rgb_group='A'),channel('Rød',rgb_group='B'),
             channel('Grønn',rgb_group='A'),channel('Grønn',rgb_group='b'),channel('Blå',rgb_group='B'),
             channel('Blå',rgb_group='A'),channel('Hvit',rgb_group='A'),channel('Dimmer',rgb_group='B')]
    assert len(rgb_groups(grouped,strict=True))==2
    stub=SimpleNamespace(frames={1:bytes([128,100,0,0,0,200,0,100,64]+[0]*503)},
                         sequence_takeover=None,states={0:{}},preset_flash={},flashes={})
    fixture=dict(id='a',name='Multi RGB',model='RGB',universe=1,address=1)
    assert dmx_visual_state(stub,0,fixture,grouped)['rgb_zones']==(('A',(100,50,50)),('B',(0,0,25)))
    try:rgb_groups(grouped+[channel('Rød',rgb_group='A')],strict=True)
    except ValueError:pass
    else:raise AssertionError('Duplicate role accepted')
    # Model grouping must not alter electrical references.
    assert electrical_model(model)==electrical_model([dict(c,rgb_group='test') for c in model])
    write_project_json(DATA,dict(models={'RGB':model},fixtures=[fixture]))
    app=QApplication([]);q.apply_theme(app);w=MainWindow();w.show();w.resize(1200,800)
    errors=[];original_hook=sys.excepthook
    sys.excepthook=lambda t,e,tb:(errors.append(e),original_hook(t,e,tb))
    def spin(ms=200):
        deadline=time.monotonic()+ms/1000
        while time.monotonic()<deadline:app.processEvents();time.sleep(.003)
        app.processEvents();assert not errors,errors
    def button(text):
        return next(b for b in w.findChildren(q.Button) if q._valid(b) and b.isVisible() and b.text()==text)
    spin(350)
    for j,v in enumerate([255,255,0,0,0,0,255]):w.set_channel(0,j,v)
    spin(200)
    card=w.control_cards['dmx:a'];visual=card.findChild(FixtureVisual)
    assert visual.sampled['rgb_zones']==(('RGB 1',(255,0,0)),('RGB 2',(0,0,255)))
    assert card.live_palette==((255,0,0),(0,0,255))
    picture=visual.grab().toImage()
    assert picture.pixelColor(18,44).red()==255
    assert picture.pixelColor(visual.width()-20,44).blue()==255
    w.data['scenes']['Original']=w.capture_scene()
    w.data['presets']['p']=dict(name='RGB2',targets={'a':dict(model=electrical_model(model),channel={'4':100},param={})})
    w.data['effects']['e']=dict(name='Puls',kind='Lys',model_name='RGB',model=electrical_model(model),
                                tracks={'1':dict(wave='Sinus',lo=0,hi=255,hz=.2,phase=0,points=[0,1],invert=False)})
    w.open_fixture_inspector('dmx:a');spin(350)
    pickers={b.property('rgb_picker_key'):b for b in w.fixture_inspector.findChildren(q.Button) if b.property('rgb_picker_key')}
    assert list(pickers)==['1:rgb-picker','4:rgb-picker'],pickers
    original=q.colorchooser.askcolor
    q.colorchooser.askcolor=lambda **kwargs:((12,231,45),'#0CE72D')
    pickers['1:rgb-picker'].click();q.colorchooser.askcolor=original;spin()
    assert list(w.frames[1][:7])==[255,12,231,45,0,0,255]
    assert pickers['1:rgb-picker'].text()=='RGB 1 · #0CE72D'
    assert pickers['4:rgb-picker'].text()=='RGB 2 · #0000FF'
    assert w.activate_scene('Original');spin()
    assert pickers['1:rgb-picker'].text()=='RGB 1 · #FF0000'
    w.close_fixture_inspector(immediate=True);spin()
    w.dev_mode=True;w.rebuild_nav();w.model_editor('RGB');spin(250)
    fields=[e for e in w.findChildren(q.Entry) if q._valid(e) and e.property('rgb_group_field') and e.isVisible()]
    assert len(fields)==7,len(fields)
    for field,name in zip(fields,['','Senter','Senter','Senter','Ytre','Ytre','Ytre']):field.setText(name)
    spin()
    assert any('Senter' in label.text() and 'Ytre' in label.text() for label in w.findChildren(q.Label) if q._valid(label) and label.isVisible())
    references={k:copy.deepcopy(w.data[k]) for k in ('scenes','presets','effects')}
    states=w.states
    button('Lagre DMX-profil').click();spin(300)
    assert w.current_page=='Armaturmodeller',w.current_page
    saved=load();new_model=saved['models']['RGB']
    assert [g['name'] for g in rgb_groups(new_model)]==['Senter','Ytre']
    assert w.states is states
    assert all(w.data[k]==v for k,v in references.items())
    assert scene_model_compatible(saved['scenes']['Original']['a'],new_model)
    assert preset_model_compatible(saved['presets']['p']['targets']['a'],new_model)
    assert effect_compatible(saved['effects']['e'],new_model,'Lys')
    w.control();spin(250);assert w.activate_scene('Original');spin()
    card=w.control_cards['dmx:a'];visual=card.findChild(FixtureVisual)
    assert visual.sampled['rgb_zones']==(('Senter',(255,0,0)),('Ytre',(0,0,255)))
    w.close_app();spin(150)
print('PASS: RGB groups, grouped dimmer/white, actual output, independent pickers, model save, scene/macro/effect compatibility')
