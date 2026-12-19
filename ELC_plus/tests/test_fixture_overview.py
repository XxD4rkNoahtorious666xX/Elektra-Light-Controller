"""Offscreen regression: editor overview is responsive, draft-only and identity-safe."""
import os,sys,tempfile,time,copy
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as temp:
    os.environ['ELC_DATA_DIR']=temp
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QPoint
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui.fixture_overview import DMXOverview,WLEDOverview,draft_dmx
    from storage import DATA,write_project_json,electrical_model,load
    model=[dict(role=r,name=r,min=0,max=255,off=0,choices='') for r in ('Pan','Tilt','Dimmer','Fargehjul')]
    spot=dict(id='head',name='Movinghead 1',model='Spot',universe=1,address=10)
    other=dict(id='head2',name='Movinghead 2',model='Spot',universe=1,address=20)
    led=dict(id='led',name='LED Tak',host='127.0.0.1',mac='001122334455')
    write_project_json(DATA,dict(models={'Spot':model,'Dimmer':model[2:3]},fixtures=[spot,other],wled_devices=[led]))
    app=QApplication([]);q.apply_theme(app);w=MainWindow();w.show();w.resize(1200,800)
    errors=[]
    sys.excepthook=lambda t,e,tb:(errors.append(e),sys.__excepthook__(t,e,tb))
    def spin(ms=120):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        app.processEvents();assert not errors,errors
    def visible(cls):
        return [v for v in w.findChildren(cls) if q._valid(v) and v.isVisible()]
    def shot(name):
        if os.environ.get('ELC_SCREENSHOTS'):w.grab().save(str(Path(os.environ['ELC_SCREENSHOTS'])/(name+'.png')))
    spin(350)
    w.set_channel(0,2,123);spin(150)
    w.data['scenes']['Fest']=w.capture_scene()
    w.data['presets']['p']=dict(name='Dimmer maks',targets={'head':dict(model=electrical_model(model),channel={'2':255},param={})})
    baseline=copy.deepcopy(w.data);disk=DATA.read_bytes();output=bytes(w.frames[1])
    w.dev_mode=True;w.rebuild_nav();w.fixture_editor(0);spin(300)
    overview=visible(DMXOverview)[0]
    n,u,a=visible(q.Entry);m=visible(q.OptionMenu)[0]
    assert overview.draft['valid'] and overview.draft['count']==4
    assert overview.metrics[1].full=='010–013' and overview.usage.full=='Scener: 1 · Makroer: 1'
    assert overview.mapTo(w,QPoint(0,0)).y()<n.mapTo(w,QPoint(0,0)).y()
    shot('01_dmx')
    a.setText('18');spin()
    assert overview.draft['conflicts']==(20,21) and not overview.draft['valid']
    assert 'Movinghead 2' in overview.status.full
    assert overview.bar.slots[19]=='conflict' and overview.bar.slots[17]=='selected'
    overview.toggle.click();spin()
    assert overview.table.isVisible() and overview.table.topLevelItemCount()==4
    assert overview.table.topLevelItem(2).text(1)=='020'
    shot('02_conflict')
    a.setText('511');spin();assert not overview.draft['valid']
    assert overview.table.topLevelItem(3).text(1)=='–'
    a.setText('');spin();assert not overview.draft['valid']
    a.setText('20');u.setText('2');spin();assert overview.draft['valid']
    m.setCurrentIndex(m.findText('Dimmer'));spin();assert overview.draft['count']==1 and overview.table.topLevelItemCount()==1
    n.setText('Ny tittel');spin();assert overview.title.full=='Ny tittel'
    for width,height in [(850,600),(1500,800)]:
        w.resize(width,height);spin()
        assert w.scroll_page.horizontalScrollBar().maximum()==0
    shot('03_expanded')
    assert w.data==baseline and DATA.read_bytes()==disk and bytes(w.frames[1])==output
    w.fixture_editor(0,True);spin(250)
    overview=visible(DMXOverview)[0]
    assert not overview.draft['valid'] and overview.draft['conflicts']==(10,11,12,13)
    assert overview.usage.full.startswith('Scener: 0')
    w.fixture_editor();spin(250);assert visible(DMXOverview)[0].title.full=='Ny armatur'
    w.wled_editor('led');w.resize(850,600);spin(350)
    overview=visible(WLEDOverview)[0]
    assert overview.status.full.startswith('Lagret enhet') and 'Simulert segment' in overview.segments.full
    shot('04_wled')
    name,host,mac=visible(q.Entry)
    host.setText('127.0.0.2');spin()
    assert overview.status.full=='Ny konfigurasjon · ikke verifisert' and overview.segments.full=='Segmenter: –'
    host.setText(led['host']);spin();assert 'Lagret enhet' in overview.status.full
    mac.setText('abc');spin();assert 'Ugyldig' in overview.mac.full
    assert w.scroll_page.horizontalScrollBar().maximum()==0
    w.wled_editor();spin(250);assert visible(WLEDOverview)[0].status.full.startswith('Ikke lagret')
    assert w.data==baseline and DATA.read_bytes()==disk
    # Real save after preview keeps existing fixture ID and validation.
    w.fixture_editor(0);spin(250)
    n,u,a=visible(q.Entry);a.setText('30')
    button=next(b for b in visible(q.Button) if b.text()=='Lagre armatur')
    button.click();spin(350)
    assert w.current_page=='Armaturer' and load()['fixtures'][0]['address']==30 and load()['fixtures'][0]['id']=='head'
    w.close_app();spin(150)
print('PASS: editor overview, channel names, draft conflict handling, WLED identity, duplication, small window, unchanged live output and real save')
