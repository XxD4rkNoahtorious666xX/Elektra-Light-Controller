"""Model overview regression: real Qt editor, draft changes and safe navigation."""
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
    from ui.model_overview import ModelOverview,model_usage,placement_preview
    from storage import DATA,write_project_json,electrical_model,load
    ch=lambda r,name:dict(role=r,name=name,min=0,max=255,off=0,choices='',control='Slider')
    model=[ch('Pan','Rotasjon'),ch('Tilt','Vinkel'),ch('Dimmer','Lysstyrke'),ch('Egendefinert','Spesial')]
    spot1=dict(id='head1',name='Movinghead 1',model='Spot',universe=1,address=10)
    spot2=dict(id='head2',name='Movinghead 2',model='Spot',universe=2,address=509)
    other=dict(id='other',name='LED',model='Dimmer',universe=1,address=14)
    write_project_json(DATA,dict(models={'Spot':model,'Dimmer':[model[2]]},fixtures=[spot1,spot2,other],
                                model_groups={'Spot':[dict(name='Avansert',id='a',open=False)]}))
    app=QApplication([]);q.apply_theme(app);w=MainWindow();w.show();w.resize(1400,900)
    errors=[]
    sys.excepthook=lambda t,e,tb:(errors.append(e),sys.__excepthook__(t,e,tb))
    def spin(ms=100):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        app.processEvents();assert not errors,errors
    def visible(cls):
        return [v for v in w.findChildren(cls) if q._valid(v) and v.isVisible()]
    def button(text,parent=None):
        found=[b for b in (parent.findChildren(q.Button) if parent else visible(q.Button))
               if q._valid(b) and b.text()==text and b.isVisible()]
        assert found,text
        return found[0]
    def shot(name):
        if os.environ.get('ELC_SCREENSHOTS'):w.grab().save(str(Path(os.environ['ELC_SCREENSHOTS'])/(name+'.png')))
    spin(350)
    w.set_channel(0,2,123);spin(150)
    w.data['scenes']['Fest']=w.capture_scene()
    w.data['presets']['p']=dict(name='Dimmer maks',targets={f['id']:dict(model=electrical_model(model),channel={'2':255},param={}) for f in (spot1,spot2)})
    w.data['effects']['effect']=dict(name='Puls',kind='Lys',model_name='Spot',model=electrical_model(model),
                                    tracks={'2':dict(wave='Sinus',lo=0,hi=255,hz=.2,phase=0,points=[0,1],invert=False)})
    baseline=copy.deepcopy(w.data);disk=DATA.read_bytes();output=bytes(w.frames[1])
    w.dev_mode=True;w.rebuild_nav();w.model_editor('Spot');spin(350)
    overview=visible(ModelOverview)[0]; name=next(v for v in visible(q.Entry) if v.get()=='Spot')
    assert overview.mapTo(w,QPoint(0,0)).y()<name.mapTo(w,QPoint(0,0)).y()
    assert [m.full for m in overview.metrics]==['4','2','4','1']
    assert [v.full for v in overview.legend]==['Bevegelse: 2','Lys: 1','Ingen: 1']
    assert overview.usage.full=='Scener: 1 · Makroer: 1 · Custom-effekter: 1'
    assert overview.draft['level']=='ok' and not overview.draft['structural']
    shot('01_model')
    overview.channel_toggle.click();overview.fixture_toggle.click();spin()
    assert overview.channels.topLevelItemCount()==4 and overview.fixtures.topLevelItemCount()==2
    assert overview.channels.topLevelItem(0).text(1)=='Rotasjon'
    assert overview.fixtures.topLevelItem(1).text(2)=='509–512'
    shot('02_expanded')
    # Navigate to the last card through the overview; no edits are applied.
    overview.channels.setCurrentItem(overview.channels.topLevelItem(3));overview.jump.click();spin()
    assert w.scroll_page.verticalScrollBar().value()>0
    w.scroll_page.verticalScrollBar().setValue(0);spin()
    name.setText('Dimmer');spin();assert overview.draft['level']=='error'
    name.setText('Spot ny');spin();assert overview.title.full=='Spot ny' and not overview.draft['structural']
    channel_name=next(v for v in visible(q.Entry) if v.get()=='Rotasjon')
    channel_name.setText('Pan-senter');spin()
    assert overview.channels.topLevelItem(0).text(1)=='Pan-senter' and not overview.draft['structural']
    # Add/remove extra controls and groups; these are not structural changes.
    button('+ Legg til kontroll').click();spin()
    assert overview.metrics[2].full=='5'
    button('+ Opprett meny').click();spin()
    assert overview.metrics[3].full=='2'
    # Reorder: the original row identity is retained.
    button('↓',button('Slett kanal')._logical_parent).click();spin()
    assert overview.channels.topLevelItem(1).text(1)=='Pan-senter'
    assert overview.draft['structural'] and overview.draft['level']=='warning'
    button('+ Legg til DMX-kanal').click();spin()
    assert overview.metrics[0].full=='5' and overview.draft['level']=='error'
    assert 'Overlapp' in overview.fixtures.topLevelItem(0).text(3)
    assert overview.fixtures.topLevelItem(1).text(2)=='509–513'
    assert 'Utenfor' in overview.fixtures.topLevelItem(1).text(3)
    shot('03_address_warning')
    # Delete channel, verify placement clears, and switch effect category.
    delete=[b for b in visible(q.Button) if b.text()=='Slett kanal'][-1]
    delete.click();spin()
    assert overview.metrics[0].full=='4' and overview.draft['level']=='warning'
    first_card=next(v for v in visible(q.Label) if v.text()=='Kanal 1')._logical_parent._logical_parent
    selectors=[v for v in first_card.findChildren(q.OptionMenu) if q._valid(v) and v.findText('Ingen')>=0 and v.findText('Bevegelse')>=0]
    selectors[0].setCurrentIndex(selectors[0].findText('Ingen'));spin()
    assert overview.channels.topLevelItem(0).text(3)=='Ingen'
    assert overview.draft['categories'][0]=='Ingen'
    assert w.data==baseline and DATA.read_bytes()==disk and bytes(w.frames[1])==output
    # Create mode starts with a fresh draft and never counts any existing fixtures.
    w.model_editor();spin(250);overview=visible(ModelOverview)[0]
    assert [m.full for m in overview.metrics]==['3','0','3','0']
    assert overview.draft['usage']==(0,0,0)
    w.model_editor('Spot');spin(250);overview=visible(ModelOverview)[0]
    assert not overview.draft['structural'] and overview.metrics[0].full=='4'
    w.resize(850,600);spin()
    viewport=w.scroll_page.viewport()
    assert overview.mapTo(viewport,QPoint(overview.width(),0)).x()<=viewport.width()
    shot('04_small')
    # Save a harmless rename through the existing action with intact references.
    w.resize(1400,900);spin()
    name=next(v for v in visible(q.Entry) if v.get()=='Spot');name.setText('Spot ny')
    button('Lagre DMX-profil').click();spin(350)
    assert w.current_page=='Armaturmodeller'
    saved=load()
    assert 'Spot ny' in saved['models'] and saved['fixtures'][0]['model']=='Spot ny'
    assert saved['effects']['effect']['model_name']=='Spot ny'
    assert len(saved['scenes'])==1 and len(saved['presets'])==1
    w.close_app();spin(150)
print('PASS: live model overview, usage counts, channel navigation, controls/groups, reorder, address conflicts, create/edit, unchanged live output and save')
