"""Read-only DMX strobe preview; never synthesizes or modifies DMX frames."""
from math import isfinite

MAX_PREVIEW_HZ=10.0
FAST_PREVIEW_HZ=15.0
PULSE_SECONDS=.040
DEFAULT_MAPPING=dict(target=None,lo=1,hi=255,hz_lo=1.,hz_hi=20.)

def normalize_mapping(raw,model):
    if not isinstance(raw,dict):
        raise ValueError('Ugyldig Strobe-kobling.')
    target=raw.get('target')
    dimmers=tuple(i for i,c in enumerate(model) if c.get('role')=='Dimmer')
    if target=='all':
        if not dimmers:raise ValueError('Strobe trenger minst én Dimmer-kanal.')
        targets=dimmers
    elif type(target) is int and target in dimmers:
        targets=(target,)
    else:raise ValueError('Strobe må knyttes til en gyldig Dimmer-kanal.')
    lo,hi=raw.get('lo'),raw.get('hi')
    if type(lo) is not int or type(hi) is not int or not 0<=lo<=hi<=255:
        raise ValueError('Strobe: DMX-område må være mellom 0 og 255, fra ≤ til.')
    a,b=raw.get('hz_lo'),raw.get('hz_hi')
    if any(type(x) not in (int,float) or not isfinite(x) or not .1<=x<=100 for x in (a,b)):
        raise ValueError('Strobe: frekvens må være mellom 0,1 og 100 Hz.')
    return dict(target=target,lo=lo,hi=hi,hz_lo=float(a),hz_hi=float(b)),targets

def strobe_links(model,strict=False):
    """(Strobe index, dimmer indices, validated mapping), disjoint targets."""
    links=[]; used=set()
    for i,c in enumerate(model):
        if 'strobe_preview' not in c:continue
        try:
            if c.get('role')!='Strobe':raise ValueError('Strobe-kobling kan bare brukes på Strobe-kanaler.')
            config,targets=normalize_mapping(c['strobe_preview'],model)
            if used.intersection(targets):raise ValueError('En dimmer kan bare styres av én Strobe-kobling.')
        except (TypeError,ValueError):
            if strict:raise
            continue
        used.update(targets);links.append((i,targets,config))
    return tuple(links)

def validate_strobe_model(model):
    strobe_links(model,strict=True)

def strobe_frequency(value,config):
    lo,hi=config['lo'],config['hi']
    if not lo<=value<=hi:return None
    t=(value-lo)/(hi-lo) if hi!=lo else 0.
    return config['hz_lo']+(config['hz_hi']-config['hz_lo'])*t

class StrobeClock:
    """Each cycle starts a short pulse. Changing Hz changes the wait, not pulse width."""
    def __init__(self,max_hz=MAX_PREVIEW_HZ):
        if max_hz not in (MAX_PREVIEW_HZ,FAST_PREVIEW_HZ):
            raise ValueError('Ugyldig grense for strobevisning.')
        self.max_hz=max_hz
        self._state={}
    def gate(self,index,hz,now,animate=True):
        if not animate or hz is None:
            self._state.pop(index,None)
            return True
        last,phase,until=self._state.get(index,(now,0.,now+PULSE_SECONDS))
        # The phase advances with the requested frequency (capped for display).
        # Start at most one pulse per sample; don't replay missed flashes.
        phase+=max(0.,now-last)*min(self.max_hz,hz)
        if phase>=1.-1e-9:
            phase=max(0.,phase-1.)%1.
            until=now+PULSE_SECONDS
        self._state[index]=(now,phase,until)
        return now<until-1e-9

def evaluate_strobes(model,values,now,animate=True,clock=None):
    """Gates affect only preview light, with a reduced flash rate by default."""
    gates={}; rows=[]
    for index,targets,cfg in strobe_links(model):
        hz=strobe_frequency(values[index],cfg)
        # Respect "UI animations"; default to the reduced preview rate.
        pulse=clock.gate(index,hz,now,animate) if clock is not None else hz is None or not animate or (now*min(MAX_PREVIEW_HZ,hz))%1.<PULSE_SECONDS*min(MAX_PREVIEW_HZ,hz)
        for target in targets:
            gates[target]=int(pulse)
            dim=values[target]
            rows.append(dict(strobe=index,dimmer=target,hz=hz,level=dim,visual_level=dim*int(pulse)))
    return gates,tuple(rows)

def effective_color_state(model,values,groups,global_dim,gates):
    """Both actual DMX levels and display-only strobe-modulated levels."""
    dim=values[global_dim] if global_dim is not None else None
    zones=[];levels=[];visual_zones=[];visual_levels=[]
    for group in groups:
        channels=group['channels']
        def component(role):return values[channels[role]] if role in channels else 0
        white=component('Hvit')
        colors=tuple(min(255,component(role)+white) for role in ('Rød','Grønn','Blå'))
        local=component('Dimmer')/255 if 'Dimmer' in channels else 1.
        scale=local*(dim/255 if dim is not None else 1.)
        gate=gates.get(global_dim,1)*gates.get(channels.get('Dimmer'),1)
        rgb=tuple(round(v*scale) for v in colors)
        zones.append((group['name'],rgb))
        visual_zones.append((group['name'],tuple(v*gate for v in rgb)))
        level=scale if 'Dimmer' in channels or dim is not None else max(colors)/255
        levels.append(level);visual_levels.append(level*gate)
    def mix(z):
        return tuple(round(sum(c[j] for _,c in z)/len(z)) for j in range(3)) if z else None
    brightness=max(levels) if levels else dim/255 if dim is not None else None
    visual_brightness=max(visual_levels) if visual_levels else dim/255*gates.get(global_dim,1) if dim is not None else None
    if not groups and gates:
        # Independently wired dimmers share the compact lamp icon. Individual
        # levels are also rendered separately in the linked-dimmer rows.
        dims=[values[i]*gates.get(i,1)/255 for i,c in enumerate(model) if c.get('role')=='Dimmer']
        if dims:visual_brightness=max(dims)
    return dict(rgb=mix(zones),rgb_zones=tuple(zones),brightness=brightness,
                visual_rgb=mix(visual_zones),visual_rgb_zones=tuple(visual_zones),visual_brightness=visual_brightness)

def card_light_state(view,group_lenses=None):
    """Adapt the sampled light (not electrical state) to the card glow renderer."""
    if group_lenses:
        zones=tuple((identifier,tuple(round(v*dim/255) for v in rgb))
                    for identifier,(rgb,dim) in group_lenses.items())
        if zones:
            rgb=tuple(round(sum(c[j] for _,c in zones)/len(zones)) for j in range(3))
            return dict(view,rgb=rgb,rgb_zones=zones,brightness=max(max(c) for _,c in zones)/255,
                        wheel=None,wheel_rgb=None)
    return dict(view,rgb=view.get('visual_rgb',view.get('rgb')),
                rgb_zones=view.get('visual_rgb_zones',view.get('rgb_zones',())),
                brightness=view.get('visual_brightness',view.get('brightness')))
