"""Native Qt regression for persistent, movable/zoomable DMX and WLED cards."""
import copy
import os
import sys
import tempfile
import time
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

with tempfile.TemporaryDirectory() as directory:
    os.environ['ELC_DATA_DIR']=directory
    from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication, QSpinBox, QDialog, QSlider
    from PySide6.QtTest import QTest
    from ui import widgets as q
    from storage import DATA, write_project_json, load, read_project
    from ui.control import control_fixture_order
    from ui.free_layout import control_layout, _overlaps, resolve_positions
    from ui.main_window import MainWindow

    model=[dict(role='Dimmer',name='Dimmer',min=0,max=255,off=0,choices='')]
    fixtures=[dict(id=name,name=name,model='Spot',universe=1,address=addr) for name,addr in [('A',1),('B',2)]]
    wled=[dict(id='led',name='WLED',host='127.0.0.1',mac='001122334455')]
    write_project_json(DATA,dict(models={'Spot':model},fixtures=fixtures,wled_devices=wled))
    app=QApplication([]); q.apply_theme(app)
    w=MainWindow(); w.show()

    def spin(ms=100):
        stop=time.monotonic()+ms/1000
        while time.monotonic()<stop:
            app.processEvents(); time.sleep(.003)
        app.processEvents()

    def button(text):
        return next(x for x in w.findChildren(q.Button) if q._valid(x) and x.isVisible() and x.text()==text)

    def view():
        return w.free_control_view

    def saved():
        return load()['control_layout']

    def no_overlap():
        rects=list(view().effective.values())
        assert all(not _overlaps(a,b) for i,a in enumerate(rects) for b in rects[i+1:])

    def to_view(key,x,y):
        return view().mapFromScene(view().nodes[key].pos()+QPointF(x,y))

    def drag(key,x,y,valid=True):
        v=view()
        start=to_view(key,60,15)
        end=v.mapFromScene(QPointF(x+60,y+15))
        assert v.viewport().rect().contains(start) and v.viewport().rect().contains(end),(start,end,v.viewport().size())
        QTest.mousePress(v.viewport(),Qt.MouseButton.LeftButton,pos=start)
        QTest.mouseMove(v.viewport(),end,delay=35)
        spin(45)
        assert v.drag_key==key and v._drag_valid==valid,(v.drag_key,v._drag_valid)
        QTest.mouseRelease(v.viewport(),Qt.MouseButton.LeftButton,pos=end)
        spin(180)
        assert v.drag_key is None

    def click_in_card(key,widget):
        v=view()
        center=widget.mapTo(v.cards[key],widget.rect().center())
        pos=v.mapFromScene(v.proxies[key].mapToScene(QPointF(center)))
        assert v.viewport().rect().contains(pos),(pos,v.viewport().size())
        QTest.mouseClick(v.viewport(),Qt.MouseButton.LeftButton,pos=pos)
        spin(180)

    spin(250); w.dev_mode=True; w.rebuild_nav(); w.resize(1250,800); w.control(); spin(400)
    w.set_channel(0,0,71); w.set_channel(1,0,139); w.update_wled(); spin(300)
    w.data['scenes']['Scene']=w.capture_scene()
    w.data['show_buttons']=[dict(name='Show',steps=[dict(scene='Scene',seconds=60)],loop=True)]
    w.save(w.data,reset=False)
    basis=copy.deepcopy(w.data)
    workers=dict(w.wled_workers); states=w.states
    button('Fri plassering').click(); spin(700)
    v=view()
    assert v is not None and v.editable and len(v.grips)==3
    assert set(saved()['positions'])==set(control_fixture_order(w.data))
    no_overlap()
    # Genuine QGraphicsView drag; snapping and collision rejection.
    drag('dmx:A',60,280)
    assert saved()['positions']['dmx:A']==[60,280]
    original=copy.deepcopy(saved())
    drag('dmx:A',round(v.nodes['dmx:B'].pos().x()),round(v.nodes['dmx:B'].pos().y()),False)
    assert saved()==original and v.nodes['dmx:A'].pos()==QPointF(60,280)
    assert w.states is states and w.wled_workers==workers
    assert w.frames[1][0]==71 and w.frames[1][1]==139
    for field in ('fixtures','wled_devices','scenes','show_buttons','presets'):
        assert w.data[field]==basis[field]
    print('PASS real drag, snapping, overlap rejected, independent lighting and data',flush=True)

    # Toggle grid through the actual checkbox and use the zoom selector.
    box=next(x for x in w.findChildren(q.CheckBox) if q._valid(x) and x.isVisible() and x.text()=='Fest til rutenett')
    box.click(); spin(100)
    assert not saved()['snap']
    zoom=next(x for x in w.findChildren(q.OptionMenu) if q._valid(x) and x.isVisible() and x.findText('65 %')>=0)
    zoom.set('65 %'); zoom.activated.emit(zoom.currentIndex()); spin(200)
    assert saved()['zoom']==65 and abs(v.transform().m11()-.65)<.001
    v.horizontalScrollBar().setValue(0); v.verticalScrollBar().setValue(0); spin(100)
    drag('dmx:A',83,267)
    dest=saved()['positions']['dmx:A']
    assert abs(dest[0]-83)<=2 and abs(dest[1]-267)<=2, dest
    # Open a compact card through the real graphics proxy. All controls
    # are now confined to the popup, not embedded in the card.
    from ui.live_preview import FixtureVisual, WLEDVisual
    assert not any(c.findChildren(q.Slider) for c in v.cards.values())
    click_in_card('dmx:A',v.cards['dmx:A'].findChild(FixtureVisual))
    spin(100)
    panel=w.fixture_inspector
    assert panel.fixture_key=='dmx:A'
    slider=next(x for x in panel.findChildren(q.Slider) if q._valid(x) and x.isVisible())
    QTest.mouseClick(slider,Qt.MouseButton.LeftButton,pos=slider.rect().center());spin(180)
    assert w.frames[1][0]!=71 and w.frames[1][1]==139,(w.frames[1][0],w.frames[1][1])
    value=w.frames[1][0]
    pos=slider.rect().center();global_pos=slider.mapToGlobal(pos)
    event=QWheelEvent(QPointF(pos),QPointF(global_pos),QPoint(),QPoint(0,-120),
                      Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.ScrollUpdate,False)
    QApplication.sendEvent(slider,event);spin(100)
    assert w.frames[1][0]==value
    w.close_fixture_inspector(immediate=True);spin(100)
    v.verticalScrollBar().setValue(0);v.horizontalScrollBar().setValue(0);spin(50)
    click_in_card('wled:led',v.cards['wled:led'].findChild(WLEDVisual));spin(100)
    power=next(x for x in w.fixture_inspector.findChildren(q.Button) if x.text().startswith('WLED '))
    before=w.states['wled:led']['on'];power.click();spin(150)
    assert w.states['wled:led']['on']!=before
    w.close_fixture_inspector(immediate=True);spin(100)
    print('PASS zoomed free movement, real popup slider and WLED button',flush=True)
    # Resize via actual dialog, preserving positions.
    def resize_dialog():
        dialog=QApplication.activeModalWidget()
        assert isinstance(dialog,QDialog)
        width,height=dialog.findChildren(QSpinBox)
        width.setValue(1700); height.setValue(1300); dialog.accept()
    QTimer.singleShot(80,resize_dialog)
    button('Arbeidsflate…').click(); spin(180)
    assert saved()['width']==1700 and saved()['height']==1300
    assert v.sceneRect().width()>=1700 and v.sceneRect().height()>=1300

    # Expanding controls in the popup must never displace another card.
    cfg=copy.deepcopy(saved())
    cfg['positions']={'wled:led':[20,20],'dmx:B':[20,400],'dmx:A':[420,20]}
    assert w.save_control_layout(cfg)
    w.control_signature=None; w.control(); spin(450);v=view()
    old=v.effective['dmx:B'].y()
    w.open_fixture_inspector('wled:led');spin(250)
    fold=next(x for x in w.fixture_inspector.findChildren(q.Button) if 'Effektinnstillinger' in x.text())
    fold.click();spin(250)
    assert v.effective['dmx:B'].y()==old
    no_overlap();assert saved()['positions']==cfg['positions']
    w.close_fixture_inspector(immediate=True);spin(100)
    assert v.effective['dmx:B'].y()==old
    print('PASS surface resizing and popup expansion without overlap',flush=True)

    # Navigation and mode switches preserve layout. An active sequence is not
    # stopped by moving cards. User mode hides edits but supports zoom.
    assert w.start_playback(w.data['show_buttons'][0],raise_errors=True)
    playing=w.playback
    drag('dmx:A',440,255)
    assert w.playback is playing
    cfg=copy.deepcopy(saved())
    w.scenes_page(); spin(150); w.control(); spin(200)
    assert view() is v and saved()==cfg
    button('Automatisk').click(); spin(300)
    assert view() is None and saved()['mode']=='auto'
    assert saved()['positions']==cfg['positions']
    button('Fri plassering').click(); spin(400)
    assert view().desired==cfg['positions']
    assert w.playback is playing
    w.stop_playback(restore=True)
    w.dev_mode=False; w.resize(850,600); w.control(); spin(400)
    assert view() and not view().editable and not view().grips
    assert not any(x.isVisible() and q._valid(x) and x.text() in ('Automatisk','Arbeidsflate…') for x in w.findChildren(q.Button))
    no_overlap()
    export=Path(directory)/'test.elcproject'; write_project_json(export,w.project_payload())
    restored,_=read_project(export)
    assert control_layout(restored,control_fixture_order(restored))==saved()
    assert control_layout({},[])['mode']=='auto'
    assert control_layout({'control_layout':{'positions':{'unknown':[0,0]},'width':'bad'}},[])['positions']=={}
    print('PASS sequence remains active, navigation, auto/free modes, locked user layout and export',flush=True)
    w.close_app(); spin(200)
