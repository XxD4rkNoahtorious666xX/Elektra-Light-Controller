"""ArtDmx wire format and live loopback test; no hardware."""
import sys, time, socket
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from artnet import *

frame=bytes(range(256))*2
packet=encode_artdmx(258,frame,255)
assert packet[:18]==b'Art-Net\x00\x00\x50\x00\x0e\xff\x00\x02\x01\x02\x00'
assert parse_artdmx(packet)==(258,255,frame)
for bad in [packet[:-1],packet+b'\x00',b'not artnet',packet[:10]+b'\x00\x0d'+packet[12:],
            packet[:15]+b'\x80'+packet[16:]]:
    assert parse_artdmx(bad) is None
assert axis_word(frame,1,2)==1
assert axis_word(frame,256,0)==65535
for invalid in [dict(base=32767,universes=2),dict(host='224.0.0.1'),dict(universes=0)]:
    try: validate_artnet_config(default_artnet_config()|invalid)
    except ValueError: pass
    else: raise AssertionError(invalid)

receiver=ArtNetReceiver()
output=ArtNetOutput(default_artnet_config()|dict(enabled=True,base=258,universes=2))
try:
    output.publish({1:frame,2:bytes([73])*512})
    output.start()
    end=time.monotonic()+2
    while time.monotonic()<end and receiver.poll(258)!=frame: time.sleep(.01)
    assert receiver.frame==frame
    output.publish({1:bytes([19])*512,2:bytes([73])*512})
    end=time.monotonic()+2
    while time.monotonic()<end and receiver.poll(258)!=bytes([19])*512: time.sleep(.01)
    assert receiver.frame==bytes([19])*512
    end=time.monotonic()+2
    while time.monotonic()<end and receiver.poll(259)!=bytes([73])*512: time.sleep(.01)
    assert receiver.frame==bytes([73])*512
    output.stop(blackout=True);output.join(1)
    assert receiver.poll(259)==bytes(512)
    assert output.diagnostics()['packets']>=5
finally:
    output.stop();output.join(1);receiver.close()
print('PASS ArtDmx format, mapping, two universes, updates and shutdown blackout')
