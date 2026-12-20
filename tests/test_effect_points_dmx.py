"""DMX-scale custom effect editor; existing normalized data is lossless."""
import os,sys,tempfile,time,copy,random
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as directory:
    os.environ['ELC_DATA_DIR']=directory
    from PySide6 import QtCore as C, QtWidgets as W
    from PySide6.QtTest import QTest
    from ui.main_window import MainWindow
    from ui import widgets as q
    from storage import DATA,write_project_json,load,electrical_model,wave_value
    from ui.effects import parse_effect_points,normalized_effect_points,effect_points_text

    assert effect_points_text([0,.25,.5,1,128/255])=='0;63.75;127.5;255;128'
    rng=random.Random(10)
    legacy=[0,1,.3333,.3,*[rng.random() for _ in range(1000)]]
    assert normalized_effect_points(parse_effect_points(effect_points_text(legacy)))==legacy
    assert normalized_effect_points(parse_effect_points('0; 128;255; 64,5'))==[0,128/255,1,64.5/255]
    for invalid in ('','-1','256','NaN','Infinity','1;;4','1;foo','0;'):
        try:parse_effect_points(invalid)
        except ValueError:pass
        else:raise AssertionError(invalid)

    def channel(role):
        return dict(role=role,min=0,max=255,off=0,choices='',name=role,control='Slider')
    model=[channel('Dimmer'),channel('Pan'),channel('Pan Fine')]
    fixture=dict(id='spot',name='Spot',model='Spot',universe=1,address=1)
    track=dict(wave='Kurve',lo=20,hi=220,hz=.5,phase=30,points=[0,.3,1,.3333],invert=True)
    effect=dict(name='Gammel',kind='Lys',model_name='Spot',model=electrical_model(model),tracks={'0':track})
    write_project_json(DATA,dict(models={'Spot':model},fixtures=[fixture],effects={'old':effect}))
    app=W.QApplication([]);q.apply_theme(app)
    w=MainWindow();w.show();w.resize(1200,900)
    errors=[];exceptions=[]
    w.error=lambda e:errors.append(str(e))
    sys.excepthook=lambda t,e,tb:(exceptions.append(e),sys.__excepthook__(t,e,tb))
    def spin(ms=150):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        assert not exceptions,exceptions
    def visible(cls):return [x for x in w.findChildren(cls) if q._valid(x) and x.isVisible()]
    def button(text):return next(x for x in visible(q.Button) if x.text()==text)
    def points():return next(x for x in visible(q.Entry) if x.property('effect_points'))
    def open_old():
        w.effect_editor('Lys','Spot','old');spin()
        return points()
    spin(350);w.dev_mode=True;w.rebuild_nav()

    # No-op editing/saving retains all normalized points and rendered samples.
    entry=open_old()
    assert entry.text()=='0;76.5;255;84.9915',entry.text()
    button('Lagre effekt').click();spin()
    saved=load()['effects']['old']['tracks']['0']
    assert saved==track
    assert [wave_value(saved,i*.013) for i in range(1000)]==[wave_value(track,i*.013) for i in range(1000)]

    # Text entry, add/remove and graph drag must all use the 0–255 scale.
    entry=open_old()
    entry.setText('0;128;255;64');spin()
    button('+ Punkt').click();assert entry.text()=='0;128;255;64;64'
    button('− Siste punkt').click();assert entry.text()=='0;128;255;64'
    graph=visible(q.Canvas)[0]
    w.scroll_page.ensureWidgetVisible(graph);spin()
    QTest.mouseClick(graph,C.Qt.MouseButton.LeftButton,pos=C.QPoint(38,12))
    spin();assert entry.text()=='255;128;255;64',entry.text()
    QTest.mouseClick(graph,C.Qt.MouseButton.LeftButton,pos=C.QPoint(38,graph.height()-25))
    spin();assert entry.text()=='0;128;255;64',entry.text()
    # Validation does not commit out-of-range values.
    entry.setText('256');button('Lagre effekt').click();spin()
    assert errors and '255' in errors[-1]
    assert load()['effects']['old']['tracks']['0']==track
    errors.clear()

    # Stepped values, live test and min/max scaling share identical conversion.
    menu=next(m for m in visible(q.OptionMenu) if m.findText('Egendefinerte trinn')>=0)
    index=menu.findText('Egendefinerte trinn')
    menu.setCurrentIndex(index);menu.activated.emit(index)
    entry.setText('128;128');spin()
    button('Start live-test').click();spin(300)
    assert w.effect_test is not None
    assert w.frames[1][0]==round(20+(220-20)*(1-128/255)),w.frames[1][0]
    button('Stopp live-test').click();spin()
    button('Lagre effekt').click();spin()
    saved=load()['effects']['old']['tracks']['0']
    assert saved['points']==[128/255]*2 and saved['wave']=='Trinn'
    assert open_old().text()=='128;128'

    # Movement offsets also use the same editor scale and storage schema.
    w.effect_editor('Bevegelse','Spot');spin()
    check=next(x for x in visible(q.CheckBox) if x.text().startswith('Kanal 2: Pan'))
    check.click();spin()
    menu=next(m for m in visible(q.OptionMenu) if m.findText('Egendefinert kurve')>=0)
    i=menu.findText('Egendefinert kurve');menu.setCurrentIndex(i);menu.activated.emit(i)
    spin();assert points().text()=='0;255'
    points().setText('64;192')
    name=next(x for x in visible(q.Entry) if x.text()=='' and not x.property('effect_points'))
    name.setText('Bevegelse')
    button('Lagre effekt').click();spin()
    move=next(e for e in load()['effects'].values() if e['name']=='Bevegelse')
    assert move['tracks']['1']['points']==[64/255,192/255]
    assert not errors,errors
    w.close_app();spin()
print('PASS: 0–255 points, exact legacy round-trip, graph dragging, validation, saved steps/curves, live scaling and movement.')
