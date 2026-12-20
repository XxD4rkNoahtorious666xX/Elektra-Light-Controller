"""Real Qt snapshot toolbar: one slot, restore, feedback, layout and navigation."""
import os,sys,tempfile,time,copy,json
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as directory:
    os.environ['ELC_DATA_DIR']=directory
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QPoint
    from storage import DATA,SHOW_SNAPSHOT,write_project_json,wled_key
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui.snapshot_card import SnapshotCard,read_snapshot,snapshot_summary
    from ui import scenes
    model=[dict(role='Dimmer',name='Lysstyrke',min=0,max=255,off=0,choices='',control='Slider')]
    fixture=dict(id='head',name='Movinghead 1',model='Spot',universe=1,address=10)
    led=dict(id='led',name='Tak',host='127.0.0.1',mac='001122334455')
    write_project_json(DATA,dict(models={'Spot':model},fixtures=[fixture],wled_devices=[led]))
    app=QApplication([]);q.apply_theme(app);w=MainWindow();w.show();w.resize(1200,800)
    errors=[];exceptions=[]
    sys.excepthook=lambda t,e,tb:(exceptions.append(e),sys.__excepthook__(t,e,tb))
    w.error=lambda e:errors.append(str(e))
    def spin(ms=120):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        app.processEvents();assert not exceptions,exceptions
    def shot(name):
        if os.environ.get('ELC_SCREENSHOTS'):
            w.grab().save(str(Path(os.environ['ELC_SCREENSHOTS'])/(name+'.png')))
    spin(450)
    assert not w.dev_mode
    w.scenes_page();spin(300)
    card=w.snapshot_card
    assert isinstance(card,SnapshotCard) and card.isVisible()
    assert not card.restore_button.isEnabled() and card.save_button.isEnabled()
    assert 'Ingen lagret kopi' in card.status.full
    shot('01_empty')
    before=copy.deepcopy(w.data);project=DATA.read_bytes();height=card.height()
    w.set_channel(0,0,87)
    w.wled_change(wled_key(led),lambda st:st.__setitem__('bri',143));spin(130)
    card.save_button.click();spin()
    assert not errors,errors
    first=read_snapshot(SHOW_SNAPSHOT)
    assert snapshot_summary(first)[:2]==(1,1)
    assert first['scene']['head']['state']['values']['0']==87
    assert first['scene']['led']['state']['bri']==143
    assert 'Lagret nå' in card.status.full and '1 DMX / 1 WLED' in card.status.full
    assert card.restore_button.isEnabled() and card.height()==height and w.frames[1][9]==87
    shot('02_saved')
    w.set_channel(0,0,199)
    w.wled_change(wled_key(led),lambda st:st.__setitem__('bri',200));spin()
    card.restore_button.click();spin()
    assert not errors and w.frames[1][9]==87 and w.states[wled_key(led)]['bri']==143
    assert 'Gjenopprettet fra' in card.status.full and card.height()==height
    assert read_snapshot(SHOW_SNAPSHOT)==first
    shot('03_restored')
    # Overwrite the one slot, without creating a new scene or writing data.json.
    w.set_channel(0,0,124);spin()
    card.save_button.click();spin()
    latest=read_snapshot(SHOW_SNAPSHOT)
    assert latest['scene']['head']['state']['values']['0']==124
    assert w.data==before and DATA.read_bytes()==project
    # Quick slot can be used after scene/sequence navigation; restoring stops ordinary playback.
    w.data['scenes']['saved_scene']=w.capture_scene();w.set_channel(0,0,60);spin()
    w.data['scenes']['alt']=w.capture_scene()
    sequence=dict(name='Test',steps=[dict(scene='alt',seconds=5)],loop=True)
    assert w.start_playback(sequence,raise_errors=True);spin()
    assert w.playback is not None
    card.restore_button.click();spin()
    assert w.playback is None and w.frames[1][9]==124
    w.control();spin(200)
    w.scenes_page();spin(200)
    card=w.snapshot_card
    assert card.restore_button.isEnabled() and card.status.full.startswith('Sist lagret:')
    # Both normal and small windows display the full toolbar without forcing the width.
    for width,height in ((850,600),(1500,800),(850,600)):
        w.resize(width,height);spin()
        assert w.width()==width
        assert w.scroll_page.horizontalScrollBar().maximum()==0
        assert card.restore_button.width()>200
        assert w.scroll_page.viewport().height()>=80
    shot('04_small')
    # Corrupt file detection does not alter file or DMX; replacement is possible.
    SHOW_SNAPSHOT.write_text('{bad',encoding='utf-8')
    w.scenes_page();spin(200);card=w.snapshot_card
    assert not card.restore_button.isEnabled() and 'kan ikke leses' in card.status.full
    assert SHOW_SNAPSHOT.read_text()=='{bad' and w.frames[1][9]==124
    card.save_button.click();spin()
    assert card.restore_button.isEnabled() and read_snapshot(SHOW_SNAPSHOT)
    w.dev_mode=True;w.rebuild_nav();w.scenes_page();spin(200)
    assert w.snapshot_card.restore_button.isEnabled()
    # Save/restore failure paths must not report success.
    w.preset_flash['held']={}
    w.save_show_snapshot();assert errors and 'Slipp Flash' in errors[-1]
    w.preset_flash.clear()
    errors.clear()
    # Invalid fixture patch on restore leaves prior values and the existing file unchanged.
    snapshot=read_snapshot(SHOW_SNAPSHOT)
    broken=copy.deepcopy(snapshot);broken['scene'].pop('head')
    write_project_json(SHOW_SNAPSHOT,broken)
    w.scenes_page();spin(200);card=w.snapshot_card
    before_feedback=card.status.full
    w.restore_show_snapshot();spin()
    assert errors and 'Armaturkonfigurasjonen er endret' in errors[-1]
    assert card.status.full==before_feedback and w.frames[1][9]==124
    write_project_json(SHOW_SNAPSHOT,snapshot)
    w.control();spin(200)
    w.close_app();spin(150)
print('PASS: empty/saved/restored/corrupt states, single-slot overwrite, DMX/WLED, scene and sequence restore, narrow windows and failed action feedback')
