"""Physical room coordinates and moving-head inverse kinematics.

Map X right, Y down, Z up. Azimuth clockwise from map top (north).
Calibration is expressed in physical DMX coordinates, before fixture inversion.
The two signed tilt solutions and all valid pan wraps are considered.
"""
import math

AXES = ('Pan','Pan Fine','Tilt','Tilt Fine')
ROOM_MAX=250.
ROOM_DEFAULT_WIDTH=16.
ROOM_DEFAULT_DEPTH=12.

def number(value, low, high):
    try:
        if isinstance(value,bool): raise ValueError
        n=float(value)
        if not math.isfinite(n) or not low<=n<=high: raise ValueError
        return n
    except (TypeError,ValueError,OverflowError):
        raise ValueError(f'Forventet tall mellom {low:g} og {high:g}.')

def fixture_signature(f,model):
    return dict(model=f['model'],roles=[c['role'] for c in model])

def aimable(model):
    roles=[c['role'] for c in model]
    return roles.count('Pan')==roles.count('Tilt')==1 and roles.count('Pan Fine')<=1 and roles.count('Tilt Fine')<=1

def room_plan(data):
    raw=data.get('room_plan',{})
    if not isinstance(raw,dict): raw={}
    try:
        w=number(raw.get('width',ROOM_DEFAULT_WIDTH),.5,ROOM_MAX)
        d=number(raw.get('depth',ROOM_DEFAULT_DEPTH),.5,ROOM_MAX)
    except ValueError: w,d=ROOM_DEFAULT_WIDTH,ROOM_DEFAULT_DEPTH
    fixtures=raw.get('fixtures',{})
    if not isinstance(fixtures,dict): fixtures={}
    return dict(width=w,depth=d,fixtures=fixtures)

def calibration_defaults(room):
    return dict(x=room['width']/2,y=room['depth']/2,z=2.5,mount='down',
                pan_travel=540.,tilt_travel=270.,heading=0.,
                pan_center=127.5,tilt_center=127.5,pan_reverse=False,tilt_reverse=False)

def validate_calibration(raw, room):
    if not isinstance(raw,dict): raise ValueError('Kalibrering mangler.')
    if raw.get('mount') not in ('up','down'): raise ValueError('Velg monteringsretning.')
    for key in ('pan_reverse','tilt_reverse'):
        if type(raw.get(key)) is not bool: raise ValueError('Ugyldig akseretning.')
    return dict(x=number(raw.get('x'),0,room['width']),
                y=number(raw.get('y'),0,room['depth']),
                z=number(raw.get('z'),0,30),
                mount=raw['mount'],
                pan_travel=number(raw.get('pan_travel'),1,1080),
                tilt_travel=number(raw.get('tilt_travel'),1,1080),
                heading=number(raw.get('heading'),-360,360)%360,
                pan_center=number(raw.get('pan_center'),0,255),
                tilt_center=number(raw.get('tilt_center'),0,255),
                pan_reverse=raw['pan_reverse'],tilt_reverse=raw['tilt_reverse'])

def fixture_calibration(room,f,model):
    raw=room['fixtures'].get(f['id'])
    if not aimable(model) or not isinstance(raw,dict) or raw.get('signature')!=fixture_signature(f,model):
        return None
    try: return validate_calibration(raw,room)
    except ValueError: return None

def solutions(cal,target,current):
    """Return best physical DMX coordinates (0..255 floats), or None if unreachable."""
    dx,dy,dz=(target[0]-cal['x'],target[1]-cal['y'],target[2]-cal['z'])
    horizontal=math.hypot(dx,dy)
    if math.hypot(horizontal,dz)<1e-6: return None
    vertical=dz if cal['mount']=='up' else -dz
    tilt=math.degrees(math.atan2(horizontal,vertical))
    ps=-1 if cal['pan_reverse'] else 1
    ts=-1 if cal['tilt_reverse'] else 1
    bearing=(math.degrees(math.atan2(dx,-dy))%360 if horizontal>1e-7 else
             cal['heading']+ps*(current[0]-cal['pan_center'])*cal['pan_travel']/255)
    options=[]
    for heading, angle in ((bearing,tilt),(bearing+180,-tilt)):
        # Equivalent rotations including multi-turn fixtures.
        for kt in range(-4,5):
            t=cal['tilt_center']+ts*(angle+360*kt)*255/cal['tilt_travel']
            if not -1e-8<=t<=255+1e-8: continue
            t=max(0.,min(255.,t))
            if horizontal<1e-7:
                pans=[current[0]]
            else:
                delta=(heading-cal['heading']+180)%360-180
                pans=[cal['pan_center']+ps*(delta+360*k)*255/cal['pan_travel'] for k in range(-4,5)]
            for p in pans:
                if not -1e-8<=p<=255+1e-8: continue
                p=max(0.,min(255.,p))
                score=(abs(p-current[0])*cal['pan_travel']+abs(t-current[1])*cal['tilt_travel'])/255
                options.append((score,p,t))
    if not options: return None
    _,p,t=min(options)
    return p,t

def current_physical(f,model,frames):
    """Use final DMX, not motor feedback. Handles fine and 8-bit axes."""
    frame=frames[f['universe']]
    roles={c['role']:j for j,c in enumerate(model)}
    start=f['address']-1
    out=[]
    for axis in ('Pan','Tilt'):
        coarse=frame[start+roles[axis]]
        fine=roles.get(axis+' Fine')
        out.append((256*coarse+frame[start+fine])/257 if fine is not None else float(coarse))
    return tuple(out)

def apply_aim_state(state, f, model, physical):
    """Set only movement. Inactive fixtures retain their inactive light channels."""
    roles={c['role'] for c in model}
    for axis,v in zip(('pan','tilt'),physical):
        if axis.capitalize()+' Fine' not in roles: v=round(v)
        state[axis]=255-v if f.get('invert_'+axis) else v
    state['pattern']='Statisk'
    state['movement_effect']=None
    state['movement_effect_time']=0
    raw=state.get('raw',{})
    for j,c in enumerate(model):
        if c['role'] in AXES: raw.pop(str(j),None); raw.pop(j,None)
    if not state.get('active'):
        state['partial_motion']=sorted(set(state.get('partial_motion',[])) | (roles & set(AXES)))

def beam_endpoint(cal, physical, plane_z, distance):
    """Estimated beam intersection with target plane or long ray in the map plane."""
    ps=-1 if cal['pan_reverse'] else 1
    ts=-1 if cal['tilt_reverse'] else 1
    az=math.radians(cal['heading']+ps*(physical[0]-cal['pan_center'])*cal['pan_travel']/255)
    angle=math.radians(ts*(physical[1]-cal['tilt_center'])*cal['tilt_travel']/255)
    vx,vy=math.sin(angle)*math.sin(az),-math.sin(angle)*math.cos(az)
    vz=math.cos(angle)*(1 if cal['mount']=='up' else -1)
    h=plane_z-cal['z']
    if abs(vz)>1e-9 and h/vz>=0:
        t=min(h/vz,distance*10)
        return cal['x']+t*vx,cal['y']+t*vy,True
    # When aimed away from the plane or nearly parallel, show projected direction only.
    return cal['x']+distance*vx,cal['y']+distance*vy,False
