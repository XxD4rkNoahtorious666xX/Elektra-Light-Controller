"""Optional Qt offscreen smoke test, using an isolated in-memory controller."""
import os,sys
from pathlib import Path
from types import SimpleNamespace
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
from ui.channel_control import ChannelControlPanel,SECTION_ROLE
from PySide6.QtCore import Qt
from ui.widgets import apply_theme

app=QApplication.instance() or QApplication([])
apply_theme(app)
data=dict(models={'RGB':[dict(role='Dimmer',name='Lysstyrke'),dict(role='Rød')]},
    fixtures=[dict(id='a',name='Front',model='RGB',universe=1,address=20),
              dict(id='b',name='Bak',model='RGB',universe=2,address=50)])
c=SimpleNamespace(dev_mode=True,sequence_takeover=None,current_page='Kanalstyring',
                  data=data,frames={1:bytearray(512),2:bytearray(512)},states={})
c.frames[1][19]=150;calls=[]
def raw(i,j,v):
    calls.append(('set',i,j,v));c.states.setdefault(i,{}).setdefault('raw',{})[str(j)]=v
def release(i,j=None):
    calls.append(('release',i,j))
    state=c.states.setdefault(i,{}).setdefault('raw',{})
    if j is None:state.clear()
    else:state.pop(str(j),None)
c.raw_channel=raw;c.release_raw=release
p=ChannelControlPanel(None,c);p.resize(850,540);p.show();app.processEvents()
assert p.model.rowCount()==6 and p.selected==(0,0)
assert p.spin.value()==150 and not calls
assert p.table.columnSpan(0,0)==4 and p.table.columnSpan(3,0)==4
assert p.model.index(0,0).data(SECTION_ROLE)[0]=='Front'
assert not (p.model.flags(p.model.index(0,0)) & Qt.ItemFlag.ItemIsSelectable)
p.search.setText('Bak');app.processEvents()
assert p.model.rowCount()==3 and p.selected==(1,0) and not calls
p.search.clear();p.table.setCurrentIndex(p.model.index(1,0));app.processEvents()
c.frames[1][19]=190;p.refresh();assert not calls
p.spin.setValue(125);assert not calls
p.apply.click();assert calls==[('set',0,0,125)]
p.manual_only.setChecked(True);assert p.model.rowCount()==2
p.slider.setValue(90);assert calls[-1]==('set',0,0,90)
c.sequence_takeover={};p.refresh();assert not p.apply.isEnabled() and not p.slider.isEnabled()
before=len(calls);p._write(222);p.release_all();assert len(calls)==before
c.sequence_takeover=None;p.refresh();p.release.click()
assert p.model.rowCount()==0 and calls[-1]==('release',0,0)
p.close();app.processEvents()
print('PASS: filter, actual DMX, safe selection, numeric apply, fader, takeover lock, release')
