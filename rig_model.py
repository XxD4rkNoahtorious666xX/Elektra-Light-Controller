"""Editable articulated assemblies, rigid transformations and DMX motion mapping.

Coordinates are local to the parent joint. Each part has a pivot position,
static Euler orientation and an independent geometry offset. Its ordered
motions transform the local frame; descendants inherit the resulting pose.
No Qt dependency: the data format and kinematics can be tested separately.
"""
from __future__ import annotations
import math
import uuid
from copy import deepcopy

KINDS = {"group":"Gruppe / ledd (uten geometri)", "box":"Boks",
         "rounded":"Avrundet boks", "cylinder":"Sylinder", "polygon":"Mangekant / prisme",
         "semicircle":"Halvsirkel / halvsylinder", "hemisphere":"Halvkule / kuppel", "sphere":"Kule / ellipsoide",
         "cone":"Kjegle", "ring":"Ring / torus"}
MOTIONS = {"rotate":"Rotasjon (vinkel)", "spin":"Kontinuerlig rotasjon (°/s)", "translate":"Lineær bevegelse"}
MIN_SIDES = 3
MAX_SIDES = 64
DEFAULT_SIDES = 6
MAX_PARTS = 100
MAX_MOTIONS = 8
IDENTITY=((1.,0.,0.),(0.,1.,0.),(0.,0.,1.))
ZERO=(0.,0.,0.)


def uid(): return uuid.uuid4().hex


def new_part(name="Ny del", kind="box", parent=None, **changes):
    part=dict(id=uid(),name=name,kind=kind,parent=parent,
        position=[0.,0.,0.],rotation=[0.,0.,0.],offset=[0.,0.,0.],
        size=[.8,.8,.8],color="#494c55",optical=False,motions=[])
    if kind=="semicircle":part["size"]=[.8,.4,.8]
    elif kind=="hemisphere":part["size"]=[.8,.8,.4]
    part.update(changes)
    if part["kind"]=="polygon":part.setdefault("sides",DEFAULT_SIDES)
    return part


def new_motion(name="Bevegelse",kind="rotate",**changes):
    motion=dict(id=uid(),name=name,kind=kind,axis=[0.,0.,1.],
        minimum=-180.,maximum=180.,channel=0,fine=0,default=32768)
    motion.update(changes)
    return motion


def descendants(parts,part_id):
    result=set()
    while True:
        new={p["id"] for p in parts if p["parent"]==part_id or p["parent"] in result}
        if new<=result:return result
        result.update(new)


def template(kind="movinghead"):
    """Generic examples, not dimensioned replicas of any manufacturer."""
    if kind=="blank":return []
    parts=[]
    def add(name,kind,parent=None,**kwargs):
        p=new_part(name,kind,parent,**kwargs);parts.append(p);return p["id"]
    if kind=="ufo":
        base=add("Sokkel","cylinder",position=[0,0,.22],size=[1.7,1.7,.44])
        pan=add("Pan / bærer","group",base,position=[0,0,.29],
                motions=[new_motion("Pan","rotate",axis=[0,0,1],minimum=-270,maximum=270,channel=1,fine=2)])
        add("Dreieskive","cylinder",pan,size=[1.3,1.3,.18],color="#292c35")
        add("Tverrbjelke","rounded",pan,position=[0,0,.08],size=[2.48,.58,.21])
        add("Venstre arm","rounded",pan,position=[-1.12,0,.58],size=[.26,.45,1.18])
        add("Høyre arm","rounded",pan,position=[1.12,0,.58],size=[.26,.45,1.18])
        tilt=add("Tilt / skive","group",pan,position=[0,0,1.15],
                 motions=[new_motion("Tilt","rotate",axis=[1,0,0],minimum=-135,maximum=135,channel=3,fine=4)])
        add("UFO-hus","polygon",tilt,size=[2.1,2.1,.38],color="#42454c",sides=DEFAULT_SIDES)
        rotor=add("Rotor","group",tilt,position=[0,0,.24],
                  motions=[new_motion("Rotor","spin",axis=[0,0,1],minimum=-360,maximum=360,channel=5,default=32768)])
        add("Lysring","ring",rotor,size=[1.98,1.98,.17],color="#35383f")
        for i in range(8):
            angle=math.tau*i/8
            add(f"LED {i+1}","cylinder",rotor,position=[.73*math.cos(angle),.73*math.sin(angle),.12],
                size=[.29,.29,.14],color="#b66cff",optical=True)
        add("Midtlys","cylinder",tilt,position=[0,0,.25],size=[.67,.67,.16],color="#d0a3ff",optical=True)
        # A contrasting rotor marker makes independent spin visible.
        add("Rotormarkør","rounded",rotor,position=[.93,0,.06],size=[.17,.13,.17],color="#e7aa5c")
    else:
        base=add("Sokkel","rounded",position=[0,0,.28],size=[2.5,1.8,.56])
        pan=add("Pan-ledd","group",base,position=[0,0,.35],
                motions=[new_motion("Pan","rotate",axis=[0,0,1],minimum=-270,maximum=270,channel=1,fine=2)])
        add("Tverrbjelke","rounded",pan,position=[0,0,.14],size=[2.36,.62,.3])
        for side,name in ((-1,"Venstre arm"),(1,"Høyre arm")):
            add(name,"rounded",pan,position=[side*1.04,0,.94],size=[.34,.62,1.68])
        tilt=add("Tilt-ledd","group",pan,position=[0,0,1.6],
                motions=[new_motion("Tilt","rotate",axis=[1,0,0],minimum=-135,maximum=135,channel=3,fine=4)])
        add("Lampehus","sphere",tilt,size=[1.65,1.9,1.65])
        add("Linsering","cylinder",tilt,position=[0,-.83,0],rotation=[90,0,0],
            size=[1.4,1.4,.24],color="#23252b")
        add("Linse","cylinder",tilt,position=[0,-.99,0],rotation=[90,0,0],
            size=[1.18,1.18,.10],color="#bd75f9",optical=True)
    return parts


