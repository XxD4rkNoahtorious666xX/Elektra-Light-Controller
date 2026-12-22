"""Run with python tests/smoke_qt.py. Native offscreen Qt, no hardware or LAN."""
import os, sys, tempfile, copy, time, json, traceback
from pathlib import Path
os.environ["QT_QPA_PLATFORM"]="offscreen"
os.environ["ELC_SIMULATE"]="1"
tmp=tempfile.TemporaryDirectory()
os.environ["ELC_DATA_DIR"]=tmp.name
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication, QPushButton, QSlider, QLineEdit, QCheckBox
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from ui import widgets as q
from storage import *
from ui.main_window import MainWindow
errors=[]
sys.excepthook=lambda t,e,tb:(errors.append(''.join(traceback.format_exception(t,e,tb))),traceback.print_exception(t,e,tb))
app=QApplication([]); q.apply_theme(app)
def spin(ms=100):
    end=time.monotonic()+ms/1000
    while time.monotonic()<end:
        app.processEvents()
        time.sleep(.003)
    app.processEvents()
    assert not errors, errors
def channel(role,**kw):
    return dict(role=role,min=0,max=255,off=0,choices='',name=role,**kw)
model=[channel('Pan'),channel('Pan Fine'),channel('Tilt'),channel('Tilt Fine'),channel('Dimmer'),channel('Rød'),channel('Grønn'),channel('Blå'),channel('Egendefinert',controls=[dict(id='flash',control='Flash',label='Blink',visibility='Alltid synlig',button_on=255,button_off=0,restore=True,color='#345678'),dict(id='toggle',control='Toggle',label='Test',visibility='Alltid synlig',button_on=180,button_off=0,restore=True,color='#345678')])]
f1=dict(id='spot1',name='Movinghead 1',model='Spot',universe=1,address=1,invert_pan=False,invert_tilt=False)
f2=dict(id='spot2',name='Movinghead 2',model='Spot',universe=1,address=20,invert_pan=False,invert_tilt=False)
data=dict(models={'Spot':model},fixtures=[f1,f2],scenes={},presets={},effects={},model_groups={},show_buttons=[],
          scene_folders=[dict(id='s',name='Festscener',hidden=False)],scene_meta={},
          sequence_folders=[dict(id='f',name='Show',hidden=False),dict(id='h',name='Skjult',hidden=True)],
          wled_devices=[dict(id='led',name='Tak',host='127.0.0.1',mac='001122334455')])
write_project_json(DATA,data)
w=MainWindow(); w.show(); spin(400)
assert w.current_page=='Lysstyring'
assert w.dmx_output.__class__.__name__=='SimDMXOutput'
w.dev_mode=True; w.rebuild_nav()
# Seed snapshots via actual engine functions.
w.set_channel(0,4,100); w.set_channel(1,4,120)
w.update_wled(); spin(500)
d=copy.deepcopy(w.data); d['scenes']['A']=w.capture_scene()
w.set_channel(0,4,210); d['scenes']['B']=w.capture_scene()
d['scene_meta']['B']=dict(folder='s',hidden=False)
d['presets']['p']=dict(name='Dimmer maks',targets={'spot1':dict(model=electrical_model(model),channel={'4':255},param={})})
track=dict(wave='Kurve',lo=0,hi=255,hz=.5,phase=0,points=[0,1,.3],invert=False)
d['effects']['ef']=dict(name='Puls',kind='Lys',model_name='Spot',model=electrical_model(model),tracks={'4':track})
d['show_buttons']=[dict(name='Flash maks',preset='p',mode='Flash',color='#916131',takeover=2,api_enabled=True,web_enabled=True,api_name='flash_max'),
                  dict(name='Makro maks',preset='p',mode='Trigger',color='#28734e',api_enabled=True,web_enabled=True,api_name='max'),
                  dict(name='Sekvens fri',steps=[dict(scene='A',seconds=.3),dict(scene='B',seconds=.3)],loop=False,color='#344e6c',api_enabled=True,web_enabled=True,api_name='seq'),
                  dict(name='Festshow',steps=[dict(scene='B',seconds=.3)],loop=False,color='#344e6c',sequence_folder='f',sequence_takeover=True),
                  dict(name='Skjult sekvens',steps=[dict(scene='A',seconds=.3)],loop=False,color='#344e6c',sequence_folder='h')]
