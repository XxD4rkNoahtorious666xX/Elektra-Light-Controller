"""Loopback WebSocket integration and native Qt paint checks. No real lights."""
import json, os, sys, threading, time
from pathlib import Path
from types import SimpleNamespace
os.environ['QT_QPA_PLATFORM']='offscreen'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from websockets.sync.server import serve
from websockets.exceptions import ConnectionClosed
from wled_preview import WLEDLiveStream, LEDFrame, parse_live_frame, WLED_PREVIEW_FPS
from wled_output import WLEDOutput
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QColor
from ui.live_preview import WLEDVisual

MAC='001122334455'
pixels=bytes([255,0,0,0,255,0,0,0,255])
strip=b'L\x01'+pixels
assert parse_live_frame(strip)==LEDFrame(3,1,pixels)
matrix=b'L\x02\x02\x02'+pixels+bytes([255,255,255])
assert parse_live_frame(matrix+b'\x00\x00\x00')==LEDFrame(2,2,pixels+bytes([255,255,255]))
for invalid in (b'', b'L\x01\x00\x00', b'L\x01\x00\x00\x00\x00', b'L\x03'+pixels,b'L\x02\x00\x02'+pixels,b'L\x02\x04\x04'+pixels,'text'):
    assert parse_live_frame(invalid) is None,invalid

received=[]; closed=[]; opened=[]
def handler(ws):
    opened.append(True)
    i=len(opened)
    try:
        ws.send(json.dumps({'info':{'mac':MAC},'state':{}}))
        command=ws.recv(timeout=3)
        received.append(command)
        assert json.loads(command)=={'lv':True},command
        n=0
        while True:
            ws.send(strip if n%2==0 else matrix)
            n+=1
            time.sleep(.04)
    except (ConnectionClosed,TimeoutError):
        pass
    finally:
        closed.append(i)

def wait_for(probe,seconds=4):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        result=probe()
        if result:return result
        time.sleep(.02)
    raise AssertionError('wait timed out')

app=QApplication([])
with serve(handler,'127.0.0.1',0,compression=None,close_timeout=.3,ping_interval=None) as server:
    port=server.socket.getsockname()[1]
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    worker=WLEDOutput(f'127.0.0.1:{port}',expected_mac=MAC)
    # No verified control identity -> no Peek request.
    assert worker.preview_frame() is None
    time.sleep(.15);assert not opened
    worker._verify_identity({'mac':MAC})
    assert isinstance(wait_for(worker.preview_frame),LEDFrame)
    assert received==['{"lv":true}']
    # UI shows exact pixel colors from the ESP, not the configured color.
    key='wled:led'
    state=dict(on=True,bri=255,seg=[dict(id=0,on=True,bri=255,col=[[127,127,127]],fx=5)])
    controller=SimpleNamespace(current_page='Lysstyring',closing=False,
      sequence_takeover=None,wled_workers={key:worker},states={key:state},
      wled_blocked=lambda d,i:False,effective_wled_state=lambda k,s:s)
    view=WLEDVisual(None,controller,dict(id='led'))
    view.resize(250,70);view.show();view.sample(dict(online=True))
    assert view._live_timer.interval()==round(1000/WLED_PREVIEW_FPS)
    view.live_frame=parse_live_frame(strip)
    image=view.grab().toImage()
    for x,c in [(35,'#ff0000'),(125,'#00ff00'),(215,'#0000ff')]:
        assert image.pixelColor(x,33)==QColor(c),(x,image.pixelColor(x,33).name())
    view.live_frame=parse_live_frame(matrix)
    image=view.grab().toImage()
    # Both layouts draw actual colors, and matrix stays rectangular.
    assert image.pixelColor(119,28)==QColor('#ff0000')
    assert image.pixelColor(131,40)==QColor('#ffffff')
    view.hide();assert not view._live_timer.isActive()
    # No GUI demand -> stream is released.
    wait_for(lambda:1 in closed)
    assert worker._preview._frame is None
    # Re-entering the page opens a new stream.
    wait_for(worker.preview_frame);assert len(received)==2
    # Normal control disconnect invalidates live data immediately.
    with worker._lock:worker._status.update(online=False,identity='offline')
    assert worker.preview_frame() is None
    wait_for(lambda:2 in closed)
    worker.stop()
    # Wrong device at same address: socket connects, but never requests Peek.
    wrong=WLEDLiveStream(f'127.0.0.1:{port}','aabbccddeeff')
    try:
        assert wrong.latest() is None
        wait_for(lambda:3 in closed)
        assert len(received)==2 and wrong.latest() is None
    finally:wrong.stop()
    server.shutdown();thread.join(2)
print('PASS: live strips/matrices, rendered RGB, identity, idle/reconnect, offline, no lighting commands')
