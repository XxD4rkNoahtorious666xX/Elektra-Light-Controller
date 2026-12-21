"""Optional PySide6 offscreen UI test of dimmer selection and preview paint."""
import os,sys
from pathlib import Path
from types import SimpleNamespace
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
from ui.strobe_editor import StrobeMappingEditor
from ui.live_preview import FixtureVisual
app=QApplication.instance() or QApplication([])
cfg=dict(target=1,lo=20,hi=220,hz_lo=1.,hz_hi=21.)
e=StrobeMappingEditor(None,cfg)
e.sync([('a',0,'1: Dimmer A'),('b',1,'2: Dimmer B')])
assert e.target.currentData()=='b'
e.sync([('b',1,'1: Dimmer B'),('a',0,'2: Dimmer A')])
assert e.mapping({'b':0,'a':1})['target']==0
e.sync([('a',0,'1: Dimmer A')])
assert e.mapping({'a':0}) is None
model=[dict(role='Dimmer',name='Dimmer'),dict(role='Strobe',name='Strobe',strobe_preview=dict(cfg,target=0))]
controller=SimpleNamespace(frames={1:bytearray([200,220]+[0]*510)},sequence_takeover=None,states={0:{}},preset_flash={},flashes={})
f=dict(universe=1,address=1)
w=FixtureVisual(None,controller,0,f,model)
assert w.strobe_count==1 and w.strobe_band==24
w.resize(260,w.height());w.show();app.processEvents();a=w.grab().toImage()
# Force a half-period transition, preserving the baseline dimmer label.
w.sampled['visual_brightness']=0
w.sampled['strobe_rows'][0]['visual_level']=0
w.update();app.processEvents();b=w.grab().toImage()
assert a!=b
assert controller.frames[1][:2]==bytearray([200,220])
print('PASS: target survives reorder; pulse changes preview only.')
# Offscreen: the opt-in mode runs its own precise refresh timer and resets
# when the card is hidden. No physical DMX changes are performed.
from strobe_preview import FAST_PREVIEW_HZ, MAX_PREVIEW_HZ
w.set_fast_preview(True)
assert w.fast_preview and w.strobe_timer.isActive()
assert w.strobe_timer.interval()==16 and w.strobe_clock.max_hz==FAST_PREVIEW_HZ
w.hide();app.processEvents()
assert not w.fast_preview and not w.strobe_timer.isActive()
assert w.strobe_clock.max_hz==MAX_PREVIEW_HZ
print('PASS: fast preview timer and hide reset.')