w.save(d,reset=False)
def widgets(cls): return [x for x in w.findChildren(cls) if q._valid(x) and x.isVisible()]
def button(text):
    result=[x for x in widgets(q.Button) if x.text()==text]
    assert result, (text,[x.text() for x in widgets(q.Button)])
    return result[0]
def page(fn,*args):
    fn(*args); spin(100)
def shot(name):
    if os.environ.get('ELC_SCREENSHOTS'):
        w.grab().save(str(Path(os.environ['ELC_SCREENSHOTS'])/f'{name}.png'))
page(w.control); spin(600); shot('control')
# Native sliders are connected to controller methods and no wheel-triggered update.
assert not widgets(q.Slider)
w.open_fixture_inspector('dmx:spot1'); spin(250); assert widgets(q.Slider)
w.close_fixture_inspector(immediate=True); spin(50)
w.set_channel(0,4,30); spin(100)
assert w.frames[1][4]==30
w.wled_change(wled_key(w.data['wled_devices'][0]),lambda st:st.__setitem__('bri',147)); spin(100); assert w.wled_workers[wled_key(w.data['wled_devices'][0])].status()['state']['bri']==147
page(w.scenes_page); shot('scenes')
button('A').click(); spin(100); assert w.frames[1][4]==100
w.set_channel(0,4,55); spin(70)
flash=next(x for x in widgets(q.Button) if x.text().startswith('Flash maks'))
QTest.mousePress(flash,Qt.MouseButton.LeftButton); spin(100)
assert w.frames[1][4]==255, (w.preset_flash,w.frames[1][4])
QTest.mouseRelease(flash,Qt.MouseButton.LeftButton); spin(100)
assert w.frames[1][4]==55
QTest.keyPress(w,Qt.Key.Key_1); spin(80); assert w.frames[1][4]==255
QTest.keyRelease(w,Qt.Key.Key_1); spin(80); assert w.frames[1][4]==55
button('Makro maks').click(); spin(100); assert w.frames[1][4]==255
page(w.show_page); shot('sequences')
w.set_channel(0,4,44); button('Sekvens fri').click(); spin(150); assert w.frames[1][4]==100
spin(700); assert w.frames[1][4]==44 and w.playback is None
button('Festshow').click(); spin(120); assert w.sequence_takeover and w.frames[1][4]==210
spin(500); assert w.sequence_takeover is None and w.frames[1][4]==44
# Each main page and editor must really render; including Qt canvas/table.
for fn,args in [(w.fixtures,()),(w.models,()),(w.model_editor,('Spot',)),(w.fixture_editor,(0,)),(w.visibility_editor,(0,)),(w.wled_editor,('led',)),
                (w.presets_page,()),(w.preset_editor,('p',)),(w.preset_button_editor,(0,)),
                (w.effects_page,('Lys',)),(w.effect_editor,('Lys','Spot','ef')),(w.effect_editor,('Bevegelse','Spot')),
                (w.dmx_addresses,()),(w.channel_page,()),(w.monitor_page,()),(w.connections_page,()),(w.settings,()),
                (w.scene_folder_manager,()),(w.folder_editor,('scene','s')),(w.scene_settings,('A',)),
                (w.sequence_folder_manager,()),(w.folder_editor,('sequence','f')),(w.sequence_settings,(3,)),(w.show_editor,(3,))]:
    print('page',fn.__name__,args,flush=True)
    page(fn,*args)
    shot(fn.__name__)
