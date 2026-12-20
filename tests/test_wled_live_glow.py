"""Regression: WLED card glow follows the same live buffer as the pixel preview."""
import os,sys,time,tempfile
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['ELC_SIMULATE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

with tempfile.TemporaryDirectory() as directory:
    os.environ['ELC_DATA_DIR']=directory
    from PySide6.QtWidgets import QApplication
    from ui import widgets as q
    from ui.main_window import MainWindow
    from ui.live_preview import WLEDVisual
    from ui.polish import FixtureGlowCard,wled_live_palette
    from wled_preview import LEDFrame
    from storage import DATA,write_project_json
    import theme
    # Matrix zones average corresponding columns, not unrelated rows.
    matrix=LEDFrame(2,2,bytes([255,0,0,0,0,255,255,0,0,0,0,255]))
    assert wled_live_palette(matrix)==((255,0,0),(0,0,255))
    # Each half of a long strip keeps its own color rather than becoming white/purple.
    strip=LEDFrame(64,1,bytes([255,0,0]*32+[0,0,255]*32))
    palette=wled_live_palette(strip)
    assert palette==((255,0,0),)*4+((0,0,255),)*4
    app=QApplication([]);q.apply_theme(app)
    bare=FixtureGlowCard(None,fg_color=theme.PANEL)
    bare.resize(280,140);bare.show()
    bare.set_light_palette(palette);app.processEvents()
    image=bare.grab().toImage()
    left,right=image.pixelColor(22,14),image.pixelColor(258,14)
    assert left.red()>left.blue()+15,(left.name(),right.name())
    assert right.blue()>right.red()+15,(left.name(),right.name())
    original=bare._palette_image
    bare.set_light_palette(palette);assert bare._palette_image is original
    bare.set_light_glow((0,0,0));assert bare.live_palette==() and bare._palette_image is None
    bare.hide()

    device=dict(id='led',name='Tak',host='127.0.0.1',mac='001122334455')
    model=[dict(role='Dimmer',name='Dimmer',min=0,max=255,off=0,choices='')]
    fixture=dict(id='spot',name='Spot',model='Spot',universe=1,address=1)
    write_project_json(DATA,dict(models={'Spot':model},fixtures=[fixture],wled_devices=[device]))
    w=MainWindow();w.show();w.resize(1200,800)
    errors=[]
    sys.excepthook=lambda t,e,tb:(errors.append(e),sys.__excepthook__(t,e,tb))
    def spin(ms=180):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents();time.sleep(.003)
        assert not errors,errors
    spin(350)
    worker=w.wled_workers['wled:led']
    incoming=[strip];worker.preview_frame=lambda:incoming[0]
    # Set the configured color deliberately different from the live colors.
    def green(st):
        st.update(on=True,bri=160)
        st['seg'][0].update(col=[[0,255,0],[0,0,0],[0,0,0]],bri=255,on=True)
    w.wled_change('wled:led',green);w.scenes_page();spin()
    w.control();spin(300)
    card=w.control_cards['wled:led']
    visual=card.findChild(WLEDVisual)
    assert visual._live_timer.isActive()
    assert visual.active_live_frame()==strip and card.live_palette==palette,card.live_palette
    # Ordinary status refresh must not replace the actual color with desired green.
    spin(300);assert card.live_palette==palette
    # Uniform live output, low brightness and black.
    for rgb,expected in [((192,0,0),(192,0,0)),((0,0,48),(0,0,48)),((0,0,0),(0,0,0))]:
        incoming[0]=LEDFrame(32,1,bytes(rgb)*32);spin(160)
        assert card.light_rgb==expected and not card.live_palette,card.light_rgb
    # Disconnect -> requested glow fallback, with no stale animation.
    incoming[0]=None;spin(160)
    assert card.light_rgb==(0,160,0) and not card.live_palette
    incoming[0]=strip;spin(160);assert card.live_palette==palette
    status=worker.status
    def offline():
        return {**status(),'online':False,'identity':'offline','message':'Frakoblet'}
    worker.status=offline;spin(250)
    assert visual.active_live_frame() is None and card.light_rgb==(0,0,0) and not card.live_palette
    worker.status=status;spin(250);assert card.live_palette==palette
    # The DMX card remains independent.
    w.set_channel(0,0,160);spin(160)
    assert w.control_cards['dmx:spot'].light_rgb==(160,160,160)
    w.scenes_page();spin(180);assert not visual._live_timer.isActive() and not card.live_palette
    w.close_app();spin(180)
print('PASS: multicolor RGB glow, actual frame priority, brightness/black, timeout/offline, navigation and DMX unchanged')
