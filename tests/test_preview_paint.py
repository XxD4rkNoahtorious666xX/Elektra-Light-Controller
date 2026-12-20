"""Pixel regression for unwanted fill inherited from the preceding trace."""
import os,sys
from pathlib import Path
from collections import deque
from types import SimpleNamespace
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['QT_SCALE_FACTOR']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QColor
from ui.live_preview import FixtureVisual,dmx_visual_state
import theme

app=QApplication([])
model=[dict(role=r,name=r) for r in ('Pan','Tilt','Dimmer')]
fixture=dict(universe=1,address=1)
controller=SimpleNamespace(frames={1:bytearray([128,128,128]+[0]*509)},
                           sequence_takeover=None,states={0:{}},preset_flash={},flashes={})
w=FixtureVisual(None,controller,0,fixture,model)
w.resize(260,w.height())
# Draw triangles deliberately tall enough to expose brush fill. The interior
# of each open curve must be the canvas color, not the preceding curve's brush.
w.sampled['tracks']=(('Pan','Test',0,'Pan',0),('Tilt','Test',1,'Tilt',0),('Lys','Test',2,'Dimmer',0))
w.sampled['brightness']=128/255
for kind,name,index,channel,value in w.sampled['tracks']:
    w.history[(kind,name,index,'DMX')]=deque([0,255,0])
w.show();app.processEvents()
img=w.grab().toImage()
x=round(260*.54+(260*.46-9)/2)
for i,kind in enumerate(('Pan','Tilt','Lys')):
    y=79+4+i*24+2+10
    assert img.pixelColor(x,y)==QColor(theme.CANVAS),f'{kind}: unexpected fill {img.pixelColor(x,y).name()}'
# Dimmer percentage uses the output frame, not the input slider.
assert dmx_visual_state(controller,0,fixture,model)['brightness']==128/255
controller.frames[1][2]=0
assert dmx_visual_state(controller,0,fixture,model)['brightness']==0
controller.frames[1][2]=255
assert dmx_visual_state(controller,0,fixture,model)['brightness']==1
w.close()
print('PASS: no inherited curve fill; dimmer reads final DMX')
