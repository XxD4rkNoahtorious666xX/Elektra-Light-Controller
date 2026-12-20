"""Regression: unavailable WLED must not block the rest of a rig."""
import copy, os, sys, tempfile, time
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

with tempfile.TemporaryDirectory() as directory:
    os.environ['ELC_DATA_DIR']=directory
    from PySide6.QtWidgets import QApplication
    from storage import DATA, SHOW_SNAPSHOT, write_project_json, electrical_model
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui.snapshot_card import read_snapshot
    import theme
    model=[dict(role='Dimmer',name='Dimmer',min=0,max=255,off=0,choices='',control='Slider')]
    fixture=dict(id='spot',name='Spot',model='Spot',universe=1,address=1)
    devices=[dict(id='offline',name='Tak',host='127.0.0.1',mac='001122334455'),
             dict(id='online',name='Vegg',host='127.0.0.2',mac='001122334456'),
             dict(id='wrong',name='Feil IP',host='127.0.0.3',mac='001122334457')]
    write_project_json(DATA,dict(models={'Spot':model},fixtures=[fixture],wled_devices=devices))
    app=QApplication([]);q.apply_theme(app)
    w=MainWindow();w.show()
    errors=[]; exceptions=[]
    w.error=lambda e:errors.append(str(e))
    sys.excepthook=lambda t,e,tb:(exceptions.append(e),sys.__excepthook__(t,e,tb))
    def spin(ms=140):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        assert not exceptions,exceptions
    # Tests use only simulated workers. Remove the initial state of two
    # unavailable devices, as on a cold start with an unplugged ESP32.
    spin(400)
    off=w.wled_workers['wled:offline']; wrong=w.wled_workers['wled:wrong']
    online_status=off.status
    wrong_status=wrong.status
    def unavailable(worker,identity):
        s=worker();s.update(online=False,identity=identity,state=None,message='Frakoblet')
        return s
    off.status=lambda:unavailable(online_status,'offline')
    wrong.status=lambda:unavailable(wrong_status,'mismatch')
    w.states.pop('wled:offline',None);w.states.pop('wled:wrong',None)
    w.set_channel(0,0,41)
    w.wled_change('wled:online',lambda st:st.update(on=True,bri=73))
    spin(350)
    assert 'wled:offline' not in w.states and 'wled:wrong' not in w.states
    w.control();spin()
    assert any(label.text()=='Frakoblet' for label in w.control_cards['wled:offline'].findChildren(q.Label))
    preset=dict(name='Testflash',targets={
        'spot':dict(model=electrical_model(model),channel={'0':223},param={}),
        'offline':dict(type='wled',values={'bri':211}),
        'online':dict(type='wled',values={'bri':211}),
        'wrong':dict(type='wled',values={'bri':211}),
        'removed':dict(type='wled',name='Slettet',values={'bri':211})})
    w.data['presets']['p']=preset
    w.data['show_buttons']=[dict(name='Flash',preset='p',mode='Flash',color=theme.BUTTON,
                               takeover=2,api_enabled=True,web_enabled=True,api_name='flash')]
    w.scenes_page();spin()
    assert w.start_preset_flash('mouse','p',None,theme.BUTTON,2,raise_errors=True)
    spin()
    f=w.preset_flash['mouse']
    assert list(f['targets'])==[0] and list(f['wled_targets'])==['wled:online']
    assert w.frames[1][0]==223 and w.effective_wled_state('wled:online',w.states['wled:online'])['bri']==211
    assert w.states['wled:online']['bri']==73
    # Offline and identity status are already shown on each fixture card;
    # keep the real missing-fixture warning and all API diagnostics.
    assert 'Tak:' not in w.player_view()['flash'] and 'Feil IP:' not in w.player_view()['flash']
    assert 'Slettet: WLED-armaturet mangler' in w.player_view()['flash']
    assert w.player_flash.isVisible() and 'Enhetsvarsel:' in w.player_flash._full_text
    assert any('Tak: frakoblet' in note for note in f['notes'])
    assert any('Feil IP: feil enhet' in note for note in f['notes'])
    w.release_preset_flash('mouse');spin();assert w.frames[1][0]==41
    assert w.wled_workers['wled:online'].status()['state']['bri']==73
    # TCP and Web dispatch share the same resolver. Stop the GUI timer while
    # testing direct dispatch to avoid the real session-lifetime cleanup.
    for web in (False,True):
        result=w.api_command('test',dict(action='flash_on',name='flash',hold_seconds=2,press=1),web=web)
        assert result['success'] and result['output_active'] and result['warnings']
        assert any('Tak: frakoblet' in note for note in result['warnings'])
        assert w.api_command('test',dict(action='flash_off',name='flash',press=1),web=web)['released']
    assert w.activate_preset('p',raise_errors=True)
    spin();assert w.frames[1][0]==223 and w.states['wled:online']['bri']==211
    detail=w.player_view()['detail']
    assert 'Slettet: WLED-armaturet mangler' in detail
    assert 'Tak:' not in detail and 'Feil IP:' not in detail
    assert w.scene_note_text(['Enhet Tak: frakoblet / venter på tilkobling','Enhet Vegg: venter på lystilstand'])==''
    assert w.scene_note_text(['Enhet Tak: lystilstand ikke hentet – ikke lagret']).startswith('Enhetsvarsel:')
    assert w.scene_note_text(['Spot: modellen er endret']).startswith('Modellvarsel:')
    # Scene saving while offline must keep DMX and online WLED.
    notes=[]
    scene=w.capture_scene(notes);assert 'spot' in scene and 'online' in scene and 'offline' not in scene and notes
    offline_state=online_status()['state'];offline_state['bri']=190
    scene['offline']=dict(type='wled',name='Tak',state=offline_state)
    previous=w.capture_scene([],previous=scene)
    assert previous['offline']==scene['offline']
    w.data['scenes']['Scene']=scene
    w.set_channel(0,0,41);w.wled_change('wled:online',lambda st:st.update(bri=73))
    assert w.activate_scene('Scene');spin()
    assert w.frames[1][0]==223 and w.states['wled:online']['bri']==211
    assert 'offline' not in w.states and 'wled:offline' not in w.states
    assert 'Enhetsvarsel:' not in w.player_view()['detail']
    assert 'frakoblet / venter på tilkobling' not in w.player_detail._full_text
    # Both sequence modes must play the scene AND macro and restore the base.
    for takeover in (False,True):
        w.set_channel(0,0,41);w.wled_change('wled:online',lambda st:st.update(bri=73));spin()
        b=dict(name='Sequence',steps=[dict(scene='Scene',seconds=10),dict(preset='p',seconds=10)],sequence_takeover=takeover)
        assert w.start_playback(b,raise_errors=True);spin()
        assert w.frames[1][0]==223
        assert 'Enhetsvarsel:' not in w.player_view()['detail']
        p=w.sequence_takeover if takeover else w.playback
        p['deadline']=0
        (w.advance_sequence_takeover if takeover else w.advance_playback)();spin()
        assert w.frames[1][0]==223 and (w.sequence_takeover if takeover else w.playback)['index']==2
        assert 'Tak:' not in w.player_view()['detail'] and 'Feil IP:' not in w.player_view()['detail']
        assert 'Slettet: WLED-armaturet mangler' in w.player_view()['detail']
        p['deadline']=0
        (w.advance_sequence_takeover if takeover else w.advance_playback)();spin()
        assert w.frames[1][0]==41 and w.states['wled:online']['bri']==73
    # Do not queue a flash for an offline ESP that returns after the press.
    assert w.start_preset_flash('mouse','p',None,theme.BUTTON,2,raise_errors=True)
    off.status=online_status
    w.update_wled();spin(400)
    assert 'wled:offline' in w.states
    assert 'wled:offline' not in w.preset_flash['mouse']['wled_targets']
    w.release_preset_flash('mouse')
    assert w.start_preset_flash('mouse','p',None,theme.BUTTON,2,raise_errors=True)
    assert 'wled:offline' in w.preset_flash['mouse']['wled_targets']
    w.release_preset_flash('mouse')
    # An offline-only Flash is a harmless no-op (no false output claim).
    off.status=lambda:unavailable(online_status,'offline')
    w.data['presets']['only_offline']=dict(name='Kun Tak',targets={'offline':dict(type='wled',values={'bri':255})})
    assert w.start_preset_flash('mouse','only_offline',None,theme.BUTTON,2,raise_errors=True)
    assert not w.preset_flash['mouse']['targets'] and not w.preset_flash['mouse']['wled_targets']
    assert 'ingen tilgjengelige mål' in w.player_view()['flash']
    assert 'Enhetsvarsel:' not in w.player_view()['flash'] and not w.player_view()['flash'].endswith(' · ')
    w.release_preset_flash('mouse')
    # Missing segment IDs are isolated from other healthy targets too.
    w.data['presets']['bad_segment']=copy.deepcopy(preset)
    w.data['presets']['bad_segment']['targets']['online']['values']={'seg:99:bri':201}
    assert w.start_preset_flash('mouse','bad_segment',None,theme.BUTTON,2,raise_errors=True)
    assert 0 in w.preset_flash['mouse']['targets'] and 'wled:online' not in w.preset_flash['mouse']['wled_targets']
    assert 'Vegg:' in w.player_view()['flash']
    w.release_preset_flash('mouse')
    # Missing WLED must not stop saving and restoring the quick snapshot.
    off.status=lambda:unavailable(online_status,'offline')
    w.states.pop('wled:offline',None)
    w.save_show_snapshot();spin()
    assert read_snapshot(SHOW_SNAPSHOT)['scene']['spot']['state']['values']['0']==41
    w.set_channel(0,0,103);w.restore_show_snapshot();spin()
    assert w.frames[1][0]==41
    assert not errors,errors
    w.close_app();spin(200)
print('PASS: silent connection notices in player, retained configuration/API warnings, missing/unverified WLED, DMX + online WLED Flash/restore, scene, sequence/takeover, reconnect, snapshot.')
