"""Run with ELC's PySide6 installed: python tests/test_simulator_card.py."""
import sys,os,time
from pathlib import Path
from types import SimpleNamespace
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QColor
from fixture_profiles import default_profile
import rig_model as rig
from ui.live_preview import FixtureVisual
app=QApplication.instance() or QApplication([])
profile=default_profile('UFO','custom');profile['parts']=rig.template('ufo')
profile['channels']['dimmer']=6
model=[dict(role=r,name=r) for r in ('Pan','Pan Fine','Tilt','Tilt Fine','Annet','Dimmer')]
fixture=dict(universe=2,address=100,model='UFO')
frame=bytearray(512);frame[99:105]=bytes([128,0,128,0,255,255])
controller=SimpleNamespace(frames={2:frame},sequence_takeover=None,states={0:{}},preset_flash={},flashes={},data={'model_visuals':{'UFO':profile}})
w=FixtureVisual(None,controller,0,fixture,model)
assert w.model_renderer is not None and w.base_top==120
w.resize(260,w.height());w.show();app.processEvents()
before=w.grab().toImage()
frame[99]=0
time.sleep(.12);w.sample();app.processEvents()
after=w.grab().toImage()
assert before!=after,'Imported fixture must respond to output DMX'
rotor=next(m for p in profile['parts'] for m in p['motions'] if m['kind']=='spin')
assert w.model_renderer.angles[rotor['id']]>0
w.close()
print('PASS: imported model follows ELC fixture address, pan and rotor update')
