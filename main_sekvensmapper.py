import customtkinter as ctk
import tkinter as tk
from tkinter import messagebox, colorchooser, filedialog, ttk
import json, math, time, random, copy, uuid
from pathlib import Path
import os, sys, queue, re, socket, ipaddress
from dmx_output import DMXOutput
from api_server import ApiServer, default_config, load_config, validate_config
import web_server as web_module
from web_server import WebControlServer, default_web_config, load_web_config, validate_web_config
from urllib.parse import urlencode
from wled_output import WLEDOutput, normalize_host, normalize_state, normalize_mac, format_mac

# Add the autofill script to the existing web server templates rather than
# replacing web_server.py (which may contain local icons/PWA customizations).
WEB_QR_PREFILL_SCRIPT="""<script id="elc-qr-prefill">
(function () {
    const hash = new URLSearchParams(window.location.hash.slice(1));
    if (!hash.has('elc_code')) return;
    const code = hash.get('elc_code');
    // A URL fragment is not included in the HTTP request. Remove it from
    // the visible URL/history entry immediately, even if already logged in.
    try {
        hash.delete('elc_code');
        const rest = hash.toString();
        history.replaceState(history.state, '', location.pathname + location.search + (rest ? '#' + rest : ''));
    } catch (_) { /* Manual login still works if history is unavailable. */ }
    const input = document.querySelector('input#code, input[name="code"]');
    if (input && /^[A-Za-z0-9]{8,64}$/.test(code)) input.value = code;
    // Do not submit or authenticate automatically.
})();
</script>"""

def install_web_qr_prefill():
    # Keep the web heading consistent, including when QR autofill is unavailable.
    if isinstance(getattr(web_module,'APP_HTML',None),str):
        web_module.APP_HTML=web_module.APP_HTML.replace("['trigger','Presets']", "['trigger','Makroer']")
    login=getattr(web_module,'LOGIN_HTML',None)
    app=getattr(web_module,'APP_HTML',None)
    if not isinstance(login,str) or not isinstance(app,str): return False
    # Guard for customized versions: do not expose credential QR codes if the
    # login field is not recognized or a cleanup script cannot be installed.
    if not re.search(r"""(?:id|name)\s*=\s*['"]code['"]""",login,re.I): return False
    def inject(page):
        if 'id="elc-qr-prefill"' in page: return page
        if not re.search(r'</body\s*>',page,re.I): return None
        return re.sub(r'</body\s*>',lambda match:WEB_QR_PREFILL_SCRIPT+match.group(0),page,count=1,flags=re.I)
    login_new=inject(login); app_new=inject(app)
    if login_new is None or app_new is None: return False
    web_module.LOGIN_HTML=login_new
    web_module.APP_HTML=app_new
    return True

ROOT=Path(__file__).resolve().parent
if getattr(sys, 'frozen', False):
    ROOT = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'Elektra' / 'Light Controller'
    ROOT.mkdir(parents=True, exist_ok=True)
DATA=ROOT/'data.json'
SHOW_SNAPSHOT=ROOT/'show_snapshot.json'
API_CONFIG=ROOT/'api_config.json'
WEB_CONFIG=ROOT/'web_config.json'
ROLES=['Pan','Pan Fine','Tilt','Tilt Fine','Dimmer','Fargehjul','Gobo','Shutter','Strobe','Motorhastighet','Rød','Grønn','Blå','Hvit','Prisme','Fokus','Zoom','Gobo-rotasjon','Egendefinert','Ubrukt']
PATTERNS=['Statisk','Sirkel','Åttetall','Horisontalt sveip','Vertikalt sveip','Random']

VIS=['Alltid synlig','Sammenleggbar','Skjult']
PARAMS=[('pan','Pan-senter',0,255),('tilt','Tilt-senter',0,255),('width','Bredde',0,127),('height','Høyde',0,127),('speed','Hastighet (Hz)',.02,2)]
def axes(model):
    return {c['role'] for c in model} & {'Pan','Tilt'}

def patterns(model):
    a=axes(model)
    return ['Statisk']+(['Sirkel','Åttetall'] if len(a)==2 else [])+(['Horisontalt sveip'] if 'Pan' in a else [])+(['Vertikalt sveip'] if 'Tilt' in a else [])+(['Random'] if a else [])

def controls(c):
    if 'controls' in c: return c['controls']
    return [dict(c,id='legacy')]

def display_items(model):
    a=axes(model); items=[]
    if a: items=[('preview','Motorvisualisering','Alltid synlig'),('pattern','Effektvalg','Alltid synlig')]
    items += [(k,l,'Sammenleggbar') for k,l,_,_ in PARAMS if (k in ('pan','width') and 'Pan' in a) or (k in ('tilt','height') and 'Tilt' in a) or (k=='speed' and a)]
    for j,c in enumerate(model):
        if c['role'] in ['Pan','Tilt','Pan Fine','Tilt Fine','Ubrukt']: continue
        for ctrl in controls(c):
            if ctrl.get('control')=='Skjult': continue
            key=str(j) if ctrl['id']=='legacy' else str(j)+':'+ctrl['id']
            items.append((key,ctrl.get('label') or channel_name(c)+' · kanal '+str(j+1),ctrl.get('visibility','Alltid synlig' if c['role']=='Dimmer' else 'Sammenleggbar')))
    return items

def channel_name(c):
    return c.get('name','').strip() or c['role']

# Address allocation is independent of current output values. Every channel in a
# model's footprint is reserved, even hidden channels and roles marked Ubrukt.
DMX_ADDRESS_COLORS=('#286b80','#76549f','#31754f','#925d2c','#91456c','#3b5fa7',
                    '#697530','#934c40','#3b7480','#62538f','#497661','#865b49')
DMX_FREE_COLOR='#344257'
DMX_CONFLICT_COLOR='#a83232'

def dmx_address_layout(data,universe):
    slots=[[] for _ in range(512)]
    fixtures=[]; warnings=[]
    candidates=[]
    for i,f in enumerate(data.get('fixtures',[])):
        if f.get('universe')!=universe: continue
        model=data.get('models',{}).get(f.get('model'))
        start=f.get('address')
        name=f.get('name','Armatur')
        if not isinstance(model,list) or not model or type(start) is not int:
            warnings.append(f'{name}: ugyldig adresse eller armaturmodell')
            continue
        end=start+len(model)-1
        if not 1<=start<=end<=512:
            warnings.append(f'{name}: adresseområde {start}–{end} utenfor universet')
        candidates.append((start,i,end,f,model))
    for color_index,(start,i,end,f,model) in enumerate(sorted(candidates,key=lambda x:(x[0],x[1]))):
        record=dict(index=i,name=str(f.get('name','Armatur')),model=str(f.get('model','')),
                    start=start,end=end,count=len(model),color=DMX_ADDRESS_COLORS[color_index%len(DMX_ADDRESS_COLORS)])
        fixtures.append(record)
        for address in range(max(1,start),min(512,end)+1):
            offset=address-start
            slots[address-1].append(dict(fixture=record,local=offset+1,channel=channel_name(model[offset])))
    free=[]
    first=None
    for address,owners in enumerate(slots,1):
        if not owners and first is None: first=address
        elif owners and first is not None:
            free.append((first,address-1)); first=None
    if first is not None: free.append((first,512))
    used=sum(bool(owners) for owners in slots)
    conflicts=sum(len(owners)>1 for owners in slots)
    return dict(universe=universe,fixtures=fixtures,slots=slots,free=free,
                used=used,available=512-used,conflicts=conflicts,warnings=warnings)

def dmx_address_range(first,last):
    return f'{first:03}' if first==last else f'{first:03}–{last:03}'

def electrical_model(model):
    return [{k:c.get(k) for k in ('role','min','max','off')} for c in model]

def validate(models,fixtures):
    used=set()
    for f in fixtures:
        n=len(models[f['model']]); a=f['address']; u=f['universe']
        if not 1<=u<=8 or not 1<=a<=513-n: raise ValueError('Adresse eller univers utenfor området')
        slots={(u,i) for i in range(a,a+n)}
        if used & slots: raise ValueError('Overlappende DMX-adresser')
        used |= slots

EFFECT_KEYS={'Bevegelse':'movement_effect','Lys':'light_effect'}
WAVES=['Sinus','Trekant','Firkant','Sagtenn','Random','Konstant','Kurve','Trinn']
def category(c):
    return c.get('effect_category','Bevegelse' if c['role'] in ('Pan','Pan Fine','Tilt','Tilt Fine','Motorhastighet') else 'Ingen' if c['role'] in ('Ubrukt','Egendefinert') else 'Lys')
def effect_channel_allowed(c,kind):
    return category(c)==kind and c['role'] not in ('Pan Fine','Tilt Fine','Ubrukt') and not (kind=='Lys' and c['role'] in ('Pan','Tilt'))

def effect_compatible(e,model,kind):
    if not isinstance(e,dict) or e.get('model_review_required') or e.get('review_tracks') or e.get('kind')!=kind or e.get('model')!=electrical_model(model): return False
    try:
        return bool(e['tracks']) and all(0<=int(j)<len(model) and effect_channel_allowed(model[int(j)],kind) for j in e['tracks'])
    except (KeyError,TypeError,ValueError): return False

def legacy_effect_indices_match(e,model):
    """Legacy in-place model edits may have changed electrical limits only.
    An old effect with a structural-review flag is deliberately not inferred."""
    if not isinstance(e,dict) or e.get('model_review_required') or e.get('review_tracks'): return False
    old=e.get('model')
    if not isinstance(old,list) or len(old)!=len(model): return False
    try:
        return bool(e['tracks']) and all(0<=int(k)<len(model) and
            old[int(k)].get('role')==model[int(k)]['role'] and
            effect_channel_allowed(model[int(k)],e['kind']) for k in e['tracks'])
    except (KeyError,TypeError,ValueError,AttributeError): return False

def repair_legacy_effects(data):
    # Only recover effects tied to their named model; never guess a replacement
    # for a removed model or a channel layout marked as structurally changed.
    for effect in data.get('effects',{}).values():
        if not isinstance(effect,dict): continue
        model=data.get('models',{}).get(effect.get('model_name'))
        if model is not None and legacy_effect_indices_match(effect,model):
            effect['model']=electrical_model(model)

def effect_track_reference(model,key,track,reason):
    try:
        j=int(key)
        if not 0<=j<len(model): raise IndexError()
        c=model[j]; role=c.get('role','Ukjent'); name=channel_name(c)
        label=f'Kanal {j+1}: {name}'
    except (IndexError,ValueError,TypeError,KeyError,AttributeError):
        role='Ukjent'; label='Kanal '+str(key)
    return dict(label=label,role=role,track=copy.deepcopy(track),reason=reason)

def effect_review_data(effect,model,kind):
    # Newly migrated effects have a trusted set of retained tracks, even if
    # other tracks require review. Legacy locks have no reliable row mapping.
    if effect.get('review_tracks') and effect.get('model')==electrical_model(model):
        kept={}; pending=copy.deepcopy(effect['review_tracks'])
        for k,track in effect.get('tracks',{}).items():
            try: valid=0<=int(k)<len(model) and effect_channel_allowed(model[int(k)],kind)
            except (TypeError,ValueError): valid=False
            if valid: kept[str(k)]=copy.deepcopy(track)
            else: pending.append(effect_track_reference(effect.get('model',[]),k,track,'Kanalens funksjon er endret'))
        return kept,pending
    if effect_compatible(effect,model,kind):
        return copy.deepcopy(effect['tracks']),[]
    pending=copy.deepcopy(effect.get('review_tracks',[]))
    for k,track in effect.get('tracks',{}).items():
        pending.append(effect_track_reference(effect.get('model',[]),k,track,'Kontroller kanalreferansen'))
    return {},pending

def wave_value(track,t):
    cycles=t*track['hz']+track['phase']/360; x=cycles%1; w=track['wave']
    if w=='Sinus': y=(1-math.cos(2*math.pi*x))/2
    elif w=='Trekant': y=1-abs(2*x-1)
    elif w=='Firkant': y=float(x<.5)
    elif w=='Sagtenn': y=x
    elif w=='Random': y=random.Random(math.floor(cycles)).random()
    elif w=='Konstant': y=0
    else:
        points=track['points']; q=x*len(points); i=int(q)%len(points); y=points[i] if w=='Trinn' else points[i]+(points[(i+1)%len(points)]-points[i])*(q-int(q))
    if track.get('invert'): y=1-y
    return track['lo']+(track['hi']-track['lo'])*y

def effect_values(e,model,f,st,t,kind):
    if not effect_compatible(e,model,kind): return {}
    out={}
    for key,track in e['tracks'].items():
        j=int(key); role=model[j]['role']; v=wave_value(track,t)
        if role in ('Pan','Tilt'):
            axis=role.lower(); v=max(0,min(255,st[axis]+(v/255*2-1)*st['width' if axis=='pan' else 'height']))
            if f.get('invert_'+axis): v=255-v
            q=round(v/255*65535); out[j]=q//256
            for k,c in enumerate(model):
                if c['role']==role+' Fine': out[k]=q%256
        else: out[j]=round(v)
    return out

def validate_scene_layout(data):
    # Scene names and snapshots keep their existing format and sequence references.
    folders=data.setdefault('scene_folders',[])
    meta=data.setdefault('scene_meta',{})
    if not isinstance(folders,list) or not isinstance(meta,dict):
        raise ValueError('Ugyldig scenemappe-oppsett')
    ids=set(); names=set()
    for folder in folders:
        if not isinstance(folder,dict):
            raise ValueError('Ugyldig scenemappe')
        fid=folder.get('id'); name=folder.get('name')
        if not isinstance(fid,str) or not fid or fid in ids or not isinstance(name,str) or not name.strip() or name.strip().casefold() in names:
            raise ValueError('Scenemapper må ha unike ID-er og navn')
        if not isinstance(folder.setdefault('hidden',False),bool):
            raise ValueError('Ugyldig synlighet for scenemappe')
        ids.add(fid); names.add(name.strip().casefold())
    for name in list(meta):
        if name not in data['scenes']:
            del meta[name]
            continue
        info=meta[name]
        if not isinstance(info,dict):
            raise ValueError('Ugyldige sceneinnstillinger')
        fid=info.setdefault('folder',None)
        if fid is not None and (not isinstance(fid,str) or fid not in ids):
            raise ValueError('Scenen viser til en ukjent mappe: '+name)
        if not isinstance(info.setdefault('hidden',False),bool):
            raise ValueError('Ugyldig synlighet for scene: '+name)


def scene_folder_id(data,name):
    return data.get('scene_meta',{}).get(name,{}).get('folder')


def scene_is_hidden(data,name):
    info=data.get('scene_meta',{}).get(name,{})
    return info.get('hidden',False) or any(f['id']==info.get('folder') and f.get('hidden',False)
                                           for f in data.get('scene_folders',[]))


def scene_groups(data,dev_mode):
    # Preserve global scene insertion order inside each folder.
    groups=[(None,'Uten mappe',False)]+[(f['id'],f['name'],f.get('hidden',False)) for f in data.get('scene_folders',[])]
    rows={fid:[] for fid,_,_ in groups}
    for i,(name,scene) in enumerate(data['scenes'].items()):
        if dev_mode or not scene_is_hidden(data,name):
            rows[scene_folder_id(data,name)].append((i,name,scene))
    return [(fid,title,hidden,rows[fid]) for fid,title,hidden in groups
            if rows[fid] or (dev_mode and fid is not None)]


def remove_scene_folder(data,fid):
    # Never delete scene contents or break references from existing sequences.
    folder=next(f for f in data['scene_folders'] if f['id']==fid)
    for name in data['scenes']:
        if scene_folder_id(data,name)==fid:
            info=data['scene_meta'][name]
            info['folder']=None
            if folder.get('hidden',False): info['hidden']=True
    data['scene_folders'].remove(folder)


def scene_option_label(data,name):
    fid=scene_folder_id(data,name)
    folder=next((f['name'] for f in data.get('scene_folders',[]) if f['id']==fid),None)
    return (folder+' / ' if folder else '')+name+(' · skjult' if scene_is_hidden(data,name) else '')


def validate_sequence_layout(data):
    folders=data.setdefault('sequence_folders',[])
    if not isinstance(folders,list):
        raise ValueError('Ugyldig sekvensmappe-oppsett')
    ids=set(); names=set()
    for folder in folders:
        if not isinstance(folder,dict):
            raise ValueError('Ugyldig sekvensmappe')
        fid=folder.get('id'); name=folder.get('name')
        if not isinstance(fid,str) or not fid or fid in ids or not isinstance(name,str) or not name.strip() or name.strip().casefold() in names:
            raise ValueError('Sekvensmapper må ha unike ID-er og navn')
        if not isinstance(folder.setdefault('hidden',False),bool):
            raise ValueError('Ugyldig synlighet for sekvensmappe')
        ids.add(fid); names.add(name.strip().casefold())
    for b in data['show_buttons']:
        if not isinstance(b,dict): raise ValueError('Ugyldig knapp')
        if 'preset' in b: continue
        fid=b.get('sequence_folder')
        if fid is not None and (not isinstance(fid,str) or fid not in ids):
            raise ValueError('Sekvensen viser til en ukjent mappe: '+str(b.get('name','')))
        if not isinstance(b.get('sequence_hidden',False),bool):
            raise ValueError('Ugyldig synlighet for sekvens: '+str(b.get('name','')))


def sequence_is_hidden(data,button):
    return button.get('sequence_hidden',False) or any(
        f['id']==button.get('sequence_folder') and f.get('hidden',False)
        for f in data.get('sequence_folders',[]))


def sequence_groups(data,dev_mode):
    groups=[(None,'Uten mappe',False)]+[(f['id'],f['name'],f.get('hidden',False))
                                      for f in data.get('sequence_folders',[])]
    rows={fid:[] for fid,_,_ in groups}
    for i,b in enumerate(data['show_buttons']):
        if 'preset' in b: continue
        if dev_mode or not sequence_is_hidden(data,b):
            rows[b.get('sequence_folder')].append((i,b))
    return [(fid,title,hidden,rows[fid]) for fid,title,hidden in groups
            if rows[fid] or (dev_mode and fid is not None)]


def remove_sequence_folder(data,fid):
    folder=next(f for f in data['sequence_folders'] if f['id']==fid)
    for b in data['show_buttons']:
        if 'preset' not in b and b.get('sequence_folder')==fid:
            b['sequence_folder']=None
            if folder.get('hidden',False): b['sequence_hidden']=True
    data['sequence_folders'].remove(folder)


def load():
    d=json.loads(DATA.read_text(encoding='utf-8')) if DATA.exists() else {'models':{},'fixtures':[]}
    d.setdefault('presets',{}); d.setdefault('show_buttons',[]); d.setdefault('scenes',{}); d.setdefault('model_groups',{})
    d.setdefault('effects',{}); d.setdefault('wled_devices',[])
    for f in d['fixtures']: f.setdefault('id',uuid.uuid4().hex)
    validate_wled_devices(d); validate_scene_layout(d); validate_sequence_layout(d)
    repair_legacy_effects(d)
    return d

def write_project_json(path,payload):
    tmp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)

def wled_key(device):
    return 'wled:'+device['id']

def wled_segment_label(sid,info):
    sid=str(sid)
    name=info.get('segment_names',{}).get(sid,'')
    return f'{name} ({sid})' if name else 'Segment '+sid

def apply_wled_values(state,values):
    """Return a copy with only the selected global/segment parameters changed."""
    if not isinstance(state,dict) or not isinstance(state.get('seg'),list):
        raise ValueError('WLED-lystilstanden er ikke hentet ennå')
    if not isinstance(values,dict) or not values:
        raise ValueError('Ingen WLED-verdier valgt')
    updated=copy.deepcopy(state)
    segments={str(seg['id']):seg for seg in updated['seg']}
    for path,value in values.items():
        if not isinstance(path,str): raise ValueError('Ugyldig WLED-parameter')
        parts=path.split(':')
        slot=None
        if path in ('on','bri'):
            dest=updated; attr=path
        elif len(parts) in (3,4) and parts[0]=='seg':
            if parts[1] not in segments:
                raise ValueError('WLED-segment '+parts[1]+' finnes ikke lenger')
            dest=segments[parts[1]]; attr=parts[2]
            if len(parts)==4 and attr=='col' and parts[3] in ('0','1','2'):
                slot=int(parts[3])
            elif len(parts)!=3 or attr not in ('on','bri','fx','sx','ix','pal'):
                raise ValueError('Ugyldig WLED-segmentparameter: '+path)
        else: raise ValueError('Ugyldig WLED-parameter: '+path)
        if slot is not None:
            if not isinstance(value,list) or len(value) not in (3,4) or any(type(x) is not int or not 0<=x<=255 for x in value):
                raise ValueError('Ugyldig WLED-farge')
            # RGB changes preserve the existing white channel on RGBW strips.
            dest['col'][slot]=list(value)+(dest['col'][slot][3:] if len(value)==3 else [])
        elif attr=='on':
            if type(value) is not bool: raise ValueError('Velg på eller av')
            dest[attr]=value
        else:
            lo=1 if attr=='bri' else 0
            if type(value) is not int or not lo<=value<=255:
                raise ValueError(f'Ugyldig WLED-verdi for {path} ({lo}–255)')
            dest[attr]=value
    return updated

def validate_wled_devices(d):
    devices=d.setdefault('wled_devices',[])
    if not isinstance(devices,list): raise ValueError('Ugyldig WLED-konfigurasjon')
    ids={f['id'] for f in d['fixtures']}; hosts=set(); macs=set()
    for device in devices:
        if not isinstance(device,dict) or not isinstance(device.get('id'),str) or not device['id'] or device['id'] in ids:
            raise ValueError('Ugyldig eller duplisert WLED-ID')
        if not isinstance(device.get('name'),str) or not device['name'].strip():
            raise ValueError('WLED-navn mangler')
        host=normalize_host(device['host'])
        if host in hosts: raise ValueError('Denne WLED-adressen er allerede lagt til')
        device['host']=host; ids.add(device['id']); hosts.add(host)
        # Old projects have no MAC; remain blocked until an operator confirms it.
        mac=normalize_mac(device['mac']) if device.get('mac') else None
        if mac and mac in macs: raise ValueError('MAC-adressen er allerede registrert på et annet WLED-armatur')
        if mac: macs.add(mac); device['mac']=mac
        else: device.pop('mac',None)

def read_project(path):
    p=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(p,dict) or p.get('format')!='elektra-light-project' or p.get('version')!=1:
        raise ValueError('Ukjent prosjektformat eller versjon.')
    d=p['data']; snapshot=p.get('snapshot'); d.setdefault('effects',{})
    if not isinstance(d['effects'],dict): raise ValueError('Ugyldige effekter')
    for key,kind in [('models',dict),('fixtures',list),('scenes',dict),('presets',dict),('show_buttons',list),('model_groups',dict)]:
        if not isinstance(d.get(key),kind): raise ValueError('Ugyldig prosjektfelt: '+key)
    ids=set()
    for f in d['fixtures']:
        if not isinstance(f.get('id'),str) or f['id'] in ids: raise ValueError('Ugyldig eller duplisert armatur-ID')
        ids.add(f['id'])
        if not isinstance(f['address'],int) or not isinstance(f['universe'],int): raise ValueError('Ugyldig DMX-adresse')
    for model in d['models'].values():
        if not isinstance(model,list) or not 1<=len(model)<=512: raise ValueError('Ugyldig armaturmodell')
        for c in model:
            if not isinstance(c,dict) or not all(k in c for k in ('role','min','max','off')): raise ValueError('Ugyldig kanalmodell')
    validate(d['models'],d['fixtures']); validate_wled_devices(d); validate_scene_layout(d); validate_sequence_layout(d)
    if snapshot is not None and (not isinstance(snapshot,dict) or not isinstance(snapshot.get('scene'),dict) or not isinstance(snapshot.get('saved'),str)):
        raise ValueError('Ugyldig lagret lysoppsett')
    repair_legacy_effects(d)
    return d,snapshot

def scene_model_compatible(entry,model):
    return (isinstance(entry,dict) and not entry.get('model_review_required')
            and isinstance(entry.get('model'),list)
            and electrical_model(entry['model'])==electrical_model(model)
            and all(not entry.get('state',{}).get(key) or effect_compatible(entry['state'][key],model,kind)
                    for kind,key in EFFECT_KEYS.items()))

def preset_model_compatible(target,model):
    return (isinstance(target,dict) and not target.get('model_review_required')
            and target.get('model')==electrical_model(model)
            and all(not target.get('param',{}).get(key) or effect_compatible(target['param'][key],model,kind)
                    for kind,key in EFFECT_KEYS.items()))

def remap_model_channels(data,old_name,new_name,old_model,new_model,order,snapshot=None):
    """Migrate references by original row identity, never by matching labels."""
    remap={old_index:new_index for new_index,old_index in enumerate(order) if old_index is not None}
    full_permutation=(len(order)==len(old_model) and set(remap)==set(range(len(old_model))))
    old_sig=electrical_model(old_model)
    # For a combined reorder/electrical edit, retain the old electrical
    # definition in the new order. The normal compatibility checks then
    # reject outdated definitions, instead of certifying old values as safe.
    moved_model=[copy.deepcopy(old_model[j]) for j in order] if full_permutation else None
    moved_sig=electrical_model(moved_model) if full_permutation else None
    if full_permutation and moved_sig==electrical_model(new_model):
        moved_model=copy.deepcopy(new_model)
    affected={f['id'] for f in data['fixtures'] if f['model']==old_name}

    def channel_key(key):
        prefix,sep,suffix=str(key).partition(':')
        if not prefix.isdigit(): return key
        j=int(prefix)
        if j not in remap: return None
        if isinstance(key,int): return remap[j]
        return str(remap[j])+sep+suffix

    def remap_dict(values):
        return {new_key:v for k,v in values.items() if (new_key:=channel_key(k)) is not None}

    def remap_list(values):
        return [new_key for k in values if (new_key:=channel_key(k)) is not None]

    def migrate_effect(effect):
        if not isinstance(effect,dict): return
        if effect.get('model_name')==old_name: effect['model_name']=new_name
        # Existing legacy locks without a trusted mapping stay available for
        # explicit recovery. Newly flagged effects keep all unresolved curves.
        model_known=effect.get('model')==old_sig
        if effect.get('model_review_required') and not effect.get('review_tracks'):
            return
        if not model_known and not legacy_effect_indices_match(effect,old_model):
            effect['model_review_required']=True
            return
        pending=copy.deepcopy(effect.get('review_tracks',[]))
        moved={}; kind=effect.get('kind')
        for key,track in effect.get('tracks',{}).items():
            try:
                old_index=int(key)
                if not 0<=old_index<len(old_model): raise IndexError()
                index=remap.get(old_index)
                if index is None:
                    reason='Kanalen er fjernet'
                elif old_model[old_index]['role']!=new_model[index]['role'] or not effect_channel_allowed(new_model[index],kind):
                    reason='Kanalens funksjon eller effektkategori er endret'
                else:
                    moved[str(index)]=copy.deepcopy(track)
                    continue
            except (IndexError,ValueError,TypeError,KeyError):
                reason='Ugyldig kanalreferanse'
            pending.append(effect_track_reference(old_model,key,track,reason))
        effect['model']=electrical_model(new_model)
        effect['tracks']=moved
        if pending or not moved:
            effect['model_review_required']=True
            if pending: effect['review_tracks']=pending
        else:
            effect.pop('model_review_required',None); effect.pop('review_tracks',None)

    def migrate_params(params):
        for key in EFFECT_KEYS.values(): migrate_effect(params.get(key))

    def migrate_scene(scene):
        for fid,entry in scene.items():
            if fid not in affected or entry.get('type')=='wled' or entry.get('model_review_required'): continue
            if not full_permutation or not scene_model_compatible(entry,old_model):
                # Keep the original saved data for reference; never reinterpret
                # a removed/replaced channel as a different physical channel.
                entry['model_review_required']=True
                continue
            entry['model']=copy.deepcopy(moved_model)
            state=entry['state']
            for key in ('values','raw'):
                if key in state: state[key]=remap_dict(state[key])
            if 'partial' in state: state['partial']=remap_list(state['partial'])
            migrate_params(state)

    for f in data['fixtures']:
        if f['id'] not in affected: continue
        if 'visibility' in f: f['visibility']=remap_dict(f['visibility'])
        if 'display_order' in f: f['display_order']=remap_list(f['display_order'])
    for scene in data.get('scenes',{}).values(): migrate_scene(scene)
    for preset in data.get('presets',{}).values():
        for fid,target in preset['targets'].items():
            if fid not in affected or target.get('type')=='wled' or target.get('model_review_required'): continue
            if not full_permutation or not preset_model_compatible(target,old_model):
                target['model_review_required']=True
                continue
            target['model']=copy.deepcopy(moved_sig)
            target['channel']=remap_dict(target['channel'])
            migrate_params(target['param'])
    for effect in data.get('effects',{}).values():
        if effect.get('model_name')==old_name: migrate_effect(effect)
    if snapshot is not None: migrate_scene(snapshot['scene'])

