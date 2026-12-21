"""Headless startup regression; no network or physical DMX."""
import ast
import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ.setdefault('ELC_SIMULATE','1')
temp=tempfile.TemporaryDirectory()
os.environ['ELC_DATA_DIR']=temp.name
from engine import EngineMixin
from simulation import SimDMXOutput,SimWLEDOutput


def ch(role,off):
    return dict(role=role,name=role,min=0,max=255,off=off,choices='',control='Slider')


class App(EngineMixin):
    def __init__(self):
        self.data=dict(models={'Spot':[ch('Pan',31),ch('Pan Fine',75),ch('Tilt',140),
                 ch('Tilt Fine',19),ch('Dimmer',0),ch('Strobe',15),ch('Fargehjul',53)],
                 'Bar':[ch('Dimmer',0),ch('Strobe',8)]},
            fixtures=[dict(id='a',name='Spot A',model='Spot',universe=1,address=3),
                      dict(id='b',name='Spot B',model='Spot',universe=2,address=101,invert_pan=True,invert_tilt=True),
                      dict(id='c',name='Strobe',model='Bar',universe=8,address=511)],
            wled_devices=[dict(id='led',name='Tak',host='127.0.0.1',mac='001122334455')])
        self.states={};self.wled_workers={};self.wled_status_time=0
        self.playback=None;self.sequence_takeover=None;self.preset_flash={};self.flashes={}
        self.dmx_output=SimDMXOutput();self.artnet_output=None
        self.player_source=('manual','Manuelt lysoppsett','')
    def stop_effect_test(self):pass
    def stop_sequence_takeover(self):self.sequence_takeover=None
    def stop_playback(self,*_,**__):self.playback=None
    def release_flashes(self,*_,**__):self.flashes={};self.preset_flash={}
    def playback_message(self,text):self.playback_text=text


class StartupOffTests(unittest.TestCase):
    def test_off_before_transport_and_exact_positions(self):
        a=App();initial=copy.deepcopy(a.data)
        a.initialize_startup_off()
        self.assertEqual(list(a.frames[1][2:9]),[31,75,140,19,0,15,53])
        self.assertEqual(list(a.frames[2][100:107]),[224,180,115,236,0,15,53])
        self.assertEqual(list(a.frames[8][510:]),[0,8])
        self.assertEqual(a.frames[4],bytearray(512))
        self.assertEqual(a.data,initial)
        self.assertEqual(a.player_source[0],'blackout')
        self.assertEqual(a.states['wled:led'],{'on':False})
        self.assertTrue(a.states[0]['active'])
        self.assertFalse(a.states[0].get('raw'))
        self.assertFalse(a.dmx_output.running)
        a.dmx_output.publish(a.frames[1]);a.dmx_output.start()
        self.assertEqual(a.dmx_output.frame,bytes(a.frames[1]))

    def test_startup_and_alt_av_same_dmx(self):
        a=App();a.initialize_startup_off();expected=copy.deepcopy(a.frames)
        a.states[0]['raw']={'4':255,'5':255};a.states[1]['pan']=220
        a.zero()
        self.assertEqual(a.frames,expected)
        self.assertEqual(a.dmx_output.frame,bytes(expected[1]))
        self.assertFalse(a.states[0].get('raw'))

    def test_literal_zero_stays_available_for_project_import(self):
        a=App();a.initialize_startup_off();a.zero(use_model_defaults=False)
        self.assertTrue(all(not any(frame) for frame in a.frames.values()))
        self.assertEqual(a.states,{'wled:led':{'on':False}})

    def test_wled_first_sync_preserves_segment_and_brightness(self):
        a=App();a.initialize_startup_off()
        worker=SimWLEDOutput('127.0.0.1',expected_mac='001122334455');worker.start()
        before=worker.status()['state'];before['on']=True;before['bri']=177
        worker.publish(before);a.wled_workers['wled:led']=worker
        a.update_wled()
        self.assertEqual(a.states['wled:led'],{**before,'on':False})
        self.assertEqual(worker.status()['state'],{**before,'on':False})

    def test_late_wled_discovery_keeps_off_intent(self):
        a=App();a.initialize_startup_off()
        class PendingWorker:
            def __init__(self):self.actual=None;self.sent=[]
            def status(self):
                return {'state':copy.deepcopy(self.actual),'identity':'verified' if self.actual else 'pending'}
            def publish(self,state):self.sent.append(copy.deepcopy(state))
        worker=PendingWorker();a.wled_workers['wled:led']=worker
        a.update_wled()
        self.assertEqual(worker.sent[-1],{'on':False})
        worker.actual={'on':True,'bri':123,'seg':[{'id':0,'on':True,'col':[[10,20,30]]}]}
        a.wled_status_time=0;a.update_wled()
        self.assertEqual(worker.sent[-1],{**worker.actual,'on':False})

    def test_invalid_off_value_skipped_not_copied(self):
        a=App();a.data['models']['Bar'][1]['off']=300;a.initialize_startup_off()
        self.assertEqual(list(a.frames[8][510:]),[0,0])
        self.assertEqual(list(a.frames[1][2:9]),[31,75,140,19,0,15,53])
        self.assertIn('Av-verdi',a.playback_text)

    def test_main_initializes_before_ui_and_transport(self):
        tree=ast.parse((ROOT/'ui'/'main_window.py').read_text())
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='MainWindow')
        init=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='__init__')
        text=ast.unparse(init)
        self.assertLess(text.index('self.initialize_startup_off()'),text.index('self.sync_wled_workers()'))
        self.assertLess(text.index('self.initialize_startup_off()'),text.index('self.control()'))
        self.assertLess(text.index('self.sync_wled_workers()'),text.index('self.update_wled()'))
        self.assertLess(text.index('self.dmx_output.publish(self.frames[1])'),text.index('self.dmx_output.start()'))
        self.assertLess(text.index('self.dmx_output.start()'),text.index('self.start_artnet_output()'))
        start=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='start_artnet_output')
        code=ast.unparse(start)
        self.assertLess(code.index('output.publish(self.frames)'),code.index('output.start()'))

if __name__=='__main__':unittest.main()
