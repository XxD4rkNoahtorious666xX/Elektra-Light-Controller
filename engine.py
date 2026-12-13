import math, random, socket, struct, threading, time, copy
class Engine:
    def __init__(self, fixtures):
        self.fixtures={int(f['ID']):f for f in fixtures}; self.lock=threading.RLock(); self.base=[bytearray(512) for _ in range(8)]; self.frames=copy.deepcopy(self.base); self.effects={}; self.routes={}; self.running=True; self.error=''; self.sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); self.sock.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1); threading.Thread(target=self.loop,daemon=True).start()
    def write(self, frames, fid, ch, value):
        f=self.fixtures[fid]; assert 0<=ch<int(f['Channels']); u,c=divmod(int(f['Address'])+ch,512); frames[int(f['Universe'])+u][c]=max(0,min(255,round(value)))
    def set(self,fid,ch,value):
        with self.lock:self.write(self.base,fid,ch,value)
    def effect(self,key, spec):
        with self.lock:
            if spec:self.effects[key]=spec
            else:self.effects.pop(key,None)
    def snapshot(self):
        with self.lock:return {'base':[list(x) for x in self.base],'effects':copy.deepcopy(self.effects)}
    def restore(self,s):
        b=s['base']; assert len(b)==8 and all(len(x)==512 for x in b)
        with self.lock:self.base=[bytearray(x) for x in b]; self.effects=copy.deepcopy(s['effects'])
    def zero(self):
        with self.lock:self.effects.clear(); self.base=[bytearray(512) for _ in range(8)]; self.frames=copy.deepcopy(self.base)
    def loop(self):
        while self.running:
            t=time.monotonic()
            with self.lock:
                frames=copy.deepcopy(self.base)
                for e in self.effects.values():
                    p=t*e.get('speed',1)*2*math.pi; kind=e['kind']; fid=e['fid']
                    if kind=='head':
                        x,y=math.cos(p),math.sin(p)
                        if e['pattern']=='Åttetall':y=math.sin(2*p)
                        if e['pattern']=='Horisontal':y=0
                        if e['pattern']=='Vertikal':x=0
                        for ch,v in [(0,e['pan']+e['width']*x),(2,e['tilt']+e['height']*y)]:
                            v=max(0,min(65535,round(v*257))); self.write(frames,fid,ch,v>>8); self.write(frames,fid,ch+1,v&255)
                    elif kind=='motor':
                        for i,ch in enumerate(e['channels']):
                            q=p+(i*2*math.pi/3 if e['pattern']=='Bølge' else i*math.pi if e['pattern']=='Vippe' else 0)
                            v=128+e['amp']*math.sin(q) if e['pattern']!='Random' else 128+e['amp']*random.Random(int(t*e['speed'])+i*123).uniform(-1,1)
                            self.write(frames,fid,ch,v)
                    elif kind=='led':
                        import colorsys
                        for i in range(0,int(self.fixtures[fid]['Channels']),e['stride']):
                            rgb=e['rgb']; rgb=tuple(255*v for v in colorsys.hsv_to_rgb((t*e['speed']+i/90)%1,1,1)) if e['pattern']=='Regnbue' else tuple(v*(.5+.5*math.sin(p+i/30)) for v in rgb) if e['pattern']=='Puls' else rgb
                            for j,v in enumerate(rgb):self.write(frames,fid,i+j,v*e['level']/255)
                            if e['stride']==4:self.write(frames,fid,i+3,0)
                self.frames=frames
                for u,(ip,portaddr) in self.routes.items():
                    try:self.sock.sendto(b'Art-Net\0'+struct.pack('<H',0x5000)+struct.pack('>H',14)+bytes([0,0])+struct.pack('<H',portaddr)+struct.pack('>H',512)+frames[u],(ip,6454))
                    except OSError as ex:self.error=str(ex)
            time.sleep(.025)