class App(ctk.CTk):
    def __init__(self):
        super().__init__(); self.title('Elektra Light Controller'); self.geometry('1200x800'); self.minsize(850,600)
        self.sequence_takeover=None; self.preset_flash={}; self.flash_keys={}; self.flash_serial=0; self.playback=None; self.play_status=None; self.flashes={}; self.dev_mode=False; self.data=load(); self.expanded_sections=set(); self.states={}; self.frames={u:bytearray(512) for u in range(1,9)}; self.selected=set(); self.monitor=None; self.monitor_window=None; self.external_monitor=None; self.external_universe=None; self.last=time.monotonic()
        self.player_source=('manual','Manuelt lysoppsett','Ingen scene eller sekvens valgt')
        self.player_card=None; self.player_cache={}
        self.api_server=None; self.api_error=''; self.api_status_cache=None; self.api_flash_cards={}
        try: self.api_config=load_config(API_CONFIG)
        except Exception as e:
            self.api_config=default_config(); self.api_error='Ugyldig API-konfigurasjon: '+str(e)
        self.web_server=None; self.web_error=''; self.web_press_versions={}; self.web_qr_prefill_supported=False
        try: self.web_config=load_web_config(WEB_CONFIG)
        except Exception as e:
            self.web_config=default_web_config(); self.web_error='Ugyldig webkonfigurasjon: '+str(e)
        self.wled_workers={}; self.wled_card_updates=[]; self.wled_status_time=0
        self.sync_wled_workers()
        self.takeover_border=ctk.CTkFrame(self,fg_color='transparent',corner_radius=0); self.takeover_border.pack(fill='both',expand=True)
        self.window_content=ctk.CTkFrame(self.takeover_border,corner_radius=0); self.window_content.pack(fill='both',expand=True,padx=5,pady=5)
        self.nav=ctk.CTkFrame(self.window_content,width=210,fg_color='#20334B'); self.nav.pack(side='left',fill='y',padx=8,pady=8)
        ctk.CTkLabel(self.nav,text='ELEKTRA\nLight Controller',font=('Arial',20,'bold')).pack(pady=12,padx=10)
        self.nav_items=ctk.CTkScrollableFrame(self.nav,width=210,height=100,fg_color='transparent')
        self.rebuild_nav()
        self.blackout_button=self.btn(self.nav,'SLÅ AV ALT',self.zero,fg_color='#a83232',height=46,font=('Arial',16,'bold')); self.blackout_button.pack_forget(); self.dmx_status=ctk.CTkLabel(self.nav,text='Kobler til uDMX ...',wraplength=185); self.dmx_status.pack(side='bottom',pady=8); self.blackout_button.pack(side='bottom',fill='x',padx=8,pady=4)
        self.api_nav_status=ctk.CTkLabel(self.nav,text='API av',wraplength=185,text_color='#a9bfd8'); self.api_nav_status.pack(side='bottom',pady=4)
        self.takeover_status=ctk.CTkLabel(self.nav,text='',wraplength=185,fg_color='#a83232',corner_radius=6)
        self.takeover_stop=ctk.CTkButton(self.nav,text='Stopp Takeover-sekvens',command=self.stop_sequence_takeover,fg_color='#826334')
        self.nav_items.pack(fill='both',expand=True,padx=2,pady=4)
        self.bind_class('ElektraSliderWheel', '<MouseWheel>', self.scroll_slider_wheel)
        self.bind_class('ElektraSliderWheel', '<Button-4>', self.scroll_slider_wheel)
        self.bind_class('ElektraSliderWheel', '<Button-5>', self.scroll_slider_wheel)
        self.bind_all('<ButtonRelease-1>',self.release_flashes,add='+'); self.bind_all('<KeyPress>',self.flash_key_press,add='+'); self.bind_all('<KeyRelease>',self.flash_key_release,add='+'); self.bind('<FocusOut>',self.check_flash_focus,add='+'); self.body=ctk.CTkFrame(self.window_content); self.body.pack(side='left',fill='both',expand=True,padx=8,pady=8); self.control(); self.after(25,self.tick)

        BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        self.iconbitmap(os.path.join(BASE_DIR, "ELC+.ico"))

        self.title('Elektra Light Controller')
        self.geometry('1200x800')
        self.minsize(850,600)
        self.dmx_output = DMXOutput(hz=25)
        self.closing = False
        self.protocol('WM_DELETE_WINDOW', self.close_app)
        self.dmx_output.start()
        if self.api_config["enabled"]:
            try: self.start_api_server()
            except Exception as e: self.api_error=str(e)
        if self.web_config['enabled']:
            try: self.start_web_server()
            except Exception as e: self.web_error=str(e)
        self.after(100,self.channel_ui_tick)

    def close_app(self):
        self.stop_effect_test()
        if self.closing: return
        self.closing = True
        self.stop_web_server(stop_sequences=False)
        self.stop_api_server(stop_sequences=False)
        self.release_flashes()
        self.stop_playback()
        self.dmx_output.stop()
        for worker in self.wled_workers.values(): worker.stop()
        self.dmx_status.configure(text='Stopper DMX ...')
        self.wait_for_dmx()

    def wait_for_dmx(self):
        if self.dmx_output.is_alive():
            self.after(50, self.wait_for_dmx)
        else:
            self.destroy()

    
    
    def rebuild_nav(self):
        for w in self.nav_items.winfo_children(): w.destroy()
        items=[('Lysstyring',self.control),('Scener',self.scenes_page),('Sekvenser',self.show_page)]
        if self.dev_mode:
            items += [('Makroer',self.presets_page),('Bevegelseseffekter',lambda:self.effects_page('Bevegelse')),('Lyseffekter',lambda:self.effects_page('Lys')),('Armaturer',self.fixtures),('Armaturmodeller',self.models),('DMX-adresser',self.dmx_addresses),('Kanalstyring',self.channel_page),('DMX Monitor',self.monitor_page),('Innstillinger',self.settings)]
        for name,fn in items:
            self.btn(self.nav_items,name,fn,height=42,font=('Arial',15,'bold'),fg_color='#405f83',hover_color='#537ba5',border_width=1,border_color='#7894b5',anchor='w')
        self.btn(self.nav_items,'Deaktiver Dev-mode' if self.dev_mode else 'Aktiver Dev-mode',self.toggle_dev,height=34,font=('Arial',13,'bold'),fg_color='#826334' if self.dev_mode else '#344e6c')
    def toggle_dev(self):
        self.dev_mode=not self.dev_mode
        if not self.dev_mode: self.close_monitor_window()
        self.rebuild_nav(); self.control()
    def compact_grid(self,p):
        grid=ctk.CTkFrame(p,fg_color='transparent'); grid.pack(fill='x',pady=8)
        cards=[]
        def reflow(event=None):
            cols=max(1,grid.winfo_width()//220)
            for i,card in enumerate(cards):
                card.grid(row=i//cols,column=i%cols,sticky='nw',padx=5,pady=5)
        grid.bind('<Configure>',reflow,add='+')
        def add_card():
            card=ctk.CTkFrame(grid,width=210,fg_color='#20334B')
            cards.append(card); reflow(); return card
        return add_card
    def panel_indices(self,collection,index):
        if collection=='scenes':
            names=list(self.data['scenes'])
            if not 0<=index<len(names): return []
            fid=scene_folder_id(self.data,names[index])
            return [i for i,name in enumerate(names) if scene_folder_id(self.data,name)==fid]
        if collection!='show_buttons':
            return list(range(len(self.data[collection])))
        buttons=self.data['show_buttons']
        if not 0<=index<len(buttons): return []
        is_preset='preset' in buttons[index]
        if is_preset: return [i for i,b in enumerate(buttons) if 'preset' in b]
        fid=buttons[index].get('sequence_folder')
        return [i for i,b in enumerate(buttons) if 'preset' not in b and b.get('sequence_folder')==fid]
    def move_panel_item(self, collection, index, delta):
        if not self.require_dev(): return
        indices=self.panel_indices(collection,index)
        if index not in indices: return
        position=indices.index(index)+delta
        if not 0<=position<len(indices): return
        target=indices[position]
        d=copy.deepcopy(self.data)
        items=list(d[collection].items()) if collection=='scenes' else d[collection]
        items[index],items[target]=items[target],items[index]
        if collection=='scenes': d[collection]=dict(items)
        try: self.save(d,reset=False)
        except Exception as e: return self.error(e)
        if collection=='scenes' or (collection=='show_buttons' and 'preset' in d[collection][target]): self.scenes_page()
        else: self.show_page()
    def panel_order_controls(self, card, collection, index):
        if not self.dev_mode: return
        indices=self.panel_indices(collection,index)
        if index not in indices: return
        position=indices.index(index)
        row=ctk.CTkFrame(card,fg_color='transparent'); row.pack(fill='x',padx=8,pady=4)
        for text,delta in [('←',-1),('→',1)]:
            ctk.CTkButton(row,text=text,width=45,height=28,
                state='normal' if 0<=position+delta<len(indices) else 'disabled',
                command=lambda delta=delta:self.move_panel_item(collection,index,delta)).pack(side='left',expand=True,fill='x',padx=2)
    def require_dev(self):
        if self.dev_mode: return True
        self.error('Aktiver Dev-mode under Innstillinger først.')
        return False
    def btn(self,p,t,fn,**kw):
        if getattr(self,"large_editor_buttons",False):
            kw.setdefault("height",40); kw.setdefault("font",("Arial",15))
        b=ctk.CTkButton(p,text=t,command=fn,**kw); b.pack(fill='x',padx=8,pady=4); return b
    def page(self,title,scroll=True):
        self.stop_effect_test()
        self.current_page=title; self.channel_rows=[]
        self.play_status=None
        self.large_editor_buttons=title in ("Armaturmodeller","Armaturer","Opprett armaturmodell","Rediger armaturmodell","Legg til armatur","Rediger armatur","Legg til WLED-armatur","Rediger WLED-armatur"); self.release_flashes(include_api=False); self.flash_keys={}; self.api_flash_cards={}; self.monitor=None; self.previews={}; self.control_refresh=[]; self.wled_card_updates=[]; self.preview_cache={}
        for w in self.body.winfo_children():
            if w is getattr(self,"channel_cache",None) or w is getattr(self,"control_cache",None) or w is self.player_card: w.pack_forget()
            else: w.destroy()
        ctk.CTkLabel(self.body,text=title,font=('Arial',26,'bold')).pack(anchor='w',padx=20,pady=(12,6))
        if title in ('Lysstyring','Scener','Sekvenser'): self.show_player()
        if not scroll: return
        p=ctk.CTkScrollableFrame(self.body); p.pack(fill='both',expand=True,padx=10,pady=10); self.scroll_page=p; return p
    def save(self,d,reset=True):
        if not self.dev_mode: raise PermissionError("Dev-mode kreves for å endre konfigurasjon")
        validate(d['models'],d['fixtures']); validate_wled_devices(d); validate_scene_layout(d); validate_sequence_layout(d); tmp=DATA.with_suffix('.tmp'); tmp.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(DATA); self.data=d
        self.sync_wled_workers()
        if reset:
            cache=getattr(self,"channel_cache",None)
            if cache is not None: cache.destroy(); self.channel_cache=None; self.channel_rows=[]
        if reset:
            self.stop_sequence_takeover(); self.release_flashes(); self.stop_playback()
            self.states={k:v for k,v in self.states.items() if isinstance(k,str)}; self.selected.clear()
            self.player_source=('manual','Manuelt lysoppsett','Armaturkonfigurasjon endret')
    def error(self,e): messagebox.showerror('Feil',str(e),parent=self)
    def entry(self,p,label,value=''):
        ctk.CTkLabel(p,text=label).pack(anchor='w',padx=8); e=ctk.CTkEntry(p); e.insert(0,str(value)); e.pack(fill='x',padx=8,pady=3); return e
    def models(self):
        if not self.require_dev(): return
        p=self.page('Armaturmodeller'); self.btn(p,'+ Opprett armaturmodell',lambda:self.model_editor())
        for n,ch in self.data['models'].items(): self.btn(p,f'{n} – {len(ch)} kanaler',lambda n=n:self.model_editor(n))
    def model_editor(self,old=None):
        if not self.require_dev(): return
        p=self.page('Opprett armaturmodell' if old is None else 'Rediger armaturmodell'); name=self.entry(p,'Modellnavn',old or ''); rows=[]; area=ctk.CTkFrame(p,fg_color='transparent'); area.pack(fill='x',pady=8)
        ctk.CTkLabel(area,text='DMX-kanaler · bruk pilene for å endre kanalrekkefølge',font=('Arial',15,'bold')).pack(anchor='w',padx=8,pady=(0,4))
        groups=copy.deepcopy(self.data.get('model_groups',{}).get(old,[])); placements=[]
        group_area=ctk.CTkFrame(p); group_area.pack(fill='x',before=area,pady=6)
        def locations(): return VIS+[g['name'] for g in groups]
        def refresh_groups():
            for opt in placements:
                if opt.winfo_exists(): opt.configure(values=locations())
            for w in group_area.winfo_children(): w.destroy()
            ctk.CTkLabel(group_area,text='Menyer og grupper').pack(anchor='w')
            for g in groups:
                row=ctk.CTkFrame(group_area); row.pack(fill='x')
                e=ctk.CTkEntry(row); e.insert(0,g['name']); e.pack(side='left',fill='x',expand=True)
                def rename(g=g,e=e):
                    n=e.get().strip(); oldname=g['name']
                    if not n or n in VIS or any(x is not g and x['name']==n for x in groups): return self.error('Velg et unikt menynavn')
                    g['name']=n
                    for opt in placements:
                        if opt.winfo_exists() and opt.get()==oldname: opt.set(n)
                    refresh_groups()
                ctk.CTkButton(row,text='Endre navn',width=90,command=rename).pack(side='left')
                var=tk.BooleanVar(value=g.get('open',False)); ctk.CTkCheckBox(row,text='Åpen',variable=var,command=lambda g=g,v=var:g.update(open=v.get())).pack(side='left')
                def move(g,delta):
                    i=groups.index(g); j=i+delta
                    if 0<=j<len(groups): groups[i],groups[j]=groups[j],groups[i]; refresh_groups()
                for t,d in [('↑',-1),('↓',1)]: ctk.CTkButton(row,text=t,width=28,command=lambda g=g,d=d:move(g,d)).pack(side='left')
                def delete(g=g):
                    groups.remove(g)
                    for opt in placements:
                        if opt.winfo_exists() and opt.get()==g['name']: opt.set('Sammenleggbar')
                    refresh_groups()
                ctk.CTkButton(row,text='−',width=28,command=delete).pack(side='left')
            def add_group():
                n=1
                while 'Meny '+str(n) in locations(): n+=1
                groups.append(dict(name='Meny '+str(n),id=uuid.uuid4().hex,open=False)); refresh_groups()
            self.btn(group_area,'+ Opprett meny',add_group)
        refresh_groups()
        def refresh_channels():
            for item in rows: item[8].pack_forget()
            for i,item in enumerate(rows):
                item[8].pack(fill='x',padx=4,pady=10)
                item[3].configure(text=f'Kanal {i+1}')
                item[9].configure(state='normal' if i>0 else 'disabled')
                item[10].configure(state='normal' if i+1<len(rows) else 'disabled')
        def move_channel(item,delta):
            i=rows.index(item); j=i+delta
            if 0<=j<len(rows):
                rows[i],rows[j]=rows[j],rows[i]
                refresh_channels()
        def add(c=None,original=None):
            c=c or {'role':'Ubrukt','min':0,'max':255,'off':0,'choices':''}
            card=ctk.CTkFrame(area,fg_color='#20334B',corner_radius=10,border_width=1,border_color='#405675')
            header=ctk.CTkFrame(card,fg_color='transparent'); header.pack(fill='x',padx=12,pady=(10,4))
            lab=ctk.CTkLabel(header,text=f'Kanal {len(rows)+1}',font=('Arial',19,'bold')); lab.pack(side='left')
            r=ctk.CTkFrame(card,fg_color='transparent')
            ctk.CTkLabel(card,text='Funksjon | Kanalnavn | Min | Maks | Av-verdi | Valg | Effektkategori',text_color='#a9bfd8').pack(anchor='w',padx=12)
            r.pack(fill='x',padx=10,pady=(2,8))
            role=ctk.CTkOptionMenu(r,values=ROLES,width=145); role.set(c['role']); role.pack(side='left'); es=[]
            channel_label=ctk.CTkEntry(r,width=125,placeholder_text='Kanalnavn'); channel_label.insert(0,c.get('name','')); channel_label.pack(side='left',padx=3)
            for key,width in [('min',45),('max',45),('off',45),('choices',150)]:
                e=ctk.CTkEntry(r,width=width); e.insert(0,str(c.get(key,''))); e.pack(side='left',padx=3,fill='x',expand=key=='choices'); es.append(e)
            extra=ctk.CTkFrame(card); extra.pack(fill='x',padx=10,pady=(0,10)); widgets=[]
            def add_control(ctrl=None):
                ctrl=ctrl or {}; wrapper=ctk.CTkFrame(extra); wrapper.pack(fill='x',pady=2); line=ctk.CTkFrame(wrapper); line.pack(fill='x')
                kind=ctk.CTkOptionMenu(line,values=['Slider','Verdi-knapp','Tallfelt','Toggle','Flash','Nedtrekksmeny','Skjult'],width=125); kind.set('Verdi-knapp' if ctrl.get('control','Verdi')=='Verdi' else ctrl['control']); kind.pack(side='left')
                fields=[]
                for key,default,width in [('label','',110),('button_off',c['off'],55),('button_on',c['max'],55),('color','#344e6c',85)]:
                    e=ctk.CTkEntry(line,width=width,placeholder_text=key); e.insert(0,str(ctrl.get(key,default))); e.pack(side='left',padx=2); fields.append(e)
                color_entry=fields[-1]
                def pick_color():
                    initial=color_entry.get().strip()
                    try: self.winfo_rgb(initial)
                    except tk.TclError: initial='#344e6c'
                    _, chosen=colorchooser.askcolor(color=initial,parent=self,title='Velg knappens farge')
                    if chosen:
                        color_entry.delete(0,'end'); color_entry.insert(0,chosen); update_swatch()
                swatch=ctk.CTkButton(line,text='Velg',width=52,height=34,command=pick_color)
                swatch.pack(side='left',padx=2)
                def update_swatch(event=None):
                    value=color_entry.get().strip()
                    if len(value)==7 and value.startswith('#'):
                        try:
                            rgb=[int(value[k:k+2],16) for k in (1,3,5)]
                            swatch.configure(fg_color=value,text_color='#000000' if sum(a*b for a,b in zip(rgb,(.299,.587,.114)))>145 else '#ffffff')
                        except ValueError: pass
                color_entry.bind('<KeyRelease>',update_swatch); update_swatch()
                restore=tk.BooleanVar(value=ctrl.get('restore',True)); ctk.CTkCheckBox(line,text='Gjenopprett',variable=restore,width=100).pack(side='left')
                vis=ctk.CTkOptionMenu(line,values=locations(),width=125); placements.append(vis); vis.set(ctrl.get('visibility','Sammenleggbar')); vis.pack(side='left')
                options=ctk.CTkFrame(wrapper); option_rows=[]
                def add_option(n='',v=0):
                    row=ctk.CTkFrame(options); row.pack(fill='x'); a=ctk.CTkEntry(row,placeholder_text='Navn'); a.insert(0,n); a.pack(side='left',fill='x',expand=True); b=ctk.CTkEntry(row,width=80); b.insert(0,str(v)); b.pack(side='left'); item=(a,b); option_rows.append(item)
                    ctk.CTkButton(row,text='−',width=28,command=lambda:(option_rows.remove(item),row.destroy())).pack(side='left')
                self.btn(options,'+ Legg til alternativ',add_option)
                for n,v in parse_choices(ctrl.get('choices',c.get('choices',''))).items(): add_option(n,v)
                def show_options(mode):
                    if mode=='Nedtrekksmeny': options.pack(fill='x')
                    else: options.pack_forget()
                kind.configure(command=show_options); show_options(kind.get())
                item=(wrapper,kind,fields,restore,vis,ctrl.get('id',uuid.uuid4().hex),option_rows); widgets.append(item)
                def delete(): widgets.remove(item); wrapper.destroy()
                ctk.CTkButton(line,text='−',width=28,command=delete).pack(side='right')
            ctk.CTkLabel(extra,text='Kontrolltype | Navn | Av/slipp | På/verdi | Farge | Flash | Synlighet').pack(anchor='w')
            for ctrl in controls(c): add_control(ctrl)
            self.btn(extra,'+ Legg til kontroll',add_control)
            cat=ctk.CTkOptionMenu(r,values=['Bevegelse','Lys','Ingen'],width=100); cat.set(category(c)); cat.pack(side='left')
            def remove():
                rows.remove(item); card.destroy(); refresh_channels()
            ctk.CTkButton(header,text='Slett kanal',width=90,height=32,fg_color='#a83232',command=remove).pack(side='right',padx=(8,0))
            down=ctk.CTkButton(header,text='↓',width=42,height=32,command=lambda:move_channel(item,1)); down.pack(side='right',padx=3)
            up=ctk.CTkButton(header,text='↑',width=42,height=32,command=lambda:move_channel(item,-1)); up.pack(side='right',padx=3)
            item=(r,role,es,lab,extra,widgets,cat,channel_label,card,up,down,original); rows.append(item)
            card.pack(fill='x',padx=4,pady=10)
            if len(rows)>1: rows[-2][10].configure(state='normal')
            up.configure(state='normal' if len(rows)>1 else 'disabled')
            down.configure(state='disabled')
        for j,c in enumerate(self.data['models'].get(old,[])): add(c,j)
        if old is None:
            for role in ['Pan','Tilt','Dimmer']:
                add(dict(role=role,min=0,max=255,off=0,choices=''))
        self.btn(p,'+ Legg til DMX-kanal',add)
        def save():
            try:
                n=name.get().strip(); assert n and rows and len(rows)<=512,'Oppgi navn og 1–512 kanaler'; assert n==old or n not in self.data['models'],'Modellnavnet finnes allerede'; channels=[]
                for _,role,es,_,extra,widgets,cat,channel_label,*_ in rows:
                    lo,hi,off=map(lambda e:int(e.get()),es[:3]); assert 0<=lo<=hi<=255 and 0<=off<=255,'Ugyldig kanalverdi'; choices=es[3].get(); parse_choices(choices); channel=dict(role=role.get(),min=lo,max=hi,off=off,choices=choices,controls=[])
                    channel['effect_category']=cat.get(); channel['name']=channel_label.get().strip()
                    for _,kind,fields,restore,visibility,ident,option_rows in widgets:
                        mode=kind.get(); mode='Verdi' if mode=='Verdi-knapp' else mode; color=fields[3].get().strip() or '#344e6c'; self.winfo_rgb(color)
                        ctrl=dict(id=ident,control=mode,label=fields[0].get().strip(),visibility=visibility.get(),color=color,restore=restore.get())
                        if mode in ('Verdi','Toggle','Flash'):
                            a,b=int(fields[1].get()),int(fields[2].get()); assert 0<=a<=255 and 0<=b<=255,'Ugyldig knappverdi'; ctrl.update(button_off=a,button_on=b)
                        if mode=='Nedtrekksmeny':
                            pairs=[(a.get().strip(),int(b.get())) for a,b in option_rows]; assert pairs and all(n and ':' not in n and ';' not in n and 0<=v<=255 for n,v in pairs),'Ugyldige alternativer'; assert len(dict(pairs))==len(pairs),'Duplikatnavn'; ctrl['choices']=';'.join(f'{n}:{v}' for n,v in pairs)
                        channel['controls'].append(ctrl)
                    channels.append(channel)
                assert all(sum(c['role']==r for c in channels)<=1 for r in ('Pan','Tilt','Pan Fine','Tilt Fine')),'Maks én kanal per motorfunksjon'
                d=copy.deepcopy(self.data); snapshot=None
                old_model=d['models'].get(old,[])
                order=[item[11] for item in rows]
                pure_order=len(order)==len(old_model) and None not in order and set(order)==set(range(len(old_model)))
                reordered=old is not None and order!=list(range(len(old_model)))
                migrate=old is not None and (reordered or n!=old or electrical_model(old_model)!=electrical_model(channels) or [category(c) for c in old_model]!=[category(c) for c in channels])
                if reordered:
                    only_reordered=pure_order and all(electrical_model([old_model[j]])==electrical_model([channels[i]]) and category(old_model[j])==category(channels[i]) for i,j in enumerate(order))
                    if only_reordered:
                        prompt='Dette endrer DMX-kanalnumrene. Kanalreferanser i kompatible scener, makroer og effekter flyttes tilsvarende.'
                    else:
                        prompt='DMX-kanalene endres. Custom-effekter følger kanalene som beholdes. Bare kurver på fjernede eller endrede kanalfunksjoner må knyttes til en kanal på nytt. Scener og makroer med inkompatible kanaloppsett må fortsatt gjennomgås.'
                    if not messagebox.askyesno('Endre DMX-kanaler',prompt+'\n\nKontroller at den nye rekkefølgen stemmer med armaturens DMX-tabell. Fortsette?',parent=self): return
                if migrate:
                    if SHOW_SNAPSHOT.exists(): snapshot=json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8'))
                    remap_model_channels(d,old,n,old_model,channels,order,snapshot)
                d['models'].pop(old,None); d['models'][n]=channels; d.setdefault('model_groups',{}).pop(old,None); d['model_groups'][n]=groups
                for f in d['fixtures']:
                    if f['model']==old:f['model']=n
                self.save(d)
                if migrate and snapshot is not None:
                    try: write_project_json(SHOW_SNAPSHOT,snapshot)
                    except Exception as e: self.error('Modellen er lagret, men det lagrede showoppsettet kunne ikke oppdateres. Lagre et nytt oppsett. '+str(e))
                self.models()
            except Exception as e:self.error(e)
        self.btn(p,'Lagre modell',save)
        if old:
            def delete():
                if not self.require_dev(): return
                if any(f['model']==old for f in self.data['fixtures']):return self.error('Modellen er i bruk')
                d=json.loads(json.dumps(self.data)); del d['models'][old]; self.save(d); self.models()
            self.btn(p,'Slett modell',delete,fg_color='#a83232')
    def wled_status_color(self,info):
        if info.get('identity') in ('mismatch','no_mac'): return '#ff7777'
        return '#80d6a3' if info.get('online') else '#ffbd65'

    def wled_blocked(self,device,info):
        return not device.get('mac') or info.get('identity') in ('mismatch','no_mac','unverified')

    def fixtures(self):
        if not self.require_dev(): return
        p=self.page('Armaturer')
        fixtures=self.data['fixtures']; devices=self.data.get('wled_devices',[])
        # Two clearly separated sections with responsive cards.
        def section(title,count,add_label,add_command):
            header=ctk.CTkFrame(p,fg_color='transparent')
            header.pack(fill='x',padx=6,pady=(12,4))
            ctk.CTkLabel(header,text=f'{title}  ({count})',font=('Arial',20,'bold')).pack(side='left',padx=4)
            ctk.CTkButton(header,text=add_label,command=add_command,height=38,width=150,fg_color='#28734e').pack(side='right',padx=4)
            grid=ctk.CTkFrame(p,fg_color='transparent'); grid.pack(fill='x',padx=6,pady=(0,12))
            cards=[]; layout=[0]
            def reflow(event=None):
                cols=max(1,min(3,grid.winfo_width()//278))
                if layout[0]==cols: return
                layout[0]=cols
                for col in range(3): grid.grid_columnconfigure(col,weight=1 if col<cols else 0,uniform='armatur' if col<cols else '')
                for i,card in enumerate(cards):
                    card.grid(row=i//cols,column=i%cols,sticky='nsew',padx=5,pady=5)
            def add_card():
                card=ctk.CTkFrame(grid,fg_color='#20334B',corner_radius=10,border_width=1,border_color='#405675')
                cards.append(card); return card
            def finish():
                if not cards: ctk.CTkLabel(grid,text='Ingen armaturer lagt til',text_color='#a9bfd8').pack(anchor='w',padx=10,pady=8)
                else:
                    grid.bind('<Configure>',reflow,add='+'); reflow()
            return add_card,finish
        add,finish=section('DMX-armaturer',len(fixtures),'+ Legg til DMX',lambda:self.fixture_editor())
        for i,f in enumerate(fixtures):
            card=add()
            ctk.CTkLabel(card,text=f['name'],font=('Arial',18,'bold'),anchor='w',wraplength=235).pack(fill='x',padx=12,pady=(12,2))
            ctk.CTkLabel(card,text=f['model'],text_color='#a9bfd8',wraplength=235,justify='left').pack(anchor='w',padx=12)
            count=len(self.data['models'][f['model']]); end=f['address']+count-1
            ctk.CTkLabel(card,text=f"Univers {f['universe']}  ·  DMX {f['address']:03}–{end:03}",font=('Arial',14,'bold')).pack(anchor='w',padx=12,pady=(5,0))
            ctk.CTkLabel(card,text=f'{count} kanaler',text_color='#a9bfd8').pack(anchor='w',padx=12,pady=(0,6))
            actions=ctk.CTkFrame(card,fg_color='transparent'); actions.pack(fill='x',padx=10,pady=(2,10))
            ctk.CTkButton(actions,text='Rediger',command=lambda i=i:self.fixture_editor(i),height=36,width=90).pack(side='left',fill='x',expand=True,padx=(0,3))
            ctk.CTkButton(actions,text='Synlighet',command=lambda i=i:self.visibility_editor(i),height=36,width=90,fg_color='#344e6c').pack(side='left',fill='x',expand=True,padx=(3,0))
        finish()
        add,finish=section('WLED-armaturer',len(devices),'+ Legg til WLED',self.wled_editor)
        for device in devices:
            card=add()
            ctk.CTkLabel(card,text=device['name'],font=('Arial',18,'bold'),anchor='w',wraplength=235).pack(fill='x',padx=12,pady=(12,2))
            ctk.CTkLabel(card,text=device['host'],text_color='#a9bfd8',wraplength=235).pack(anchor='w',padx=12)
            ctk.CTkLabel(card,text='MAC: '+format_mac(device.get('mac')),text_color='#a9bfd8',font=('Arial',12)).pack(anchor='w',padx=12)
            status=ctk.CTkLabel(card,text='Kobler til …',font=('Arial',14,'bold'),wraplength=235,justify='left')
            status.pack(anchor='w',padx=12,pady=(6,0))
            detail=ctk.CTkLabel(card,text='',font=('Arial',12),text_color='#a9bfd8',wraplength=235,justify='left')
            detail.pack(anchor='w',padx=12,pady=(0,6))
            self.btn(card,'Rediger / bekreft MAC' if not device.get('mac') else 'Rediger',lambda ident=device['id']:self.wled_editor(ident),height=36)
            def update(device=device,status=status,detail=detail,cache=[None]):
                info=self.wled_workers[wled_key(device)].status()
                seen=info.get('observed_mac'); state=info.get('state')
                if info.get('identity')=='mismatch':
                    desc='Funnet: '+format_mac(seen)
                elif not device.get('mac') and seen:
                    desc='Funnet: '+format_mac(seen)
                    if info.get('device_name'): desc+=' · '+info['device_name']
                elif state is not None:
                    desc=f"{len(state.get('seg',[]))} segmenter"
                else: desc=''
                value=(info['message'],self.wled_status_color(info),desc)
                if value!=cache[0]:
                    status.configure(text=value[0],text_color=value[1]); detail.configure(text=value[2]); cache[0]=value
            self.wled_card_updates.append(update); update()
        finish()

    def sync_wled_workers(self):
        devices={wled_key(d):d for d in self.data.get('wled_devices',[])}
        for key,worker in list(self.wled_workers.items()):
            device=devices.get(key)
            expected=device.get('mac') if device else None
            if device is None or worker.host!=device['host'] or worker.expected_mac!=expected:
                worker.stop(); del self.wled_workers[key]
                # An IP change on the same verified physical device preserves the desired
                # logical state. A changed/unconfirmed identity must never inherit it.
                if device is None or not expected or worker.expected_mac!=expected:
                    self.states.pop(key,None)
        for key,device in devices.items():
            if key not in self.wled_workers:
                worker=WLEDOutput(device['host'],expected_mac=device.get('mac')); self.wled_workers[key]=worker; worker.start()

    def wled_editor(self,ident=None):
        if not self.require_dev(): return
        device=next((d for d in self.data.get('wled_devices',[]) if d['id']==ident),{})
        p=self.page('Rediger WLED-armatur' if device else 'Legg til WLED-armatur')
        name=self.entry(p,'Navn',device.get('name',''))
        host=self.entry(p,'IP-adresse eller vertsnavn',device.get('host',''))
        mac=self.entry(p,'Forventet MAC-adresse',format_mac(device['mac']) if device.get('mac') else '')
        ctk.CTkLabel(p,text='MAC identifiserer den fysiske ESP32-en. Behold MAC når IP-adressen endres. Uten bekreftet MAC sendes ingen lyskommandoer.',wraplength=620,justify='left').pack(anchor='w',padx=8,pady=6)
        if device:
            key=wled_key(device); worker=self.wled_workers[key]
            ident_box=ctk.CTkFrame(p,fg_color='#20334B'); ident_box.pack(fill='x',padx=8,pady=8)
            ctk.CTkLabel(ident_box,text='Enhet funnet på lagret adresse',font=('Arial',16,'bold')).pack(anchor='w',padx=10,pady=(8,2))
            detected=ctk.CTkLabel(ident_box,text='',wraplength=600,justify='left'); detected.pack(anchor='w',padx=10,pady=4)
            def use_detected():
                try:
                    if normalize_host(host.get())!=device['host']:
                        raise ValueError('Lagre den nye IP-adressen først, eller skriv inn kjent MAC manuelt.')
                    info=worker.status(); observed=info.get('observed_mac')
                    if not observed: raise ValueError('Ingen MAC funnet på den lagrede adressen ennå.')
                    mac.delete(0,'end'); mac.insert(0,format_mac(observed))
                except Exception as e: self.error(e)
            use_button=self.btn(ident_box,'Bruk funnet MAC',use_detected,fg_color='#344e6c')
            cache=[None]
            def update():
                info=worker.status(); seen=info.get('observed_mac')
                msg=info['message']
                if seen:
                    msg+='\n'+(info.get('device_name') or 'WLED')+' · '+format_mac(seen)
                value=(msg,self.wled_status_color(info),bool(seen))
                if value!=cache[0]:
                    detected.configure(text=value[0],text_color=value[1]); use_button.configure(state='normal' if value[2] else 'disabled'); cache[0]=value
            self.wled_card_updates.append(update); update()
        else:
            ctk.CTkLabel(p,text='Du kan lagre uten MAC og bekrefte enheten etter at den er funnet. Kontroller at det er riktig ESP32 før du godkjenner den.',wraplength=620,justify='left').pack(anchor='w',padx=8,pady=6)
        def save():
            try:
                n=name.get().strip()
                if not n: raise ValueError('Oppgi navn')
                addr=normalize_host(host.get()); expected=normalize_mac(mac.get()) if mac.get().strip() else None
                previous=device.get('mac')
                if expected!=previous:
                    if previous:
                        question='Å endre eller fjerne MAC innebærer at dette armaturet kan knyttes til en annen fysisk enhet. Eksisterende scener og makroer beholder armatur-ID-en. Fortsette?'
                    else:
                        question=f'Bekreft at {format_mac(expected)} tilhører riktig ESP32 ({n}). Sammenlign med MAC-adressen i WLED eller ruteren før du godkjenner.'
                    if not messagebox.askyesno('Bekreft fysisk WLED-enhet',question,parent=self): return
                d=copy.deepcopy(self.data); devices=d.setdefault('wled_devices',[])
                new=dict(id=ident or uuid.uuid4().hex,name=n,host=addr)
                if expected: new['mac']=expected
                if device: devices[devices.index(device)]=new
                else: devices.append(new)
                self.stop_sequence_takeover(); self.stop_playback(restore=True); self.release_flashes()
                self.save(d,reset=False); self.fixtures()
            except Exception as e: self.error(e)
        self.btn(p,'Lagre WLED-armatur',save,fg_color='#28734e')
        if device:
            def delete():
                if not messagebox.askyesno('Slett WLED-armatur','Fjerne armaturet fra ELC+? WLED-enheten beholder sitt siste lysoppsett.',parent=self): return
                d=copy.deepcopy(self.data); d['wled_devices']=[x for x in d['wled_devices'] if x['id']!=ident]
                try:
                    self.stop_sequence_takeover(); self.stop_playback(restore=True); self.release_flashes()
                    self.save(d,reset=False); self.fixtures()
                except Exception as e: self.error(e)
            self.btn(p,'Slett WLED-armatur',delete,fg_color='#a83232')

    def update_wled(self):
        # All worker communication is asynchronous; this method runs in Tk's thread.
        now=time.monotonic()
        refresh=now>=self.wled_status_time
        if refresh: self.wled_status_time=now+.3
        for key,worker in self.wled_workers.items():
            if refresh:
                info=worker.status(); actual=info.get('state')
                if actual is not None and info.get('identity')=='verified':
                    if key not in self.states:
                        self.states[key]=actual
                    elif 'seg' not in self.states[key]:
                        self.states[key]={**actual,**self.states[key]}
            active=self.sequence_takeover['states'] if self.sequence_takeover is not None else self.states
            state=active.get(key,self.states.get(key))
            if self.sequence_takeover is None:
                state=self.effective_wled_state(key,state)
            worker.publish(state)

    def effective_wled_state(self,key,state):
        # Exactly as DMX Flash: priority wins per parameter, then last press at equal priority.
        # Never write the overlay back to the manual state.
        for flash in sorted(self.preset_flash.values(),key=lambda x:(x['level'],x['serial'])):
            values=flash.get('wled_targets',{}).get(key)
            if not values: continue
            try: state=apply_wled_values(state,values)
            except (ValueError,KeyError,TypeError): continue
        return state

    def wled_change(self,key,change):
        device=next((d for d in self.data.get('wled_devices',[]) if wled_key(d)==key),None)
        if device is None or self.wled_blocked(device,self.wled_workers[key].status()): return
        if key not in self.states or 'seg' not in self.states[key]: return
        self.stop_playback()
        change(self.states[key]); self.mark_player_manual()

    def wled_card(self,card,device):
        key=wled_key(device); worker=self.wled_workers[key]
        ctk.CTkLabel(card,text=device['name'],font=('Arial',18,'bold'),wraplength=240).pack(anchor='w',padx=12,pady=(10,2))
        ctk.CTkLabel(card,text='WLED · '+device['host'],text_color='#a9bfd8',wraplength=245).pack(anchor='w',padx=12)
        status=ctk.CTkLabel(card,text='Kobler til …'); status.pack(anchor='w',padx=12)
        body=ctk.CTkFrame(card,fg_color='transparent'); body.pack(fill='x',padx=4,pady=(0,8))
        selected=[None]; signature=[None]; status_cache=[None]; bindings=[]
        def render():
            # Only called for a different segment, identity or segment structure.
            bindings.clear()
            for widget in body.winfo_children(): widget.destroy()
            state=self.states.get(key); info=worker.status()
            if self.wled_blocked(device,info):
                ctk.CTkLabel(body,text='Styring blokkert',text_color='#ff7777',font=('Arial',15,'bold')).pack(padx=8,pady=(5,2))
                reason='MAC må bekreftes under Armaturer i Dev-mode.' if not device.get('mac') else 'Kontroller IP og MAC under Armaturer.'
                ctk.CTkLabel(body,text=reason,wraplength=230,justify='left').pack(padx=8,pady=(0,7))
                if info.get('identity')=='mismatch':
                    ctk.CTkLabel(body,text='Funnet: '+format_mac(info.get('observed_mac')),wraplength=230,text_color='#ff7777').pack(padx=8,pady=(0,6))
                return
            if state is None or 'seg' not in state:
                ctk.CTkLabel(body,text='Venter på lysoppsett fra WLED',wraplength=240).pack(padx=8,pady=8); return
            def current_state(): return self.states[key]
            def change(attr,val):
                self.wled_change(key,lambda st:st.__setitem__(attr,val))
            def power():
                change('on',not current_state()['on'])
            def power_style(button,value,on,off):
                button.configure(text=on if value else off,fg_color='#28734e' if value else '#344e6c')
            power_button=self.btn(body,'WLED',power)
            self.watch_control(lambda:current_state()['on'],lambda v:power_style(power_button,v,'WLED PÅ','WLED AV'),bindings)
            refresh=self.slider(body,'Lysstyrke',1,255,state['bri'],lambda v:change('bri',v))
            bindings.append(lambda refresh=refresh:refresh(current_state()['bri']))
            segments={str(seg['id']):seg for seg in state['seg']}
            if not segments:
                ctk.CTkLabel(body,text='Ingen aktive WLED-segmenter').pack(pady=4); return
            if selected[0] not in segments: selected[0]=next(iter(segments))
            segment_options={wled_segment_label(sid,info):sid for sid in segments}
            def select_segment(value):
                selected[0]=segment_options[value]; render()
            if len(segments)>1:
                ctk.CTkLabel(body,text='Segment').pack(anchor='w',padx=8)
                menu=ctk.CTkOptionMenu(body,values=list(segment_options),command=select_segment)
                menu.set(wled_segment_label(selected[0],info)); menu.pack(fill='x',padx=8,pady=3)
            else:
                ctk.CTkLabel(body,text=wled_segment_label(selected[0],info)).pack(anchor='w',padx=8,pady=(3,2))
            sid=selected[0]
            def current_segment():
                return next((item for item in self.states.get(key,{}).get('seg',[]) if str(item['id'])==sid),None)
            seg=segments[sid]
            def seg_change(attr,val):
                def apply(st):
                    for item in st['seg']:
                        if str(item['id'])==sid: item[attr]=val; break
                self.wled_change(key,apply)
            def seg_power():
                current=current_segment()
                if current is not None: seg_change('on',not current['on'])
            if len(segments)>1:
                button=self.btn(body,'Segment',seg_power)
                self.watch_control(lambda:current_segment()['on'],lambda v:power_style(button,v,'Segment på','Segment av'),bindings)
                refresh=self.slider(body,'Segmentlysstyrke',1,255,seg['bri'],lambda v:seg_change('bri',v))
                bindings.append(lambda refresh=refresh:refresh(current_segment()['bri']))
            def pick_color(slot):
                current=current_segment()
                if current is None: return
                rgb=current['col'][slot][:3]
                _,chosen=colorchooser.askcolor(color='#%02x%02x%02x'%tuple(rgb),parent=self,title='Velg WLED-farge')
                if chosen:
                    # A scene may have changed the state while the color dialog was open.
                    current=current_segment()
                    if current is None: return
                    colors=copy.deepcopy(current['col'])
                    colors[slot]=[int(chosen[i:i+2],16) for i in (1,3,5)]+colors[slot][3:]
                    seg_change('col',colors)
            def color_button(parent,slot,label):
                button=self.btn(parent,label,lambda:pick_color(slot))
                def update_color(rgb):
                    hexcolor='#%02x%02x%02x'%tuple(rgb)
                    button.configure(text=label+' · '+hexcolor.upper(),fg_color=hexcolor,text_color='#101010' if sum(rgb)>480 else '#ffffff')
                self.watch_control(lambda:tuple(current_segment()['col'][slot][:3]),update_color,bindings)
            color_button(body,0,'Farge')
            def selector(parent,label,attr,names):
                opts={f'{j}: {n}':j for j,n in enumerate(names) if isinstance(n,str) and n not in ('RSVD','-','')}
                if seg[attr] not in opts.values(): opts[f'{seg[attr]}: Lagret verdi']=seg[attr]
                ctk.CTkLabel(parent,text=label).pack(anchor='w',padx=8)
                opt=ctk.CTkOptionMenu(parent,values=list(opts),command=lambda v:seg_change(attr,opts[v])); opt.pack(fill='x',padx=8,pady=3)
                def refresh():
                    value=current_segment()[attr]
                    if opts.get(opt.get())==value: return
                    name=next((n for n,v in opts.items() if v==value),None)
                    if name is None:
                        name=f'{value}: Lagret verdi'; opts[name]=value; opt.configure(values=list(opts))
                    if opt.get()!=name: opt.set(name)
                bindings.append(refresh); refresh()
            selector(body,'Effekt','fx',info['effects'])
            extra=self.fold_section(body,('wled',key),'Effektinnstillinger')
            for label,attr in [('Hastighet','sx'),('Intensitet','ix')]:
                refresh=self.slider(extra,label,0,255,seg[attr],lambda v,attr=attr:seg_change(attr,v))
                bindings.append(lambda refresh=refresh,attr=attr:refresh(current_segment()[attr]))
            selector(extra,'Fargepalett','pal',info['palettes'])
            color_button(extra,1,'Farge 2'); color_button(extra,2,'Farge 3')
        def update():
            info=worker.status(); value=(info['message'],self.wled_status_color(info))
            if value!=status_cache[0]:
                status.configure(text=value[0],text_color=value[1]); status_cache[0]=value
            st=self.states.get(key); sig=(self.wled_blocked(device,info),info.get('identity'),info.get('observed_mac'),None if st is None or 'seg' not in st else tuple(str(x['id']) for x in st['seg']),tuple(info['effects']),tuple(info['palettes']),tuple(sorted(info.get('segment_names',{}).items())))
            if sig!=signature[0]:
                signature[0]=sig; render()
            else:
                for refresh in bindings: refresh()
        self.wled_card_updates.append(update); update()

    def add_wled_scene_states(self,scene,states,base=None):
        # Old scenes do not contain WLED entries: keep those devices unchanged.
        if base is not None:
            states.update({k:copy.deepcopy(v) for k,v in base.items() if isinstance(k,str)})
        for device in self.data.get('wled_devices',[]):
            entry=scene.get(device['id'])
            if entry is not None:
                if entry.get('type')!='wled': raise ValueError('Inkompatibelt WLED-armatur: '+device['name'])
                states[wled_key(device)]=normalize_state(entry['state'])
        return states

    def fixture_editor(self,i=None,duplicate=False):
        if not self.require_dev(): return
        if not self.data['models']:return self.model_editor()
        f=self.data['fixtures'][i] if i is not None else {}; p=self.page('Legg til armatur' if i is None else 'Rediger armatur'); n=self.entry(p,'Navn',(f.get('name','')+' kopi') if duplicate else f.get('name','')); m=ctk.CTkOptionMenu(p,values=list(self.data['models'])); m.set(f.get('model',next(iter(self.data['models'])))); m.pack(fill='x',padx=8); u=self.entry(p,'Univers (1–8)',f.get('universe',1)); a=self.entry(p,'Startadresse (1–512)',f.get('address',1)); inv=[]
        for axis in ['pan','tilt']:
            v=tk.BooleanVar(value=f.get('invert_'+axis,False)); ctk.CTkCheckBox(p,text='Inverter '+axis,variable=v).pack(anchor='w',pady=5); inv.append(v)
        def save():
            try:
                assert n.get().strip(),'Navn mangler'; d=json.loads(json.dumps(self.data)); new=dict(id=uuid.uuid4().hex if i is None or duplicate else f['id'],name=n.get().strip(),model=m.get(),universe=int(u.get()),address=int(a.get()),invert_pan=inv[0].get(),invert_tilt=inv[1].get());
                if f.get('model')==m.get():
                    for key in ('visibility','display_order'):
                        if key in f: new[key]=copy.deepcopy(f[key])
                if i is None or duplicate:d['fixtures'].append(new)
                else:d['fixtures'][i]=new
                self.save(d); self.fixtures()
            except Exception as e:self.error(e)
        self.btn(p,'Lagre armatur',save)
        if i is not None and not duplicate:
            self.btn(p,'Synlighet og rekkefølge',lambda:self.visibility_editor(i))
            self.btn(p,'Dupliser armatur',lambda:self.fixture_editor(i,True))
            def delete():
                if not self.require_dev(): return
                d=json.loads(json.dumps(self.data)); d['fixtures'].pop(i); self.save(d); self.fixtures()
            self.btn(p,'Slett armatur',delete,fg_color='#a83232')
    def visibility_editor(self,i):
        if not self.require_dev(): return
        f=self.data['fixtures'][i]; p=self.page('Synlighet – '+f['name']); model=self.data['models'][f['model']]
        items={k:(label,default) for k,label,default in display_items(model)}
        order=[k for k in f.get('display_order',[]) if k in items]; order += [k for k in items if k not in order]
        values={k:f.get('visibility',{}).get(k,'Arv fra modell') for k in items}
        area=ctk.CTkFrame(p); area.pack(fill='x')
        def render():
            for w in area.winfo_children(): w.destroy()
            for k in order:
                row=ctk.CTkFrame(area); row.pack(fill='x',pady=3)
                label,default=items[k]; ctk.CTkLabel(row,text=label+' ('+default+')').pack(side='left',padx=6)
                opt=ctk.CTkOptionMenu(row,values=['Arv fra modell']+VIS+[g['name'] for g in self.data.get('model_groups',{}).get(f['model'],[])],command=lambda v,k=k:values.__setitem__(k,v)); opt.set(values[k]); opt.pack(side='right',padx=4)
                for text,delta in [('↓',1),('↑',-1)]:
                    ctk.CTkButton(row,text=text,width=32,command=lambda k=k,d=delta:move(k,d)).pack(side='right',padx=2)
        def move(k,d):
            a=order.index(k); b=a+d
            if 0<=b<len(order): order[a],order[b]=order[b],order[a]; render()
        def save():
            if not self.require_dev(): return
            d=copy.deepcopy(self.data); target=d['fixtures'][i]; target['visibility']={k:v for k,v in values.items() if v!='Arv fra modell'}; target['display_order']=order
            try: self.save(d,reset=False); self.fixtures()
            except Exception as e: self.error(e)
        render(); self.btn(p,'Lagre visning',save)
    def fixture_state(self,i):
        return self.states.setdefault(i,dict(values={},pattern='Statisk',pan=128,tilt=128,width=40,height=30,speed=.2,phase=0,active=False,random=(0,0),target=(0,0),elapsed=0))
    def control(self):
        # Keep the scrollable panel and all its bindings alive across page changes.
        # Only a structural/configuration change requires new widgets.
        signature=(self.dev_mode, self.data['fixtures'], self.data['models'],
                   self.data.get('model_groups',{}), self.data.get('wled_devices',[]),
                   self.data.get('effects',{}))
        panel=getattr(self,'control_panel',None)
        reusable=panel is not None and panel.winfo_exists() and signature==getattr(self,'control_signature',None)
        if reusable:
            if getattr(self,'current_page',None)!='Lysstyring':
                self.page('Lysstyring',scroll=False)
                self.control_cache.pack(fill='both',expand=True,padx=10,pady=10)
                self.scroll_page=panel
                self.control_refresh,self.wled_card_updates,self.previews,self.preview_cache=self.cached_control_bindings
            self.refresh_control_values()
            for update in self.wled_card_updates: update()
            self.update_player()
            return
        self.page('Lysstyring',scroll=False)
        cache=getattr(self,'control_cache',None)
        if cache is not None: cache.destroy()
        p=ctk.CTkScrollableFrame(self.body); p.pack(fill='both',expand=True,padx=10,pady=10)
        self.scroll_page=self.control_panel=p; self.control_cache=p._parent_frame
        self.control_signature=copy.deepcopy(signature)
        self.cached_control_bindings=(self.control_refresh,self.wled_card_updates,self.previews,self.preview_cache)
        if not self.data['fixtures'] and not self.data.get('wled_devices'):
            ctk.CTkLabel(p,text='Ingen armaturer lagt til ennå.').pack(pady=20)
            if self.dev_mode:
                self.btn(p,'Opprett armaturmodell',lambda:self.model_editor())
                self.btn(p,'Legg til armatur',lambda:self.fixture_editor()); self.btn(p,'Legg til WLED-armatur',self.wled_editor)
            else: ctk.CTkLabel(p,text='Aktiver Dev-mode under Innstillinger for å legge til armaturer.').pack()
            return
        if self.dev_mode: self.btn(p,'+ Lagre som scene',self.save_scene,fg_color='#28734e')
        grid=ctk.CTkFrame(p,fg_color='transparent'); grid.pack(fill='both',expand=True)
        cards=[]
        for i,f in enumerate(self.data['fixtures']):
            card=ctk.CTkFrame(grid,fg_color='#20334B',corner_radius=12,width=275); cards.append(card)
            self.head_card(card,i,f)
        for device in self.data.get('wled_devices',[]):
            card=ctk.CTkFrame(grid,fg_color='#20334B',corner_radius=12,width=275); cards.append(card)
            self.wled_card(card,device)
        layout=[0]
        def reflow(event=None):
            cols=max(1,grid.winfo_width()//300)
            if cols==layout[0]: return
            layout[0]=cols
            for i,card in enumerate(cards): card.grid(row=i//cols,column=i%cols,sticky='nw',padx=5,pady=5)
        grid.bind('<Configure>',reflow,add='+'); reflow()
    def capture_scene(self):
        scene={f['id']: {'model': copy.deepcopy(self.data['models'][f['model']]),
                          'name': f['name'], 'state': copy.deepcopy(self.fixture_state(i))}
                for i,f in enumerate(self.data['fixtures'])}
        for device in self.data.get('wled_devices',[]):
            state=self.states.get(wled_key(device))
            if state is None or 'seg' not in state:
                raise ValueError('Venter på WLED-oppsett fra '+device['name']+'. Koble til enheten før lagring.')
            scene[device['id']]=dict(type='wled',name=device['name'],state=copy.deepcopy(state))
        return scene
    def save_scene(self, existing=None):
        if not self.require_dev(): return
        if not self.data['fixtures'] and not self.data.get('wled_devices'): return self.error('Ingen armaturer å lagre')
        name=existing
        if name is None:
            name=ctk.CTkInputDialog(text='Navn på scenen:',title='Lagre som scene').get_input()
        if not name or not name.strip(): return
        name=name.strip()
        if name in self.data['scenes'] and not messagebox.askyesno('Overskriv scene',f'Erstatt {name} med nåværende lysoppsett?',parent=self): return
        try:
            d=copy.deepcopy(self.data); d['scenes'][name]=self.capture_scene()
            self.save(d,reset=False)
        except Exception as e: return self.error(e)
        messagebox.showinfo('Scene lagret',f'{name} er tilgjengelig under Scener.',parent=self)
        self.scenes_page()
    def scene_states(self,name,base=None):
        """One scene-loading policy for direct activation and both sequence types."""
        scene=self.data['scenes'].get(name)
        if not isinstance(scene,dict):
            raise ValueError('Scenen finnes ikke lenger. Velg en gyldig scene.')
        if not (self.data['fixtures'] or self.data.get('wled_devices')):
            raise ValueError('Ingen armaturer')
        states={}
        for i,f in enumerate(self.data['fixtures']):
            model=self.data['models'][f['model']]
            if f['id'] not in scene:
                # Explicit inactive zero state: no saved effect, raw override or
                # channel default leaks through, including Pan/Tilt fine channels.
                # Sliders also show zero for the missing fixture's DMX values.
                states[i]=dict(values={j:0 for j in range(len(model))},
                    pattern='Statisk',pan=0,tilt=0,width=40,height=30,speed=.2,
                    phase=0,active=False,random=(0,0),target=(0,0),elapsed=0)
                continue
            entry=scene[f['id']]
            if not scene_model_compatible(entry,model):
                raise ValueError('Armaturmodellen til «'+f['name']+'» er endret. Oppdater scenen i Dev-mode.')
            st=copy.deepcopy(entry['state']); st['values']={int(k):v for k,v in st['values'].items()}
            # Preserve the visible output of legacy scenes with light gating.
            if st.pop('on',True) is False:
                for j,c in enumerate(model):
                    if c['role'] in ['Dimmer','Shutter','Rød','Grønn','Blå','Hvit']: st['values'][j]=c['off']
            states[i]=st
        # Existing WLED behavior is intentionally unchanged: an omitted WLED
        # device keeps its last requested state; only explicit WLED entries apply.
        self.add_wled_scene_states(scene,states,base)
        return states

    def activate_scene(self,name,show=True):
        # Visibility restricts the user-mode scene panel, not sequence playback.
        if show and not self.dev_mode and scene_is_hidden(self.data,name): return False
        try: new=self.scene_states(name,self.states)
        except Exception as e:
            if show: self.error(e)
            return False
        if not new:
            if show: self.error('Ingen kompatible armaturer i scenen')
            return False
        if show: self.stop_playback()
        self.states=new; self.frames={u:bytearray(512) for u in range(1,9)}
        self.player_source=('scene',name,'')
        if show: self.playback_message('Sist aktivert: '+name)
        return True
    def delete_scene(self,name):
        if not self.require_dev(): return
        if not messagebox.askyesno('Slett scene',f'Slette {name}?',parent=self): return
        if any(step.get('scene')==name for b in self.data['show_buttons'] for step in b.get('steps',[])): return self.error('Scenen brukes av en showknapp. Fjern koblingen først.')
        d=copy.deepcopy(self.data); del d['scenes'][name]; d['scene_meta'].pop(name,None)
        try: self.save(d,reset=False)
        except Exception as e: return self.error(e)
        self.scenes_page()
    def scenes_page(self):
        p=self.page('Scener')
        # Fixed toolbar outside the scrolling scene and preset grids.
        toolbar=ctk.CTkFrame(self.body,fg_color='#20334B'); toolbar.pack(fill='x',padx=10,pady=4,before=p._parent_frame)
        ctk.CTkButton(toolbar,text='Lagre nåværende oppsett',command=self.save_show_snapshot,fg_color='#28734e',height=42).pack(side='left',expand=True,fill='x',padx=6,pady=8)
        self.snapshot_restore=ctk.CTkButton(toolbar,text='Gjenopprett oppsett',command=self.restore_show_snapshot,height=42,state='normal' if SHOW_SNAPSHOT.exists() else 'disabled')
        self.snapshot_restore.pack(side='left',expand=True,fill='x',padx=6,pady=8)
        try: status='Lagret: '+json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8'))['saved']
        except Exception: status='Ingen gyldig lagring ennå'
        self.snapshot_status=ctk.CTkLabel(self.body,text=status); self.snapshot_status.pack(before=p._parent_frame,anchor='w',padx=18)
        self.btn(p,'Til lysstyring',self.control)
        ctk.CTkLabel(p,text='Makroknapper',font=('Arial',20,'bold')).pack(anchor='w',padx=8,pady=(16,4))
        if self.dev_mode: self.btn(p,'+ Ny makroknapp',self.preset_button_editor)
        presets=[(i,b) for i,b in enumerate(self.data['show_buttons']) if 'preset' in b]
        if presets:
            add_card=self.compact_grid(p)
            for i,b in presets: self.panel_button_card(add_card(),i,b)
        else: ctk.CTkLabel(p,text='Ingen makroknapper ennå.').pack(anchor='w',padx=8,pady=6)
        ctk.CTkLabel(p,text='Lagrede scener',font=('Arial',20,'bold')).pack(anchor='w',padx=8,pady=(12,4))
        if self.dev_mode:
            row=ctk.CTkFrame(p,fg_color='transparent'); row.pack(fill='x',padx=8,pady=4)
            ctk.CTkButton(row,text='+ Lagre scene',command=self.save_scene,fg_color='#28734e',height=36).pack(side='left',expand=True,fill='x',padx=(0,4))
            ctk.CTkButton(row,text='Administrer scenemapper',command=self.scene_folder_manager,height=36).pack(side='left',expand=True,fill='x',padx=(4,0))
        groups=scene_groups(self.data,self.dev_mode)
        for fid,title,hidden,items in groups:
            if fid is None:
                target=p
            else:
                title+=f' ({len(items)})'
                if self.dev_mode and hidden: title+=' · SKJULT I BRUKERMODUS'
                target=self.fold_section(p,('scene-folder',fid),title,default=True)
            if not items:
                ctk.CTkLabel(target,text='Ingen scener i mappen.').pack(anchor='w',padx=12,pady=8)
                continue
            add_card=self.compact_grid(target)
            for i,name,scene in items:
                card=add_card()
                self.btn(card,name if len(name)<=22 else name[:21]+'…',lambda n=name:self.activate_scene(n),width=190,height=52,font=('Arial',15,'bold'))
                ctk.CTkLabel(card,text=f'{len(scene)} armaturer').pack()
                if self.dev_mode:
                    if scene_is_hidden(self.data,name):
                        text='Skjult via mappe' if hidden else 'Skjult i brukermodus'
                        ctk.CTkLabel(card,text=text,text_color='#f2bc79',font=('Arial',12,'bold')).pack(pady=(2,0))
                    self.btn(card,'Mappe / synlighet',lambda n=name:self.scene_settings(n))
                    self.btn(card,'Oppdater scene',lambda n=name:self.save_scene(n))
                    self.btn(card,'Slett scene',lambda n=name:self.delete_scene(n),fg_color='#a83232')
                    self.panel_order_controls(card,'scenes',i)
        if not any(items for _,_,_,items in groups):
            ctk.CTkLabel(p,text='Ingen lagrede scener ennå.' if self.dev_mode or not self.data['scenes'] else 'Ingen synlige scener.').pack(anchor='w',padx=8,pady=6)
    def scene_settings(self,name):
        if not self.require_dev(): return
        if name not in self.data['scenes']: return self.scenes_page()
        p=self.page('Sceneinnstillinger')
        self.btn(p,'Tilbake til scener',self.scenes_page)
        ctk.CTkLabel(p,text=name,font=('Arial',20,'bold'),wraplength=520).pack(anchor='w',padx=8,pady=8)
        options={'Uten mappe':None}
        options.update({'Mappe: '+f['name']:f['id'] for f in self.data['scene_folders']})
        info=self.data['scene_meta'].get(name,{})
        ctk.CTkLabel(p,text='Plasser i mappe').pack(anchor='w',padx=8)
        opt=ctk.CTkOptionMenu(p,values=list(options))
        opt.set(next(label for label,fid in options.items() if fid==info.get('folder')))
        opt.pack(fill='x',padx=8,pady=5)
        hidden=tk.BooleanVar(value=info.get('hidden',False))
        ctk.CTkCheckBox(p,text='Skjul denne scenen i brukermodus',variable=hidden).pack(anchor='w',padx=8,pady=12)
        ctk.CTkLabel(p,text='En skjult mappe skjuler alle scenene i den. Skjulte scener kan fortsatt brukes i sekvenser.',wraplength=520,justify='left').pack(anchor='w',padx=8,pady=5)
        def save():
            if not self.require_dev(): return
            try:
                d=copy.deepcopy(self.data)
                d['scene_meta'][name]=dict(folder=options[opt.get()],hidden=bool(hidden.get()))
                self.save(d,reset=False)
            except Exception as e: return self.error(e)
            self.scenes_page()
        self.btn(p,'Lagre sceneinnstillinger',save,fg_color='#28734e')

    def scene_folder_manager(self):
        self.folder_manager('scene')

    def sequence_folder_manager(self):
        self.folder_manager('sequence')

    def folder_manager(self,kind):
        if not self.require_dev(): return
        scene=kind=='scene'
        plural='scener' if scene else 'sekvenser'
        key='scene_folders' if scene else 'sequence_folders'
        p=self.page('Scenemapper' if scene else 'Sekvensmapper')
        self.btn(p,'Tilbake til '+plural,self.scenes_page if scene else self.show_page)
        self.btn(p,'+ Ny mappe',lambda:self.folder_editor(kind),fg_color='#28734e')
        folders=self.data[key]
        for i,folder in enumerate(folders):
            fid=folder['id']
            count=(sum(scene_folder_id(self.data,name)==fid for name in self.data['scenes']) if scene else
                   sum('preset' not in b and b.get('sequence_folder')==fid for b in self.data['show_buttons']))
            row=ctk.CTkFrame(p,fg_color='#20334B'); row.pack(fill='x',padx=8,pady=5)
            info=ctk.CTkFrame(row,fg_color='transparent'); info.pack(side='left',fill='x',expand=True,padx=8,pady=8)
            ctk.CTkLabel(info,text=folder['name'],font=('Arial',16,'bold'),wraplength=360,justify='left').pack(anchor='w')
            ctk.CTkLabel(info,text=f'{count} {plural} · '+('Skjult i brukermodus' if folder['hidden'] else 'Synlig i brukermodus'),text_color='#f2bc79' if folder['hidden'] else '#a9bfd8').pack(anchor='w')
            ctk.CTkButton(row,text='Rediger',width=95,command=lambda fid=fid:self.folder_editor(kind,fid)).pack(side='right',padx=8)
            for label,delta in [('↓',1),('↑',-1)]:
                ctk.CTkButton(row,text=label,width=34,state='normal' if 0<=i+delta<len(folders) else 'disabled',command=lambda fid=fid,delta=delta:self.move_folder(kind,fid,delta)).pack(side='right',padx=2)
        if not folders: ctk.CTkLabel(p,text='Ingen mapper ennå.').pack(anchor='w',padx=8,pady=8)

    def move_folder(self,kind,fid,delta):
        if not self.require_dev(): return
        key='scene_folders' if kind=='scene' else 'sequence_folders'
        d=copy.deepcopy(self.data); folders=d[key]
        i=next((i for i,f in enumerate(folders) if f['id']==fid),None)
        if i is None or not 0<=i+delta<len(folders): return
        folders[i],folders[i+delta]=folders[i+delta],folders[i]
        try: self.save(d,reset=False)
        except Exception as e: return self.error(e)
        self.folder_manager(kind)

    def folder_editor(self,kind,fid=None):
        if not self.require_dev(): return
        scene=kind=='scene'
        key='scene_folders' if scene else 'sequence_folders'
        singular='scenemappe' if scene else 'sekvensmappe'
        old=next((f for f in self.data[key] if f['id']==fid),{})
        if fid is not None and not old: return self.folder_manager(kind)
        p=self.page(('Rediger ' if old else 'Ny ')+singular)
        self.btn(p,'Tilbake til mapper',lambda:self.folder_manager(kind))
        name=self.entry(p,'Mappenavn',old.get('name',''))
        hidden=tk.BooleanVar(value=old.get('hidden',False))
        ctk.CTkCheckBox(p,text='Skjul hele mappen i brukermodus',variable=hidden).pack(anchor='w',padx=8,pady=12)
        note=('Alle scener i mappen skjules fra sceneoversikten i brukermodus, men de kan fortsatt spilles av i sekvenser.' if scene else
              'Alle sekvenser i mappen skjules fra sekvensoversikten i brukermodus. API- og webtilgang styres fortsatt separat.')
        ctk.CTkLabel(p,text=note,wraplength=520,justify='left').pack(anchor='w',padx=8,pady=5)
        def save():
            if not self.require_dev(): return
            try:
                n=name.get().strip()
                if not n: raise ValueError('Oppgi et mappenavn')
                d=copy.deepcopy(self.data); folders=d[key]
                if any(f['id']!=fid and f['name'].strip().casefold()==n.casefold() for f in folders):
                    raise ValueError('Det finnes allerede en mappe med dette navnet')
                if old:
                    next(f for f in folders if f['id']==fid).update(name=n,hidden=bool(hidden.get()))
                else:
                    folders.append(dict(id=uuid.uuid4().hex,name=n,hidden=bool(hidden.get())))
                self.save(d,reset=False)
            except Exception as e: return self.error(e)
            self.folder_manager(kind)
        self.btn(p,'Lagre mappe',save,fg_color='#28734e')
        if old:
            def delete():
                if not self.require_dev(): return
                text=('Slette mappen? Scenene flyttes ut av mappen og beholdes. Scener fra en skjult mappe forblir skjult.' if scene else
                      'Slette mappen? Sekvensene flyttes ut av mappen og beholdes. Sekvenser fra en skjult mappe forblir skjult.')
                if not messagebox.askyesno('Slett mappe',text,parent=self): return
                try:
                    d=copy.deepcopy(self.data)
                    (remove_scene_folder if scene else remove_sequence_folder)(d,fid)
                    self.save(d,reset=False)
                except Exception as e: return self.error(e)
                self.folder_manager(kind)
            self.btn(p,'Slett mappe',delete,fg_color='#a83232')

    def sequence_folder_fields(self,p,button):
        box=ctk.CTkFrame(p,fg_color='#20334B'); box.pack(fill='x',padx=8,pady=8)
        options={'Uten mappe':None}
        options.update({'Mappe: '+f['name']:f['id'] for f in self.data['sequence_folders']})
        ctk.CTkLabel(box,text='Plasser i mappe',font=('Arial',15,'bold')).pack(anchor='w',padx=8,pady=(8,3))
        opt=ctk.CTkOptionMenu(box,values=list(options))
        opt.set(next(label for label,fid in options.items() if fid==button.get('sequence_folder')))
        opt.pack(fill='x',padx=8,pady=5)
        hidden=tk.BooleanVar(value=button.get('sequence_hidden',False))
        ctk.CTkCheckBox(box,text='Skjul sekvensen i brukermodus',variable=hidden).pack(anchor='w',padx=8,pady=8)
        ctk.CTkLabel(box,text='En skjult mappe skjuler alle sekvensene i den. API- og webtilgang styres separat.',wraplength=520,justify='left').pack(anchor='w',padx=8,pady=(0,8))
        return lambda:dict(sequence_folder=options[opt.get()],sequence_hidden=bool(hidden.get()))

    def sequence_settings(self,index):
        if not self.require_dev(): return
        if not 0<=index<len(self.data['show_buttons']): return self.show_page()
        button=self.data['show_buttons'][index]
        if 'preset' in button: return self.show_page()
        p=self.page('Sekvensinnstillinger')
        self.btn(p,'Tilbake til sekvenser',self.show_page)
        ctk.CTkLabel(p,text=button.get('name','Sekvens'),font=('Arial',20,'bold'),wraplength=520).pack(anchor='w',padx=8,pady=8)
        read_fields=self.sequence_folder_fields(p,button)
        def save():
            if not self.require_dev(): return
            try:
                d=copy.deepcopy(self.data); d['show_buttons'][index].update(read_fields())
                self.save(d,reset=False)
            except Exception as e: return self.error(e)
            self.show_page()
        self.btn(p,'Lagre sekvensinnstillinger',save,fg_color='#28734e')

    def mark_player_manual(self):
        """A manual edit changes the base, not a running Takeover overlay."""
        kind,name,_=getattr(self,'player_source',('manual','Manuelt lysoppsett',''))
        if kind!='manual':
            prefix={'scene':'Scene','preset':'Makro','snapshot':'Oppsett','blackout':'Blackout'}.get(kind,'')
            self.player_source=('manual','Manuelt lysoppsett',('Endret etter '+prefix.lower()+': '+name) if prefix else 'Manuelt endret')
        elif not getattr(self,'player_source',None) or self.player_source[2]=='Ingen scene eller sekvens valgt':
            self.player_source=('manual','Manuelt lysoppsett','Manuelt endret')

    @staticmethod
    def player_time(seconds,precise=False):
        if precise: return f'{max(0.,seconds):.1f} s'
        n=max(0,int(seconds))
        hours,rest=divmod(n,3600); minutes,sec=divmod(rest,60)
        return f'{hours}:{minutes:02}:{sec:02}' if hours else f'{minutes:02}:{sec:02}'

    def player_view(self,now=None):
        """Create presentation state without touching DMX/WLED or Tk widgets."""
        if now is None: now=time.monotonic()
        base=getattr(self,'player_source',('manual','Manuelt lysoppsett','Ingen scene eller sekvens valgt'))
        takeover=self.sequence_takeover
        p=takeover if takeover is not None else self.playback
        flash_names=[]
        for flash in sorted(self.preset_flash.values(),key=lambda f:(f.get('level',0),f.get('serial',0)),reverse=True):
            name=flash.get('display_name') or flash.get('api_name') or flash.get('preset_name') or 'Makro'
            label=f"{name} (F{flash.get('level',0)})"
            if label not in flash_names: flash_names.append(label)
        if self.flashes: flash_names.append(f'{len(self.flashes)} kanal-Flash')
        flash_line=''
        if flash_names:
            shown=', '.join(flash_names[:3])
            if len(flash_names)>3: shown+=f' +{len(flash_names)-3}'
            flash_line=('Flash holdt · blokkert av Takeover: ' if takeover is not None else 'Flash aktiv: ')+shown
        if p is not None:
            if takeover is not None:
                steps=p.get('steps',[])
                durations=[float(x[1]) for x in steps]
                title=p.get('name','Takeover-sekvens')
                loop=p.get('loop',False)
            else:
                b=p['button']; steps=b.get('steps',[])
                durations=[float(x['seconds']) for x in steps]
                title=b.get('name','Sekvens'); loop=b.get('loop',False)
            count=len(steps); index=max(0,min(count,p.get('index',0)))
            total=sum(durations)
            if index:
                step=steps[index-1]
                if takeover is not None:
                    step_kind='Makro' if 'preset' in step[2] else 'Scene'
                    step_label=step[0]
                else:
                    step_kind='Makro' if 'preset' in step else 'Scene'
                    step_label=p.get('step_label') or (self.data['presets'].get(step.get('preset'),{}).get('name','Ukjent makro') if step_kind=='Makro' else step.get('scene','Ukjent scene'))
                seconds=durations[index-1]
                remaining=max(0.,min(seconds,p['deadline']-now))
                elapsed=sum(durations[:index-1])+seconds-remaining
                detail=f'Trinn {index}/{count}  ·  {step_kind}: {step_label}'
                timer=f'{self.player_time(elapsed,total<10)} / {self.player_time(total,total<10)}    ·    {self.player_time(remaining,True) if seconds<10 else self.player_time(math.ceil(remaining))} igjen av trinn'
            else:
                elapsed=0.; detail='Klargjør første trinn …'; timer=f'{self.player_time(0,total<10)} / {self.player_time(total,total<10)}'
            source='Web' if p.get('api_web') else 'API' if p.get('api_run_id') else 'Lokalt'
            mode=('TAKEOVER-SEKVENS' if takeover is not None else 'SPILLER SEKVENS')+(' · LOOP' if loop else '')+' · '+source
            under=''
            if takeover is not None:
                if self.playback is not None: under='I bakgrunnen: '+self.playback['button'].get('name','Sekvens')
                else: under='Underliggende oppsett: '+base[1]
            return dict(mode=mode,title=title,detail=detail,timer=timer,progress=max(0.,min(1.,elapsed/total)) if total>0 else 0.,
                        accent='#ff8a8a' if takeover is not None else '#80d6a3',
                        border='#c94a4a' if takeover is not None else '#3e836b',
                        stop='Stopp takeover' if takeover is not None else 'Stopp sekvens',
                        under=under,flash=flash_line)
        kind,title,detail=base
        mode={'scene':'AKTIV SCENE','preset':'SIST AKTIVERTE MAKRO','snapshot':'GJENOPPRETTET OPPSETT','blackout':'BLACKOUT','manual':'MANUELL STYRING'}.get(kind,'LYSSTYRING')
        return dict(mode=mode,title=title,detail=detail,timer='',progress=None,
                    accent='#ff8a8a' if kind=='blackout' else '#80d6a3' if kind in ('scene','preset','snapshot') else '#a9bfd8',
                    border='#58383e' if kind=='blackout' else '#405f83',stop='',under='',flash=flash_line)

    def stop_player(self):
        # Stop the visible sequence; a Takeover releases its background unchanged.
        if self.sequence_takeover is not None: self.stop_sequence_takeover()
        else: self.stop_playback(restore=True)
        self.update_player()

    def show_player(self):
        # Shared, fixed player outside the scrolling armature/scene/sequence content.
        # Reuse the actual widget during navigation between pages.
        if self.player_card is None:
            card=ctk.CTkFrame(self.body,fg_color='#20334B',corner_radius=12,border_width=1,border_color='#405f83')
            self.player_card=card; self.player_cache={}
            row=ctk.CTkFrame(card,fg_color='transparent'); row.pack(fill='x',padx=14,pady=(10,2))
            row.grid_columnconfigure(0,weight=1)
            names=ctk.CTkFrame(row,fg_color='transparent'); names.grid(row=0,column=0,sticky='ew')
            self.player_mode=ctk.CTkLabel(names,text='',font=('Arial',11,'bold'),anchor='w',text_color='#a9bfd8'); self.player_mode.pack(fill='x')
            self.player_title=ctk.CTkLabel(names,text='',font=('Arial',23,'bold'),anchor='w',justify='left'); self.player_title.pack(fill='x')
            self.player_stop_btn=ctk.CTkButton(row,text='Stopp sekvens',command=self.stop_player,width=134,height=38,fg_color='#a83232',hover_color='#872727')
            self.player_stop_btn.grid(row=0,column=1,padx=(10,0))
            self.player_detail=ctk.CTkLabel(card,text='',font=('Arial',13),anchor='w',justify='left',text_color='#deebf8'); self.player_detail.pack(fill='x',padx=14,pady=(0,4))
            self.player_progress_box=ctk.CTkFrame(card,fg_color='transparent')
            self.player_progress=ctk.CTkProgressBar(self.player_progress_box,height=8,progress_color='#80d6a3',fg_color='#152437'); self.player_progress.pack(fill='x')
            self.player_timer=ctk.CTkLabel(self.player_progress_box,text='',font=('Arial',12),anchor='w',text_color='#a9bfd8'); self.player_timer.pack(fill='x',pady=(2,0))
            self.player_under=ctk.CTkLabel(card,text='',font=('Arial',12),anchor='w',justify='left',text_color='#a9bfd8')
            self.player_flash=ctk.CTkLabel(card,text='',font=('Arial',12,'bold'),anchor='w',justify='left',text_color='#ffdb9c')
            # Keep labels readable even at the minimum window width.
            footer=ctk.CTkFrame(card,height=7,fg_color='transparent'); footer.pack(fill='x')
            self.player_footer=footer
            def wrap(event):
                width=max(150,event.width-32)
                self.player_title.configure(wraplength=max(130,width-150))
                for w in (self.player_detail,self.player_under,self.player_flash): w.configure(wraplength=width)
            card.bind('<Configure>',wrap,add='+')
        self.player_card.pack(fill='x',padx=10,pady=(2,4))
        self.update_player()

    def update_player(self):
        card=getattr(self,'player_card',None)
        if card is None or not card.winfo_exists() or not card.winfo_manager(): return
        view=self.player_view()
        cache=self.player_cache
        def text(key,widget):
            if cache.get(key)!=view[key]:
                widget.configure(text=view[key]); cache[key]=view[key]
        def option(key,widget,option):
            if cache.get(key)!=view[key]:
                widget.configure(**{option:view[key]}); cache[key]=view[key]
        text('mode',self.player_mode); text('title',self.player_title); text('detail',self.player_detail); text('timer',self.player_timer)
        if view['detail']:
            if not self.player_detail.winfo_manager():
                anchor=next((w for w in (self.player_progress_box,self.player_under,self.player_flash) if w.winfo_manager()),self.player_footer)
                self.player_detail.pack(fill='x',padx=14,pady=(0,4),before=anchor)
        elif self.player_detail.winfo_manager(): self.player_detail.pack_forget()
        option('accent',self.player_mode,'text_color'); option('border',card,'border_color')
        if view['stop']:
            text('stop',self.player_stop_btn)
            if not self.player_stop_btn.winfo_manager(): self.player_stop_btn.grid(row=0,column=1,padx=(10,0))
        elif self.player_stop_btn.winfo_manager(): self.player_stop_btn.grid_remove()
        if view['progress'] is not None:
            if not self.player_progress_box.winfo_manager():
                anchor=next((w for w in (self.player_under,self.player_flash) if w.winfo_manager()),self.player_footer)
                self.player_progress_box.pack(fill='x',padx=14,pady=(3,2),before=anchor)
            if cache.get('progress_color')!=view['accent']:
                self.player_progress.configure(progress_color=view['accent']); cache['progress_color']=view['accent']
            progress=round(view['progress'],3)
            if cache.get('progress')!=progress:
                self.player_progress.set(progress); cache['progress']=progress
        elif self.player_progress_box.winfo_manager():
            self.player_progress_box.pack_forget(); cache.pop('progress',None)
        for key,widget in [('under',self.player_under),('flash',self.player_flash)]:
            text(key,widget)
            if view[key]:
                if not widget.winfo_manager():
                    anchor=self.player_flash if key=='under' and self.player_flash.winfo_manager() else self.player_footer
                    widget.pack(fill='x',padx=14,pady=(0,2),before=anchor)
            elif widget.winfo_manager(): widget.pack_forget()

    def playback_message(self,text):
        self.playback_text=text
        self.update_player()
    def stop_playback(self,restore=False,message=None):
        p=self.playback
        if p is None: return
        self.playback=None
        if restore:
            self.states=copy.deepcopy(p['previous_states'])
            self.player_source=copy.deepcopy(p.get('previous_player_source',('manual','Manuelt lysoppsett','Tidligere oppsett gjenopprettet')))
            self.playback_message(message or 'Stoppet – tidligere oppsett gjenopprettet')
        else:
            self.playback_message(message or 'Stoppet – siste scene beholdes')
    def save_show_snapshot(self):
        if not self.data['fixtures'] and not self.data.get('wled_devices'): return self.error('Ingen armaturer å lagre')
        if self.preset_flash or self.flashes:
            return self.error('Slipp Flash før du lagrer oppsettet.')
        try:
            snapshot=dict(scene=self.capture_scene(), saved=time.strftime('%d.%m.%Y %H:%M:%S'))
            tmp=SHOW_SNAPSHOT.with_suffix('.tmp')
            tmp.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2),encoding='utf-8')
            tmp.replace(SHOW_SNAPSHOT)
        except Exception as e: return self.error(e)
        self.snapshot_status.configure(text='Lagret: '+snapshot['saved'])
        self.snapshot_restore.configure(state='normal')
        self.playback_message('Nåværende oppsett lagret')

    def restore_show_snapshot(self):
        try:
            snapshot=json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8'))
            scene=snapshot['scene']; new={}
            for i,f in enumerate(self.data['fixtures']):
                entry=scene.get(f['id'])
                if not scene_model_compatible(entry,self.data['models'][f['model']]):
                    raise ValueError('Armaturkonfigurasjonen er endret. Lagre et nytt oppsett først.')
                st=copy.deepcopy(entry['state']); st['values']={int(k):v for k,v in st['values'].items()}; new[i]=st
            if len(new)!=sum(1 for x in scene.values() if x.get('type')!='wled'):
                raise ValueError('Armaturkonfigurasjonen er endret. Lagre et nytt oppsett først.')
            self.add_wled_scene_states(scene,new,self.states)
            if not new:
                raise ValueError('Armaturkonfigurasjonen er endret. Lagre et nytt oppsett først.')
        except Exception as e: return self.error(e)
        self.stop_playback()
        self.states=new; self.frames={u:bytearray(512) for u in range(1,9)}
        self.player_source=('snapshot','Lagret oppsett','Gjenopprettet fra '+str(snapshot.get('saved','lagring')))
        self.playback_message('Lagret oppsett gjenopprettet')

    def show_page(self):
        p=self.page('Sekvenser')
        if self.dev_mode:
            row=ctk.CTkFrame(p,fg_color='transparent'); row.pack(fill='x',padx=8,pady=4)
            ctk.CTkButton(row,text='+ Ny sekvens (scene/makro)',command=self.show_editor,fg_color='#28734e',height=36).pack(side='left',expand=True,fill='x',padx=(0,4))
            ctk.CTkButton(row,text='Administrer sekvensmapper',command=self.sequence_folder_manager,height=36).pack(side='left',expand=True,fill='x',padx=(4,0))
        groups=sequence_groups(self.data,self.dev_mode)
        for fid,title,hidden,items in groups:
            if fid is None:
                target=p
            else:
                title+=f' ({len(items)})'
                if self.dev_mode and hidden: title+=' · SKJULT I BRUKERMODUS'
                target=self.fold_section(p,('sequence-folder',fid),title,default=True)
            if not items:
                ctk.CTkLabel(target,text='Ingen sekvenser i mappen.').pack(anchor='w',padx=12,pady=8)
                continue
            add_card=self.compact_grid(target)
            for i,b in items: self.panel_button_card(add_card(),i,b)
        if not any(items for _,_,_,items in groups):
            any_sequences=any('preset' not in b for b in self.data['show_buttons'])
            ctk.CTkLabel(p,text='Ingen synlige sekvenser.' if any_sequences and not self.dev_mode else 'Ingen sekvenser ennå.').pack(pady=12)

    def sequence_card_settings(self,card,index,button):
        if not self.dev_mode or 'preset' in button: return
        if sequence_is_hidden(self.data,button):
            text='Skjult via mappe' if any(f['id']==button.get('sequence_folder') and f['hidden'] for f in self.data['sequence_folders']) else 'Skjult i brukermodus'
            ctk.CTkLabel(card,text=text,text_color='#f2bc79',font=('Arial',12,'bold')).pack(pady=(2,0))
        self.btn(card,'Mappe / synlighet',lambda:self.sequence_settings(index))

    def panel_button_card(self,card,i,b):
        if 'preset' not in b and not b.get('steps'):
            self.btn(card,b.get('name','Ukjent knapp'),lambda:self.error('Knappen mangler scene eller makro. Rediger knappen først.'),width=190,height=55)
            ctk.CTkLabel(card,text='Mangler scene eller makro').pack()
            if self.dev_mode: self.btn(card,'Rediger',lambda i=i:self.show_editor(i))
            self.sequence_card_settings(card,i,b)
            self.panel_order_controls(card,'show_buttons',i)
            return
        if 'preset' in b and b.get('mode')=='Flash':
            level=max(0,min(4,int(b.get('takeover',0))))
            key=str(len(self.flash_keys)+1) if len(self.flash_keys)<9 else None
            button=self.btn(card,b['name'][:16]+f' · F{level}',lambda:None,width=190,height=55,font=('Arial',15,'bold'),fg_color=b.get('color','#344e6c'))
            args=(b['preset'],button,b.get('color','#344e6c'),level,False,b['name'])
            if (b.get('api_enabled') or b.get('web_enabled')) and isinstance(b.get('api_name'),str): self.api_flash_cards[b['api_name'].casefold()]=(button,b.get('color','#344e6c'))
            if key:
                self.flash_keys[key]=args
                ctk.CTkLabel(card,text=f'Hold {key} · Takeover {level}').pack()
            def press(event,args=args):
                self.start_preset_flash('mouse',*args)
                return 'break'
            def bind_press(w):
                w.bind('<ButtonPress-1>',press,add='+')
                for child in w.winfo_children(): bind_press(child)
            for child in button.winfo_children(): bind_press(child)
        else:
            self.btn(card,b['name'] if len(b['name'])<=22 else b['name'][:21]+'…',lambda b=b:self.activate_preset(b['preset']) if 'preset' in b else self.start_playback(b),width=190,height=55,font=('Arial',15,'bold'),fg_color=b.get('color','#344e6c'))
        ctk.CTkLabel(card,text=("Makro: "+self.data["presets"].get(b["preset"],{}).get("name","Mangler") if "preset" in b else f"{len(b['steps'])} trinn · "+('Loop' if b.get('loop',False) else 'Én gang')+(' · TAKEOVER-SEKVENS' if b.get('sequence_takeover', b.get('scene_takeover', False)) else '')),wraplength=190).pack()
        if self.dev_mode:
            if b.get('api_enabled') or b.get('web_enabled'):
                access='API + Web' if b.get('api_enabled') and b.get('web_enabled') else 'Web' if b.get('web_enabled') else 'API'
                ctk.CTkLabel(card,text=access+': '+str(b.get('api_name','')),text_color='#a9bfd8',wraplength=190).pack()
            self.btn(card,'Rediger',lambda i=i,b=b:self.preset_button_editor(i) if 'preset' in b else self.show_editor(i))
        self.sequence_card_settings(card,i,b)
        self.panel_order_controls(card,'show_buttons',i)
    def show_editor(self,index=None):
        if not self.require_dev(): return
        options={f'Scene {i+1}: {scene_option_label(self.data,n)}':('scene',n) for i,n in enumerate(self.data['scenes'])}
        options.update({f"Makro {i+1}: {v['name']}":('preset',k) for i,(k,v) in enumerate(self.data['presets'].items())})
        names=list(options)
        if not names: return self.error('Lagre minst én scene eller én makro først')
        b=self.data['show_buttons'][index] if index is not None else {}
        p=self.page('Rediger sekvensknapp'); name=self.entry(p,'Knappnavn',b.get('name','')); color=self.entry(p,'Knappfarge (hex)',b.get('color','#344e6c'))
        loop=tk.BooleanVar(value=b.get('loop',False)); ctk.CTkCheckBox(p,text='Gjenta sekvens (loop)',variable=loop).pack(anchor='w',padx=8,pady=8)
        takeover=tk.BooleanVar(value=b.get('sequence_takeover', b.get('scene_takeover', False))); ctk.CTkCheckBox(p,text='Takeover-sekvens – eksklusiv lysutgang',variable=takeover).pack(anchor='w',padx=8,pady=8)
        read_folder=self.sequence_folder_fields(p,b)
        api_enabled,api_name,web_enabled=self.api_button_fields(p,b)
        area=ctk.CTkFrame(p); area.pack(fill='x'); rows=[]
        def move(item,delta):
            i=rows.index(item); j=i+delta
            if 0<=j<len(rows): rows[i],rows[j]=rows[j],rows[i]; reorder()
        def reorder():
            for row,_,_ in rows: row.pack_forget()
            for row,_,_ in rows: row.pack(fill='x',pady=3)
        def add(step=None):
            step=step or {}; row=ctk.CTkFrame(area); scene=ctk.CTkOptionMenu(row,values=names); scene.set(next((label for label,(kind,key) in options.items() if step.get(kind)==key), names[0] if not step else 'Mangler – velg på nytt')); scene.pack(side='left',fill='x',expand=True,padx=4)
            seconds=ctk.CTkEntry(row,width=90); seconds.insert(0,str(step.get('seconds',5))); seconds.pack(side='left',padx=4)
            item=(row,scene,seconds); rows.append(item)
            for t,d in [('↑',-1),('↓',1)]: ctk.CTkButton(row,text=t,width=30,command=lambda d=d:move(item,d)).pack(side='left')
            ctk.CTkButton(row,text='−',width=30,command=lambda:(rows.remove(item),row.destroy())).pack(side='left'); reorder()
        ctk.CTkLabel(area,text='Scene / makro | Varighet (sekunder) | Rekkefølge').pack(anchor='w')
        for step in (b.get('steps') or [{}]): add(step)
        self.btn(p,'+ Legg til trinn',add)
        def save():
            try:
                n=name.get().strip(); col=color.get().strip(); assert n and rows,'Oppgi navn og minst ett trinn'; assert len(col)==7 and col.startswith('#'),'Bruk hex-farge'; int(col[1:],16)
                steps=[{options[sc.get()][0]:options[sc.get()][1], 'seconds':float(sec.get().replace(',','.'))} for _,sc,sec in rows]
                assert all(math.isfinite(x['seconds']) and .1<=x['seconds']<=86400 for x in steps),'Varighet må være 0,1–86400 sekunder'
                d=copy.deepcopy(self.data); item=dict(name=n,color=col,loop=loop.get(),steps=steps,sequence_takeover=takeover.get())
                item.update(read_folder())
                self.set_api_button_fields(item,index,api_enabled,api_name,web_enabled)
                if index is None: d['show_buttons'].append(item)
                else: d['show_buttons'][index]=item
                self.save(d,reset=False); self.show_page()
            except Exception as e: self.error(e)
        self.btn(p,'Lagre knapp',save)
        if index is not None:
            def delete():
                if not messagebox.askyesno('Slett','Slette showknappen?',parent=self): return
                d=copy.deepcopy(self.data); d['show_buttons'].pop(index); self.save(d,reset=False); self.show_page()
            self.btn(p,'Slett knapp',delete,fg_color='#a83232')
    def stop_show_sequences(self):
        self.stop_playback(restore=True); self.stop_sequence_takeover()

    def stop_sequence_takeover(self):
        was_active=self.sequence_takeover is not None
        self.sequence_takeover=None
        self.takeover_border.configure(fg_color='transparent')
        self.takeover_status.pack_forget()
        self.takeover_stop.pack_forget()
        if was_active: self.update_player()

    def prepare_sequence_steps(self,b,takeover=False):
        """Both sequence types validate the same scene-loading policy."""
        if not b.get('steps') or not (self.data['fixtures'] or self.data.get('wled_devices')):
            raise ValueError('Ingen trinn eller armaturer')
        prepared=[]
        for number,step in enumerate(b['steps'],1):
            label='Ukjent trinn'
            try:
                if not isinstance(step,dict): raise ValueError('Ugyldig sekvenstrinn')
                try: seconds=float(step.get('seconds'))
                except (TypeError,ValueError): raise ValueError('Ugyldig trinnvarighet') from None
                if not math.isfinite(seconds) or not .1<=seconds<=86400:
                    raise ValueError('Varigheten må være 0,1–86400 sekunder')
                if 'preset' in step:
                    label='Makro'
                    item=self.data['presets'].get(step['preset'])
                    if not isinstance(item,dict):
                        raise ValueError('Makroen finnes ikke lenger. Rediger sekvensen og velg en gyldig makro.')
                    label='Makro: '+item.get('name','Ukjent')
                    self.resolve_preset_targets(item)
                    prepared.append((item['name'],seconds,{'preset':copy.deepcopy(item)}))
                    continue
                name=step.get('scene')
                label='Scene: '+str(name or 'Ikke valgt')
                scene=self.data['scenes'].get(name)
                if not isinstance(scene,dict):
                    raise ValueError('Scenen finnes ikke lenger. Rediger sekvensen og velg en gyldig scene.')
                for device in self.data.get('wled_devices',[]):
                    if device['id'] in scene and 'seg' not in self.states.get(wled_key(device),{}):
                        raise ValueError('Koble til '+device['name']+' før sekvensen startes, slik at tidligere lysoppsett kan gjenopprettes.')
                states=self.scene_states(name)
                if not states and not any(wled_key(device) in self.states for device in self.data.get('wled_devices',[])):
                    raise ValueError('Scenen inneholder ingen tilgjengelige armaturer. Oppdater scenen i Dev-mode.')
                prepared.append((name,seconds,states))
            except (KeyError,TypeError,ValueError) as e:
                detail=str(e) if not isinstance(e,KeyError) else 'Lagrede scenedata eller makrodata mangler nødvendige felter. Oppdater trinnet i Dev-mode.'
                raise ValueError(f'Trinn {number} ({label}): {detail}') from e
        return prepared

    def start_sequence_takeover(self,b,raise_errors=False):
        self.stop_effect_test()
        # Freeze scene definitions, not the underlying manual state.
        try:
            steps=self.prepare_sequence_steps(b,takeover=True)
        except Exception as e:
            if raise_errors: raise ValueError('Takeover kan ikke startes: '+str(e)) from e
            return self.error('Takeover kan ikke startes: '+str(e))
        self.sequence_takeover=dict(name=b['name'],steps=steps,loop=b.get('loop',False),index=0,deadline=0,states=copy.deepcopy(self.states))
        self.advance_sequence_takeover()
        return self.sequence_takeover is not None

    def advance_sequence_takeover(self):
        p=self.sequence_takeover
        if p is None or time.monotonic()<p['deadline']: return
        i=p['index']
        if i>=len(p['steps']):
            if not p['loop']: self.stop_sequence_takeover(); return
            i=0
        name,seconds,states=p['steps'][i]
        if 'preset' in states:
            try: self.apply_preset_states(states['preset'],p['states'])
            except Exception as e:
                self.stop_sequence_takeover(); self.playback_message('Takeover stoppet: '+str(e)); return
        else:
            previous_wled={k:v for k,v in p['states'].items() if isinstance(k,str)}
            p['states']={**previous_wled,**copy.deepcopy(states)}
        p['index']=i+1; p['deadline']=time.monotonic()+seconds
        self.takeover_border.configure(fg_color='#FF2020')
        if not self.takeover_status.winfo_manager():
            self.takeover_status.pack(fill='x',padx=8,pady=6,before=self.nav_items._parent_frame)
            self.takeover_stop.pack(side='bottom',fill='x',padx=8,pady=4,before=self.nav_items._parent_frame)
        self.takeover_status.configure(text=f"TAKEOVER-SEKVENS AKTIV\n{p['name']}\n{i+1}/{len(p['steps'])}: {name}",fg_color='#a83232')

    def start_playback(self,b,raise_errors=False):
        if b.get('sequence_takeover', b.get('scene_takeover', False)): return self.start_sequence_takeover(b,raise_errors)
        try:
            self.prepare_sequence_steps(b,takeover=False)
        except Exception as e:
            if raise_errors: raise
            return self.error(e)
        self.stop_playback(restore=True); self.playback=dict(button=copy.deepcopy(b),index=0,deadline=0,previous_states=copy.deepcopy(self.states),previous_player_source=copy.deepcopy(getattr(self,'player_source',('manual','Manuelt lysoppsett','')))); self.advance_playback()
        return self.playback is not None
    def advance_playback(self):
        p=self.playback
        if p is None or time.monotonic()<p['deadline']: return
        b=p['button']; steps=b.get('steps',[]); i=p['index']
        if not steps:
            self.stop_playback(restore=True); return
        if i>=len(steps):
            if not b.get('loop',False):
                self.stop_playback(restore=True,message='Ferdig – tidligere oppsett gjenopprettet'); return
            i=0
        step=steps[i]
        if 'preset' in step:
            label=self.data['presets'].get(step['preset'],{}).get('name','Mangler makro')
            ok=self.activate_preset(step['preset'],show=False)
        else:
            label=step['scene']; ok=self.activate_scene(label,show=False)
        if not ok:
            self.stop_playback(restore=True,message='Stoppet: inkompatibelt eller manglende trinn '+label+' – tidligere oppsett gjenopprettet'); return
        p['index']=i+1; p['deadline']=time.monotonic()+step['seconds']; p['step_label']=label; self.playback_message(f"{b['name']} · {i+1}/{len(steps)} · {label}")

    def effect_options(self,model,kind,current=None):
        opts={'Ingen custom-effekt':None}
        for ident,e in self.data.get('effects',{}).items():
            if effect_compatible(e,model,kind): opts[e['name']+' · '+ident[:6]]=e
        if effect_compatible(current,model,kind) and current not in opts.values(): opts['Lagret: '+current['name']]=current
        return opts

    def effect_channel_allowed(self,c,kind):
        return effect_channel_allowed(c,kind)

    def effects_page(self,kind):
        if not self.require_dev(): return
        p=self.page('Bevegelseseffekter' if kind=='Bevegelse' else 'Lyseffekter')
        if not hasattr(self,'effect_library_query'): self.effect_library_query={}
        search=ctk.CTkEntry(p,placeholder_text='Søk etter effekt, modell eller kanal ...',height=38)
        search.pack(fill='x',padx=8,pady=(0,8))
        previous=self.effect_library_query.get(kind,'')
        if previous: search.insert(0,previous)
        area=ctk.CTkFrame(p,fg_color='transparent'); area.pack(fill='x',padx=4)
        models=self.data['models']
        library={}
        for ident,e in self.data.get('effects',{}).items():
            if e.get('kind')!=kind: continue
            library.setdefault(e.get('model_name') or 'Ukjent modell',[]).append((ident,e))
        wave_labels={'Kurve':'Egendefinert kurve','Trinn':'Egendefinerte trinn'}

        def details(e,model):
            compatible=model is not None and effect_compatible(e,model,kind)
            # Don't label old tracks with new channel names if the model has changed.
            channels=model if compatible else e.get('model',[])
            tracks=e.get('tracks',{})
            names=[]; waves=[]
            for j,track in tracks.items():
                try:
                    index=int(j)
                    if not 0<=index<len(channels): raise IndexError()
                    names.append(f'{index+1}: {channel_name(channels[index])}')
                except (ValueError,TypeError,IndexError,KeyError,AttributeError):
                    names.append('Kanal '+str(j))
                wave=track.get('wave','Ukjent') if isinstance(track,dict) else 'Ukjent'
                name=wave_labels.get(wave,wave)
                if name not in waves: waves.append(name)
            for pending in e.get('review_tracks',[]):
                names.append(pending.get('label','Ukjent kanal')+' (velg på nytt)')
                wave=pending.get('track',{}).get('wave','Ukjent')
                name=wave_labels.get(wave,wave)
                if name not in waves: waves.append(name)
            return compatible,names,waves

        def render(event=None):
            # Rebuild only the effect list, leaving focus and the search text untouched.
            for child in area.winfo_children(): child.destroy()
            query=search.get().strip().casefold()
            self.effect_library_query[kind]=search.get()
            shown=0
            for model_name in sorted(set(models)|set(library), key=str.casefold):
                model=models.get(model_name)
                can_create=model is not None and any(self.effect_channel_allowed(c,kind) for c in model)
                all_effects=sorted(library.get(model_name,[]),key=lambda pair:pair[1].get('name','').casefold())
                if not can_create and not all_effects: continue
                model_match=not query or query in model_name.casefold()
                effects=[]
                for ident,e in all_effects:
                    compatible,names,waves=details(e,model)
                    if model_match or query in ' '.join([e.get('name',''),*names,*waves]).casefold():
                        effects.append((ident,e,compatible,names,waves))
                if not model_match and not effects: continue
                shown+=1
                shell=ctk.CTkFrame(area,fg_color='#293f59',corner_radius=10)
                shell.pack(fill='x',padx=4,pady=6)
                header=ctk.CTkFrame(shell,fg_color='transparent'); header.pack(fill='x',padx=8,pady=8)
                key=('effect-library',kind,model_name)
                if not hasattr(self,'seen_sections'): self.seen_sections=set()
                if key not in self.seen_sections:
                    self.seen_sections.add(key); self.expanded_sections.add(key)
                body=ctk.CTkFrame(shell,fg_color='transparent')
                expanded=[bool(query) or key in self.expanded_sections]
                populated=[False]
                count=f'{len(effects)}/{len(all_effects)}' if query and len(effects)!=len(all_effects) else str(len(all_effects))
                heading=f'{model_name}  ·  {count} '+('effekt' if len(all_effects)==1 else 'effekter')
                if can_create:
                    ctk.CTkButton(header,text='+ Ny effekt',height=36,width=110,fg_color='#28734e',
                                  command=lambda name=model_name:self.effect_editor(kind,name)).pack(side='right',padx=(8,0))
                toggle=ctk.CTkButton(header,text='',anchor='w',font=('Arial',16,'bold'),height=36,fg_color='#344e6c')
                toggle.pack(side='left',fill='x',expand=True)

                def populate(body=body,effects=effects,model=model,model_name=model_name,done=populated):
                    if done[0]: return
                    done[0]=True
                    if model is None:
                        ctk.CTkLabel(body,text='Armaturmodellen mangler. Velg en annen modell for å gjenopprette de lagrede kurvene.',
                                     text_color='#ffbd65',wraplength=490,justify='left').pack(anchor='w',padx=10,pady=4)
                    if not effects:
                        ctk.CTkLabel(body,text='Ingen lagrede effekter' if not query else 'Ingen effekter samsvarer med søket',
                                     text_color='#a9bfd8').pack(anchor='w',padx=10,pady=8)
                        return
                    grid=ctk.CTkFrame(body,fg_color='transparent'); grid.pack(fill='x',padx=4,pady=(0,5))
                    cards=[]
                    for ident,e,compatible,names,waves in effects:
                        card=ctk.CTkFrame(grid,fg_color='#20334B',corner_radius=9,border_width=1,border_color='#405675')
                        cards.append(card)
                        ctk.CTkLabel(card,text=e.get('name','Uten navn'),font=('Arial',17,'bold'),anchor='w',wraplength=210,justify='left').pack(fill='x',padx=12,pady=(10,3))
                        ctk.CTkLabel(card,text=f'{len(names)} '+('kanal' if len(names)==1 else 'kanaler'),text_color='#a9bfd8').pack(anchor='w',padx=12)
                        listed=', '.join(names[:4])
                        if len(names)>4: listed+=f' +{len(names)-4}'
                        ctk.CTkLabel(card,text=listed or 'Ingen kanaler',wraplength=210,justify='left',anchor='w').pack(fill='x',padx=12,pady=(2,4))
                        ctk.CTkLabel(card,text=' · '.join(waves[:3])+ (f' +{len(waves)-3}' if len(waves)>3 else '') if waves else 'Ingen kurveform',
                                     text_color='#a9bfd8',wraplength=210,justify='left',anchor='w').pack(fill='x',padx=12,pady=(0,6))
                        if not compatible:
                            ctk.CTkLabel(card,text='Modellen er endret' if model is not None else 'Modellen mangler',text_color='#ffbd65',wraplength=210).pack(anchor='w',padx=12,pady=(0,4))
                        ctk.CTkButton(card,text='Rediger' if compatible else 'Gjenopprett / rediger',height=34,
                                      command=lambda ident=ident,name=model_name:self.effect_editor(kind,name,ident)).pack(side='bottom',fill='x',padx=10,pady=(4,10))
                    cols_before=[0]
                    def reflow(event=None):
                        cols=max(1,min(3,grid.winfo_width()//260))
                        if cols==cols_before[0]: return
                        cols_before[0]=cols
                        for col in range(3): grid.grid_columnconfigure(col,weight=1 if col<cols else 0,uniform='effect' if col<cols else '')
                        for i,card in enumerate(cards):
                            card.grid(row=i//cols,column=i%cols,sticky='nsew',padx=4,pady=4)
                    grid.bind('<Configure>',reflow,add='+'); reflow()

                def refresh(body=body,toggle=toggle,heading=heading,expanded=expanded,populate=populate):
                    toggle.configure(text=('▼  ' if expanded[0] else '▶  ')+heading)
                    if expanded[0]:
                        body.pack(fill='x',padx=8,pady=(0,5)); populate()
                    else: body.pack_forget()
                def flip(expanded=expanded,key=key,refresh=refresh):
                    expanded[0]=not expanded[0]
                    if not query:
                        if expanded[0]: self.expanded_sections.add(key)
                        else: self.expanded_sections.discard(key)
                    refresh()
                toggle.configure(command=flip); refresh()
            if not shown:
                msg='Ingen treff' if query else ('Ingen armaturmodeller med kanaler for denne effekttypen.' if models else 'Opprett en armaturmodell før du lager effekter.')
                ctk.CTkLabel(area,text=msg,text_color='#a9bfd8',wraplength=500).pack(anchor='w',padx=10,pady=16)
        search.bind('<KeyRelease>',render)
        render()

    def effect_recovery_page(self,kind,model_name,ident,old):
        model=self.data['models'][model_name]
        kept,pending=effect_review_data(old,model,kind)
        p=self.page('Gjenopprett '+kind.lower()+'seffekt')
        self.btn(p,'‹ Tilbake til effekter',lambda:self.effects_page(kind),fg_color='#344e6c')
        ctk.CTkLabel(p,text=old.get('name','Effekt'),font=('Arial',22,'bold')).pack(anchor='w',padx=8,pady=8)
        ctk.CTkLabel(p,text='De lagrede kurvene er beholdt. Velg den nye kanalen for hver uavklart kurve, eller fjern den eksplisitt. '+str(len(kept))+' kompatible kurver beholdes automatisk.',
                     wraplength=620,justify='left').pack(anchor='w',padx=8,pady=5)
        options={f'Kanal {j+1}: {channel_name(c)}':str(j) for j,c in enumerate(model) if effect_channel_allowed(c,kind) and str(j) not in kept}
        choices=['Velg kanal …','Fjern denne kurven']+list(options)
        rows=[]
        for entry in pending:
            row=ctk.CTkFrame(p,fg_color='#20334B'); row.pack(fill='x',padx=8,pady=5)
            ctk.CTkLabel(row,text=entry.get('label','Ukjent kanal')+' · '+entry.get('reason','Kontroller kanalen'),wraplength=620,justify='left',text_color='#ffbd65').pack(anchor='w',padx=8,pady=4)
            tr=entry['track']
            ctk.CTkLabel(row,text=f"{tr.get('wave','Kurve')} · {tr.get('lo',0)}–{tr.get('hi',255)} · {tr.get('hz',.2)} Hz · fase {tr.get('phase',0)}°",wraplength=620,justify='left').pack(anchor='w',padx=8)
            opt=ctk.CTkOptionMenu(row,values=choices); opt.set(choices[0]); opt.pack(fill='x',padx=8,pady=6)
            rows.append((entry,opt))
        def proceed():
            tracks=copy.deepcopy(kept)
            for entry,opt in rows:
                selected=opt.get()
                if selected==choices[0]: return self.error('Velg kanal eller fjern hver uavklart kurve.')
                if selected==choices[1]: continue
                j=options[selected]
                if j in tracks: return self.error('To kurver kan ikke bruke samme kanal. Velg forskjellige kanaler.')
                tracks[j]=copy.deepcopy(entry['track'])
            draft=dict(old,name=old.get('name',''),model_name=model_name,model=electrical_model(model),tracks=tracks)
            draft.pop('model_review_required',None); draft.pop('review_tracks',None)
            self.effect_editor(kind,model_name,ident,draft=draft)
        self.btn(p,'Fortsett til effekteditor',proceed,fg_color='#28734e')

    def effect_editor(self,kind,model_name,ident=None,draft=None):
        if not self.require_dev(): return
        old=self.data.get('effects',{}).get(ident,{}) if draft is None else draft
        model=self.data['models'].get(model_name)
        if model is None:
            options=[name for name,m in self.data['models'].items() if any(effect_channel_allowed(c,kind) for c in m)]
            if not options: return self.error('Ingen modeller med kompatible kanaler finnes.')
            p=self.page('Velg armaturmodell'); self.btn(p,'‹ Tilbake til effekter',lambda:self.effects_page(kind))
            ctk.CTkLabel(p,text='Velg ny armaturmodell for «'+old.get('name','Effekt')+'». Kurvene beholdes til du lagrer.',wraplength=560).pack(anchor='w',padx=8,pady=8)
            opt=ctk.CTkOptionMenu(p,values=options); opt.pack(fill='x',padx=8)
            self.btn(p,'Velg modell',lambda:self.effect_editor(kind,opt.get(),ident),fg_color='#28734e')
            return
        if old and draft is None and (not effect_compatible(old,model,kind) or old.get('model_name')!=model_name):
            return self.effect_recovery_page(kind,model_name,ident,old)
        p=self.page('Rediger '+kind.lower()+'seffekt'); self.btn(p,'‹ Tilbake til effekter',lambda:self.effects_page(kind),fg_color='#344e6c'); name=self.entry(p,'Navn',old.get('name',''))
        ctk.CTkLabel(p,text='Pan/Tilt: 0–255 tilsvarer -100 til +100 % av bredde/høyde. Andre kanaler: direkte DMX.\nVelg kanal og kurveform. Grafen viser én periode.').pack(anchor='w',padx=8)
        if draft is not None:
            ctk.CTkLabel(p,text='Kontroller kurvene på de nye kanalene. Endringene lagres først når du trykker Lagre effekt.',text_color='#ffbd65',wraplength=550).pack(anchor='w',padx=8,pady=5)
        testbar=ctk.CTkFrame(p); testbar.pack(fill='x',padx=8,pady=8)
        ctk.CTkLabel(testbar,text='Live-test på fysisk armatur',font=('Arial',16,'bold')).pack(anchor='w',padx=8)
        targets={f"{f['name']} · U{f['universe']} / {f['address']}":i for i,f in enumerate(self.data['fixtures']) if f['model']==model_name}
        target=ctk.CTkOptionMenu(testbar,values=list(targets) or ['Ingen kompatible armaturer'],command=lambda _:self.stop_effect_test()); target.pack(fill='x',padx=8,pady=4)
        status=ctk.CTkLabel(testbar,text='Test av'); status.pack(anchor='w',padx=8)
        rows=[]
        for j,c in enumerate(model):
            if not self.effect_channel_allowed(c,kind): continue
            tr=old.get('tracks',{}).get(str(j),{})
            rows.append(self.effect_track_editor(p,j,c,tr))
        def read_effect():
                n=name.get().strip(); tracks={}
                for j,on,w,fields,points,inv in rows:
                    if not on.get(): continue
                    lo,hi,hz,phase=[float(x.get().replace(',','.')) for x in fields]
                    pts=[float(x.replace(',','.')) for x in points.get().split(';')] if w.get() in ('Kurve','Trinn') else [0,1]
                    if not all(math.isfinite(x) for x in [lo,hi,hz,phase,*pts]) or not (0<=lo<=hi<=255 and .001<=hz<=20 and 0<=phase<=360 and pts and all(0<=x<=1 for x in pts)): raise ValueError('Ugyldig effektverdi')
                    tracks[str(j)]=dict(wave=w.get(),lo=lo,hi=hi,hz=hz,phase=phase,points=pts,invert=inv.get())
                if not tracks: raise ValueError('Velg minst én kanal')
                return dict(name=n,kind=kind,model_name=model_name,model=electrical_model(model),tracks=tracks)
        def start_test():
            try:
                if self.sequence_takeover is not None: raise ValueError('Stopp Takeover først')
                if target.get() not in targets: raise ValueError('Velg en armatur')
                read_effect()
                self.stop_effect_test()
                self.effect_test=dict(index=targets[target.get()],read=read_effect,status=status,time=0)
                status.configure(text='LIVE-TEST AKTIV',text_color='#ffbd65')
            except Exception as e: self.error(e)
        self.btn(testbar,'Start live-test',start_test,fg_color='#28734e')
        self.btn(testbar,'Stopp live-test',self.stop_effect_test,fg_color='#a83232')
        def save():
            try:
                effect=read_effect()
                if not effect['name']: raise ValueError('Oppgi navn')
                d=copy.deepcopy(self.data); d.setdefault('effects',{})[ident or uuid.uuid4().hex]=effect
                self.save(d,reset=False); self.effects_page(kind)
            except Exception as e: self.error(e)
        self.btn(p,'Lagre effekt',save,fg_color='#28734e')
        if ident:
            def delete():
                if not messagebox.askyesno('Slett effekt','Slette fra biblioteket? Lagrede scener og makroer beholder sine kopier.',parent=self): return
                d=copy.deepcopy(self.data); del d['effects'][ident]; self.save(d,reset=False); self.effects_page(kind)
            self.btn(p,'Slett effekt',delete,fg_color='#a83232')

    def stop_effect_test(self):
        test=getattr(self,'effect_test',None)
        self.effect_test=None
        if test and test['status'].winfo_exists():
            test['status'].configure(text='Test av',text_color=('gray10','gray90'))

    def apply_effect_test(self,dt):
        test=getattr(self,'effect_test',None)
        if not test: return
        if not self.dev_mode or self.sequence_takeover is not None:
            self.stop_effect_test(); return
        try:
            effect=test['read'](); i=test['index']; f=self.data['fixtures'][i]
            model=self.data['models'][f['model']]
            if not effect_compatible(effect,model,effect['kind']): raise ValueError('Inkompatibel modell')
            test['time']+=dt
            values=effect_values(effect,model,f,self.fixture_state(i),test['time'],effect['kind'])
        except (ValueError,TypeError,IndexError,KeyError,tk.TclError):
            test['status'].configure(text='Test pauset – kontroller verdiene',text_color='#ffbd65'); return
        test['status'].configure(text='LIVE-TEST AKTIV',text_color='#ffbd65')
        for j,v in values.items():
            self.frames[f['universe']][f['address']-1+j]=max(0,min(255,int(v)))

    def effect_track_editor(self,p,j,c,tr):
        box=ctk.CTkFrame(p); box.pack(fill='x',pady=5)
        enabled=tk.BooleanVar(value=bool(tr))
        check=ctk.CTkCheckBox(box,text=f"Kanal {j+1}: {channel_name(c)}",variable=enabled); check.pack(anchor='w',padx=8,pady=8)
        panel=ctk.CTkFrame(box,fg_color='transparent')
        labels={k:k for k in WAVES}; labels.update(Kurve='Egendefinert kurve',Trinn='Egendefinerte trinn')
        reverse={v:k for k,v in labels.items()}; w=tk.StringVar(value=tr.get('wave','Sinus'))
        ctk.CTkLabel(panel,text='Kurveform').pack(anchor='w',padx=8)
        menu=ctk.CTkOptionMenu(panel,values=list(labels.values()),command=lambda v:(w.set(reverse[v]),refresh())); menu.set(labels[w.get()]); menu.pack(fill='x',padx=8)
        hint=ctk.CTkLabel(panel,text=''); hint.pack(anchor='w',padx=8)
        graph=tk.Canvas(panel,height=180,bg='#172638',highlightthickness=0); graph.pack(fill='x',padx=8,pady=6)
        settings=ctk.CTkFrame(panel,fg_color='transparent'); settings.pack(fill='x'); fields=[]
        for k,(key,label,default) in enumerate([('lo','Minimum',0),('hi','Maksimum',255),('hz','Hastighet (Hz)',.2),('phase','Fase (grader)',0)]):
            cell=ctk.CTkFrame(settings,fg_color='transparent'); cell.grid(row=k//2,column=k%2,sticky='ew'); settings.grid_columnconfigure(k%2,weight=1); fields.append(self.entry(cell,label,tr.get(key,default)))
        inv=tk.BooleanVar(value=tr.get('invert',False)); ctk.CTkCheckBox(panel,text='Inverter kurve',variable=inv,command=lambda:refresh()).pack(anchor='w',padx=8,pady=5)
        custom=ctk.CTkFrame(panel); points=self.entry(custom,'Knutepunkter (0–1, semikolon)',';'.join(map(str,tr.get('points',[0,1]))))
        ctk.CTkLabel(custom,text='Dra oransje punkter opp/ned. Punktene har lik tidsavstand.').pack(anchor='w',padx=8)
        def pts():
            v=[float(x.replace(',','.')) for x in points.get().split(';')]
            if not v or not all(0<=x<=1 for x in v): raise ValueError()
            return v
        def put(v):
            points.delete(0,'end'); points.insert(0,';'.join(map(str,v))); refresh()
        def count(d):
            try: v=pts()
            except ValueError: v=[0,1]
            if d>0: v.append(v[-1])
            elif len(v)>1: v.pop()
            put(v)
        self.btn(custom,'+ Punkt',lambda:count(1)); self.btn(custom,'− Siste punkt',lambda:count(-1))
        def bounds(): return 38,12,max(39,graph.winfo_width()-12),max(13,graph.winfo_height()-25)
        def refresh(*args):
            kind=w.get(); editable=kind in ('Kurve','Trinn')
            hint.configure(text={'Kurve':'Egendefinert · gradvise overganger','Trinn':'Egendefinert · direkte overganger'}.get(kind,'Forhåndsdefinert kurve'))
            if editable:
                if not custom.winfo_manager(): custom.pack(fill='x',padx=8,pady=5)
            else: custom.pack_forget()
            graph.delete('all'); x0,y0,x1,y1=bounds()
            try:
                lo,hi,hz,phase=[float(f.get().replace(',','.')) for f in fields]
                if not (0<=lo<=hi<=255 and .001<=hz<=20 and 0<=phase<=360): raise ValueError()
                v=pts() if editable else [0,1]; track=dict(wave=kind,lo=lo,hi=hi,hz=hz,phase=phase,points=v,invert=inv.get())
                def xy(x,y): return x0+x*(x1-x0),y1-y/255*(y1-y0)
                for n in (0,64,128,192,255):
                    _,y=xy(0,n); graph.create_line(x0,y,x1,y,fill='#34485e'); graph.create_text(x0-5,y,text=str(n),anchor='e',fill='white')
                graph.create_text(x0,y1+12,text='0 s',anchor='w',fill='white'); graph.create_text(x1,y1+12,text=f'{1/hz:.3g} s',anchor='e',fill='white')
                coords=[]
                for i in range(401): coords.extend(xy(i/400,wave_value(track,i/400/hz)))
                graph.create_line(*coords,fill='#75c7ff',width=2)
                if editable:
                    for i,n in enumerate(v):
                        x,y=xy(i/len(v),255*n); graph.create_oval(x-4,y-4,x+4,y+4,fill='#ffbd65',outline='')
                    graph.create_text(x1,y0+7,text='Oransje: kildepunkter før skalering/fase',anchor='ne',fill='#ffbd65')
            except (ValueError,OverflowError,ZeroDivisionError): graph.create_text((x0+x1)/2,(y0+y1)/2,text='Kontroller verdiene',fill='white')
        drag=[None]
        def move(e):
            if drag[0] is None: return
            try: v=pts()
            except ValueError: return
            x0,y0,x1,y1=bounds(); v[drag[0]]=round(max(0,min(1,(y1-e.y)/(y1-y0))),4); put(v)
        def start(e):
            if w.get() not in ('Kurve','Trinn'): return
            try: v=pts()
            except ValueError: return
            x0,y0,x1,y1=bounds(); drag[0]=max(0,min(len(v)-1,round((e.x-x0)/(x1-x0)*len(v)))); move(e)
        graph.bind('<Button-1>',start); graph.bind('<B1-Motion>',move); graph.bind('<ButtonRelease-1>',lambda e:drag.__setitem__(0,None)); graph.bind('<Configure>',refresh)
        for f in fields+[points]: f.bind('<KeyRelease>',refresh)
        def toggle():
            if enabled.get(): panel.pack(fill='x',padx=4,pady=4); refresh()
            else: panel.pack_forget()
        check.configure(command=toggle); toggle()
        return j,enabled,w,fields,points,inv

    def select_effect(self,i,key,e):
        self.stop_playback(); st=self.fixture_state(i); st[key]=copy.deepcopy(e); st[key+'_time']=0; self.mark_player_manual()

    def presets_page(self):
        if not self.require_dev(): return
        p=self.page('Makroer')
        ctk.CTkLabel(p,text='Endrer bare valgte DMX-kanaler, bevegelsesparametere og WLED-innstillinger.').pack(pady=8)
        if self.dev_mode: self.btn(p,'+ Ny makro',self.preset_editor)
        add_card=self.compact_grid(p)
        for ident,item in self.data['presets'].items():
            card=add_card()
            self.btn(card,item['name'] if len(item['name'])<=22 else item['name'][:21]+'…',lambda ident=ident:self.activate_preset(ident),width=190,height=52,font=('Arial',15,'bold'))
            ctk.CTkLabel(card,text=f"{len(item['targets'])} armaturer").pack()
            if self.dev_mode: self.btn(card,'Rediger',lambda ident=ident:self.preset_editor(ident))

    def wled_preset_fields(self,p,old):
        # Shared editor layout: checkbox for each parameter, with its own value.
        rows=[]; retained=[]
        for device in self.data.get('wled_devices',[]):
            fid=device['id']; key=wled_key(device)
            saved_target=old.get('targets',{}).get(fid,{})
            saved=saved_target.get('values',{}) if saved_target.get('type')=='wled' else {}
            box=self.fold_section(p,('preset-wled',fid),device['name']+' · WLED',bool(saved))
            state=self.states.get(key)
            if not device.get('mac') or state is None or 'seg' not in state:
                ctk.CTkLabel(box,text='Bekreft MAC og koble til WLED. Åpne deretter editoren på nytt for å velge verdier.',wraplength=450,justify='left').pack(anchor='w',padx=8,pady=5)
                if saved:
                    keep=tk.BooleanVar(value=True)
                    ctk.CTkCheckBox(box,text='Behold tidligere lagrede WLED-verdier',variable=keep).pack(anchor='w',padx=8,pady=5)
                    retained.append((fid,keep,copy.deepcopy(saved_target)))
                continue
            info=self.wled_workers[key].status()
            available=set()
            def add(parent,path,label,default,kind='int',lo=0,names=None):
                available.add(path)
                value=saved.get(path,default)
                row=ctk.CTkFrame(parent); row.pack(fill='x',pady=2)
                enabled=tk.BooleanVar(value=path in saved)
                ctk.CTkCheckBox(row,text=label,variable=enabled).pack(side='left',padx=5)
                if kind=='bool':
                    entry=ctk.CTkOptionMenu(row,values=['På','Av'],width=140)
                    entry.set('På' if value else 'Av'); entry.pack(side='right',padx=5)
                    read=lambda:entry.get()=='På'
                elif kind=='choice' and names:
                    opts={f'{j}: {n}':j for j,n in enumerate(names) if isinstance(n,str) and n not in ('RSVD','-','')}
                    if value not in opts.values(): opts[f'{value}: Lagret verdi']=value
                    entry=ctk.CTkOptionMenu(row,values=list(opts),width=200)
                    entry.set(next(n for n,v in opts.items() if v==value)); entry.pack(side='right',padx=5)
                    read=lambda:opts[entry.get()]
                elif kind=='color':
                    entry=ctk.CTkEntry(row,width=120); entry.insert(0,'#'+''.join(f'{v:02X}' for v in value)); entry.pack(side='right',padx=5)
                    def read():
                        h=entry.get().strip().lstrip('#')
                        if len(h) not in (6,8): raise ValueError('Farge må være #RRGGBB eller #RRGGBBWW')
                        return [int(h[i:i+2],16) for i in range(0,len(h),2)]
                    def pick():
                        try: rgb=read()
                        except ValueError: rgb=list(default)
                        _,chosen=colorchooser.askcolor(color='#%02x%02x%02x'%tuple(rgb[:3]),parent=self,title='Velg makrofarge')
                        if chosen:
                            entry.delete(0,'end'); entry.insert(0,chosen.upper()+(''.join(f'{v:02X}' for v in rgb[3:]))); enabled.set(True)
                    ctk.CTkButton(row,text='Velg farge',width=85,command=pick).pack(side='right',padx=4)
                else:
                    entry=ctk.CTkEntry(row,width=90); entry.insert(0,str(value)); entry.pack(side='right',padx=5)
                    def read():
                        v=int(entry.get())
                        if not lo<=v<=255: raise ValueError(f'{label}: må være {lo}–255')
                        return v
                rows.append((fid,path,enabled,read))
            add(box,'on','WLED av/på',state['on'],'bool')
            add(box,'bri','Total lysstyrke',state['bri'],lo=1)
            for segment in state['seg']:
                sid=str(segment['id']); prefix='seg:'+sid+':'
                sub=self.fold_section(box,('preset-wled-segment',fid,sid),wled_segment_label(sid,info),len(state['seg'])==1 or any(k.startswith(prefix) for k in saved))
                add(sub,prefix+'on','Segment av/på',segment['on'],'bool')
                add(sub,prefix+'bri','Segmentlysstyrke',segment['bri'],lo=1)
                for i,co in enumerate(segment['col']):
                    add(sub,prefix+'col:'+str(i),'Farge '+str(i+1),co,'color')
                add(sub,prefix+'fx','Effekt',segment['fx'],'choice',names=info['effects'])
                add(sub,prefix+'pal','Fargepalett',segment['pal'],'choice',names=info['palettes'])
                add(sub,prefix+'sx','Hastighet',segment['sx'])
                add(sub,prefix+'ix','Intensitet',segment['ix'])
            missing=set(saved)-available
            if missing:
                ctk.CTkLabel(box,text='Lagrede verdier for segmenter som ikke lenger finnes, fjernes når du lagrer.',wraplength=450,text_color='#ffbd65').pack(anchor='w',padx=8,pady=4)
        return rows,retained

    def preset_editor(self,ident=None):
        if not self.require_dev(): return
        old=self.data['presets'].get(ident,{})
        p=self.page('Rediger makro')
        name=self.entry(p,'Navn',old.get('name',''))
        ctk.CTkLabel(p,text='Huk av bare verdiene som skal endres. Verdiene kan redigeres før lagring.').pack()
        rows=[]
        for i,f in enumerate(self.data['fixtures']):
            model=self.data['models'][f['model']]
            saved=old.get('targets',{}).get(f['id'],{})
            st=self.fixture_state(i)
            box=self.fold_section(p,('preset',f['id']),f"{f['name']} · {f['model']}")
            if saved and not preset_model_compatible(saved,model):
                ctk.CTkLabel(box,text='Armaturmodellen er endret. '+('Velg kanalene på nytt.' if saved.get('model_review_required') else 'Kontroller kanalene og verdiene før lagring.'),text_color='#ffbd65',wraplength=460).pack(anchor='w',padx=8,pady=4)
                if saved.get('model_review_required'): saved={}
            fields=[]
            for j,c in enumerate(model):
                if c['role'] in ('Pan','Pan Fine','Tilt','Tilt Fine','Ubrukt'): continue
                labels=', '.join(x.get('label','') for x in controls(c) if x.get('label'))
                fields.append(('channel',str(j),f"Kanal {j+1}: {channel_name(c)} {labels}",st['values'].get(j,0 if not st['active'] else c['off']),0,255))
            a=axes(model)
            for k,label,lo,hi in PARAMS:
                if (k in ('pan','width') and 'Pan' in a) or (k in ('tilt','height') and 'Tilt' in a) or (k=='speed' and a):
                    fields.append(('param',k,label,st[k],lo,hi))
            if a: fields.append(('param','pattern','Effekt',st['pattern'],None,None))
            for kind,key in EFFECT_KEYS.items():
                fields.append(('param',key,kind+'seffekt',st.get(key),None,None))
            for kind,key,label,default,lo,hi in fields:
                values=saved.get(kind,{})
                row=ctk.CTkFrame(box); row.pack(fill='x',pady=2)
                enabled=tk.BooleanVar(value=key in values)
                ctk.CTkCheckBox(row,text=label,variable=enabled).pack(side='left',padx=5)
                if key in EFFECT_KEYS.values():
                    opts=self.effect_options(model,next(k for k,v in EFFECT_KEYS.items() if v==key),values.get(key,default)); e=ctk.CTkOptionMenu(row,values=list(opts)); e.set(next((n for n,v in opts.items() if v==values.get(key,default)),next(iter(opts)))); e.effect_options=opts
                elif key=='pattern':
                    e=ctk.CTkOptionMenu(row,values=patterns(model)); e.set(values.get(key,default))
                else:
                    e=ctk.CTkEntry(row,width=90); e.insert(0,str(values.get(key,default)))
                e.pack(side='right',padx=5)
                rows.append((f,model,kind,key,enabled,e,lo,hi))
        wled_rows,retained_wled=self.wled_preset_fields(p,old)
        def save():
            try:
                n=name.get().strip()
                if not n: raise ValueError('Oppgi navn')
                targets={}
                for f,model,kind,key,enabled,e,lo,hi in rows:
                    if not enabled.get(): continue
                    if key in EFFECT_KEYS.values(): v=copy.deepcopy(e.effect_options[e.get()])
                    elif key=='pattern': v=e.get()
                    else:
                        v=float(e.get().replace(',','.')) if key=='speed' or (kind=='param' and key in ('pan','tilt') and any(c['role']==key.capitalize()+' Fine' for c in model)) else int(e.get())
                        if not math.isfinite(v) or not lo<=v<=hi: raise ValueError(f'Ugyldig verdi: {f["name"]} / {key}')
                    target=targets.setdefault(f['id'],dict(model=electrical_model(model),channel={},param={}))
                    target[kind][key]=v
                for fid,path,enabled,read in wled_rows:
                    if enabled.get():
                        targets.setdefault(fid,dict(type='wled',values={} ))['values'][path]=read()
                for fid,keep,saved_target in retained_wled:
                    if keep.get(): targets[fid]=saved_target
                # Validate new values against the current known state. Existing offline targets
                # may be retained without changing any of their saved parameters.
                for device in self.data.get('wled_devices',[]):
                    target=targets.get(device['id']); state=self.states.get(wled_key(device))
                    if target and state is not None and 'seg' in state:
                        apply_wled_values(state,target['values'])
                if not targets: raise ValueError('Velg minst én verdi')
                d=copy.deepcopy(self.data); d['presets'][ident or uuid.uuid4().hex]=dict(name=n,targets=targets)
                self.save(d,reset=False); self.presets_page()
            except Exception as e: self.error(e)
        self.btn(p,'Lagre makro',save)
        if ident:
            def delete():
                if any(b.get('preset')==ident or any(step.get('preset')==ident for step in b.get('steps',[])) for b in self.data['show_buttons']): return self.error('Makro brukes av en showknapp. Fjern koblingen først.')
                if not messagebox.askyesno('Slett makro','Slette makro?',parent=self): return
                d=copy.deepcopy(self.data); del d['presets'][ident]; self.save(d,reset=False); self.presets_page()
            self.btn(p,'Slett makro',delete,fg_color='#a83232')

    def flash_key_press(self,event):
        if self.current_page=='Scener' and event.keysym in self.flash_keys:
            self.start_preset_flash('key:'+event.keysym,*self.flash_keys[event.keysym])
            return 'break'

    def flash_key_release(self,event):
        self.release_preset_flash('key:'+event.keysym)

    def resolve_preset_targets(self,item,states=None):
        # Validate all targets before applying any changes.
        states=self.states if states is None else states
        fixtures={f['id']:(i,f) for i,f in enumerate(self.data['fixtures'])}
        devices={d['id']:d for d in self.data.get('wled_devices',[])}
        dmx_targets={}; wled_targets={}
        for fid,target in item['targets'].items():
            if target.get('type')=='wled':
                device=devices.get(fid)
                if device is None: raise ValueError('WLED-armaturet mangler. Rediger makro først.')
                if not device.get('mac'): raise ValueError(device['name']+': bekreft MAC under Armaturer først.')
                key=wled_key(device); values=target['values']
                try: apply_wled_values(states.get(key),values)
                except (ValueError,KeyError,TypeError) as e:
                    raise ValueError(device['name']+': '+str(e)) from e
                wled_targets[key]=values
            else:
                if fid not in fixtures or not preset_model_compatible(target,self.data['models'][fixtures[fid][1]['model']]):
                    raise ValueError('Armatur mangler eller modellen er endret. Rediger makro først.')
                i,f=fixtures[fid]; dmx_targets[i]=target
        return dmx_targets,wled_targets

    def start_preset_flash(self,source,ident,button,color,level,raise_errors=False,display_name=None):
        if source in self.preset_flash: return True
        try:
            item=self.data['presets'].get(ident)
            if not item: raise ValueError('Makro finnes ikke')
            targets,wled_targets=self.resolve_preset_targets(item)
        except Exception as e:
            if raise_errors: raise
            return self.error(e)
        self.flash_serial+=1
        self.preset_flash[source]=dict(preset_name=item['name'],display_name=display_name,targets=copy.deepcopy(targets),wled_targets=copy.deepcopy(wled_targets),button=button,color=color,level=level,serial=self.flash_serial,motion={})
        if button is not None and button.winfo_exists(): button.configure(fg_color='#28734e')
        return True

    def release_preset_flash(self,source=None):
        for key in list(self.preset_flash) if source is None else [source]:
            flash=self.preset_flash.pop(key,None)
            if flash is None: continue
            button=flash['button']
            if button is not None and button.winfo_exists() and not any(x['button'] is button for x in self.preset_flash.values()):
                button.configure(fg_color=flash['color'])

    def apply_takeover(self,dt):
        # Overlay only the selected DMX channels; base state is never overwritten.
        for flash in sorted(self.preset_flash.values(),key=lambda x:(x['level'],x['serial'])):
            for i,target in flash['targets'].items():
                f=self.data['fixtures'][i]; model=self.data['models'][f['model']]
                values={int(k):v for k,v in target['channel'].items()}
                params=dict(target['param'])
                if 'pattern' in params and 'movement_effect' not in params: params['movement_effect']=None
                if params:
                    base=self.fixture_state(i)
                    motion=flash['motion'].setdefault(i,{k:copy.deepcopy(base[k]) for k in ('phase','elapsed','random','target')})
                    st={**base,**motion,**params}
                    pos=self.motion_position(st,f,dt)
                    motion.update({k:st[k] for k in ('phase','elapsed','random','target')})
                    for j,c in enumerate(model):
                        role=c['role']
                        for axis,keys in [('Pan',{'pan','width','pattern','speed'}),('Tilt',{'tilt','height','pattern','speed'})]:
                            if role in (axis,axis+' Fine') and keys & params.keys():
                                q=round(pos[axis=='Tilt']/255*65535)
                                values[j]=q%256 if role.endswith('Fine') else q//256
                for kind,key in EFFECT_KEYS.items():
                    if key not in params: continue
                    base=self.fixture_state(i); old=effect_values(base.get(key),model,f,base,base.get(key+'_time',0),kind)
                    clock=flash['motion'].setdefault(i,{})
                    clock[key+'_time']=clock.get(key+'_time',0)+dt
                    new=effect_values(params[key],model,f,{**base,**params},clock[key+'_time'],kind)
                    for j in old.keys()-new.keys():
                        c=model[j]; role=c['role']; v=base['values'].get(j,c['off']) if base['active'] or str(j) in base.get('partial',[]) else 0
                        if role in ('Pan','Pan Fine','Tilt','Tilt Fine') and (base['active'] or role in base.get('partial_motion',[])):
                            q=round(base.get('base_position',(0,0))[role.startswith('Tilt')]/255*65535); v=q%256 if role.endswith('Fine') else q//256
                        values.setdefault(j,v)
                    values.update(new)
                for j,v in values.items():
                    self.frames[f['universe']][f['address']-1+j]=max(0,min(255,int(v)))

    def activate_preset(self,ident,show=True,raise_errors=False):
        item=self.data['presets'].get(ident)
        if not item:
            if raise_errors: raise ValueError('Makro finnes ikke')
            if show: self.error('Makro finnes ikke')
            return False
        try:
            self.resolve_preset_targets(item)
            if show: self.stop_playback()
            self.apply_preset_states(item,self.states)
        except Exception as e:
            if raise_errors: raise
            if show: self.error(e)
            return False
        self.player_source=('preset',item['name'],'Valgte makrokanaler aktivert')
        if show:
            self.playback_message('Makro aktivert: '+item['name'])
        return True

    def apply_preset_states(self,item,states):
        dmx_targets,wled_targets=self.resolve_preset_targets(item,states)
        wled_updates={key:apply_wled_values(states[key],values) for key,values in wled_targets.items()}
        for i,target in dmx_targets.items():
            st=states.setdefault(i,dict(values={},pattern='Statisk',pan=128,tilt=128,width=40,height=30,speed=.2,phase=0,active=False,random=(0,0),target=(0,0),elapsed=0))
            st['values'].update({int(k):v for k,v in target['channel'].items()})
            if 'pattern' in target['param'] and 'movement_effect' not in target['param']: st['movement_effect']=None
            st.update(copy.deepcopy(target['param']))
            for key in EFFECT_KEYS.values():
                if key in target['param']: st[key+'_time']=0
            if not st['active']:
                st['partial']=list(set(st.get('partial',[])) | set(target['channel']))
                if target['param']:
                    roles=set(st.get('partial_motion',[]))
                    for axis,keys in [('Pan',{'pan','width','pattern','speed'}),('Tilt',{'tilt','height','pattern','speed'})]:
                        if keys & target['param'].keys(): roles.update([axis,axis+' Fine'])
                    st['partial_motion']=list(roles)
        states.update(wled_updates)

    def preset_button_editor(self,index=None):
        if not self.require_dev(): return
        presets=self.data['presets']
        if not presets: return self.error('Opprett minst én makro først')
        b=self.data['show_buttons'][index] if index is not None else {}
        p=self.page('Rediger makroknapp')
        name=self.entry(p,'Knappnavn',b.get('name',''))
        color=self.entry(p,'Knappfarge (hex)',b.get('color','#344e6c'))
        options={f"{i+1}. {v['name']}":k for i,(k,v) in enumerate(presets.items())}
        opt=ctk.CTkOptionMenu(p,values=list(options)); opt.pack(fill='x',padx=8)
        opt.set(next((n for n,k in options.items() if k==b.get('preset')),next(iter(options))))
        ctk.CTkLabel(p,text='Knappetype').pack(anchor='w',padx=8)
        mode=ctk.CTkOptionMenu(p,values=['Trigger','Flash']); mode.set(b.get('mode','Trigger')); mode.pack(fill='x',padx=8)
        ctk.CTkLabel(p,text='Takeover-level (kun Flash)').pack(anchor='w',padx=8)
        level=ctk.CTkOptionMenu(p,values=['0','1','2','3','4']); level.set(str(b.get('takeover',0))); level.pack(fill='x',padx=8)
        api_enabled,api_name,web_enabled=self.api_button_fields(p,b)
        def save():
            try:
                n=name.get().strip(); col=color.get().strip()
                if not n or len(col)!=7 or not col.startswith('#'): raise ValueError('Oppgi navn og hex-farge')
                int(col[1:],16)
                d=copy.deepcopy(self.data); item=dict(name=n,color=col,preset=options[opt.get()],mode=mode.get(),takeover=int(level.get()) if mode.get()=='Flash' else 0)
                self.set_api_button_fields(item,index,api_enabled,api_name,web_enabled)
                if index is None: d['show_buttons'].append(item)
                else: d['show_buttons'][index]=item
                self.save(d,reset=False); self.scenes_page()
            except Exception as e: self.error(e)
        self.btn(p,'Lagre knapp',save)
        if index is not None:
            def delete():
                if not messagebox.askyesno('Slett','Slette makroknappen?',parent=self): return
                d=copy.deepcopy(self.data); d['show_buttons'].pop(index); self.save(d,reset=False); self.scenes_page()
            self.btn(p,'Slett knapp',delete,fg_color='#a83232')

    def watch_control(self,read,write,bindings=None,ready=None):
        # Read from the current state, not the dict that existed when the card was built.
        # Programmatic widget setters never invoke their user commands.
        cache=[object()]
        def refresh():
            value=read()
            if value==cache[0] or (ready is not None and not ready()): return
            write(value)
            cache[0]=copy.deepcopy(value)
        (self.control_refresh if bindings is None else bindings).append(refresh)
        refresh()
        return refresh

    def refresh_control_values(self):
        if self.current_page!='Lysstyring': return
        for refresh in self.control_refresh: refresh()
        self.update_previews()

    def head_card(self,p,i,f):
        s=self.fixture_state(i)
        ctk.CTkLabel(p,text=f['name'],font=('Arial',22,'bold')).pack(anchor='w',padx=14,pady=(12,0))
        ctk.CTkLabel(p,text=f"{f['model']}  •  U{f['universe']} / DMX {f['address']}",text_color='#a9bfd8').pack(anchor='w',padx=14)
        status=ctk.CTkLabel(p,text=''); status.pack(anchor='w',padx=14,pady=4)
        self.previews[i]=(None,status)
        model=self.data['models'][f['model']]; items={k:(label,default) for k,label,default in display_items(model)}
        for kind,key in EFFECT_KEYS.items():
            # An effect stored in a scene may no longer be in the effect library.
            # Reserve an anchor so this menu can appear/disappear without rebuilding the card.
            anchor=ctk.CTkFrame(p,height=1,fg_color='transparent'); anchor.pack(fill='x')
            row=ctk.CTkFrame(p,fg_color='transparent')
            ctk.CTkLabel(row,text=kind+'seffekt').pack(anchor='w',padx=8)
            opts={}
            menu=ctk.CTkOptionMenu(row,values=['Ingen custom-effekt'],command=lambda v,key=key,opts=opts:self.select_effect(i,key,opts[v])); menu.pack(fill='x',padx=8,pady=4)
            def refresh_effect(current,kind=kind,opts=opts,menu=menu,row=row,anchor=anchor):
                new=self.effect_options(model,kind,current)
                if list(new)!=list(opts): menu.configure(values=list(new))
                opts.clear(); opts.update(new)
                label=next((n for n,e in opts.items() if e==current),next(iter(opts)))
                if menu.get()!=label: menu.set(label)
                if len(opts)>1:
                    if not row.winfo_manager(): row.pack(fill='x',before=anchor)
                elif row.winfo_manager(): row.pack_forget()
            refresh_selection=self.watch_control(lambda key=key:self.fixture_state(i).get(key),refresh_effect)
            def sync_selection(key=key,refresh_selection=refresh_selection,opts=opts,menu=menu):
                refresh_selection()
                current=self.fixture_state(i).get(key)
                if opts.get(menu.get())!=current:
                    label=next((n for n,e in opts.items() if e==current),next(iter(opts)))
                    if menu.get()!=label: menu.set(label)
            self.control_refresh[-1]=sync_selection
        order=[k for k in f.get('display_order',[]) if k in items]; order += [k for k in items if k not in order]
        params={k:(label,lo,hi) for k,label,lo,hi in PARAMS}
        def draw(parent,k):
            if k=='preview':
                canvas=tk.Canvas(parent,width=235,height=80,bg='#142235',highlightthickness=0); canvas.pack(fill='x',padx=12,pady=4); self.previews[i]=(canvas,status)
            elif k=='pattern':
                menu=ctk.CTkOptionMenu(parent,values=patterns(model),command=lambda v:self.head_param(i,'pattern',v)); menu.set(s['pattern']); menu.pack(fill='x',padx=12,pady=4)
                self.control_refresh.append(lambda:menu.set(v) if menu.get()!=(v:=self.fixture_state(i)['pattern']) else None)
            elif k in params:
                label,lo,hi=params[k]
                if k in ('pan','tilt') and any(c['role']==k.capitalize()+' Fine' for c in model):
                    self.precision_slider(parent,i,k,label,s[k])
                else:
                    refresh=self.slider(parent,label,lo,hi,s[k],lambda v,k=k:self.head_param(i,k,v))
                    self.control_refresh.append(lambda k=k,refresh=refresh:refresh(self.fixture_state(i)[k]))
            else:
                j=int(k.split(':')[0]); ident=k.split(':',1)[1] if ':' in k else 'legacy'; ctrl=next(x for x in controls(model[j]) if x['id']==ident); self.channel_control(parent,i,j,{**model[j],**ctrl},items[k][0])
        folded=[]; grouped={}; groups=self.data.get('model_groups',{}).get(f['model'],[])
        for k in order:
            vis=f.get('visibility',{}).get(k,items[k][1])
            if vis=='Alltid synlig': draw(p,k)
            elif vis=='Sammenleggbar': folded.append(k)
            elif vis!='Skjult': grouped.setdefault(vis,[]).append(k)
        if folded:
            body=self.fold_section(p,(f['id'],'details'),'Flere innstillinger')
            for k in folded: draw(body,k)
        for g in groups:
            if g['name'] in grouped:
                body=self.fold_section(p,(f['id'],g['id']),g['name'],g.get('open',False))
                for k in grouped.pop(g['name']): draw(body,k)
        for name,keys in grouped.items():
            body=self.fold_section(p,(f['id'],name),name)
            for k in keys: draw(body,k)
        ctk.CTkLabel(p,text='',height=4).pack()
    def channel_control(self,p,i,j,c,label):
        mode=c.get('control','Slider'); name=c.get('label') or label
        fixture=self.data['fixtures'][i]; channel=self.data['models'][fixture['model']][j]
        default=next((x['button_off'] for x in controls(channel) if x.get('control')=='Toggle'),channel['off'])
        def get_value(): return self.fixture_state(i)['values'].get(j,default)
        value=get_value()
        if mode=='Skjult': return
        if mode in ('Toggle','Verdi'):
            def active(): return get_value()==c['button_on']
            def draw(on):
                b.configure(text=name+(' – PÅ' if on else ' – AV') if mode=='Toggle' else name+(' ✓' if on else ''),fg_color='#28734e' if on else c.get('color','#344e6c'))
            def toggle():
                self.set_channel(i,j,c['button_off'] if active() and mode=='Toggle' else c['button_on']); refresh()
            b=self.btn(p,name,toggle); refresh=self.watch_control(active,draw); return
        if mode=='Flash':
            b=self.btn(p,name+' · FLASH',lambda:None,fg_color='#344e6c')
            def press(event):
                self.stop_playback()
                if (i,j) not in self.flashes:
                    self.flashes[i,j]=(c['button_on'],None if c.get('restore',True) else c['button_off'],b)
                    b.configure(fg_color='#28734e')
                return 'break'
            def bind_press(w):
                w.bind('<ButtonPress-1>',press,add='+')
                for child in w.winfo_children(): bind_press(child)
            # Bind native children, avoiding CTkButton's restricted bind API.
            for child in b.winfo_children(): bind_press(child)
            return
        if mode=='Slider':
            refresh=self.slider(p,name,c['min'],c['max'],value,lambda v:self.set_channel(i,j,v)); self.control_refresh.append(lambda:refresh(get_value())); return
        if mode=='Tallfelt':
            e=self.entry(p,name,value)
            def display(v):
                if e.get()!=str(v): e.delete(0,'end'); e.insert(0,str(v))
            # Do not overwrite a number the user is in the middle of typing.
            def ready():
                focus=self.focus_get()
                return focus is not e and not str(focus).startswith(str(e)+'.')
            def commit(event=None):
                try:
                    v=max(c['min'],min(c['max'],int(e.get())))
                    self.set_channel(i,j,v); display(v)
                except ValueError: self.error('Skriv inn et heltall')
            e.bind('<Return>',commit); self.btn(p,'Sett verdi',commit)
            self.watch_control(get_value,display,ready=ready)
            return
        choices=parse_choices(c.get('choices',''))
        if choices:
            opt=ctk.CTkOptionMenu(p,values=list(choices),command=lambda v:self.set_channel(i,j,choices[v])); opt.set(next((n for n,v in choices.items() if v==value),'Velg verdi')); opt.pack(fill='x',padx=8,pady=4)
            def refresh_choice():
                value=get_value()
                if choices.get(opt.get())==value: return
                label=next((n for n,nv in choices.items() if nv==value),'Velg verdi')
                if opt.get()!=label: opt.set(label)
            self.control_refresh.append(refresh_choice)
    def release_flashes(self,event=None,include_api=True):
        if event is not None: self.release_preset_flash('mouse')
        elif include_api: self.release_preset_flash()
        else:
            for source in list(self.preset_flash):
                if not source.startswith('api:'): self.release_preset_flash(source)
        for (i,j),(_,release,b) in list(self.flashes.items()):
            if release is not None:
                st=self.fixture_state(i); st['active']=True; st['values'][j]=round(release); self.mark_player_manual()
            if b.winfo_exists(): b.configure(fg_color='#344e6c')
        self.flashes.clear()
    def check_flash_focus(self,event=None):
        self.after_idle(lambda: self.release_flashes(include_api=False) if self.focus_displayof() is None else None)
    def fold_section(self,parent,key,title,default=False):
        if not hasattr(self,"seen_sections"): self.seen_sections=set()
        if key not in self.seen_sections:
            self.seen_sections.add(key)
            if default: self.expanded_sections.add(key)
        shell=ctk.CTkFrame(parent,fg_color='#293f59'); shell.pack(fill='x',padx=12,pady=4)
        body=ctk.CTkFrame(shell,fg_color='transparent')
        def refresh():
            opened=key in self.expanded_sections
            button.configure(text=('▼  ' if opened else '▶  ')+title)
            if opened: body.pack(fill='x',padx=4,pady=(0,6))
            else: body.pack_forget()
        def toggle():
            if key in self.expanded_sections: self.expanded_sections.remove(key)
            else: self.expanded_sections.add(key)
            refresh()
        button=ctk.CTkButton(shell,text=title,anchor='w',fg_color='#344e6c',command=toggle)
        button.pack(fill='x',padx=4,pady=4); refresh()
        return body
    def choose_channel(self,i,j,v):
        self.set_channel(i,j,v)
    def head_param(self,i,k,v):
        self.stop_playback()
        s=self.fixture_state(i); s[k]=v; s['active']=True; self.mark_player_manual()
        if k=='pattern': s['movement_effect']=None
    def all_pattern(self,v):
        for i,f in enumerate(self.data['fixtures']):
            if v in patterns(self.data['models'][f['model']]): self.head_param(i,'pattern',v)
    def stop_all(self):self.all_pattern('Statisk')
    def update_previews(self):
        for i,(canvas,status) in getattr(self,'previews',{}).items():
            s=self.fixture_state(i); cache=self.preview_cache.setdefault(i,{})
            if cache.get('pattern')!=s['pattern']:
                status.configure(text=s['pattern']); cache['pattern']=s['pattern']
            if canvas is None: continue
            w=max(1,canvas.winfo_width()); h=max(1,canvas.winfo_height())
            x,y=s.get('position',(0,0)); x=round(8+x/255*max(0,w-16),1); y=round(8+y/255*max(0,h-16),1)
            geometry=(w,h)
            if cache.get('geometry')!=geometry:
                canvas.delete('all')
                canvas.create_line(w/2,8,w/2,h-8,fill='#405675'); canvas.create_line(8,h/2,w-8,h/2,fill='#405675')
                cache['dot']=canvas.create_oval(x-5,y-5,x+5,y+5,fill='#73b7ff',outline='')
                cache['geometry']=geometry; cache['position']=(x,y)
            elif cache.get('position')!=(x,y):
                canvas.coords(cache['dot'],x-5,y-5,x+5,y+5); cache['position']=(x,y)
    def scroll_slider_wheel(self,event):
        # Run before the slider's own widget/class bindings, and stop propagation.
        canvas=self.scroll_page._parent_canvas
        if getattr(event,'num',None)==4: steps=-1
        elif getattr(event,'num',None)==5: steps=1
        else:
            delta=event.delta
            steps=-(max(1,abs(delta)//120) if delta>0 else -max(1,abs(delta)//120)) if delta else 0
        if steps: canvas.yview_scroll(steps,'units')
        return 'break'
    def protect_slider_wheel(self,widget):
        tag='ElektraSliderWheel'
        widget.bindtags((tag,)+tuple(t for t in widget.bindtags() if t!=tag))
        for child in widget.winfo_children(): self.protect_slider_wheel(child)
    def precision_slider(self,p,i,k,label,value):
        # Store the complete 16-bit centre on the existing 0–255 scale.
        def parts(v): return divmod(max(0,min(65535,round(float(v)*257))),256)
        coarse,fine=parts(value)
        def commit(a,b): self.head_param(i,k,(a*256+b)/257)
        def coarse_change(v):
            _,b=parts(self.fixture_state(i)[k]); commit(int(v),b)
        def fine_change(v):
            a,_=parts(self.fixture_state(i)[k]); commit(a,int(v))
        refresh_coarse=self.slider(p,label,0,255,coarse,coarse_change)
        refresh_fine=self.slider(p,k.capitalize()+' – finjustering',0,255,fine,fine_change)
        def refresh(v):
            a,b=parts(v); refresh_coarse(a); refresh_fine(b)
        self.control_refresh.append(lambda:refresh(self.fixture_state(i)[k]))
        row=ctk.CTkFrame(p,fg_color='transparent'); row.pack(fill='x',padx=8,pady=(0,4))
        def nudge(delta):
            a,b=parts(self.fixture_state(i)[k]); b=max(0,min(255,b+delta))
            refresh_fine(b); commit(a,b)
        for text,delta in [('−',-1),('+',1)]:
            ctk.CTkButton(row,text=text,width=40,height=26,command=lambda d=delta:nudge(d)).pack(side='left',expand=True,fill='x',padx=2)

    def slider(self,p,label,lo,hi,value,fn):
        integer=float(lo).is_integer() and float(hi).is_integer()
        steps=int(hi-lo) if integer else max(1,round((hi-lo)/.01))
        def quantize(v): return int(round(v)) if integer else round(v,2)
        def fmt(v): return str(quantize(v)) if integer else f'{v:.2f}'
        last=[quantize(value)]
        l=ctk.CTkLabel(p,text=f'{label}: {fmt(value)}'); l.pack(anchor='w',padx=8)
        def change(v):
            v=quantize(v)
            if v!=last[0]:
                last[0]=v; l.configure(text=f'{label}: {fmt(v)}')
            fn(v)
        if lo==hi:return lambda v:None
        s=ctk.CTkSlider(p,width=220,from_=lo,to=hi,number_of_steps=steps,command=change); s.set(max(lo,min(hi,last[0]))); s.pack(fill='x',padx=8,pady=3); self.protect_slider_wheel(s)
        def refresh(v):
            v=quantize(v)
            if v==last[0] and quantize(s.get())==max(lo,min(hi,v)): return
            s.set(max(lo,min(hi,v)))
            if v!=last[0]: l.configure(text=f'{label}: {fmt(v)}')
            last[0]=v
        return refresh
    def set_channel(self,i,j,v):
        self.stop_playback()
        s=self.fixture_state(i); s.get('raw',{}).pop(str(j),None); s['active']=True; s['values'][j]=round(v); self.mark_player_manual()
    def set_param(self,k,v):
        for i in self.selected:s=self.fixture_state(i); s[k]=v; s['active']=True
        if self.selected: self.mark_player_manual()
    def zero(self):
        self.stop_effect_test()
        self.stop_sequence_takeover()
        self.stop_playback(); self.release_flashes()
        previous=self.states; self.states={}
        for device in self.data.get('wled_devices',[]):
            key=wled_key(device); state=copy.deepcopy(previous.get(key,{})); state['on']=False
            self.states[key]=state; self.wled_workers[key].publish(state)
        self.frames={u:bytearray(512) for u in range(1,9)}
        self.dmx_output.publish(self.frames[1])
        self.player_source=('blackout','Alt lys slått av','DMX- og WLED-utgang nullstilt')
        self.playback_message('Alle DMX- og WLED-armaturer slått av')
    def raw_channel(self,i,j,v):
        if not self.dev_mode: return
        self.stop_playback()
        self.fixture_state(i).setdefault('raw',{})[str(j)]=max(0,min(255,round(float(v))))
        self.mark_player_manual()
    def release_raw(self,i,j=None):
        if not self.dev_mode: return
        raw=self.fixture_state(i).setdefault('raw',{})
        if j is None:
            if raw: self.mark_player_manual()
            raw.clear()
        elif str(j) in raw:
            raw.pop(str(j)); self.mark_player_manual()
    def dmx_addresses(self):
        if not self.require_dev(): return
        p=self.page('DMX-adresser')
        layouts={u:dmx_address_layout(self.data,u) for u in range(1,9)}
        labels={f"Univers {u}  ·  {d['used']}/512":u for u,d in layouts.items()}
        u=getattr(self,'dmx_address_universe',1)
        if u not in layouts: u=1
        state=dict(layout=layouts[u],selected=None,geometry=None,table_ranges={},address_rows={})
        # Universe selection and usage summary.
        top=ctk.CTkFrame(p,fg_color='#20334B',corner_radius=10); top.pack(fill='x',padx=4,pady=(0,8))
        toolbar=ctk.CTkFrame(top,fg_color='transparent'); toolbar.pack(fill='x',padx=12,pady=(9,0))
        ctk.CTkLabel(toolbar,text='Univers',font=('Arial',15,'bold')).pack(side='left',padx=(0,8))
        universe_select=ctk.CTkOptionMenu(toolbar,values=list(labels),width=210,height=34)
        universe_select.set(next(label for label,n in labels.items() if n==u))
        universe_select.pack(side='left')
        universe_output=ctk.CTkLabel(toolbar,text='',font=('Arial',12),text_color='#a9bfd8')
        universe_output.pack(side='right')
        summary=ctk.CTkLabel(top,text='',font=('Arial',16,'bold'),anchor='w',justify='left')
        summary.pack(fill='x',padx=12,pady=(8,2))
        free_summary=ctk.CTkLabel(top,text='',font=('Arial',12),text_color='#a9bfd8',anchor='w',justify='left')
        free_summary.pack(fill='x',padx=12,pady=(0,6))
        usage=ctk.CTkProgressBar(top,height=9,progress_color='#63a7d8',fg_color=DMX_FREE_COLOR)
        usage.pack(fill='x',padx=12,pady=(0,10))
        warning=ctk.CTkLabel(top,text='',text_color='#ff9292',justify='left',anchor='w',wraplength=500)
        # Address map: one Canvas rather than 512 Tk/CTk widgets.
        map_card=ctk.CTkFrame(p,fg_color='#20334B',corner_radius=10); map_card.pack(fill='x',padx=4,pady=(0,8))
        map_header=ctk.CTkFrame(map_card,fg_color='transparent'); map_header.pack(fill='x',padx=12,pady=(8,4))
        ctk.CTkLabel(map_header,text='Adressekart  ·  1–512',font=('Arial',16,'bold')).pack(side='left')
        legend=ctk.CTkFrame(map_card,fg_color='transparent'); legend.pack(fill='x',padx=12,pady=(0,4))
        for color,label in [(DMX_FREE_COLOR,'Ledig'),('#286b80','Tildelt (farge per armatur)'),(DMX_CONFLICT_COLOR,'Overlapp')]:
            ctk.CTkLabel(legend,text='■',text_color=color,font=('Arial',16,'bold')).pack(side='left',padx=(0,3))
            ctk.CTkLabel(legend,text=label,font=('Arial',11),text_color='#dce7f4').pack(side='left',padx=(0,9))
        canvas=tk.Canvas(map_card,bg='#152437',highlightthickness=0,height=336)
        canvas.pack(fill='x',padx=10,pady=(0,4))
        detail=ctk.CTkLabel(map_card,text='Klikk på en adresse for å se armatur og kanalnavn.',anchor='w',justify='left',font=('Arial',13,'bold'),wraplength=500)
        detail.pack(fill='x',padx=12,pady=(2,10))
        # The table uses one lightweight native widget; switching modes need
        # not recreate the map. Every row links to the relevant map address.
        table_card=ctk.CTkFrame(p,fg_color='#20334B',corner_radius=10)
        table_card.pack(fill='x',padx=4,pady=(0,8))
        ctk.CTkLabel(table_card,text='Adresseliste',font=('Arial',16,'bold')).pack(anchor='w',padx=12,pady=(8,4))
        table_modes=['Armaturer','Kanal for kanal','Ledige blokker']
        table_mode=ctk.CTkSegmentedButton(table_card,values=table_modes)
        table_mode.set('Armaturer'); table_mode.pack(fill='x',padx=12,pady=(0,8))
        table_box=ctk.CTkFrame(table_card,fg_color='transparent'); table_box.pack(fill='x',padx=10,pady=(0,10))
        style=ttk.Style(self)
        style.configure('ELCAddress.Treeview',background='#20334B',fieldbackground='#20334B',foreground='#edf5ff',rowheight=24,font=('Arial',11))
        style.configure('ELCAddress.Treeview.Heading',font=('Arial',10,'bold'),padding=4)
        style.map('ELCAddress.Treeview',background=[('selected','#436c91')],foreground=[('selected','#ffffff')])
        tree=ttk.Treeview(table_box,columns=('address','owner','detail','amount'),show='headings',
                          selectmode='browse',height=9,style='ELCAddress.Treeview')
        vertical=ttk.Scrollbar(table_box,orient='vertical',command=tree.yview)
        tree.configure(yscrollcommand=vertical.set)
        vertical.pack(side='right',fill='y'); tree.pack(side='left',fill='both',expand=True)
        tree.tag_configure('free',background='#29364a',foreground='#a9bfd8')
        tree.tag_configure('conflict',background='#a83232',foreground='#ffffff')
        ctk.CTkLabel(p,text='Alle kanaler i armaturmodellens adresseområde reserveres, også skjulte og ubrukte kanaler. WLED-armaturer bruker ikke DMX-adresser.',
                     font=('Arial',12),text_color='#a9bfd8',wraplength=500,justify='left').pack(anchor='w',padx=12,pady=(0,8))

        def slot_rect(address):
            width,cols,step,row_h,pad=state['geometry']
            i=address-1; row,col=divmod(i,cols)
            x=pad+col*step; y=pad+row*row_h
            return x,y,x+step-2,y+row_h-2

        def highlight():
            canvas.delete('selection')
            address=state['selected']
            if address is None or state['geometry'] is None: return
            x1,y1,x2,y2=slot_rect(address)
            canvas.create_rectangle(x1+1,y1+1,x2-1,y2-1,outline='#ffffff',width=2,tags='selection')

        def draw_map(event=None,force=False):
            width=canvas.winfo_width()
            if width<100: return
            cols=32 if width>=820 else 24 if width>=620 else 16
            pad=6; row_h=21
            geom=(width,cols,(width-2*pad)/cols,row_h,pad)
            if not force and state['geometry']==geom: return
            state['geometry']=geom
            height=2*pad+math.ceil(512/cols)*row_h
            if int(float(canvas.cget('height')))!=height: canvas.configure(height=height)
            canvas.delete('all')
            for address,owners in enumerate(state['layout']['slots'],1):
                x1,y1,x2,y2=slot_rect(address)
                color=DMX_FREE_COLOR if not owners else DMX_CONFLICT_COLOR if len(owners)>1 else owners[0]['fixture']['color']
                text_color='#a9bfd8' if not owners else '#ffffff'
                canvas.create_rectangle(x1,y1,x2,y2,fill=color,outline='')
                canvas.create_text((x1+x2)/2,(y1+y2)/2,text=f'{address:03}',fill=text_color,font=('Arial',8,'bold'))
            highlight()

        def choose_address(address,sync_table=True):
            if not 1<=address<=512: return
            state['selected']=address
            owners=state['layout']['slots'][address-1]
            if owners:
                parts=[]
                for owner in owners:
                    f=owner['fixture']
                    parts.append(f"{f['name']}  ·  kanal {owner['local']}: {owner['channel']}  ·  DMX {dmx_address_range(f['start'],f['end'])}")
                text=f"DMX {address:03}  ·  "+('OVERLAPP: ' if len(owners)>1 else '')+'  |  '.join(parts)
            else:
                span=next((b for b in state['layout']['free'] if b[0]<=address<=b[1]),(address,address))
                text=f'DMX {address:03}  ·  Ledig  ·  blokk {dmx_address_range(*span)} ({span[1]-span[0]+1} kanaler)'
            detail.configure(text=text,text_color='#ff9292' if len(owners)>1 else '#edf5ff')
            highlight()
            if sync_table:
                iid=state['address_rows'].get(address)
                if iid and tree.exists(iid):
                    if tree.selection()!=(iid,): tree.selection_set(iid)
                    tree.see(iid)
                else:
                    previous=tree.selection()
                    if previous: tree.selection_remove(*previous)

        def click_map(event):
            if state['geometry'] is None: return
            width,cols,step,row_h,pad=state['geometry']
            if event.x<pad or event.y<pad or event.x>=width-pad: return
            col=int((event.x-pad)/step); row=int((event.y-pad)/row_h)
            if col>=cols: return
            choose_address(row*cols+col+1)
        canvas.bind('<Configure>',draw_map)
        canvas.bind('<Button-1>',click_map)

        def fill_table(mode=None):
            mode=mode or table_mode.get()
            layout=state['layout']
            tree.delete(*tree.get_children())
            state['table_ranges']={}; state['address_rows']={}
            headings=('DMX','Armatur','Modell','Kanaler') if mode=='Armaturer' else ('DMX','Armatur','Kanalnavn','Lokal kanal') if mode=='Kanal for kanal' else ('DMX','Status','', 'Kanaler')
            for col,label,width,minimum in zip(('address','owner','detail','amount'),headings,(92,170,180,82),(72,95,95,55)):
                tree.heading(col,text=label)
                tree.column(col,width=width,minwidth=minimum,anchor='center' if col in ('address','amount') else 'w',stretch=col in ('owner','detail'))
            def insert(iid,values,first,last,tag):
                tree.insert('','end',iid=iid,values=values,tags=(tag,))
                state['table_ranges'][iid]=(first,last)
                for address in range(max(1,first),min(512,last)+1): state['address_rows'].setdefault(address,iid)
            if mode=='Armaturer':
                for f in layout['fixtures']:
                    tag=f'f{f["index"]}'
                    tree.tag_configure(tag,background=f['color'],foreground='#ffffff')
                    insert(tag,(dmx_address_range(f['start'],f['end']),f['name'],f['model'],f['count']),f['start'],f['end'],tag)
            elif mode=='Kanal for kanal':
                for address,owners in enumerate(layout['slots'],1):
                    if not owners: values=(f'{address:03}','Ledig','—','—'); tag='free'
                    elif len(owners)>1:
                        values=(f'{address:03}',' / '.join(x['fixture']['name'] for x in owners),' / '.join(x['channel'] for x in owners),' / '.join(str(x['local']) for x in owners)); tag='conflict'
                    else:
                        owner=owners[0]; f=owner['fixture']; tag=f'f{f["index"]}'
                        tree.tag_configure(tag,background=f['color'],foreground='#ffffff')
                        values=(f'{address:03}',f['name'],owner['channel'],owner['local'])
                    insert(f'a{address}',values,address,address,tag)
            else:
                for start,end in layout['free']:
                    insert(f'free{start}',(dmx_address_range(start,end),'Ledig blokk','',end-start+1),start,end,'free')
            if state['selected'] is not None: choose_address(state['selected'])

        def select_row(event=None):
            selection=tree.selection()
            if not selection: return
            span=state['table_ranges'].get(selection[0])
            if span is None: return
            selected=state['selected']
            # Programmatic selection from the map must not jump to the start
            # of the owning fixture when the user clicked a different channel.
            if selected is None or not span[0]<=selected<=span[1]:
                choose_address(max(1,min(512,span[0])),sync_table=False)
        tree.bind('<<TreeviewSelect>>',select_row)
        table_mode.configure(command=fill_table)

        def select_universe(label):
            u=labels[label]
            self.dmx_address_universe=u
            layout=layouts[u]; state['layout']=layout; state['selected']=None
            largest=max(layout['free'],key=lambda span:span[1]-span[0],default=None)
            universe_output.configure(text='uDMX-utgang' if u==1 else 'Simulert univers')
            summary.configure(text=f"{layout['used']} opptatt   ·   {layout['available']} ledig   ·   {len(layout['fixtures'])} armaturer")
            free_summary.configure(text=('Største ledige blokk: '+dmx_address_range(*largest)+f'  ({largest[1]-largest[0]+1} kanaler)') if largest else 'Ingen ledige DMX-adresser')
            usage.set(layout['used']/512)
            issues=([f"{layout['conflicts']} overlappende adresser"] if layout['conflicts'] else [])+layout['warnings']
            if issues:
                warning.configure(text='  ·  '.join(issues))
                if not warning.winfo_manager(): warning.pack(fill='x',padx=12,pady=(0,8))
            elif warning.winfo_manager(): warning.pack_forget()
            detail.configure(text='Klikk på en adresse for å se armatur og kanalnavn.',text_color='#a9bfd8')
            draw_map(force=True); fill_table()
        universe_select.configure(command=select_universe)
        select_universe(universe_select.get())

    def channel_page(self):
        if not self.require_dev(): return
        self.page('Kanalstyring')
        # Keep the channel page in its own container when navigating away.
        self.scroll_page._parent_frame.destroy()
        cache=getattr(self,'channel_cache',None)
        signature=json.dumps([self.data['fixtures'],self.data['models']],sort_keys=True)
        if cache is not None and self.channel_signature!=signature:
            cache.destroy(); cache=None
        if cache is not None:
            cache.pack(fill='both',expand=True,padx=10,pady=10)
            self.channel_rows=self.cached_channel_rows
            self.scroll_page=self.channel_scroll
            self.refresh_channel_rows()
            return
        cache=ctk.CTkFrame(self.body,fg_color='transparent'); self.channel_cache=cache
        self.channel_signature=signature
        cache.pack(fill='both',expand=True,padx=10,pady=10)
        p=ctk.CTkScrollableFrame(cache); p.pack(fill='both',expand=True)
        self.scroll_page=self.channel_scroll=p
        ctk.CTkLabel(p,text='Live DMX 0–255 · Manuell overstyring').pack(anchor='w',padx=8,pady=8)
        self.btn(p,'Frigi alle manuelle kanaler',lambda:[self.release_raw(i) for i in range(len(self.data['fixtures']))])
        bg='#20334B'; fg='#ffffff'
        def button(parent,text,command,**kw):
            return tk.Button(parent,text=text,command=command,bg='#405f83',fg=fg,activebackground='#537ba5',activeforeground=fg,disabledforeground='#8493a5',relief='flat',bd=0,font=('Arial',10),**kw)
        for i,f in enumerate(self.data['fixtures']):
            card=tk.Frame(p,bg=bg); card.pack(anchor='w',padx=5,pady=5)
            tk.Label(card,text=f['name'],bg=bg,fg=fg,font=('Arial',16,'bold')).pack(anchor='w',padx=10,pady=8)
            button(card,'Frigi armaturens kanaler',lambda i=i:self.release_raw(i)).pack(fill='x',padx=8,pady=4)
            for j,c in enumerate(self.data['models'][f['model']]):
                row=tk.Frame(card,bg=bg); row.pack(fill='x',padx=5,pady=2)
                tk.Label(row,text=channel_name(c),width=15,anchor='w',bg=bg,fg=fg,font=('Arial',10)).pack(side='left')
                value=self.frames[f['universe']][f['address']-1+j]
                live=tk.Label(row,text=f'{value:03}',width=3,bg=bg,fg=fg,font=('Consolas',15,'bold')); live.pack(side='left',padx=4)
                entry=tk.Entry(row,width=5,bg='#344e6c',fg=fg,insertbackground=fg,relief='flat',font=('Arial',11)); entry.insert(0,str(value)); entry.pack(side='left',padx=3)
                def commit(event=None,i=i,j=j,entry=entry):
                    try:
                        v=int(entry.get())
                        if not 0<=v<=255: raise ValueError()
                    except ValueError: return self.error('Skriv et heltall fra 0 til 255')
                    self.raw_channel(i,j,v)
                entry.bind('<Return>',commit)
                button(row,'Sett',commit,width=4).pack(side='left',padx=3)
                release=button(row,'Frigi',lambda i=i,j=j:self.release_raw(i,j),width=5); release.pack(side='left',padx=3)
                self.channel_rows.append([i,j,live,release,None,None])
        self.cached_channel_rows=self.channel_rows
        self.refresh_channel_rows()
    def refresh_channel_rows(self):
        for row in self.channel_rows:
            i,j,live,release,last_value,last_manual=row
            f=self.data['fixtures'][i]; v=self.frames[f['universe']][f['address']-1+j]
            manual=str(j) in self.fixture_state(i).get('raw',{})
            if v!=last_value: live.configure(text=f'{v:03}'); row[4]=v
            if manual!=last_manual:
                live.configure(fg='#ffbd65' if manual else '#ffffff')
                release.configure(state='normal' if manual else 'disabled'); row[5]=manual
    def channel_ui_tick(self):
        if self.closing: return
        if self.current_page=='Kanalstyring' and self.dev_mode: self.refresh_channel_rows()
        elif self.current_page=='Lysstyring': self.refresh_control_values()
        now=time.monotonic()
        if now>=getattr(self,'wled_ui_time',0):
            self.wled_ui_time=now+(.1 if self.current_page=='Lysstyring' else .3)
            for update in self.wled_card_updates: update()
        self.update_player()
        self.after(100,self.channel_ui_tick)
    def motion_position(self,s,f,dt):
        s['phase']=(s['phase']+dt*s['speed']*2*math.pi)%(2*math.pi); t=s['phase']; p=s['pattern']; x=y=0
        if p in ['Sirkel','Åttetall','Horisontalt sveip']:x=math.cos(t)
        if p in ['Sirkel','Åttetall','Vertikalt sveip']:y=math.sin(t*(2 if p=='Åttetall' else 1))
        if p=='Random':
            s['elapsed']+=dt*s['speed'];
            if s['elapsed']>=1:s['elapsed']=0;s['target']=(random.uniform(-1,1),random.uniform(-1,1))
            s['random']=tuple(a+(b-a)*min(1,dt*3) for a,b in zip(s['random'],s['target'])); x,y=s['random']
        pos=[max(0,min(255,s['pan']+s['width']*x)),max(0,min(255,s['tilt']+s['height']*y))]; pos=[255-v if f.get('invert_'+axis) else v for v,axis in zip(pos,['pan','tilt'])]
        return pos
    def render_states(self,states,frames,dt,flashes):
        for i,f in enumerate(self.data['fixtures']):
            s=states.get(i)
            if s is None: continue
            if not s['active'] and not any(s.get(k) for k in EFFECT_KEYS.values()) and not s.get('partial') and not s.get('partial_motion') and not s.get('raw') and not any(k[0]==i for k in flashes):continue
            pos=self.motion_position(s,f,dt)
            s['base_position']=list(pos); s['position']=pos
            model=self.data['models'][f['model']]; effects={}
            for kind,key in EFFECT_KEYS.items():
                if s.get(key):
                    s[key+'_time']=s.get(key+'_time',0)+dt
                    effects.update(effect_values(s[key],model,f,s,s[key+'_time'],kind))
            for axis in ('Pan','Tilt'):
                coarse=next((j for j,c in enumerate(model) if c['role']==axis),None); fine=next((j for j,c in enumerate(model) if c['role']==axis+' Fine'),None)
                if coarse in effects: pos[axis=='Tilt']=(effects[coarse]*256+effects.get(fine,0))/65535*255 if fine is not None else effects[coarse]
            for j,c in enumerate(self.data['models'][f['model']]):
                role=c['role']; v=s['values'].get(j,next((x['button_off'] for x in controls(c) if x.get('control')=='Toggle'),c['off']))
                if role in ['Pan','Pan Fine','Tilt','Tilt Fine']:
                    q=round(pos[role.startswith('Tilt')]/255*65535); v=q%256 if role.endswith('Fine') else q//256
                if not s['active'] and not (str(j) in s.get('partial',[]) or role in s.get('partial_motion',[])): v=0
                if j in effects: v=effects[j]
                if str(j) in s.get('raw',{}): v=s['raw'][str(j)]
                if (i,j) in flashes: v=flashes[i,j][0]
                frames[f['universe']][f['address']-1+j]=max(0,min(255,int(v)))

    def tick(self):
        if self.closing: return
        self.api_tick()
        self.advance_playback()
        now=time.monotonic(); dt=min(.1,now-self.last); self.last=now; self.frames={u:bytearray(512) for u in range(1,9)}
        for i in range(len(self.data['fixtures'])): self.fixture_state(i)
        self.render_states(self.states,self.frames,dt,self.flashes)
        self.advance_sequence_takeover()
        if self.sequence_takeover is not None:
            self.frames={u:bytearray(512) for u in range(1,9)}
            self.render_states(self.sequence_takeover['states'],self.frames,dt,{})
        else:
            self.apply_effect_test(dt)
            self.apply_takeover(dt)
        self.dmx_output.publish(self.frames[1])
        self.update_wled()
        status = self.dmx_output.get_status()
        if status!=getattr(self,'dmx_status_cache',None):
            self.dmx_status.configure(text=status, text_color="#80d6a3" if status.startswith("uDMX tilkoblet") else "#ffbd65")
            self.dmx_status_cache=status
        for label, selector in ((self.monitor,getattr(self,'universe',None)),(self.external_monitor,self.external_universe)):
            if label is not None and label.winfo_exists():
                b=self.frames[int(selector.get())]
                label.configure(text='\n'.join('  '.join(f'{j+1:03}: {b[j]:03}' for j in range(k,k+8)) for k in range(0,512,8)))
        self.after(25,self.tick)
    def monitor_page(self):
        if not self.require_dev(): return
        p=self.page('DMX Monitor'); self.btn(p,'Åpne DMX Monitor i eget vindu',self.open_monitor_window)
        self.universe=ctk.CTkOptionMenu(p,values=[str(i) for i in range(1,9)]); self.universe.pack(); self.monitor=ctk.CTkLabel(p,text='',font=('Consolas',14),justify='left'); self.monitor.pack(pady=10)
    def open_monitor_window(self):
        if not self.require_dev(): return
        if self.monitor_window is not None and self.monitor_window.winfo_exists():
            self.monitor_window.deiconify(); self.monitor_window.lift(); self.monitor_window.focus_set(); return
        w=ctk.CTkToplevel(self); self.monitor_window=w; w.title('DMX Monitor'); w.geometry('850x700'); w.minsize(600,350)
        w.protocol('WM_DELETE_WINDOW',self.close_monitor_window)
        bar=ctk.CTkFrame(w); bar.pack(fill='x',padx=10,pady=10)
        ctk.CTkLabel(bar,text='Univers').pack(side='left',padx=8)
        self.external_universe=ctk.CTkOptionMenu(bar,values=[str(i) for i in range(1,9)]); self.external_universe.pack(side='left'); self.external_universe.set(self.universe.get() if self.monitor is not None else '1')
        ctk.CTkCheckBox(bar,text='Alltid øverst',command=lambda:w.attributes('-topmost',bool(top.get())),variable=(top:=tk.BooleanVar(master=w,value=False))).pack(side='right',padx=8)
        area=ctk.CTkScrollableFrame(w); area.pack(fill='both',expand=True,padx=10,pady=(0,10))
        self.external_monitor=ctk.CTkLabel(area,text='',font=('Consolas',14),justify='left'); self.external_monitor.pack(pady=8)
    def close_monitor_window(self):
        w=self.monitor_window; self.monitor_window=None; self.external_monitor=None; self.external_universe=None
        if w is not None and w.winfo_exists(): w.destroy()
    def project_payload(self):
        return dict(format='elektra-light-project',version=1,
                    data=copy.deepcopy(self.data),
                    snapshot=json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8')) if SHOW_SNAPSHOT.exists() else None)

    def export_project(self):
        if not self.require_dev(): return
        path=filedialog.asksaveasfilename(parent=self,title='Eksporter prosjekt',defaultextension='.elcproject',initialfile='Elektra.elcproject',filetypes=[('Elektra-prosjekt','*.elcproject'),('JSON','*.json')])
        if not path: return
        try:
            target=Path(path)
            if target.resolve() in (DATA.resolve(),SHOW_SNAPSHOT.resolve()): raise ValueError('Velg en separat prosjektfil.')
            write_project_json(target,self.project_payload())
        except Exception as e: return self.error(e)
        messagebox.showinfo('Prosjekt eksportert',str(target),parent=self)

    def import_project(self):
        if not self.require_dev(): return
        path=filedialog.askopenfilename(parent=self,title='Importer prosjekt',filetypes=[('Elektra-prosjekt','*.elcproject'),('JSON','*.json'),('Alle filer','*.*')])
        if not path: return
        try:
            d,snapshot=read_project(Path(path))
            if not messagebox.askyesno('Importer prosjekt',f"Importer {len(d['fixtures'])+len(d.get('wled_devices',[]))} armaturer og {len(d['show_buttons'])} showknapper?\n\nDette erstatter nåværende prosjekt og nullstiller lysutgangen. En sikkerhetskopi opprettes først.",parent=self): return
            backup=ROOT/('backup_'+time.strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:8]+'.elcproject')
            write_project_json(backup,self.project_payload())
            old_data=DATA.read_bytes() if DATA.exists() else None
            old_snapshot=SHOW_SNAPSHOT.read_bytes() if SHOW_SNAPSHOT.exists() else None
            self.zero()
            try:
                if snapshot is None: SHOW_SNAPSHOT.unlink(missing_ok=True)
                else: write_project_json(SHOW_SNAPSHOT,snapshot)
                self.save(d)
                self.zero()
            except Exception:
                for target,old in ((DATA,old_data),(SHOW_SNAPSHOT,old_snapshot)):
                    if old is None: target.unlink(missing_ok=True)
                    else: target.write_bytes(old)
                self.data=load(); self.sync_wled_workers()
                raise
            self.settings()
            messagebox.showinfo('Prosjekt importert','Prosjektet er lastet inn.\nSikkerhetskopi: '+str(backup),parent=self)
        except Exception as e: self.error(e)

    def api_button_fields(self,p,b):
        box=ctk.CTkFrame(p,fg_color='#20334B'); box.pack(fill='x',padx=8,pady=8)
        ctk.CTkLabel(box,text='Ekstern styring',font=('Arial',16,'bold')).pack(anchor='w',padx=8,pady=(8,2))
        enabled=tk.BooleanVar(value=b.get('api_enabled',False))
        web=tk.BooleanVar(value=b.get('web_enabled',False))
        ctk.CTkCheckBox(box,text='Tillat ekstern aktivering via TCP/API',variable=enabled).pack(anchor='w',padx=8,pady=4)
        ctk.CTkCheckBox(box,text='Vis og tillat i webklient',variable=web).pack(anchor='w',padx=8,pady=4)
        name=self.entry(box,'API-/webnavn (bokstaver, tall, _ og -)',b.get('api_name',''))
        return enabled,name,web

    def set_api_button_fields(self,item,index,enabled,name,web=None):
        supported='preset' not in item or item.get('mode','Trigger') in ('Trigger','Flash')
        allow=bool(enabled.get()) and supported
        allow_web=bool(web.get()) and supported if web is not None else False
        alias=name.get().strip()
        if allow or allow_web:
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',alias):
                raise ValueError('Oppgi et API-/webnavn med 1–64 bokstaver, tall, _ eller -')
            if any(i!=index and (b.get('api_enabled') or b.get('web_enabled')) and str(b.get('api_name','')).casefold()==alias.casefold() for i,b in enumerate(self.data['show_buttons'])):
                raise ValueError('API-/webnavnet brukes allerede av en annen knapp')
        item.update(api_enabled=allow,web_enabled=allow_web,api_name=alias)

    def api_button(self,name,kind=None,web=False):
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',name):
            raise ValueError('Oppgi knappens API-/webnavn')
        scope='web_enabled' if web else 'api_enabled'
        matches=[b for b in self.data['show_buttons'] if (b.get('api_enabled') is True or b.get('web_enabled') is True) and isinstance(b.get('api_name'),str) and b['api_name'].casefold()==name.casefold()]
        if len(matches)!=1 or matches[0].get(scope) is not True: raise ValueError('Ukjent, deaktivert eller duplisert knapp')
        b=matches[0]
        if 'preset' in b:
            actual={'Trigger':'trigger','Flash':'flash'}.get(b.get('mode','Trigger'))
        else:
            actual='sequence' if b.get('steps') else None
        if actual is None or (kind is not None and actual!=kind): raise ValueError('API-/webnavnet har feil knappetype')
        return b,actual

    def start_api_server(self):
        if self.api_server is not None: return
        server=ApiServer(self.api_config)
        server.start()
        self.api_server=server; self.api_error=''; self.api_status_cache=None

    def stop_api_server(self,stop_sequences=True):
        server=self.api_server; self.api_server=None
        if server is not None: server.stop()
        for source in list(self.preset_flash):
            if source.startswith('api:') and not self.preset_flash[source].get('api_web'): self.release_preset_flash(source)
        if stop_sequences:
            if self.playback and self.playback.get('api_run_id') and not self.playback.get('api_web'): self.stop_playback(restore=True)
            if self.sequence_takeover and self.sequence_takeover.get('api_run_id') and not self.sequence_takeover.get('api_web'): self.stop_sequence_takeover()
        self.api_status_cache=None

    def api_settings(self,p):
        box=ctk.CTkFrame(p,fg_color='#20334B'); box.pack(fill='x',padx=8,pady=12)
        ctk.CTkLabel(box,text='TCP / JSON API',font=('Arial',20,'bold')).pack(anchor='w',padx=8,pady=8)
        status=ctk.CTkLabel(box,text=self.api_status_text(),wraplength=550); status.pack(anchor='w',padx=8)
        enabled=tk.BooleanVar(value=self.api_config['enabled'])
        ctk.CTkCheckBox(box,text='Aktiver API-server',variable=enabled).pack(anchor='w',padx=8,pady=6)
        host=self.entry(box,'Lytteadresse (127.0.0.1 lokalt, egen LAN-IP eller 0.0.0.0)',self.api_config['host'])
        port=self.entry(box,'TCP-port',self.api_config['port'])
        token=self.entry(box,'API-nøkkel (deles kun med EKS)',self.api_config['token'])
        def copy_token():
            self.clipboard_clear(); self.clipboard_append(token.get())
        self.btn(box,'Kopier API-nøkkel',copy_token)
        def apply():
            if not self.require_dev(): return
            try:
                config=validate_config(dict(enabled=bool(enabled.get()),host=host.get().strip(),port=int(port.get()),token=token.get().strip()))
                if config['enabled'] and config['host']!='127.0.0.1' and not messagebox.askyesno('Tillat LAN-tilgang','API-et bruker ukryptert TCP. Bruk bare internt, betrodd nettverk og ikke åpne porten mot internett. Fortsette?',parent=self): return
                old=self.api_config
                self.stop_api_server(); self.api_config=config
                try:
                    if config['enabled']: self.start_api_server()
                    write_project_json(API_CONFIG,config)
                except Exception:
                    self.stop_api_server(); self.api_config=old
                    if old['enabled']:
                        try: self.start_api_server()
                        except Exception as e: self.api_error=str(e)
                    raise
                self.api_error=''
                self.settings()
            except Exception as e:
                self.error(e)
                if status.winfo_exists(): status.configure(text=self.api_status_text())
        self.btn(box,'Lagre API-innstillinger',apply,fg_color='#28734e')
        ctk.CTkLabel(box,text='Kun API-merkede sekvens- og makroknapper kan brukes eksternt (Trigger og Flash). API-serveren kjører også i brukermodus.',wraplength=550,justify='left').pack(anchor='w',padx=8,pady=8)

    def start_web_server(self):
        if self.web_server is not None: return
        self.web_qr_prefill_supported=install_web_qr_prefill()
        server=WebControlServer(self.web_config)
        server.start()
        self.web_server=server; self.web_error=''; self.api_status_cache=None

    def stop_web_server(self,stop_sequences=True):
        server=self.web_server; self.web_server=None
        if server is not None: server.stop()
        for source,flash in list(self.preset_flash.items()):
            if flash.get('api_web'): self.release_preset_flash(source)
        self.web_press_versions.clear()
        if stop_sequences:
            if self.playback and self.playback.get('api_web'): self.stop_playback(restore=True)
            if self.sequence_takeover and self.sequence_takeover.get('api_web'): self.stop_sequence_takeover()
        self.api_status_cache=None

    def web_status_text(self):
        if self.web_server is not None: return f"Web: port {self.web_config['port']}"
        return 'Web av' if not self.web_error else 'Web-feil: '+self.web_error

    def web_mobile_urls(self,config):
        """Show real IPv4 addresses, never a loopback or a placeholder QR."""
        port=config['port']; host=config['host']
        def usable(ip):
            try:
                address=ipaddress.IPv4Address(ip)
                return not (address.is_loopback or address.is_unspecified or address.is_multicast or address.is_reserved)
            except ValueError: return False
        if host!='0.0.0.0':
            return [f'http://{host}:{port}'] if usable(host) else []
        candidates=set(); preferred=None
        try:
            candidates.update(r[4][0] for r in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET))
        except OSError: pass
        # Select the interface used by the default route; UDP connect only
        # resolves the local route here, no data is transmitted.
        try:
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
                probe.connect(('192.0.2.1',9))
                preferred=probe.getsockname()[0]
                candidates.add(preferred)
        except OSError: pass
        ips=sorted((ip for ip in candidates if usable(ip)),
                   key=lambda ip:(ip!=preferred,ipaddress.IPv4Address(ip).is_link_local,int(ipaddress.IPv4Address(ip))))
        return [f'http://{ip}:{port}' for ip in ips]

    def web_urls(self,config):
        host=config['host']; port=config['port']
        if host!='0.0.0.0': return [f'http://{host}:{port}']
        return self.web_mobile_urls(config) or [f'http://PC-ENS-IP:{port}']

    @staticmethod
    def web_qr_image(url):
        # Optional dependency: missing QR support must not stop the light controller.
        # By default the URL is credential-free; optional web-code autofill uses a fragment.
        import qrcode
        qr=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,box_size=7,border=4)
        qr.add_data(url)
        qr.make(fit=True)
        return qr.make_image(fill_color='black',back_color='white').convert('RGB')

    def web_qr_settings(self,parent):
        panel=ctk.CTkFrame(parent,fg_color='#192b40'); panel.pack(fill='x',padx=8,pady=(8,12))
        ctk.CTkLabel(panel,text='Koble til med QR-kode',font=('Arial',17,'bold')).pack(anchor='w',padx=12,pady=(10,2))
        ctk.CTkLabel(panel,text='Skann med telefonens kamera. Telefonen må være på samme tilgjengelige lokalnett.',wraplength=540,justify='left',text_color='#a9bfd8').pack(anchor='w',padx=12,pady=(0,6))
        address=ctk.CTkOptionMenu(panel,values=['Ingen nettverksadresse'])
        address.pack(fill='x',padx=12,pady=4)
        include_code=tk.BooleanVar(value=False)
        supported=bool(getattr(self,'web_qr_prefill_supported',False))
        # Tkinter's native label owns the Tk image association. CustomTkinter
        # 6.0 can dispose of the old CTkImage before its internal label clears it.
        picture=tk.Label(panel,text='',bg='#192b40',borderwidth=0,highlightthickness=0)
        picture.qr_image=None
        picture.pack(padx=12,pady=6)
        info=ctk.CTkLabel(panel,text='',wraplength=540,justify='left',text_color='#ffbd65')
        info.pack(anchor='w',padx=12,pady=(0,4))
        available=[]; displayed_url=[None]
        def show_qr(url):
            code_requested=url in available and supported and include_code.get()
            qr_url=url+'/#'+urlencode({'elc_code':self.web_config['code']}) if code_requested else url
            # Include the fill option and current credential in the image cache.
            if url in available and qr_url==displayed_url[0] and picture.qr_image is not None:
                return
            # Detach the old PhotoImage from the native label FIRST, while its
            # Python reference is still alive; then release that reference.
            picture.configure(image='')
            picture.qr_image=None
            displayed_url[0]=None
            info.configure(text='')
            if url not in available: return
            try:
                from PIL import ImageTk
                raw=self.web_qr_image(qr_url)
                image=ImageTk.PhotoImage(raw,master=picture)
                picture.configure(image=image)
                picture.qr_image=image
                displayed_url[0]=qr_url
            except ImportError:
                info.configure(text='QR-bibliotek mangler. Installer qrcode[pil] og start ELC+ på nytt.')
            except Exception as e:
                info.configure(text='Kunne ikke generere QR-koden: '+str(e))
        address.configure(command=show_qr)
        warning=ctk.CTkLabel(panel,text='',wraplength=540,justify='left',text_color='#ffbd65')
        def toggle_code():
            if include_code.get() and supported:
                warning.configure(text='QR-koden inneholder webkoden. Vis den bare til personer som skal ha tilgang.')
                if not warning.winfo_manager(): warning.pack(anchor='w',padx=12,pady=(0,4),before=picture)
            else: warning.pack_forget()
            show_qr(address.get())
        code_toggle=ctk.CTkCheckBox(panel,text='Fyll inn webkoden automatisk',variable=include_code,command=toggle_code)
        code_toggle.pack(anchor='w',padx=12,pady=4,before=picture)
        if not supported:
            code_toggle.configure(state='disabled')
            if self.web_server is not None:
                warning.configure(text='Denne webserverversjonen støtter ikke automatisk utfylling. Bruk vanlig QR-kode.')
                warning.pack(anchor='w',padx=12,pady=(0,4),before=picture)
        def copy_url():
            url=address.get()
            if url in available:
                self.clipboard_clear(); self.clipboard_append(url)
        buttons=ctk.CTkFrame(panel,fg_color='transparent'); buttons.pack(fill='x',padx=8,pady=(0,6))
        copy_button=ctk.CTkButton(buttons,text='Kopier webadresse',command=copy_url)
        copy_button.pack(side='left',fill='x',expand=True,padx=4,pady=3)
        def refresh():
            old=address.get()
            available[:]=self.web_mobile_urls(self.web_config) if self.web_server is not None else []
            if not available:
                address.configure(values=['Ingen nettverksadresse'],state='disabled')
                address.set('Ingen nettverksadresse'); copy_button.configure(state='disabled')
                code_toggle.configure(state='disabled')
                include_code.set(False); warning.pack_forget()
                show_qr('')
                if self.web_server is None:
                    message='Aktiver webklienten og lagre webinnstillingene først.'
                elif self.web_config['host'].startswith('127.'):
                    message='Webklienten lytter kun på denne PC-en. Velg 0.0.0.0 eller en lokal IP-adresse og lagre.'
                else:
                    message='Ingen lokal IPv4-adresse funnet. Kontroller nettverkstilkoblingen og oppdater adressene.'
                info.configure(text=message)
                return
            address.configure(values=available,state='normal' if len(available)>1 else 'disabled')
            code_toggle.configure(state='normal' if supported else 'disabled')
            chosen=old if old in available else available[0]
            address.set(chosen); copy_button.configure(state='normal')
            show_qr(chosen)
        ctk.CTkButton(buttons,text='Oppdater nettverksadresse',command=refresh).pack(side='left',fill='x',expand=True,padx=4,pady=3)
        refresh()

    def web_settings(self,p):
        box=ctk.CTkFrame(p,fg_color='#20334B'); box.pack(fill='x',padx=8,pady=12)
        ctk.CTkLabel(box,text='Webklient (mobil)',font=('Arial',20,'bold')).pack(anchor='w',padx=8,pady=8)
        status=ctk.CTkLabel(box,text=self.web_status_text()+'\n'+'\n'.join(self.web_urls(self.web_config)),wraplength=550,justify='left')
        status.pack(anchor='w',padx=8)
        enabled=tk.BooleanVar(value=self.web_config['enabled'])
        ctk.CTkCheckBox(box,text='Aktiver webklient',variable=enabled).pack(anchor='w',padx=8,pady=6)
        host=self.entry(box,'Lytteadresse (0.0.0.0 = lokalt nettverk)',self.web_config['host'])
        port=self.entry(box,'Webport',self.web_config['port'])
        code=self.entry(box,'Webkode (skrives inn på telefonen)',self.web_config['code'])
        def copy_code():
            self.clipboard_clear(); self.clipboard_append(code.get())
        self.btn(box,'Kopier webkode',copy_code)
        def apply():
            if not self.require_dev(): return
            try:
                config=validate_web_config(dict(enabled=bool(enabled.get()),host=host.get().strip(),port=int(port.get()),code=code.get().strip()))
                if config['enabled'] and config['host']!='127.0.0.1' and not messagebox.askyesno('Tillat webstyring','Webklienten bruker ukryptert HTTP. Bruk den kun på et betrodd lokalnett og ikke åpne porten mot internett. Fortsette?',parent=self): return
                old=self.web_config
                self.stop_web_server(); self.web_config=config
                try:
                    if config['enabled']: self.start_web_server()
                    write_project_json(WEB_CONFIG,config)
                except Exception:
                    self.stop_web_server(); self.web_config=old
                    if old['enabled']:
                        try: self.start_web_server()
                        except Exception as e: self.web_error=str(e)
                    raise
                self.web_error=''
                self.settings()
            except Exception as e:
                self.error(e)
                if status.winfo_exists(): status.configure(text=self.web_status_text())
        self.btn(box,'Lagre webinnstillinger',apply,fg_color='#28734e')
        self.web_qr_settings(box)
        ctk.CTkLabel(box,text='Telefonen viser bare knapper med «Vis og tillat i webklient». TCP-API-et trenger ikke være aktivt.',wraplength=550,justify='left').pack(anchor='w',padx=8,pady=8)

    def api_status_text(self):
        if self.api_server is not None:
            n=sum(source.startswith('api:') and not flash.get('api_web') for source,flash in self.preset_flash.items())
            return f"API: {self.api_config['host']}:{self.api_config['port']}"+(f" · {n} Flash aktiv" if n else '')
        return 'API av' if not self.api_error else 'API-feil: '+self.api_error

    def api_status(self):
        runs=[]
        for p,takeover in ((self.playback,False),(self.sequence_takeover,True)):
            if p is None: continue
            runs.append(dict(name=p['name'] if takeover else p['button']['name'],api_name=p.get('api_name'),run_id=p.get('api_run_id'),takeover=takeover,step=p['index']))
        return dict(success=True,sequences=runs,takeover=self.sequence_takeover is not None,
                    flashes=[dict(name=f.get('api_name'),level=f['level'],output_active=self.sequence_takeover is None)
                             for source,f in self.preset_flash.items() if source.startswith('api:')],
                    status=getattr(self,'playback_text',''))

    def api_validate_sequence(self,b):
        # Local, TCP and web buttons use the same validation and missing-fixture policy.
        self.prepare_sequence_steps(b,takeover=bool(b.get('sequence_takeover',b.get('scene_takeover',False))))

    def api_command(self,session,request,web=False):
        action=request.get('action')
        if action=='activate_preset': action='trigger_preset'  # Compatibility alias; same button permissions.
        if web and action not in ('get_buttons','start_sequence','stop_sequence','trigger_preset','flash_on','flash_off'):
            raise ValueError('Kommando er ikke tilgjengelig på web')
        if action=='get_buttons':
            buttons=[]
            for b in self.data['show_buttons']:
                if not b.get('web_enabled' if web else 'api_enabled'): continue
                try: item,kind=self.api_button(b.get('api_name'),web=web)
                except ValueError: continue
                if item is not b: continue
                button=dict(name=b['api_name'],label=b['name'],type=kind)
                if kind=='flash': button['takeover']=b.get('takeover',0)
                elif kind=='sequence': button.update(takeover=b.get('sequence_takeover',b.get('scene_takeover',False)),loop=b.get('loop',False))
                buttons.append(button)
            if web:
                for button in buttons:
                    definition,_=self.api_button(button['name'],web=True)
                    button['color']=definition.get('color','#28669a')
                    if button['type']=='sequence':
                        running=next((p for p in (self.playback,self.sequence_takeover) if p and str(p.get('api_name','')).casefold()==button['name'].casefold()),None)
                        button['running']=running is not None
                        button['run_id']=running.get('api_run_id') if running and running.get('api_web') else None
                return dict(success=True,buttons=buttons,takeover=self.sequence_takeover is not None)
            return dict(success=True,buttons=buttons)
        if action=='get_status': return self.api_status()
        if action=='trigger_preset':
            b,_=self.api_button(request.get('name'),'trigger',web=web)
            if not self.activate_preset(b['preset'],show=True,raise_errors=True):
                raise ValueError('Makro kunne ikke aktiveres')
            return dict(success=True,name=b['api_name'])
        if action=='start_sequence':
            b,_=self.api_button(request.get('name'),'sequence',web=web)
            self.api_validate_sequence(b)
            if not self.start_playback(b,raise_errors=True): raise ValueError(getattr(self,'playback_text','Sekvensen kunne ikke startes'))
            takeover=b.get('sequence_takeover',b.get('scene_takeover',False))
            current=self.sequence_takeover if takeover else self.playback
            run_id=uuid.uuid4().hex
            current.update(api_run_id=run_id,api_name=b['api_name'],api_web=web,api_owner=session if web else None)
            return dict(success=True,name=b['api_name'],run_id=run_id,takeover=bool(takeover))
        if action=='stop_sequence':
            # An old API stop request must never stop a locally started sequence.
            name=request.get('name'); run_id=request.get('run_id')
            if name is not None and not isinstance(name,str): raise ValueError('Ugyldig API-navn')
            if run_id is not None and not isinstance(run_id,str): raise ValueError('Ugyldig run_id')
            if web:
                self.api_button(name,'sequence',web=True)
                if not run_id: raise ValueError('Webstopp krever avspillings-ID')
            stopped=[]
            for p,takeover in ((self.playback,False),(self.sequence_takeover,True)):
                if not p or not p.get('api_run_id'): continue
                if web and not p.get('api_web'): continue
                if name is not None and name.casefold()!=p.get('api_name','').casefold(): continue
                if run_id is not None and run_id!=p['api_run_id']: continue
                stopped.append(p['api_run_id'])
                if takeover: self.stop_sequence_takeover()
                else: self.stop_playback(restore=True)
            return dict(success=True,stopped=stopped)
        if action in ('flash_on','flash_off'):
            name=request.get('name')
            if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',name): raise ValueError('Oppgi Flash-knappens API-navn')
            source='api:'+('web:' if web else 'tcp:')+session+':'+name.casefold()
            if web:
                if action=='flash_on' or source not in self.web_press_versions: self.api_button(name,'flash',web=True)
                press=request.get('press')
                if type(press) is not int or not 1<=press<=2**31-1: raise ValueError('Ugyldig Flash-trykk')
                old=self.web_press_versions.get(source)
                if old and (press<old[0] or (press==old[0] and old[1] and action=='flash_on')):
                    return dict(success=True,released=False,output_active=False) if action=='flash_off' else dict(success=False,error='Flash-trykket er allerede frigitt')
                if not old and len(self.web_press_versions)>=2048: raise ValueError('For mange Flash-trykk')
                if old and press>old[0]: self.release_preset_flash(source)
                self.web_press_versions[source]=(press,action=='flash_off',time.monotonic()+120)
            if action=='flash_off':
                active=source in self.preset_flash; self.release_preset_flash(source)
                return dict(success=True,released=active)
            b,_=self.api_button(name,'flash',web=web)
            hold=3 if web else request.get('hold_seconds',10)
            if type(hold) not in (float,int) or not math.isfinite(hold) or not .1<=hold<=60: raise ValueError('hold_seconds må være mellom 0,1 og 60')
            level=int(b.get('takeover',0))
            if not 0<=level<=4: raise ValueError('Ugyldig Takeover-level')
            current=self.preset_flash.get(source)
            preset=self.data['presets'].get(b['preset'])
            if current and (current.get('api_definition')!=b or current.get('api_preset')!=preset):
                self.release_preset_flash(source); current=None
            if current is None:
                self.start_preset_flash(source,b['preset'],None,b.get('color','#344e6c'),level,raise_errors=True)
            self.preset_flash[source].update(display_name=b['name'],api_session=session,api_web=web,api_name=b['api_name'],api_deadline=time.monotonic()+hold,api_definition=copy.deepcopy(b),api_preset=copy.deepcopy(preset))
            return dict(success=True,name=b['api_name'],hold_seconds=hold,output_active=self.sequence_takeover is None)
        raise ValueError('Ukjent API-kommando')

    def api_tick(self):
        for server,web in ((self.api_server,False),(self.web_server,True)):
            if server is None: continue
            started=time.monotonic()
            for _ in range(4):
                if time.monotonic()-started>.008: break
                try: session,request,future=server.commands.get_nowait()
                except queue.Empty: break
                if not future.set_running_or_notify_cancel(): continue
                if not server.connected(session):
                    future.set_result(dict(success=False,error='Forbindelsen er lukket')); continue
                try: result=self.api_command(session,request,web=web)
                except Exception as e: result=dict(success=False,error=str(e))
                future.set_result(result)
        for p,takeover in ((self.playback,False),(self.sequence_takeover,True)):
            if p and p.get('api_web'):
                try: self.api_button(p.get('api_name'),'sequence',web=True)
                except ValueError:
                    if takeover: self.stop_sequence_takeover()
                    else: self.stop_playback(restore=True)
        now=time.monotonic()
        for source,version in list(self.web_press_versions.items()):
            if now>=version[2]: self.web_press_versions.pop(source,None)
        active_names=set()
        for source,flash in list(self.preset_flash.items()):
            if not source.startswith('api:'): continue
            web=bool(flash.get('api_web'))
            server=self.web_server if web else self.api_server
            try:
                b,_=self.api_button(flash['api_name'],'flash',web=web)
                valid=(server is not None and server.connected(flash['api_session']) and now<flash['api_deadline']
                       and b==flash['api_definition'] and self.data['presets'].get(b['preset'])==flash['api_preset'])
            except (ValueError,KeyError,TypeError): valid=False
            if not valid: self.release_preset_flash(source)
            else: active_names.add(flash['api_name'].casefold())
        for alias,(button,color) in list(self.api_flash_cards.items()):
            if not button.winfo_exists(): continue
            local=any(x.get('button') is button for x in self.preset_flash.values())
            wanted='#28734e' if local or (alias in active_names and self.sequence_takeover is None) else color
            if button.cget('fg_color')!=wanted: button.configure(fg_color=wanted)
        text=self.api_status_text()+'\n'+self.web_status_text()
        if text!=self.api_status_cache:
            self.api_status_cache=text; self.api_nav_status.configure(text=text)

    def settings(self):
        if not self.require_dev(): return
        p=self.page('Innstillinger'); self.btn(p,'Deaktiver Dev-mode' if self.dev_mode else 'Aktiver Dev-mode',self.toggle_dev);  ctk.CTkLabel(p,text='Utgang: uDMX USB – univers 1 (25 Hz)\nUnivers 2–8: simulering. Se tilkoblingsstatus i sidemenyen.\nKonfigurasjon: '+str(DATA),wraplength=700).pack(pady=20)
        self.api_settings(p)
        self.web_settings(p)
        self.btn(p,'Eksporter prosjekt',self.export_project,height=42)
        self.btn(p,'Importer prosjekt',self.import_project,height=42)
        ctk.CTkLabel(p,text='Import erstatter prosjektet. Eksport inkluderer lagrede oppsett, ikke aktive effekter.',wraplength=650).pack(pady=12)

def parse_choices(text):
    result={}
    for item in text.split(';'):
        if not item.strip():continue
        name,span=item.split(':',1); parts=span.split('-'); lo=int(parts[0]); hi=int(parts[-1]);
        if len(parts)>2 or name.strip() in result or not name.strip() or not 0<=lo<=hi<=255:raise ValueError('Ugyldig verdiområde')
        result[name.strip()]=(lo+hi)//2
    return result

if __name__=='__main__':
    ctk.set_appearance_mode('dark'); ctk.set_default_color_theme('blue'); App().mainloop()
    
