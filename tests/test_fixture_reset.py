"""Single fixture reset, model metadata, exact 16-bit axes and UI regression."""
import os,sys,tempfile,time,copy
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as directory:
    os.environ['ELC_DATA_DIR']=directory
    from PySide6.QtWidgets import QApplication
    from storage import DATA,SHOW_SNAPSHOT,write_project_json,load,electrical_model
    from ui.main_window import MainWindow
    from ui import widgets as q
    from ui.widgets import messagebox
    import theme
    def ch(role,off=0,**kwargs):
        return dict(role=role,name=role,min=0,max=255,off=off,choices='',control='Slider',**kwargs)
    model=[ch('Pan',reset_value=11),ch('Pan Fine',reset_value=22),ch('Tilt'),ch('Tilt Fine'),ch('Dimmer'),ch('Fargehjul',off=7)]
    fixtures=[dict(id='a',name='Head A',model='Spot',universe=1,address=1,
                   invert_pan=True,invert_tilt=True),
              dict(id='b',name='Head B',model='Spot',universe=1,address=10),
              dict(id='c',name='Simple',model='Simple',universe=1,address=20,invert_pan=True),
              dict(id='d',name='Universe 2',model='Spot',universe=2,address=8)]
    led=dict(id='led',name='Tak',host='127.0.0.1',mac='001122334455')
    write_project_json(DATA,dict(models={'Spot':model,'Simple':[ch('Pan',off=17,reset_value=201),ch('Dimmer')]},
                                fixtures=fixtures,wled_devices=[led]))
    app=QApplication([]);q.apply_theme(app);w=MainWindow();w.show();w.resize(1200,800)
    errors=[];exceptions=[]
    w.error=lambda e:errors.append(str(e))
    sys.excepthook=lambda t,e,tb:(exceptions.append(e),sys.__excepthook__(t,e,tb))
    messagebox.askyesno=lambda *a,**kw:True
    def spin(ms=160):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        assert not exceptions,exceptions
    def button(parent,text):
        found=[x for x in parent.findChildren(q.Button) if q._valid(x) and x.text()==text and x.isVisible()]
        assert found,text
        return found[0]
    def reset_button(key,parent=None):
        # Reset is intentionally only exposed in the settings inspector.
        assert not any(q._valid(x) and x.property('fixture_reset_key')==key
                       for x in w.control_cards[key].findChildren(q.Button))
        if not q._valid(w.fixture_inspector) or w.fixture_inspector.fixture_key!=key:
            w.open_fixture_inspector(key);spin(250)
        candidates=(parent or w.fixture_inspector).findChildren(q.Button)
        return next(x for x in candidates if q._valid(x) and x.property('fixture_reset_key')==key)
    spin(400)
    assert not w.dev_mode
    # Set up nonzero manual output and durable scene/macro references.
    w.set_channel(0,4,192); w.head_param(0,'pan',200);w.set_channel(1,4,151)
    w.set_channel(2,1,60);w.head_param(2,'pan',90);spin()
    w.data['scenes']['Fest']=w.capture_scene()
    w.data['presets']['macro']=dict(name='Macro',targets={'a':dict(model=electrical_model(model),channel={'4':230},param={})})
    w.data['effects']['light']=dict(name='Pulse',kind='Lys',model_name='Spot',model=electrical_model(model),
        tracks={'4':dict(wave='Konstant',lo=99,hi=99,hz=.2,phase=0,points=[0,1],invert=False)})
    w.save_show_snapshot()
    refs={k:copy.deepcopy(w.data[k]) for k in ('scenes','presets','effects')}
    snapshot=SHOW_SNAPSHOT.read_bytes()
    scene_before={u:bytearray(512) for u in range(1,9)}
    w.render_states(w.scene_states('Fest'),scene_before,0,{})
    before=bytes(w.frames[1])
    # Av-verdi changes via the model editor; scene outputs and live output unchanged.
    w.dev_mode=True;w.rebuild_nav();w.model_editor('Spot');spin(300)
    entries=[e for e in w.findChildren(q.Entry) if q._valid(e) and e.property('model_off_value') is True and e.isVisible()]
    assert len(entries)==6,len(entries)
    wanted=[142,13,93,231,0,42]
    for entry,value in zip(entries,wanted):entry.setText(str(value))
    button(w,'Lagre DMX-profil').click();spin(300)
    assert not errors,errors
    assert [c['off'] for c in load()['models']['Spot']]==wanted
    assert 'Fest' in w.data['scenes']
    scene_after={u:bytearray(512) for u in range(1,9)}
    w.render_states(w.scene_states('Fest'),scene_after,0,{})
    assert scene_before==scene_after
    assert w.data['presets']['macro']['targets']['a']['channel']==refs['presets']['macro']['targets']['a']['channel']
    assert w.data['effects']['light']['tracks']==refs['effects']['light']['tracks']
    assert SHOW_SNAPSHOT.exists() and bytes(w.frames[1])==before
    # Reload the model from disk (including explicit zero values).
    w.data=load()
    physical=[255-v for v in wanted[:4]]+wanted[4:]
    # Control page: reset actual fixture only, including fine and inversion.
    w.dev_mode=False;w.rebuild_nav();w.control();spin(200)
    st=w.fixture_state(0);st.update(pattern='Sirkel',raw={'0':222,'4':255},
                                  light_effect=copy.deepcopy(w.data['effects']['light']))
    spin(100)
    before_other=bytes(w.frames[1][9:15])
    reset_button('dmx:a').click();spin(150)
    assert list(w.frames[1][:6])==physical,list(w.frames[1][:6])
    assert bytes(w.frames[1][9:15])==before_other
    assert w.states[0]['pattern']=='Statisk' and not w.states[0].get('light_effect') and not w.states[0].get('raw')
    assert round(w.states[0]['pan']*257)==142*256+13
    assert round(w.states[0]['tilt']*257)==93*256+231
    labels={label.text() for label in w.fixture_inspector.findChildren(q.Label) if q._valid(label)}
    assert {'Pan-senter: 142','Pan – finjustering: 13','Tilt-senter: 93','Tilt – finjustering: 231'}<=labels,labels
    # The inverted 8-bit model resets to its logical centre.
    reset_button('dmx:c').click();spin()
    assert list(w.frames[1][19:21])==[238,0]
    # Another fixture using the same model has independent state and gets
    # the model's values only when pressed in its own inspector/card.
    w.open_fixture_inspector('dmx:b');spin(250)
    reset_button('dmx:b',w.fixture_inspector).click();spin(150)
    assert list(w.frames[1][9:15])==wanted
    assert list(w.frames[1][:6])==physical
    w.close_fixture_inspector(immediate=True);spin()
    # A held preset overlay must still win while the reset changes base.
    flash_reset=reset_button('dmx:a')
    assert w.start_preset_flash('test','macro',None,theme.BUTTON,2,raise_errors=True)
    flash_reset.click();spin()
    assert w.frames[1][4]==230
    w.release_preset_flash('test');spin();assert w.frames[1][4]==0
    # Normal and takeover sequences use the existing priority rules.
    w.set_channel(1,4,81);w.activate_scene('Fest');spin()
    assert w.start_playback(dict(name='Normal',steps=[dict(scene='Fest',seconds=10)]),raise_errors=True)
    spin();other=bytes(w.frames[1][9:15]);reset_button('dmx:a').click();spin()
    assert w.playback is None and bytes(w.frames[1][9:15])==other and list(w.frames[1][:6])==physical
    assert w.start_playback(dict(name='Takeover',sequence_takeover=True,steps=[dict(scene='Fest',seconds=10)]),raise_errors=True)
    spin();active=bytes(w.frames[1][:6]);reset_button('dmx:a').click();spin()
    assert w.sequence_takeover is not None and bytes(w.frames[1][:6])==active
    w.stop_sequence_takeover();spin();assert list(w.frames[1][:6])==physical
    # WLED reset only turns off the selected device; preserves colours/segments.
    w.wled_change('wled:led',lambda st:st.update(on=True,bri=171))
    spin();saved=copy.deepcopy(w.states['wled:led']);saved['on']=False
    reset_button('wled:led').click();spin()
    assert w.states['wled:led']==saved and w.wled_workers['wled:led'].status()['state']['on'] is False
    worker=w.wled_workers['wled:led'];original=worker.status
    def disconnected():
        info=original();info.update(online=False,identity='offline',state=None,message='Frakoblet');return info
    worker.status=disconnected;spin(400)
    assert not reset_button('wled:led').isEnabled()
    reset_button('dmx:a').click();spin();assert list(w.frames[1][:6])==physical
    # A local Flash's configured release value cannot undo a newer reset.
    class DummyFlash:
        def winfo_exists(self):return False
    w.flashes[(0,4)]=(255,171,DummyFlash())
    reset_button('dmx:a').click();spin()
    assert w.frames[1][4]==255
    w.release_flashes();spin();assert w.frames[1][4]==0
    # The reset is an ordinary editable state, not a permanent DMX override.
    w.head_param(0,'pan',(200*256+33)/257.);spin()
    assert list(w.frames[1][:2])==[55,222]
    # ALT AV uses the same Av-verdi state as each inspector reset, stops
    # ordinary/Takeover sequences and releases Flash across all universes.
    worker.status=original;spin(400)
    w.wled_change('wled:led',lambda st:st.update(on=True,bri=123))
    w.head_param(3,'pan',200);w.set_channel(3,4,235)
    spin()
    assert w.start_playback(dict(name='Normal',steps=[dict(scene='Fest',seconds=10)]),raise_errors=True)
    assert w.start_playback(dict(name='Takeover',sequence_takeover=True,steps=[dict(scene='Fest',seconds=10)]),raise_errors=True)
    assert w.start_preset_flash('test','macro',None,theme.BUTTON,2,raise_errors=True)
    w.flashes[(0,4)]=(255,171,DummyFlash())
    w.states[0]['raw']={'0':222}
    w.scenes_page();spin()
    # Page navigation releases local flashes; add again to check ALT AV.
    assert w.start_preset_flash('test','macro',None,theme.BUTTON,2,raise_errors=True)
    w.flashes[(0,4)]=(255,171,DummyFlash())
    page=w.current_page
    w.blackout_button.click()
    expected={u:bytearray(512) for u in range(1,9)}
    expected[1][:6]=bytes(physical)
    expected[1][9:15]=bytes(wanted)
    expected[1][19:21]=bytes([238,0])
    expected[2][7:13]=bytes(wanted)
    assert w.frames==expected,[(u,list(w.frames[u][:25])) for u in (1,2)]
    assert w.playback is None and w.sequence_takeover is None and not w.flashes and not w.preset_flash
    assert all(w.states[i]['pattern']=='Statisk' and not w.states[i].get('raw') and not w.states[i].get('light_effect') for i in range(4))
    spin(500)
    assert w.frames==expected and w.current_page==page
    assert w.states['wled:led']['on'] is False
    assert w.wled_workers['wled:led'].status()['state']['on'] is False
    # No persistent override: normal manual changes still work.
    w.head_param(0,'pan',100);w.set_channel(3,4,99);spin()
    assert w.frames[1][0]==155 and w.frames[2][11]==99
    # An unavailable WLED must never prevent ALT AV from resetting DMX.
    worker.status=disconnected;spin(400)
    w.blackout_button.click();spin()
    assert w.frames==expected and w.states['wled:led']['on'] is False
    worker.status=original
    # Project imports can still explicitly request literal zeros.
    w.zero(use_model_defaults=False);spin();assert all(not any(frame) for frame in w.frames.values())
    assert not errors,errors
    w.close_app();spin(150)
print('PASS: individual reset and ALT AV, Av-verdi, fine/inversion, all universes, Flash/Takeover, offline WLED and explicit project-import zero.')
