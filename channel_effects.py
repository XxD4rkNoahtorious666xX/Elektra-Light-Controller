"""Configurable 8-bit DMX channel intervals and time-based preview effects.

Rules apply in list order; the last matching rule for a target/property wins.
Intervals use inclusive DMX byte endpoints. Ordinary mappings are the fallback.
The engine is independent of Qt and never sends DMX.
"""
from __future__ import annotations
import math
import random
import uuid
from copy import deepcopy

MAX_RULES = 128
PULSE_SECONDS = .045
MAX_FLASH_PREVIEW_HZ = 10.
DEFAULT_COLORS = ["#ffffff", "#ff0000", "#00ff00", "#0000ff", "#ffcc00", "#ff00ff", "#00ffff"]
# action: (label, independent property, min/max input units)
ACTIONS = {
    "angle": ("Vinkel", "motion", "°"),
    "spin": ("Kontinuerlig rotasjon", "motion", "°/s"),
    "translate": ("Lineær bevegelse", "motion", "enheter"),
    "hold": ("Hold posisjon", "motion", ""),
    "random_angle": ("Tilfeldig vinkel", "motion", "°"),
    "color": ("Fast farge", "color", ""),
    "color_select": ("Fargehjul – velg farge", "color", ""),
    "color_cycle": ("Roterende fargehjul", "color", "farger/s"),
    "random_color": ("Tilfeldig farge", "color", "farger/s"),
    "dimmer": ("Lysstyrke", "dimmer", "0–255"),
    "steady": ("Kontinuerlig lys", "shutter", ""),
    "blackout": ("Lukk lys / blackout", "shutter", ""),
    "strobe": ("Strobe", "shutter", "Hz"),
}
BOUNDS = {"angle":(-36000,36000),"spin":(-3600,3600),"translate":(-100,100),
          "random_angle":(-36000,36000),"color_cycle":(-20,20),"random_color":(.05,20),
          "dimmer":(0,255),"strobe":(.1,20)}
DEFAULT_LIMITS = {"angle":(0,360),"spin":(0,360),"translate":(0,1),
                  "random_angle":(-180,180),"color_cycle":(.5,5),"random_color":(.5,5),
                  "dimmer":(0,255),"strobe":(.5,15)}

def new_rule(channel=1, target="light:*", action="strobe", low=1, high=255, **changes):
    a,b=DEFAULT_LIMITS.get(action,(0,0))
    r=dict(id=uuid.uuid4().hex,channel=channel,target=target,action=action,
           low=low,high=high,minimum=a,maximum=b,colors=DEFAULT_COLORS.copy(),rate=1.)
    r.update(changes)
    return r

def targets(profile):
    """Stable target IDs plus friendly names; light:* expands to every group."""
    out={"light:*":"Alle lys","light:global":"Felles lys (uten lysgruppe)"}
    if profile.get("shape")=="custom":
        for g in profile.get("light_groups",[]):out["light:"+g["id"]]=g["name"]
        for part in profile.get("parts",[]):
            for m in part["motions"]:out["motion:"+m["id"]]=part["name"]+" / "+m["name"]
    else:out.update({"axis:pan":"Pan","axis:tilt":"Tilt"})
    return out

def allowed(action, target):
    prop=ACTIONS[action][1]
    if target.startswith("axis:"):return prop=="motion" and action!="translate"
    return (prop=="motion") == target.startswith("motion:")

def validate_rules(raw, profile):
    if not isinstance(raw,list) or len(raw)>MAX_RULES:
        raise ValueError(f"Modellen kan ha maksimalt {MAX_RULES} kanalintervaller.")
    out=[];ids=set();known=targets(profile)
    def integer(v,lo,hi,label):
        if type(v) is not int or not lo<=v<=hi:raise ValueError(f"{label}: bruk {lo}–{hi}.")
        return v
    def number(v,lo,hi,label):
        if type(v) not in (int,float) or not math.isfinite(v) or not lo<=v<=hi:
            raise ValueError(f"{label}: bruk {lo}–{hi}.")
        return float(v)
    for i,raw_rule in enumerate(raw,1):
        if not isinstance(raw_rule,dict):raise ValueError("Ugyldig kanalintervall.")
        r=deepcopy(raw_rule);prefix=f"Intervall {i}"
        ident=r.get("id")
        if not isinstance(ident,str) or not ident or ident in ids:raise ValueError(prefix+": ugyldig/duplisert ID.")
        ids.add(ident)
        action=r.get("action");target=r.get("target")
        if not isinstance(action,str) or action not in ACTIONS or not isinstance(target,str) or target not in known or not allowed(action,target):
            raise ValueError(prefix+": velg en gyldig funksjon og et gyldig mål.")
        ch=integer(r.get("channel"),1,512,prefix+" / Kanal")
        if profile["start"]+ch-1>512:raise ValueError(prefix+": DMX-adressen overstiger 512.")
        lo=integer(r.get("low"),0,255,prefix+" / Fra DMX")
        hi=integer(r.get("high"),lo,255,prefix+" / Til DMX")
        vmin,vmax=BOUNDS.get(action,(0,0))
        a,b=DEFAULT_LIMITS.get(action,(0,0))
        if action in BOUNDS:
            r["minimum"]=number(r.get("minimum",a),vmin,vmax,prefix+" / Fra verdi")
            r["maximum"]=number(r.get("maximum",b),vmin,vmax,prefix+" / Til verdi")
        else:r.update(minimum=0.,maximum=0.)
        if action=="random_angle":
            r["rate"]=number(r.get("rate",1),.05,20,prefix+" / Bytter per sekund")
        else:r["rate"]=1.
        if action in ("color","color_select","color_cycle","random_color"):
            colors=r.get("colors",DEFAULT_COLORS)
            if (not isinstance(colors,list) or not 1<=len(colors)<=64 or
                any(not isinstance(c,str) or len(c)!=7 or c[0]!="#" or
                    any(k not in "0123456789abcdefABCDEF" for k in c[1:]) for c in colors)):
                raise ValueError(prefix+": angi 1–64 gyldige hex-farger (#RRGGBB).")
            r["colors"]=colors[:1] if action=="color" else colors
        else:r["colors"]=DEFAULT_COLORS.copy()
        for prev in out:
            if (prev["channel"]==ch and prev["target"]==target and
                ACTIONS[prev["action"]][1]==ACTIONS[action][1] and
                max(prev["low"],lo)<=min(prev["high"],hi)):
                raise ValueError(prefix+f": overlapper et annet intervall på kanal {ch} for samme mål/funksjon.")
        out.append(r)
    return out

