"""Native offscreen regression for all six UI upgrades."""
import os, sys, time, tempfile, copy
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

with tempfile.TemporaryDirectory() as temp:
    os.environ['ELC_DATA_DIR']=temp
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QPoint,Qt
    from PySide6.QtTest import QTest
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui.modern import PanelTile
    from ui.polish import FixtureGlowCard,FlashButton,dmx_glow,wled_glow
    from ui.topology import ConnectionMap
    from storage import DATA,write_project_json,electrical_model
    import theme
    model=[dict(role=r,name=r,min=0,max=255,off=0,choices='') for r in ('Pan','Tilt','Dimmer','Fargehjul')]
    model[2]['controls']=[dict(id='f',control='Flash',label='Kanal-Flash',visibility='Alltid synlig',button_on=255,button_off=0,restore=True)]
    model[3]['wheel_colors']=[dict(lo=0,hi=63,color='#ff0000'),dict(lo=64,hi=127,color='#0000ff')]
    fixtures=[dict(id='head',name='Movinghead 1',model='Movinghead',universe=1,address=1)]
    device=dict(id='led',name='LED Tak',host='127.0.0.1',mac='001122334455')
    write_project_json(DATA,dict(models={'Movinghead':model},fixtures=fixtures,wled_devices=[device]))
    app=QApplication([]);q.apply_theme(app)
    w=MainWindow();w.show();w.resize(1200,800)
    errors=[]
    sys.excepthook=lambda t,e,tb: (errors.append(e),sys.__excepthook__(t,e,tb))
    def spin(ms=100):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        app.processEvents();assert not errors,errors
    def shot(name):
        if os.getenv('ELC_SCREENSHOTS'):
            w.grab().save(str(Path(os.environ['ELC_SCREENSHOTS'])/(name+'.png')))
    def tile(name):
        return next(b for b in w.findChildren(PanelTile) if b.isVisible() and b.text()==name)
    spin(300)
    card=w.control_cards['dmx:head']
    assert isinstance(card,FixtureGlowCard)
    coords=card.geometry()
    w.set_channel(0,2,128);w.set_channel(0,3,0);spin(220)
    assert 120<=card.light_rgb[0]<=132 and card.light_rgb[1:]==(0,0),card.light_rgb
    w.set_channel(0,3,90);spin(220)
    assert 120<=card.light_rgb[2]<=132 and card.light_rgb[:2]==(0,0)
    assert card.geometry()==coords
    w.set_channel(0,2,0);spin(220);assert card.light_rgb==(0,0,0)
    def green(st):
        st.update(on=True,bri=160)
        st['seg'][0].update(col=[[0,255,0],[0,0,0],[0,0,0]],bri=255,on=True)
    w.wled_change('wled:led',green);spin(250)
    assert w.control_cards['wled:led'].light_rgb==(0,160,0)
    w.wled_change('wled:led',lambda st:st.update(on=False));spin(250)
    assert w.control_cards['wled:led'].light_rgb==(0,0,0)
    assert wled_glow(('Blokkert',(('0',(255,0,0),100,0),)))==(0,0,0)
    assert wled_glow(('WLED',(('0',(100,0,0),40,0),('1',(0,200,0),80,1))))==(100,200,0)
    assert dmx_glow(dict(wheel=None,rgb=(10,20,30),brightness=.5))==(10,20,30)
    # Capture two real scene states.
    for name,value,wheel in [('Rød',192,0),('Blå',160,90)]:
        w.set_channel(0,2,value);w.set_channel(0,3,wheel);spin(110)
        w.data['scenes'][name]=w.capture_scene()
    shot('01_glow')
    w.data['presets']['p']=dict(name='Full',targets={'head':dict(model=electrical_model(model),channel={'2':255},param={})})
    seq=dict(name='Takeover',steps=[dict(scene='Rød',seconds=60)],sequence_takeover=True,loop=True,color='#b43c55')
    w.data['show_buttons']=[dict(name='Full',preset='p',mode='Trigger',color='#279b80'),
                             dict(name='Blink',preset='p',mode='Flash',takeover=2,color='#d5a74a'),seq]
    data=copy.deepcopy(w.data)
    w.scenes_page();spin(95)
    assert q._valid(w._page_transition) and w._page_transition.isVisible()
    # Input must dismiss the visual snapshot without eating the actual action.
    QTest.mouseClick(tile('Rød'),Qt.MouseButton.LeftButton);spin(120)
    assert not w._page_transition.isVisible()
    assert tile('Rød').activity=='AKTIV' and tile('Rød').chase_timer.isActive()
    phase=tile('Rød')._chase_phase;spin(130);assert tile('Rød')._chase_phase!=phase
    baseline=w.player_card.height()
    spin(300);assert not w.player_flip.isEnabled()
    QTest.mousePress(tile('Blink'),Qt.MouseButton.LeftButton);spin(130)
    assert tile('Blink').activity=='FLASH AKTIV' and tile('Blink').ripple.phase<1
    assert w.frames[1][2]==255 and any('Blink' in x[1] for x in w.player_layers.layers)
    assert not w.player_flip.isEnabled()
    shot('02_flash')
    QTest.mouseRelease(tile('Blink'),Qt.MouseButton.LeftButton);spin(240)
    assert not tile('Blink').activity and w.frames[1][2]==192
    assert not w.player_layers.layers
    tile('Full').click();spin(240)
    assert any('Sist brukt makro' in x[1] for x in w.player_layers.layers)
    assert w.player_card.height()==baseline
    w.start_playback(seq,raise_errors=True);spin(480)
    assert any(x[0]=='takeover' for x in w.player_layers.layers)
    QTest.mousePress(tile('Blink'),Qt.MouseButton.LeftButton);spin(130)
    assert any('Blokkert Flash' in x[1] for x in w.player_layers.layers)
    assert w.frames[1][2]==192
    shot('03_layers')
    QTest.mouseRelease(tile('Blink'),Qt.MouseButton.LeftButton);spin(140)
    w.stop_sequence_takeover();spin(230)
    assert w.player_card.height()==baseline
    # Actual channel Flash still works in the inspector.
    w.control();spin(230);w.open_fixture_inspector('dmx:head');spin(260)
    raw=next(b for b in w.fixture_inspector.findChildren(FlashButton) if b.isVisible())
    QTest.mousePress(raw,Qt.MouseButton.LeftButton);spin(100)
    assert raw._held and w.frames[1][2]==255
    QTest.mouseRelease(raw,Qt.MouseButton.LeftButton);spin(120)
    assert not raw._held
    w.close_fixture_inspector(immediate=True)
    w.dev_mode=True;w.rebuild_nav();w.connections_page();spin(300)
    diagram=w.connection_map
    assert isinstance(diagram,ConnectionMap)
    assert {x['key'] for x in diagram.nodes}=={'dmx','artnet','api','web','wled:led'}
    assert all(n['level']=='simulated' for n in diagram.nodes if n['key'] in ('dmx','wled:led'))
    shot('04_topology')
    hit=next(r for r,n in diagram.hits if n['key']=='wled:led')
    QTest.mouseClick(diagram,Qt.MouseButton.LeftButton,pos=hit.center().toPoint());spin(150)
    assert w.scroll_page.verticalScrollBar().value()>0
    w.scroll_page.verticalScrollBar().setValue(0);spin(100)
    w.resize(850,600);spin(250)
    assert w.scroll_page.horizontalScrollBar().maximum()==0
    shot('05_narrow')
    # Navigate away during live refresh, and honor motion opt-out.
    theme.UI_ANIMATIONS=False
    w.scenes_page();spin(250)
    tile('Rød').click();spin(200)
    assert not tile('Rød').chase_timer.isActive()
    assert not w.player_flip.isEnabled() and not w._page_transition.isVisible()
    assert w.data==data
    w.close_app();spin(150)
print('PASS: DMX/WLED glow, scene chase, native flash, layers, scene navigation, topology, narrow layout and opt-out; data unchanged')