def validate_rig(raw,start=1):
    if not isinstance(raw,list) or len(raw)>MAX_PARTS:
        raise ValueError(f"Modellen må ha høyst {MAX_PARTS} deler.")
    parts=deepcopy(raw)
    ids=set();motion_ids=set()
    def num(value,lo,hi,label):
        if type(value) not in (int,float) or not math.isfinite(value) or not lo<=value<=hi:
            raise ValueError(f"{label}: verdi må være mellom {lo} og {hi}.")
        return float(value)
    def vector(p,key,lo,hi):
        if not isinstance(p.get(key),(tuple,list)) or len(p[key])!=3:
            raise ValueError(f"{key}: angi X, Y og Z.")
        p[key]=[num(v,lo,hi,key) for v in p[key]]
    def identifier(obj,key,seen):
        value=obj.get(key)
        if not isinstance(value,str) or not value or value in seen:raise ValueError("Duplikat eller manglende ID.")
        seen.add(value)
    def label(obj):
        if not isinstance(obj.get("name"),str) or not obj["name"].strip():raise ValueError("Alle deler og bevegelser trenger et navn.")
        obj["name"]=obj["name"].strip()[:80]
    def integer(obj,key,lo,hi):
        v=obj.get(key)
        if type(v) is not int or not lo<=v<=hi:raise ValueError(f"{key}: bruk {lo}–{hi}.")
        return v
    for part in parts:
        if not isinstance(part,dict):raise ValueError("Ugyldig 3D-del.")
        identifier(part,"id",ids);label(part)
        if part.get("kind") not in KINDS:raise ValueError("Ukjent 3D-form.")
        if part["kind"]=="polygon" or "sides" in part:
            part.setdefault("sides",DEFAULT_SIDES)
            integer(part,"sides",MIN_SIDES,MAX_SIDES)
        vector(part,"position",-100,100);vector(part,"offset",-100,100)
        vector(part,"rotation",-3600,3600);vector(part,"size",.03,20)
        color=part.get("color")
        if not isinstance(color,str) or len(color)!=7 or color[0]!="#" or any(c not in "abcdefABCDEF0123456789" for c in color[1:]):
            raise ValueError("Farge må være en hexkode, f.eks. #494c55.")
        if type(part.get("optical")) is not bool:raise ValueError("Ugyldig lysinnstilling.")
        motions=part.get("motions")
        if not isinstance(motions,list) or len(motions)>MAX_MOTIONS:raise ValueError(f"Høyst {MAX_MOTIONS} bevegelser per del.")
        for motion in motions:
            if not isinstance(motion,dict):raise ValueError("Ugyldig bevegelse.")
            identifier(motion,"id",motion_ids);label(motion)
            if motion.get("kind") not in MOTIONS:raise ValueError("Ukjent bevegelsestype.")
            vector(motion,"axis",-100,100)
            if math.hypot(*motion["axis"])<1e-9:raise ValueError(f"{motion['name']}: aksen kan ikke være nullvektor.")
            limit=36000 if motion["kind"]=="rotate" else 3600 if motion["kind"]=="spin" else 100
            motion["minimum"]=num(motion.get("minimum"),-limit,limit,"Fra")
            motion["maximum"]=num(motion.get("maximum"),-limit,limit,"Til")
            ch=integer(motion,"channel",0,512);fine=integer(motion,"fine",0,512)
            integer(motion,"default",0,65535)
            if fine and (not ch or fine==ch):raise ValueError("Fine krever en annen, aktiv hovedkanal.")
            if max(ch,fine) and start+max(ch,fine)-1>512:raise ValueError(f"{motion['name']}: DMX-adressen overstiger 512.")
    by_id={p["id"]:p for p in parts}
    for part in parts:
        seen={part["id"]}
        parent=part.get("parent")
        while parent is not None:
            if not isinstance(parent,str) or parent not in by_id or parent in seen:
                raise ValueError("Delhierarkiet har en ugyldig forelder eller sirkel.")
            seen.add(parent);parent=by_id[parent].get("parent")
    return parts


