"""Geometry plus actual Qt interaction and DMX pipeline (simulation only)."""
import os,sys,time,tempfile,math,copy,traceback
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from room_aim import *
assert room_plan({})['width']==16 and room_plan({})['depth']==12
assert room_plan({'room_plan':{'width':150,'depth':120}})['width']==150
room=dict(width=8,depth=6,fixtures={})
cal=calibration_defaults(room);cal.update(x=4,y=3,z=3)
for mount in ('up','down'):
    for reverse in (False,True):
        c=dict(cal,mount=mount,pan_reverse=reverse,tilt_reverse=reverse,heading=33)
        for target in [(4,1,0),(6,3,0),(4,5,0),(2,3,0),(4,3,0),(1,1,1.2)] if mount=='down' else [(4,1,5),(6,3,4),(4,5,4),(2,3,4),(4,3,5)]:
            solution=solutions(c,target,(127.5,127.5))
            assert solution is not None
            x,y,hit=beam_endpoint(c,solution,target[2],30)
            assert hit and math.dist((x,y),target[:2])<1e-7
assert solutions(dict(cal,tilt_travel=20),(0,0,0),(127.5,127.5)) is None
assert solutions(cal,(4,3,3),(127.5,127.5)) is None

with tempfile.TemporaryDirectory() as directory:
    os.environ['ELC_DATA_DIR']=directory
    from PySide6 import QtCore as C, QtWidgets as W
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from storage import DATA,write_project_json,load
    from ui import widgets as q
    from ui.room_plan import RoomMap, RoomMapScroll
    from ui.main_window import MainWindow
    def channel(role): return dict(role=role,min=0,max=255,off=0,name=role,choices='')
    model=[channel(role) for role in ('Pan','Pan Fine','Tilt','Tilt Fine','Dimmer','Rød')]
    model8=[channel(role) for role in ('Pan','Tilt','Dimmer')]
    f=dict(id='h1',name='Spot 1',model='Spot',universe=1,address=1,invert_pan=True,invert_tilt=True)
    f2=dict(id='h2',name='Spot 2',model='Spot 8',universe=2,address=10)
    f3=dict(id='h3',name='Ikke kalibrert',model='Spot',universe=1,address=20)
    f4=dict(id='led',name='LED',model='LED',universe=1,address=40)
    room['fixtures']['h1']=dict(cal,signature=fixture_signature(f,model))
    room['fixtures']['h2']=dict(cal,x=1,y=1,signature=fixture_signature(f2,model8))
    write_project_json(DATA,dict(models={'Spot':model,'Spot 8':model8,'LED':[channel('Dimmer')]},fixtures=[f,f2,f3,f4],room_plan=room))
    app=W.QApplication([]);q.apply_theme(app)
    errors=[]
    sys.excepthook=lambda t,e,tb:(errors.append(str(e)),traceback.print_exception(t,e,tb))
    w=MainWindow();w.show();w.resize(1050,700)
    def wait(ms=110):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        app.processEvents();assert not errors,errors
    def visible(cls): return [x for x in w.findChildren(cls) if q._valid(x) and x.isVisible()]
    def button(text): return next(x for x in visible(W.QPushButton) if x.text()==text)
    def live(): return next(x for x in visible(W.QCheckBox) if x.text()=='Klikksikting aktiv')
    def map_widget(): return visible(RoomMap)[0]
    def click_world(x,y):
        canvas=map_widget()
        QTest.mouseClick(canvas,Qt.MouseButton.LeftButton,pos=canvas.point(x,y).toPoint());wait()
    wait()
    w.set_channel(0,4,135);w.set_channel(0,5,77)
    w.fixture_state(0)['pattern']='Sirkel'
    # Movement must NOT turn on an inactive 8-bit light.
    wait()
    w.room_plan_page();wait()
    assert len(visible(W.QListWidget))==1 and visible(W.QListWidget)[0].count()==3
    assert not live().isChecked()
    button('Alle').click();wait()
    old=copy.deepcopy(w.fixture_state(0))
    click_world(6,4)
    assert w.fixture_state(0)['pattern']==old['pattern']
    live().setChecked(True);click_world(6,4)
    assert w.fixture_state(0)['pattern']=='Statisk'
    assert w.frames[1][4:6]==bytes([135,77])
    assert w.frames[2][11]==0 and not w.fixture_state(1)['active']
    assert w.frames[1][19:25]==bytes(6)
    for fixture,m,c in [(f,model,room['fixtures']['h1']),(f2,model8,room['fixtures']['h2'])]:
        output=current_physical(fixture,m,w.frames)
        x,y,hit=beam_endpoint(c,output,0,30)
        assert hit and math.dist((x,y),map_widget().target)<.15,(fixture['name'],x,y,map_widget().target)
    # Manual XYZ editing updates only preview, even with live click aiming on.
    frozen=bytes(w.frames[1][:6])
    def xyz(axis): return next(x for x in visible(W.QDoubleSpinBox) if x.objectName()=='room_target_'+axis)
    def type_value(field,value):
        field.setFocus();field.selectAll()
        QTest.keyClicks(field.lineEdit(),value)
        QTest.keyClick(field.lineEdit(),Qt.Key.Key_Return)
        wait()
    type_value(xyz('x'),'5.125')
    type_value(xyz('y'),'2.625')
    type_value(xyz('z'),'1.250')
    assert map_widget().target==(5.125,2.625)
    assert map_widget().height_target==1.25
    assert bytes(w.frames[1][:6])==frozen
    button('Sikt mot mål').click();wait()
    assert bytes(w.frames[1][:6])!=frozen
    x,y,hit=beam_endpoint(cal,current_physical(f,model,w.frames),1.25,30)
    assert hit and math.dist((x,y),(5.125,2.625))<.01
    # Click mode reflects the map coordinate in the numeric field, not a stale value.
    xyz('z').setValue(0);click_world(6,4)
    assert (xyz('x').value(),xyz('y').value())==map_widget().target
    # Zoom and hiding the list do not change target or output.
    frozen=bytes(w.frames[1][:6])
    zoom=next(x for x in visible(W.QComboBox) if x.objectName()=='room_zoom')
    area=visible(RoomMapScroll)[0]
    zoom.setCurrentIndex(2);wait()
    assert area.horizontalScrollBar().maximum()>0 and area.verticalScrollBar().maximum()>0
    button('Skjul liste').click();wait()
    assert not visible(W.QListWidget)
    button('Vis liste').click();zoom.setCurrentIndex(0);wait()
    assert area.horizontalScrollBar().maximum()==0 and area.verticalScrollBar().maximum()==0
    assert bytes(w.frames[1][:6])==frozen
    # A light effect remains in charge of its channels; old raw pan is released.
    from core import electrical_model
    effect=dict(name='Lys',kind='Lys',model=electrical_model(model),tracks={'4':dict(wave='Konstant',lo=90,hi=90,hz=1,points=[],phase=0,invert=False)})
    w.fixture_state(0)['light_effect']=effect
    w.fixture_state(0)['raw']={'0':1,'5':88}
    wait();click_world(5,4)
    assert w.fixture_state(0)['light_effect']==effect
    assert w.fixture_state(0)['raw']=={'5':88}
    assert w.frames[1][4:6]==bytes([90,88])
    # Room operations are real scene-capturable motion, not output bypasses.
    scene=w.capture_scene()
    before=bytes(w.frames[1][:6])
    w.data['scenes']['before']=scene
    assert w.start_sequence_takeover(dict(name='overlay',steps=[dict(scene='before',seconds=1.2)],loop=False))
    wait();click_world(2,1)
    assert bytes(w.frames[1][:6])==before
    wait(1300)
    after=bytes(w.frames[1][:6]);assert before!=after and after[4:6]==before[4:6]
    assert w.activate_scene('before')
    wait();assert bytes(w.frames[1][:6])==before
    # Edit configuration in Dev-mode; no hardware command during change.
    w.dev_mode=True;w.rebuild_nav();w.room_plan_page();wait()
    listing=visible(W.QListWidget)[0]
    listing.setCurrentRow(2)
    button('Plasser markert på kart').click()
    def save_dialog():
        dialog=app.activeModalWidget()
        assert isinstance(dialog,W.QDialog)
        assert dialog.windowTitle().startswith('Kalibrer')
        box=dialog.findChild(W.QDialogButtonBox)
        box.button(W.QDialogButtonBox.StandardButton.Save).click()
    C.QTimer.singleShot(100,save_dialog)
    click_world(3,2);wait()
    assert 'h3' in load()['room_plan']['fixtures']
    assert bytes(w.frames[1][:6])==before
    assert not live().isChecked()
    # Resize + navigate: mapped page has no runaway minimum width.
    w.resize(850,600);wait()
    assert map_widget().width()>0 and map_widget().height()>0
    if os.environ.get('ELC_SCREENSHOT'):
        w.grab().save(os.environ['ELC_SCREENSHOT'])
    assert w.project_payload()['data']['room_plan']==w.data['room_plan']
    # Larger room persists with existing fixture calibration intact.
    previous=copy.deepcopy(w.data['room_plan']['fixtures'])
    def enlarge_dialog():
        dialog=app.activeModalWidget()
        assert dialog.windowTitle()=='Romstørrelse'
        dialog.findChild(W.QDoubleSpinBox,'room_width').setValue(150)
        dialog.findChild(W.QDoubleSpinBox,'room_depth').setValue(120)
        dialog.findChild(W.QDialogButtonBox).button(W.QDialogButtonBox.StandardButton.Save).click()
    C.QTimer.singleShot(100,enlarge_dialog)
    button('Romstørrelse').click();wait()
    assert load()['room_plan']['width']==150 and load()['room_plan']['depth']==120
    assert load()['room_plan']['fixtures']==previous
    assert xyz('x').maximum()==150 and xyz('y').maximum()==120
    assert not live().isChecked()
    w.control();wait();w.room_plan_page();wait()
    assert not live().isChecked()
    w.zero();wait()
    expected=bytearray(512);expected[:4]=bytes([255]*4) # Inverted Pan/Tilt and Fine, Av-verdi 0.
    assert w.frames[1]==expected
    assert not any(w.frames[2])
    w.close_app();wait()
print('PASS: geometry, GUI clicks, typed XYZ, zoom, larger room, calibration, 8/16-bit DMX, inversion, scene, takeover, blackout, persistence')