def channels(rules):
    return sorted({r["channel"] for r in rules})

def decode_rules(frame,rules,start):
    values={}
    for ch in channels(rules):
        address=start+ch-1
        if not 1<=address<=len(frame):raise ValueError(f"Kanalintervall: DMX-kanal {address} mangler.")
        values[ch]=int(frame[address-1])
    return values

def normalized(rule,value):
    lo,hi=rule["low"],rule["high"]
    return 0. if lo==hi else max(0.,min(1.,(value-lo)/(hi-lo)))

def mapped(rule, value):
    return rule["minimum"]+(rule["maximum"]-rule["minimum"])*normalized(rule,value)

def merge_word(word,coarse,fine,changed):
    """Apply a manually changed interval-channel byte to a mapped 16-bit word."""
    high=changed.get(coarse,word>>8)
    low=changed.get(fine,word&255) if fine else high
    return (high<<8)|low

def rgb(hexcolor):
    return tuple(int(hexcolor[i:i+2],16) for i in (1,3,5))

def active_rules(rules,values,light_targets):
    active={}
    for rule in rules:
        ch,lo,hi=rule["channel"],rule["low"],rule["high"]
        if ch not in values or not lo<=values[ch]<=hi:continue
        target=rule["target"];prop=ACTIONS[rule["action"]][1]
        destinations=light_targets if target=="light:*" else (target,)
        for t in destinations:
            active[t,prop]=rule
    return active

class EffectEngine:
    def __init__(self,rng=None):
        self.rng=rng or random.Random()
        self.reset()

    def reset(self):
        self.last=None;self.pose={};self.temporal={}

    def update(self,rules,values,base_pose,base_lights,now,flash=False):
        """Return pose overrides, effective lens states, and strobe frequencies.

        base_pose maps motion/axis IDs to (rotate/translate, current value).
        base_lights maps light IDs to (RGB or None, dimmer).
        flash=False gives steady representative light with frequency readout.
        Even when enabled, frequencies above the preview limit stay steady.
        """
        elapsed=0. if self.last is None else max(0.,now-self.last)
        dt=min(.2,elapsed);self.last=now
        active=active_rules(rules,values,tuple(base_lights))
        states={}
        def state_for(key,rule):
            state=self.temporal.get(key)
            new=state is None or state["id"]!=rule["id"]
            if new:state={"id":rule["id"],"phase":0.,"next":now}
            states[key]=state
            return state,new
        overrides={}
        for target,base in base_pose.items():
            key=(target,"motion");rule=active.get(key)
            if rule is None:
                self.pose[target]=base
                continue
            action=rule["action"];v=mapped(rule,values[rule["channel"]])
            state,new=state_for(key,rule)
            previous=self.pose.get(target,base)
            if action=="angle":pose=("rotate",v)
            elif action=="translate":pose=("translate",v)
            elif action=="spin":
                angle=previous[1] if previous[0]=="rotate" else 0.
                pose=("rotate",(angle+(0. if new else dt)*v)%360.)
            elif action=="hold":pose=previous
            else: # random angle, held between updates
                if new or now>=state["next"]:
                    state["value"]=self.rng.uniform(rule["minimum"],rule["maximum"])
                    state["next"]=now+1./rule["rate"]
                pose=("rotate",state["value"])
            self.pose[target]=pose;overrides[target]=pose
        result={};strobes={}
        for target,(color,brightness) in base_lights.items():
            for prop in ("color","dimmer","shutter"):
                key=(target,prop);rule=active.get(key)
                if rule is None:continue
                action=rule["action"];v=mapped(rule,values[rule["channel"]])
                state,new=state_for(key,rule)
                if action=="color":color=rgb(rule["colors"][0])
                elif action=="color_select":
                    t=normalized(rule,values[rule["channel"]])
                    index=min(len(rule["colors"])-1,int(t*len(rule["colors"])))
                    color=rgb(rule["colors"][index])
                elif action=="color_cycle":
                    state["phase"]=(state["phase"]+(0. if new else elapsed)*v)%len(rule["colors"])
                    color=rgb(rule["colors"][int(state["phase"])])
                elif action=="random_color":
                    if new or now>=state["next"]:
                        state["value"]=self.rng.choice(rule["colors"])
                        state["next"]=now+1./v
                    color=rgb(state["value"])
                elif action=="dimmer":brightness=round(v)
                elif action=="blackout":brightness=0
                elif action=="strobe":
                    strobes[target]=v
                    state["phase"]=(state["phase"]+(0. if new else elapsed)*v)%1.
                    # A fixed-duration pulse, not a 50% duty cycle.
                    if flash and v<=MAX_FLASH_PREVIEW_HZ and state["phase"]/v>=PULSE_SECONDS:
                        brightness=0
                # steady simply leaves dimmer unchanged
            result[target]=(color,brightness)
        self.temporal=states
        return overrides,result,strobes
