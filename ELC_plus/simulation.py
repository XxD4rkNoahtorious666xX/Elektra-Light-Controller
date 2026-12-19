"""Offline hardware simulation for smoke tests and safe migration testing."""
from copy import deepcopy

class SimDMXOutput:
    def __init__(self,**kwargs):
        self.frame=bytes(512)
        self.running=False
    def start(self): self.running=True
    def stop(self): self.running=False
    def is_alive(self): return self.running
    def publish(self,frame): self.frame=bytes(frame)
    def get_status(self): return "SIMULERING · ingen fysisk DMX-utgang"

class SimWLEDOutput:
    def __init__(self,host,expected_mac=None,**kwargs):
        self.host=host
        self.expected_mac=expected_mac
        self.running=False
        self._state={"on":False,"bri":128,"seg":[{"id":0,"on":True,"bri":255,"col":[[255,255,255],[0,0,0],[0,0,0]],"fx":0,"sx":128,"ix":128,"pal":0}]}
    def start(self): self.running=True
    def stop(self): self.running=False
    def publish(self,state):
        if self.expected_mac and state is not None and self.running:
            self._state=deepcopy(state)
    def status(self):
        verified=bool(self.expected_mac)
        return dict(online=verified,identity="verified" if verified else "unverified",message="SIMULERING · WLED" if verified else "SIMULERING · MAC mangler",
                    observed_mac=self.expected_mac,device_name="Simulert WLED",
                    state=deepcopy(self._state) if verified else None,effects=["Solid","Blink","Breathe"],palettes=["Default","Rainbow"],segment_names={"0":"Simulert segment"})