def vec_add(a,b):return tuple(x+y for x,y in zip(a,b))
def vec_scale(a,k):return tuple(x*k for x in a)
def mv(a,v):return tuple(sum(x*y for x,y in zip(row,v)) for row in a)
def transpose(a):return tuple(zip(*a))
def mm(a,b):return tuple(tuple(sum(x*y for x,y in zip(row,col)) for col in transpose(b)) for row in a)


def axis_rotation(axis,degrees):
    length=math.hypot(*axis)
    if length<1e-12:return IDENTITY
    x,y,z=(n/length for n in axis);a=math.radians(degrees);c,s=math.cos(a),math.sin(a);t=1-c
    return ((c+x*x*t,x*y*t-z*s,x*z*t+y*s),
            (y*x*t+z*s,c+y*y*t,y*z*t-x*s),
            (z*x*t-y*s,z*y*t+x*s,c+z*z*t))


def euler(rotation):
    x,y,z=rotation
    return mm(axis_rotation((0,0,1),z),mm(axis_rotation((0,1,0),y),axis_rotation((1,0,0),x)))


def motion_value(motion,word):
    word=max(0,min(65535,int(word)))
    # With symmetric speed ranges the center DMX value is stationary;
    # 8-bit channels expand to multiples of 257, so both center bytes stop.
    if motion["kind"]=="spin" and motion["minimum"]==-motion["maximum"]:
        if word in (32767,32768) or (not motion["fine"] and word in (127*257,128*257)):
            return 0.
    return motion["minimum"]+(motion["maximum"]-motion["minimum"])*word/65535.


def defaults(parts):
    return {m["id"]:m["default"] for p in parts for m in p["motions"]}


def world_transforms(parts,words=None,spin_angles=None,pose_overrides=None):
    words=words or {};spin_angles=spin_angles or {};pose_overrides=pose_overrides or {};by_id={p["id"]:p for p in parts};result={}
    def solve(part_id):
        if part_id in result:return result[part_id]
        p=by_id[part_id]
        r,t=solve(p["parent"]) if p["parent"] is not None else (IDENTITY,ZERO)
        t=vec_add(t,mv(r,p["position"]))
        r=mm(r,euler(p["rotation"]))
        for motion in p["motions"]:
            value=motion_value(motion,words.get(motion["id"],motion["default"]))
            kind=motion["kind"]
            override=pose_overrides.get(motion["id"])
            if override is not None:kind,value=override
            axis=motion["axis"];length=math.hypot(*axis)
            if length<1e-12:continue
            if kind in ("rotate","spin"):
                angle=spin_angles.get(motion["id"],0.) if kind=="spin" else value
                r=mm(r,axis_rotation(axis,angle))
            else:t=vec_add(t,mv(r,vec_scale(axis,value/length)))
        result[part_id]=(r,t)
        return r,t
    for part in parts:solve(part["id"])
    return result


def advance_spin(parts,words,angles,dt):
    """Integrate DMX-mapped signed angular rates into independent joint angles."""
    out={}
    for part in parts:
        for m in part["motions"]:
            if m["kind"]=="spin":
                word=words.get(m["id"],m["default"])
                speed=motion_value(m,word)
                out[m["id"]]=(angles.get(m["id"],0.)+speed*max(0.,dt))%360.
    return out


def decode_motion_frame(frame,parts,start):
    """Return updated 16-bit words; unmapped motions remain manually controlled."""
    values={}
    for p in parts:
        for m in p["motions"]:
            ch,fine=m["channel"],m["fine"]
            if not ch:continue
            coarse=start+ch-1;fine_address=start+fine-1 if fine else 0
            if max(coarse,fine_address)>len(frame):
                raise ValueError(f"{m['name']}: DMX-kanal {max(coarse,fine_address)} mangler.")
            value=frame[coarse-1]
            values[m["id"]]=(value<<8)|(frame[fine_address-1] if fine else value)
    return values
