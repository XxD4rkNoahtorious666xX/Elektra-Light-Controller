"""Model list and connection page regression, with fake hardware and Qt offscreen."""
import os, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

with tempfile.TemporaryDirectory() as directory:
    os.environ['ELC_DATA_DIR']=directory
    from PySide6.QtWidgets import QApplication
    from storage import DATA, write_project_json, load
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui import connections
    from dmx_output import DMXOutput

    model=lambda role,name: [dict(role=role,name=name,min=0,max=255,off=0,choices='')]
    models={'Zulu':model('Dimmer','Lysstyrke'),'Alpha':model('Pan','Rotasjon'),'Beta':model('Rød','Farge')}
    device=dict(id='led',name='Tak',host='127.0.0.1',mac='001122334455')
    write_project_json(DATA,dict(models=models,fixtures=[dict(id='z',name='Z',model='Zulu',universe=1,address=1)],wled_devices=[device]))
    app=QApplication([]); q.apply_theme(app); w=MainWindow(); w.show()

    def spin(ms=150):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents(); time.sleep(.003)
        app.processEvents()
    def visible(cls):
        return [x for x in w.findChildren(cls) if q._valid(x) and x.isVisible()]
    def edits():
        return [x for x in visible(q.Button) if x.text()=='Rediger DMX-profil']
    spin()
    assert not any(x.text()=='Tilkoblinger' for x in visible(q.Button))
    w.dev_mode=True; w.rebuild_nav(); w.models(); spin()
    assert len(edits())==3
    search=next(x for x in visible(q.Entry) if 'Søk etter modell' in x.placeholderText())
    # Search by model or renamed channel, and reflow without touching data.
    for term,expected in [('a',2),('ROTASJON',1),('zzz',0),('',3)]:
        search.setText(term); spin()
        assert len(edits())==expected,(term,len(edits()))
    search.setText('Beta'); spin()
    edits()[0].click(); spin()
    assert w.current_page=='Rediger armaturmodell'
    assert any(x.get()=='Beta' for x in visible(q.Entry))
    w.models(); spin()
    for width in (850,1200,1500):
        w.resize(width,650); spin()
        assert w.scroll_page.horizontalScrollBar().maximum()==0
    assert load()['models']==w.data['models']
    assert list(w.data['models'])==list(models)

    # Model diagnostics in real mode, without using hardware.
    dmx=DMXOutput()
    class Device:
        def ctrl_transfer(self,*args,**kwargs): return len(args[4])
    frame=bytes(512)
    with patch('dmx_output.time.sleep'):
        assert dmx._send(Device(),frame)
        last=dmx.get_diagnostics()['last_transfer']
        assert last is not None
        assert dmx._send(Device(),frame,frame)
        assert dmx.get_diagnostics()['last_transfer']==last
    dmx._status('uDMX tilkoblet · Univers 1')
    good=dict(identity='verified',online=True,message='Tilkoblet',state={'seg':[{}]},
              observed_mac=device['mac'],device_name='WLED')
    bad=dict(identity='mismatch',online=False,message='Feil enhet – styring blokkert',
             observed_mac='aabbccddeeff',state={'seg':[{},{}]})
    fake=SimpleNamespace(dmx_output=dmx,data=w.data,wled_workers={'wled:led':SimpleNamespace(status=lambda:good)},
                         api_server=None,web_server=None,api_error='',web_error='',
                         api_config=w.api_config,web_config=w.web_config)
    with patch.object(connections,'SIMULATE',False):
        rows=connections.connection_status(fake,last+1)
        assert rows[0]['level']=='ok' and rows[1]['level']=='ok'
        assert connections.connection_status(fake,last+20)[0]['status']=='Sist bekreftet'
        fake.wled_workers['wled:led'].status=lambda:bad
        rows=connections.connection_status(fake)
        assert rows[1]['status']=='Blokkert' and 'segmenter' not in rows[1]['detail']
        assert 'AA:BB:CC:DD:EE:FF' in rows[1]['detail']
        dmx._status('DMX USB-feil (1/3), prøver igjen: Pipe error')
        assert connections.connection_status(fake)[0]['level']=='warning'
        dmx._status('DMX frakoblet: Pipe error')
        assert connections.connection_status(fake)[0]['level']=='error'
    # Navigate away and allow the refresh timer to fire without touching destroyed UI.
    w.connections_page(); spin()
    assert any(x.text()=='Simulering' for x in visible(q.Label))
    w.resize(850,600); spin()
    assert w.scroll_page.horizontalScrollBar().maximum()==0
    w.models(); spin(1200)
    w.close_app(); spin()
print('PASS: model search, reflow, editor navigation, connection snapshots and timer')
