"""Offscreen Qt regression: rearrange DMX/WLED cards without modifying lights."""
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
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from ui import widgets as q
    from storage import DATA, load, write_project_json, read_project
    from ui.control import control_fixture_order, _CardDragHandle
    from ui.main_window import MainWindow

    model=[dict(role='Dimmer',name='Dimmer',min=0,max=255,off=0,choices='')]
    fixtures=[dict(id=name,name=name,model='Spot',universe=1,address=addr) for name,addr in [('A',1),('B',2)]]
    devices=[dict(id='led',name='WLED',host='127.0.0.1',mac='001122334455')]
    write_project_json(DATA,dict(models={'Spot':model},fixtures=fixtures,wled_devices=devices))
    app=QApplication([])
    q.apply_theme(app)
    w=MainWindow()
    w.show()

    def spin(ms=100):
        stop=time.monotonic()+ms/1000
        while time.monotonic()<stop:
            app.processEvents(); time.sleep(.003)
        app.processEvents()

    def visual():
        return sorted(w.control_cards,key=lambda k:(w.control_cards[k]._layout_options['row'],w.control_cards[k]._layout_options['column']))

    def visible_handles():
        return {x.fixture_key:x for x in w.findChildren(_CardDragHandle) if q._valid(x) and x.isVisible()}

    def arrow(key,label):
        return next(x for x in w.control_cards[key].findChildren(q.Button) if q._valid(x) and x.isVisible() and x.text()==label)

    def drag(source,target):
        handle=visible_handles()[source]
        card=w.control_cards[target]
        begin=handle.rect().center()
        end=handle.mapFromGlobal(card.mapToGlobal(QPoint(25,25)))
        QTest.mousePress(handle,Qt.MouseButton.LeftButton,pos=begin)
        QTest.mouseMove(handle,end,delay=40)
        spin(50)
        assert handle._dragging, (source,target,begin,end)
        QTest.mouseRelease(handle,Qt.MouseButton.LeftButton,pos=end)
        spin(200)

    def check(expected):
        assert visual()==expected,(visual(),expected)
        assert control_fixture_order(w.data)==expected
        assert control_fixture_order(load())==expected

    spin(500)
    assert not visible_handles()
    w.dev_mode=True
    w.rebuild_nav()
    w.resize(1250,800)
    w.control()
    spin(400)
    default=['dmx:A','dmx:B','wled:led']
    assert visual()==default
    assert set(visible_handles())==set(default)
    w.set_channel(0,0,71); w.set_channel(1,0,139)
    w.update_wled(); spin(400)
    w.wled_change('wled:led',lambda value:value.__setitem__('bri',113))
    w.data['scenes']['Oppsett']=w.capture_scene()
    w.data['show_buttons']=[dict(name='Show',steps=[dict(scene='Oppsett',seconds=60)],loop=True)]
    w.save(w.data,reset=False)
    baseline=copy.deepcopy(w.data)
    workers=dict(w.wled_workers)
    cards=dict(w.control_cards)
    states=w.states
    # Drag across types, retaining existing card objects and DMX index bindings.
    drag('wled:led','dmx:A')
    check(['wled:led','dmx:A','dmx:B'])
    assert w.states is states
    assert w.wled_workers==workers and w.control_cards==cards
    assert w.frames[1][0]==71 and w.frames[1][1]==139
    assert w.states['wled:led']['bri']==113
    for field in ('fixtures','wled_devices','scenes','show_buttons','presets'):
        assert w.data[field]==baseline[field]
    print('PASS drag WLED before DMX without changing outputs, configuration, scenes or widgets',flush=True)
    # Move while a regular sequence is running (no stop/reset).
    assert w.start_playback(w.data['show_buttons'][0],raise_errors=True)
    spin(150)
    active=w.playback
    arrow('dmx:B','←').click()
    spin(200)
    check(['wled:led','dmx:B','dmx:A'])
    assert w.playback is active and w.frames[1][0]==71 and w.frames[1][1]==139
    assert not arrow('wled:led','←').isEnabled() and not arrow('dmx:A','→').isEnabled()
    w.stop_playback(restore=True)
    # Layout is responsive, stays ordered when reopening the page, and user mode
    # gets the same layout but no grips or reorder buttons.
    w.resize(850,600); spin(350)
    check(['wled:led','dmx:B','dmx:A'])
    # A drag at the viewport edge scrolls a tall layout, while releasing
    # outside the list cancels the move without writing a different order.
    p=w.control_panel
    bar=p.verticalScrollBar()
    bar.setValue(0); spin(100)
    assert bar.maximum()>0
    handle=visible_handles()['wled:led']
    begin=handle.rect().center()
    edge=p.viewport().mapToGlobal(QPoint(p.viewport().width()//3,p.viewport().height()-5))
    QTest.mousePress(handle,Qt.MouseButton.LeftButton,pos=begin)
    QTest.mouseMove(handle,handle.mapFromGlobal(edge),delay=40)
    spin(550)
    assert bar.value()>0,bar.value()
    outside=p.viewport().mapToGlobal(QPoint(-25,15))
    QTest.mouseRelease(handle,Qt.MouseButton.LeftButton,pos=handle.mapFromGlobal(outside))
    spin(120)
    check(['wled:led','dmx:B','dmx:A'])
    assert not handle._dragging
    bar.setValue(0)
    if os.environ.get('ELC_ORDER_SCREENSHOT'):
        w.grab().save(os.environ['ELC_ORDER_SCREENSHOT'])
    w.scenes_page(); spin(150); w.control(); spin(250)
    assert w.control_cards==cards
    check(['wled:led','dmx:B','dmx:A'])
    w.dev_mode=False; w.control(); spin(250)
    check(['wled:led','dmx:B','dmx:A'])
    assert not visible_handles()
    assert not any(x.text() in ('←','→') for card in w.control_cards.values() for x in card.findChildren(q.Button) if q._valid(x) and x.isVisible())
    print('PASS arrow control, live sequence, narrow window, navigation, user mode',flush=True)
    # Project export and legacy/stale layout metadata.
    export=Path(directory)/'test.elcproject'
    write_project_json(export,w.project_payload())
    restored,_=read_project(export)
    assert control_fixture_order(restored)==['wled:led','dmx:B','dmx:A']
    restored['control_fixture_order']=['missing','dmx:B','dmx:B',None,{},'wled:led']
    restored['fixtures'].append(dict(id='new',name='New',model='Spot',universe=1,address=3))
    assert control_fixture_order(restored)==['dmx:B','wled:led','dmx:A','dmx:new']
    restored['fixtures'].pop(1)
    assert control_fixture_order(restored)==['wled:led','dmx:A','dmx:new']
    restored.pop('control_fixture_order')
    assert control_fixture_order(restored)==['dmx:A','dmx:new','wled:led']
    w.close_app(); spin(200)
    print('PASS layout persistence, project export, missing/new armatures and legacy defaults',flush=True)
