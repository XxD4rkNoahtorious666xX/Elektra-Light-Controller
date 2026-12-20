"""Presentation metadata for fixture-specific color-wheel DMX ranges."""
import re
from PySide6.QtGui import QColor
from core import controls

# Exact names only, not a guess based on DMX position. Explicit maps override.
NAMES={
    'hvit':'#ffffff','åpen':'#ffffff','åpent':'#ffffff','open':'#ffffff',
    'rød':'#ff0000','grønn':'#00ff00','blå':'#0000ff','gul':'#ffff00',
    'oransje':'#ffa500','lilla':'#a020f0','fiolett':'#8a2be2',
    'rosa':'#ff69b4','turkis':'#00ffff','lyseblå':'#80cfff',
    'mørkeblå':'#000080','lime':'#00ff00','amber':'#ffbf00',
    'magenta':'#ff00ff','cyan':'#00ffff','uv':'#8a2be2',
    'white':'#ffffff','red':'#ff0000','green':'#00ff00','blue':'#0000ff',
    'yellow':'#ffff00','orange':'#ffa500','purple':'#a020f0','violet':'#8a2be2',
    'pink':'#ff69b4','light blue':'#80cfff','dark blue':'#000080',
}
HEX=re.compile(r'^#[0-9a-fA-F]{6}$')


def valid_map(entries):
    """Validate editable mapping (inclusive DMX bounds, no overlap)."""
    out=[];used=set()
    for item in entries:
        lo,hi=int(item['lo']),int(item['hi']);color=item['color'].strip()
        if not 0<=lo<=hi<=255 or not HEX.fullmatch(color):
            raise ValueError('Fargekart: bruk DMX-verdier 0–255 og en gyldig farge.')
        span=set(range(lo,hi+1))
        if used & span:raise ValueError('Fargekart: DMX-områdene kan ikke overlappe.')
        used.update(span);out.append(dict(lo=lo,hi=hi,color=color.lower()))
    return sorted(out,key=lambda r:r['lo'])


def named_color(name):
    name=name.strip().casefold()
    value=NAMES.get(name)
    if value is None and HEX.fullmatch(name):value=name
    if value is None:return None
    c=QColor(value)
    return c.red(),c.green(),c.blue()


def resolve_wheel(channel,value):
    """Resolve final DMX value, using configured ranges then named controls.
    Ambiguous matches or wheel rotation ranges have no assumed color.
    """
    try:
        rules=valid_map(channel.get('wheel_colors',[]))
    except (TypeError,ValueError,KeyError,AttributeError):
        rules=[]
    for r in rules:
        if r['lo']<=value<=r['hi']:
            return named_color(r['color']),r['color'].upper()

    candidates=[]
    for source in [channel,*controls(channel)]:
        for raw in str(source.get('choices','')).split(';'):
            if not raw.strip():continue
            try:
                name,span=raw.split(':',1)
                parts=span.split('-')
                if len(parts)>2:continue
                lo,hi=int(parts[0]),int(parts[-1])
            except ValueError:continue
            color=named_color(name)
            if color is not None and 0<=lo<=value<=hi<=255:candidates.append((color,name.strip()))
        if source.get('control') in ('Verdi','Toggle','Flash') and source.get('button_on')==value:
            name=str(source.get('label') or '')
            color=named_color(name)
            if color is not None:candidates.append((color,name.strip()))
    if candidates and len({c for c,_ in candidates})==1:return candidates[0]
    return None,None


def wheel_palette(channel):
    """Selectable fixed-color spans, using the very same mapping as live preview.

    Unmapped/ambiguous (e.g. rotation) values never become swatches. Intersect
    with the channel's configured range before taking a safe representative byte.
    """
    lo=max(0,int(channel.get('min',0)))
    hi=min(255,int(channel.get('max',255)))
    spans=[]
    current=None
    for value in range(lo,hi+1):
        rgb,label=resolve_wheel(channel,value)
        key=(rgb,label) if rgb is not None else None
        if key is None:
            current=None
            continue
        if current is None or current['rgb']!=rgb or current['label']!=label:
            current=dict(lo=value,hi=value,rgb=rgb,label=label)
            spans.append(current)
        else:
            current['hi']=value
    for span in spans:
        span['value']=(span['lo']+span['hi'])//2
    return tuple(spans)
