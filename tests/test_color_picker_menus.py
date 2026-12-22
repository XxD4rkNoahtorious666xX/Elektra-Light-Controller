"""Model placement of RGB and wheel pickers, discrete DMX wheel selection."""
import os,sys,time,copy,tempfile
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as directory:
    os.environ['ELC_DATA_DIR']=directory
    from PySide6.QtWidgets import QApplication,QDialog
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui.wheel_colors import wheel_palette
    from ui.live_preview import FixtureVisual
    from storage import DATA,write_project_json,load,electrical_model,display_items,scene_model_compatible
    import theme
    def ch(role,**kw):
        c=dict(role=role,name=role,min=0,max=255,off=0,choices='',effect_category='Lys',
               controls=[dict(id='s',control='Slider',label=role,visibility='Alltid synlig',color=theme.BUTTON,restore=True)])
        c.update(kw);return c
    wheel=ch('Fargehjul',min=5,max=70,choices='Hvit:0-9;Rød:10-19;Blå:20-29;Rotasjon:30-59;Grønn:60-79',
             wheel_colors=[dict(lo=12,hi=17,color='#ffff00')])
    palette=wheel_palette(wheel)
    assert [(s['lo'],s['hi'],s['value']) for s in palette]==[(5,9,7),(10,11,10),(12,17,14),(18,19,18),(20,29,24),(60,70,65)]
    assert wheel_palette(ch('Fargehjul',choices='Rotasjon:0-255'))==()
    model=[ch('Dimmer'),ch('Rød'),ch('Grønn'),ch('Blå'),ch('Rød'),ch('Grønn'),ch('Blå'),wheel]
    device=dict(id='a',name='RGB + hjul',model='Hybrid',universe=1,address=1)
    write_project_json(DATA,dict(models={'Hybrid':model},fixtures=[device]))
    app=QApplication([]);q.apply_theme(app);w=MainWindow();w.show();w.resize(1250,800)
    errors=[];original_hook=sys.excepthook
    sys.excepthook=lambda t,e,tb:(errors.append(e),original_hook(t,e,tb))
    def spin(ms=180):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:app.processEvents();time.sleep(.003)
        app.processEvents();assert not errors,errors
    def button(text,parent=None):
        return next(b for b in (parent or w).findChildren(q.Button) if q._valid(b) and b.isVisible() and b.text()==text)
    def placements():
        return [b for b in w.findChildren(q.OptionMenu) if q._valid(b) and b.isVisible() and b.property('color_picker_placement')]
    spin(250)
    for j,v in enumerate([255,255,0,0,0,0,255,15]):w.set_channel(0,j,v)
    spin()
    w.data['scenes']['A']=w.capture_scene()
    original=copy.deepcopy(w.data['scenes']);states=w.states
    w.dev_mode=True;w.rebuild_nav();w.model_editor('Hybrid');spin(250)
    button('+ Opprett meny').click();spin()
    place=placements()
    assert len(place)==3,len(place)
    for selector,target in zip(place,['Meny 1','Skjult','Meny 1']):
        selector.setCurrentIndex(selector.findText(target))
    # Rename the menu before saving: both pickers follow it.
    name=next(e for e in w.findChildren(q.Entry) if q._valid(e) and e.isVisible() and e.get()=='Meny 1')
    name.setText('Farger');button('Endre navn').click();spin()
    assert [e.get() for e in placements()]==['Farger','Skjult','Farger']
    button('Lagre DMX-profil').click();spin(300)
    assert w.current_page=='Armaturmodeller' and states is w.states and w.data['scenes']==original
    saved=load();new_model=saved['models']['Hybrid']
    assert {k:vis for k,label,vis in display_items(new_model) if k.endswith('-picker')}=={
        '1:rgb-picker':'Farger','4:rgb-picker':'Skjult','7:wheel-picker':'Farger'}
    assert scene_model_compatible(original['A']['a'],new_model)
    w.control();spin();w.open_fixture_inspector('dmx:a');spin(300)
    panel=w.fixture_inspector
    rgb=[b for b in panel.findChildren(q.Button) if b.property('rgb_picker_key')]
    assert len(rgb)==1 and rgb[0].property('rgb_picker_key')=='1:rgb-picker'
    wp=next(b for b in panel.findChildren(q.Frame) if b.property('wheel_picker_key'))
    status=next(b for b in wp.findChildren(q.Label) if b.property('wheel_picker_status'))
    picks={b.property('wheel_swatch_value'):b for b in wp.findChildren(q.Button) if b.property('wheel_swatch_value') is not None}
    assert list(picks)==[7,10,14,18,24,65],picks
    fold=button('▼  Farger',panel);assert rgb[0].isVisible() and wp.isVisible()
    fold.click();spin();assert not rgb[0].isVisible() and not wp.isVisible()
    button('▶  Farger',panel).click();spin()
    assert '#FFFF00' in status.text() and 'DMX 15' in status.text()
    assert all(b.isVisible() for b in picks.values())
    assert picks[14].property('wheel_swatch_active')
    assert not any(d.isVisible() for d in w.findChildren(QDialog))
    # Select directly in the inspector; the current range retains its byte.
    picks[14].click();spin()
    assert w.frames[1][7]==15
    if os.environ.get('ELC_SCREENSHOTS'):wp.grab().save(str(Path(os.environ['ELC_SCREENSHOTS'])/'wheel_palette_inline.png'))
    picks[24].click();spin(250)
    assert list(w.frames[1][:8])==[255,255,0,0,0,0,255,24]
    assert 'Blå' in status.text() and 'DMX 24' in status.text()
    assert picks[24].property('wheel_swatch_active') and not picks[14].property('wheel_swatch_active')
    v=w.control_cards['dmx:a'].findChild(FixtureVisual)
    assert v.sampled['wheel_rgb']==(0,0,255)
    # Unmapped rotation has no selected swatch; controls never guess a color.
    w.set_channel(0,7,40);spin()
    assert not any(b.property('wheel_swatch_active') for b in picks.values())
    assert 'DMX 40' in status.text()
    assert w.activate_scene('A');spin()
    assert '#FFFF00' in status.text() and w.frames[1][7]==15
    assert picks[14].property('wheel_swatch_active')
    w.resize(850,600);spin()
    assert all(b.width()>55 for b in picks.values())
    assert wp.width()<=panel.width()
    assert not any(d.isVisible() for d in w.findChildren(QDialog))
    w.close_fixture_inspector(immediate=True);spin()
    w.model_editor('Hybrid');spin()
    assert [e.get() for e in placements()]==['Farger','Skjult','Farger']
    w.close_app();spin(100)
print('PASS: RGB/wheel model placement and rename, one hidden RGB, shared collapsible menu, inline discrete palette, safe range, narrow layout and scene restoration')