page(w.effect_editor,'Lys','Spot','ef')
target=next(x for x in widgets(q.OptionMenu) if x.findText('Movinghead 1 · U1 / 1')>=0)
target.set('Movinghead 1 · U1 / 1')
button('Start live-test').click(); spin(140); assert w.effect_test is not None
button('Stopp live-test').click(); spin(60); assert w.effect_test is None
page(w.monitor_page); w.open_monitor_window(); spin(150); assert w.monitor_window.isVisible()
w.close_monitor_window(); spin(80)
# Layout grouping/visibility works after actual navigation and snapshot restoration.
w.dev_mode=False; w.rebuild_nav(); page(w.show_page)
assert not any('Skjult sekvens'==x.text() for x in widgets(q.Button))
w.dev_mode=True; w.rebuild_nav(); page(w.show_page)
assert button('Skjult sekvens')
# Folder metadata is retained in exported project.
path=Path(tmp.name)/'test.elcproject'
write_project_json(path,w.project_payload()); d2,_=read_project(path)
assert d2['sequence_folders']==w.data['sequence_folders']
# Real loopback TCP and HTTP protocol requests are processed by the Qt event loop.
import socket, threading, urllib.request, http.cookiejar
from elc_client import ELCClient
def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0)); return sock.getsockname()[1]
w.api_config=dict(enabled=True,host='127.0.0.1',port=free_port(),token='testkey'*6)
w.web_config=dict(enabled=True,host='127.0.0.1',port=free_port(),code='testweb1234')
w.start_api_server(); w.start_web_server()
def request(fn):
    result=[]
    def go():
        try: result.append(fn())
        except BaseException as e: result.append(e)
    t=threading.Thread(target=go,daemon=True); t.start()
    end=time.monotonic()+8
    while t.is_alive() and time.monotonic()<end: spin(20)
    assert not t.is_alive() and result
    if isinstance(result[0],BaseException): raise result[0]
    return result[0]
client=ELCClient(port=w.api_config['port'],token=w.api_config['token'])
assert {b['name'] for b in request(client.get_buttons)['buttons']}=={'max','flash_max','seq'}
w.set_channel(0,4,41)
assert request(lambda:client.flash_on('flash_max'))['success']
spin(100); assert w.frames[1][4]==255
assert request(lambda:client.flash_off('flash_max'))['success']
spin(100); assert w.frames[1][4]==41
assert request(lambda:client.trigger_preset('max'))['success']
spin(100); assert w.frames[1][4]==255
assert request(lambda:client.start_sequence('seq'))['success']
spin(700); assert w.frames[1][4]==255
page(w.connections_page)
from ui.connections import connection_status
status={r['key']:r for r in connection_status(w)}
assert status['api']['status']=='Kjører' and status['api']['detail'].startswith('1 /')
assert status['web']['status']=='Kjører' and status['web']['detail'].startswith('0 /')
client.close()
url=f"http://127.0.0.1:{w.web_config['port']}"
opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def post(path,payload):
    r=urllib.request.Request(url+path,json.dumps(payload).encode(),headers={'Content-Type':'application/json','X-ELC-Web':'1'})
    with opener.open(r,timeout=5) as response:return json.load(response)
assert request(lambda:post('/login',dict(code=w.web_config['code'])))['success']
assert w.web_server.session_count()==1
spin(1100)
assert any('1 / 16 gyldige innlogginger' in lbl.text() for lbl in widgets(q.Label))
shot('connections_active')
def web(action,**fields): return request(lambda:post('/command',dict(action=action,tab='b'*32,**fields)))
assert {b['name'] for b in web('get_buttons')['buttons']}=={'max','flash_max','seq'}
w.set_channel(0,4,37)
assert web('flash_on',name='flash_max',press=1)['success']
spin(80); assert w.frames[1][4]==255
assert web('flash_off',name='flash_max',press=1)['success']
spin(80); assert w.frames[1][4]==37
assert web('trigger_preset',name='max')['success']
spin(80); assert w.frames[1][4]==255
assert json.loads(urllib.request.urlopen(url+'/manifest.webmanifest').read())['display']=='standalone'
assert urllib.request.urlopen(url+'/icon-192.png').read().startswith(b'\x89PNG')
qr=w.web_qr_image(url); assert qr.size[0]>100 and qr.size[0]==qr.size[1]
print('PASS: TCP + web permissions, DMX macro trigger, momentary Flash and release, QR generation',flush=True)
w.stop_web_server(); w.stop_api_server()
spin(1100)
assert all(r['status']!='Kjører' for r in connection_status(w) if r['key'] in ('api','web'))
# Regression: actual Qt model save/edit and recovery buttons, with dialogs
# acknowledged programmatically and no physical output.
from ui.widgets import messagebox
messagebox.askyesno=lambda *args,**kwargs:True
messagebox.showinfo=lambda *args,**kwargs:None
def fail_on_error(e): raise AssertionError(str(e))
w.error=fail_on_error
w.dev_mode=True
page(w.scenes_page)
w.save_show_snapshot()
page(w.model_editor,'Spot')
button('+ Legg til DMX-kanal').click(); spin(150)
button('Lagre DMX-profil').click(); spin(250)
assert len(w.data['models']['Spot'])==10
assert w.activate_scene('A'); spin(80); assert w.frames[1][4]==100
assert w.activate_preset('p'); spin(80); assert w.frames[1][4]==255
assert w.start_playback(w.data['show_buttons'][2],raise_errors=True)
spin(100); assert w.frames[1][4]==100
spin(700); assert w.frames[1][4]==255
page(w.scenes_page)
w.restore_show_snapshot(); spin(100)
assert w.frames[1][4]==255
d=copy.deepcopy(w.data); d['scenes']['A']['spot1']['model_review_required']=True
d['presets']['p']['targets']['spot1']['model_review_required']=True
w.save(d,reset=False)
page(w.models)
button('Gjenopprett låste DMX-profilkoblinger').click(); spin(100)
button('Spot').click(); spin(400)
button('Bekreft og gjenopprett').click(); spin(250)
assert not saved_reference_groups(w.data,'Spot')
assert w.activate_scene('A'); spin(100); assert w.frames[1][4]==100
assert w.activate_preset('p'); spin(100); assert w.frames[1][4]==255
assert len(list((ROOT/'model_backups').glob('*.elcproject')))>=2
print('PASS: model editor save, scene/sequence/macro/snapshot after adding a channel, locked reference repair and backup',flush=True)
# Already-locked scenes must play even before manual model recovery, including
# after another real cosmetic edit in the Qt model editor.
d=copy.deepcopy(w.data)
d['scenes']['A']['spot1']['model_review_required']=True
w.save(d,reset=False)
page(w.model_editor,'Spot')
name_field=next(x for x in widgets(q.Entry) if x.get()=='Dimmer')
name_field.delete(0,'end'); name_field.insert(0,'Ny dimmerkontroll')
button('Lagre DMX-profil').click(); spin(250)
assert w.data['scenes']['A']['spot1']['model_review_required']
stored=copy.deepcopy(w.data['scenes']['A'])
page(w.scenes_page)
button('A').click(); spin(120)
assert w.frames[1][4]==100
assert 'Modellvarsel:' in w.player_source[2]
assert w.data['scenes']['A']==stored
w.set_channel(0,4,47)
for takeover in (False,True):
    b=dict(name='Test model scene',steps=[dict(scene='A',seconds=2.0)],sequence_takeover=takeover,loop=False)
    assert w.start_playback(b,raise_errors=True)
    spin(100)
    assert w.frames[1][4]==100,(takeover,w.frames[1][4],w.playback,w.sequence_takeover)
    assert 'Modellvarsel:' in w.player_view()['detail']
    spin(2100)
    assert w.frames[1][4]==47,(takeover,w.frames[1][4])
print('PASS: old review flag, cosmetic Qt model edit, direct scene and both sequence types with warnings, saved scene unchanged',flush=True)
w.close_app(); spin(50)
assert not errors
print('PASS: Qt pages/editors, DMX state, local Flash, macro, normal and takeover sequences, visibility, project export/import',flush=True)
tmp.cleanup()
