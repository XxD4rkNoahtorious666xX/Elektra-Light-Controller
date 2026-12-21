"""ELC model validation, DMX and WLED state transformations and effect math. No GUI dependency."""
import theme
from strobe_preview import validate_strobe_model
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

RGB_ROLES=('Rød','Grønn','Blå')
RGB_COLOR_ROLES=RGB_ROLES+('Hvit',)
RGB_GROUP_ROLES=RGB_COLOR_ROLES+('Dimmer',)

def rgb_groups(model,strict=False):
    """Logical groups, independent of electrical DMX/scene references.

    Unnamed color channels are paired by ordinal within each role. An
    unnamed dimmer is global (first as before); a named dimmer is local.
    """
    groups={}; counts={}
    for j,c in enumerate(model):
        role=c.get('role')
        if role not in RGB_GROUP_ROLES:continue
        raw=c.get('rgb_group','')
        if not isinstance(raw,str):
            if strict:raise ValueError(f'Kanal {j+1}: ugyldig RGB-gruppenavn')
            raw=''
        name=raw.strip()
        if name:
            ident=('named',name.casefold())
        elif role=='Dimmer':continue
        else:
            ordinal=counts.get(role,0)+1;counts[role]=ordinal
            ident=('auto',ordinal)
            name=f'RGB {ordinal}'
        group=groups.setdefault(ident,dict(name=name,channels={},automatic=ident[0]=='auto'))
        if role in group['channels']:
            if strict:
                raise ValueError(f'RGB-gruppe {name}: flere kanaler med funksjon {role}. Velg ulike gruppenavn.')
            continue
        group['channels'][role]=j
    result=[]
    names={g['name'].casefold() for g in groups.values() if not g['automatic']}
    for group in groups.values():
        channels=group['channels']
        color_indices=[channels[r] for r in RGB_COLOR_ROLES if r in channels]
        if not color_indices:
            if strict:raise ValueError(f"RGB-gruppe {group['name']}: dimmer uten fargekanaler")
            continue
        if group['automatic'] and group['name'].casefold() in names:
            group['name']='Auto '+group['name']
        group['first']=min(color_indices)
        # Numeric channel prefix lets existing visibility migration follow
        # the original R channel even after model reorder or group rename.
        group['picker_key']=str(channels['Rød'])+':rgb-picker' if all(r in channels for r in RGB_ROLES) else None
        result.append(group)
    return tuple(sorted(result,key=lambda g:g['first']))

def rgb_global_dimmer(model):
    return next((j for j,c in enumerate(model)
                 if c.get('role')=='Dimmer' and not str(c.get('rgb_group') or '').strip()),None)

def display_items(model):
    a=axes(model); items=[]
    if a: items=[('preview','Motorvisualisering','Alltid synlig'),('pattern','Effektvalg','Alltid synlig')]
    items += [(k,l,'Sammenleggbar') for k,l,_,_ in PARAMS if (k in ('pan','width') and 'Pan' in a) or (k in ('tilt','height') and 'Tilt' in a) or (k=='speed' and a)]
    for group in rgb_groups(model):
        if group['picker_key'] is not None:
            items.append((group['picker_key'],'Farge · '+group['name'],model[group['channels']['Rød']].get('color_picker_visibility','Alltid synlig')))
    for j,c in enumerate(model):
        if c['role'] in ['Pan','Tilt','Pan Fine','Tilt Fine','Ubrukt']: continue
        if c['role']=='Fargehjul':
            items.append((str(j)+':wheel-picker','Fargehjul · '+channel_name(c),c.get('color_picker_visibility','Alltid synlig')))
        for ctrl in controls(c):
            if ctrl.get('control')=='Skjult': continue
            key=str(j) if ctrl['id']=='legacy' else str(j)+':'+ctrl['id']
            items.append((key,ctrl.get('label') or channel_name(c)+' · kanal '+str(j+1),ctrl.get('visibility','Alltid synlig' if c['role']=='Dimmer' else 'Sammenleggbar')))
    return items

def channel_name(c):
    return c.get('name','').strip() or c['role']

# Address allocation is independent of current output values. Every channel in a
# model's footprint is reserved, even hidden channels and roles marked Ubrukt.
DMX_ADDRESS_COLORS=theme.DMX_ADDRESS_COLORS
DMX_FREE_COLOR=theme.DMX_FREE
DMX_CONFLICT_COLOR=theme.DMX_CONFLICT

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

def same_role_layout(saved, model):
    # Limits, names and control widgets do not change which DMX slot the
    # value belongs to. Never use this as a guess for a flagged structural edit.
    return (isinstance(saved,list) and len(saved)==len(model)
            and all(isinstance(a,dict) and a.get('role')==b.get('role')
                    for a,b in zip(saved,model)))



def model_reset_value(channel):
    """Use the channel's Av-verdi; motor bytes are logical slider values."""
    value=channel.get('off',0)
    if type(value) is not int or not 0<=value<=255:
        raise ValueError(f"{channel_name(channel)}: Av-verdi må være et heltall fra 0 til 255")
    return value


def validate(models,fixtures):
    for model in models.values():
        for channel in model: model_reset_value(channel)
        rgb_groups(model,strict=True)
        validate_strobe_model(model)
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
    if not isinstance(e,dict) or e.get('model_review_required') or e.get('review_tracks') or e.get('kind')!=kind or not same_role_layout(e.get('model'),model): return False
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


def scene_model_compatible(entry,model):
    return (isinstance(entry,dict) and not entry.get('model_review_required')
            and isinstance(entry.get('model'),list) and isinstance(entry.get('state'),dict)
            and same_role_layout(entry['model'],model)
            and all(not entry.get('state',{}).get(key) or effect_compatible(entry['state'][key],model,kind)
                    for kind,key in EFFECT_KEYS.items()))

def preset_model_compatible(target,model):
    return (isinstance(target,dict) and not target.get('model_review_required')
            and same_role_layout(target.get('model'),model)
            and all(not target.get('param',{}).get(key) or effect_compatible(target['param'][key],model,kind)
                    for kind,key in EFFECT_KEYS.items()))

def saved_reference_groups(data,model_name,snapshot=None):
    """Yield every incompatible saved entry for the model, grouped by layout."""
    model=data['models'][model_name]
    affected={f['id']:f['name'] for f in data['fixtures'] if f['model']==model_name}
    groups={}
    def add(label,fid,entry,is_scene):
        if fid not in affected or not isinstance(entry,dict) or entry.get('type')=='wled': return
        compatible=scene_model_compatible if is_scene else preset_model_compatible
        if compatible(entry,model): return
        old=entry.get('model')
        if not isinstance(old,list) or not all(isinstance(c,dict) and 'role' in c for c in old): return
        key=json.dumps(old,sort_keys=True,ensure_ascii=False)
        group=groups.setdefault(key,dict(model=old,entries=[]))
        group['entries'].append((label+' / '+affected[fid],entry,is_scene))
    for name,scene in data.get('scenes',{}).items():
        for fid,entry in scene.items(): add('Scene: '+name,fid,entry,True)
    for preset in data.get('presets',{}).values():
        for fid,entry in preset.get('targets',{}).items(): add('Makro: '+preset.get('name',''),fid,entry,False)
    if snapshot is not None:
        for fid,entry in snapshot.get('scene',{}).items(): add('Lagret oppsett',fid,entry,True)
    return list(groups.values())


def migrate_saved_reference(entry,new_model,mapping,is_scene,new_name=None):
    """Move retained DMX values by an explicit old-index -> new-index map.

    No value is moved to a different role. Unknown/deleted slots are omitted;
    the UI previews/describes the change and backs up the project before commit.
    """
    old=entry['model']
    safe={j:k for j,k in mapping.items() if isinstance(j,int) and isinstance(k,int)
          and 0<=j<len(old) and 0<=k<len(new_model) and old[j]['role']==new_model[k]['role']}
    if len(set(safe.values()))!=len(safe): raise ValueError('To gamle kanaler kan ikke bruke samme nye kanal')
    def idx(key):
        try: return int(key)
        except (ValueError,TypeError): return -1
    def moved(values):
        return {str(safe[idx(key)]):copy.deepcopy(v) for key,v in values.items() if idx(key) in safe}
    def params(obj):
        old_axes=axes(old)
        retained={old[j]['role'] for j in safe} & {'Pan','Tilt'}
        new_axes=axes(new_model)
        for axis,keys in [('Pan',('pan','width')),('Tilt',('tilt','height'))]:
            if axis not in retained and not is_scene:
                for k in keys: obj.pop(k,None)
            elif axis not in retained and is_scene:
                obj.update({keys[0]:128,keys[1]:40 if axis=='Pan' else 30})
        if old_axes!=new_axes or retained!=old_axes:
            if is_scene:
                obj['pattern']='Statisk'
                obj['partial_motion']=[r for r in obj.get('partial_motion',[]) if r.removesuffix(' Fine') in retained and any(c['role']==r for c in new_model)]
            else:
                obj.pop('pattern',None); obj.pop('speed',None)
        if 'pattern' in obj and obj['pattern'] not in patterns(new_model):
            if is_scene: obj['pattern']='Statisk'
            else: obj.pop('pattern')
        for kind,key in EFFECT_KEYS.items():
            effect=obj.get(key)
            if not effect: continue
            tracks={}
            if isinstance(effect,dict) and not (effect.get('model_review_required') and not effect.get('review_tracks')) and same_role_layout(effect.get('model'),old):
                for j,track in effect.get('tracks',{}).items():
                    if idx(j) in safe and effect_channel_allowed(new_model[safe[idx(j)]],kind):
                        tracks[str(safe[idx(j)])]=copy.deepcopy(track)
            if tracks:
                result=copy.deepcopy(effect)
                if new_name is not None: result['model_name']=new_name
                result.update(model=electrical_model(new_model),tracks=tracks)
                result.pop('review_tracks',None); result.pop('model_review_required',None)
                obj[key]=result
            elif is_scene: obj[key]=None
            else: obj.pop(key,None)
    if is_scene:
        st=entry['state']
        values=moved(st.get('values',{}))
        # Freeze the saved default of retained non-motion channels. New or
        # repurposed non-motion channels start at their configured off value.
        if st.get('active'):
            motor={'Pan','Pan Fine','Tilt','Tilt Fine'}
            for j,k in safe.items():
                if old[j]['role'] not in motor:
                    default=next((x.get('button_off',old[j]['off']) for x in controls(old[j]) if x.get('control')=='Toggle'),old[j]['off'])
                    values.setdefault(str(k),default)
            for k,c in enumerate(new_model):
                if k not in safe.values() and c['role'] not in motor:
                    values[str(k)]=c['off']
        st['values']=values
        if 'raw' in st: st['raw']=moved(st['raw'])
        if 'partial' in st: st['partial']=[str(safe[idx(j)]) for j in st['partial'] if idx(j) in safe]
        params(st)
        entry['model']=copy.deepcopy(new_model)
    else:
        entry['channel']=moved(entry.get('channel',{}))
        params(entry.setdefault('param',{}))
        entry['model']=electrical_model(new_model)
    entry.pop('model_review_required',None)


def scene_channel_mapping(entry,new_model):
    """Conservative fallback for a scene left behind by an earlier model edit.

    The actual row mapping is used at model-save time. At playback of older
    data, do not infer ambiguous custom/duplicate channels or reinterpret a
    changed role. Named channels can move; otherwise only unique specific
    roles are safe to associate.
    """
    old=entry.get('model')
    if not isinstance(old,list) or not all(isinstance(c,dict) and isinstance(c.get('role'),str) for c in old):
        return {}
    if not entry.get('model_review_required') and same_role_layout(old,new_model):
        return {j:j for j in range(len(old))}
    mapping={}
    def identity(c):
        name=str(c.get('name') or '').strip().casefold()
        role=c['role']
        return (role,name) if name and name!=role.casefold() else None
    # A stale review flag alone must not lock a cosmetically edited
    # model. If the electrical DMX definition is still identical at every
    # offset, keep the actual DMX slot numbers, including unnamed channels.
    # A uniquely named row that moved is evidence of structural reordering.
    if electrical_model(old)==electrical_model(new_model):
        moved_name=False
        for j,c in enumerate(old):
            ident=identity(c)
            if ident is None or sum(identity(ch)==ident for ch in old)!=1: continue
            matches=[k for k,ch in enumerate(new_model) if identity(ch)==ident]
            if len(matches)==1 and matches[0]!=j:
                moved_name=True; break
        if not moved_name: return {j:j for j in range(len(old))}
    for j,c in enumerate(old):
        ident=identity(c)
        if ident is None or sum(identity(ch)==ident for ch in old)!=1: continue
        matches=[k for k,ch in enumerate(new_model) if identity(ch)==ident]
        if len(matches)==1: mapping[j]=matches[0]
    # Unique semantic role is enough if there is exactly one on each model.
    # A generic custom channel may mean an entirely different DMX command.
    for j,c in enumerate(old):
        role=c['role']
        if j in mapping or role in ('Egendefinert','Ubrukt'): continue
        if sum(ch['role']==role for ch in old)!=1: continue
        matches=[k for k,ch in enumerate(new_model) if ch['role']==role]
        if len(matches)==1 and matches[0] not in mapping.values(): mapping[j]=matches[0]
    return mapping


def scene_entry_for_playback(entry,model,model_name):
    """Return a temporary, compatible snapshot plus a human-readable note.

    Never change the stored scene, or remove its review flag, during playback.
    An unresolved model does not prevent other fixtures from playing.
    """
    if not isinstance(entry,dict) or not isinstance(entry.get('state'),dict):
        return None,'ugyldig lagret armatur – DMX nullstilt'
    if scene_model_compatible(entry,model):
        return copy.deepcopy(entry),''
    mapping=scene_channel_mapping(entry,model)
    if not mapping:
        return None,'ingen sikre kanalreferanser – DMX nullstilt'
    draft=copy.deepcopy(entry)
    try:
        migrate_saved_reference(draft,model,mapping,True,model_name)
        # An embedded effect can carry its own older review flag even when
        # the outer scene has a good model. Recover independently known
        # tracks rather than rejecting the entire scene or all its curves.
        for kind,key in EFFECT_KEYS.items():
            effect=entry['state'].get(key)
            if not isinstance(effect,dict) or effect.get('kind')!=kind: continue
            if same_role_layout(effect.get('model'),entry['model']) and not (effect.get('model_review_required') and not effect.get('review_tracks')):
                effect_map=mapping
            else:
                effect_map=scene_channel_mapping(effect,model)
            tracks={}
            for j,track in effect.get('tracks',{}).items():
                try: k=effect_map.get(int(j))
                except (ValueError,TypeError): continue
                if k is not None and k in mapping.values() and effect_channel_allowed(model[k],kind):
                    tracks[str(k)]=copy.deepcopy(track)
            if tracks:
                adapted=copy.deepcopy(effect)
                adapted.update(model=electrical_model(model),model_name=model_name,tracks=tracks)
                adapted.pop('model_review_required',None); adapted.pop('review_tracks',None)
                draft['state'][key]=adapted
            else:
                draft['state'][key]=None
        if not scene_model_compatible(draft,model):
            return None,'ukjent modell – DMX nullstilt'
    except (KeyError,TypeError,ValueError,IndexError,AttributeError):
        return None,'ugyldig modellreferanse – DMX nullstilt'
    old=entry['model']
    if len(mapping)==len(old)==len(model):
        note='eldre modellreferanse tilpasset'
    else:
        note='modell tilpasset; uavklarte kanaler bruker standard-/av-verdier'
    if any(entry['state'].get(key) and (
            not draft['state'].get(key) or len(draft['state'][key].get('tracks',{}))!=len(entry['state'][key].get('tracks',{}))
            or entry['state'][key].get('review_tracks'))
            for key in EFFECT_KEYS.values() if isinstance(entry['state'].get(key),dict)):
        note+='; uavklarte effektkurver utelatt'
    return draft,note


def remap_model_channels(data,old_name,new_name,old_model,new_model,order,snapshot=None):
    """Migrate references by known original row identity, not labels."""
    remap={old_index:new_index for new_index,old_index in enumerate(order) if old_index is not None}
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
        # Library effects retain unresolved curves for the explicit editor.
        if effect.get('model_review_required') and not effect.get('review_tracks'): return
        if not same_role_layout(effect.get('model'),old_model):
            effect['model_review_required']=True
            return
        pending=copy.deepcopy(effect.get('review_tracks',[]))
        moved={}; kind=effect.get('kind')
        for key,track in effect.get('tracks',{}).items():
            try:
                old_index=int(key)
                if not 0<=old_index<len(old_model): raise IndexError()
                index=remap.get(old_index)
                if index is None: reason='Kanalen er fjernet'
                elif old_model[old_index]['role']!=new_model[index]['role'] or not effect_channel_allowed(new_model[index],kind):
                    reason='Kanalens funksjon eller effektkategori er endret'
                else:
                    moved[str(index)]=copy.deepcopy(track)
                    continue
            except (IndexError,ValueError,TypeError,KeyError): reason='Ugyldig kanalreferanse'
            pending.append(effect_track_reference(old_model,key,track,reason))
        effect['model']=electrical_model(new_model)
        effect['tracks']=moved
        if pending or not moved:
            effect['model_review_required']=True
            if pending: effect['review_tracks']=pending
        else:
            effect.pop('model_review_required',None); effect.pop('review_tracks',None)

    def migrate(entry,is_scene):
        if entry.get('type')=='wled' or entry.get('model_review_required'): return
        if not same_role_layout(entry.get('model'),old_model):
            entry['model_review_required']=True
            return
        migrate_saved_reference(entry,new_model,remap,is_scene,new_name)

    def migrate_scene(scene):
        for fid,entry in scene.items():
            if fid in affected: migrate(entry,True)

    for f in data['fixtures']:
        if f['id'] not in affected: continue
        if 'visibility' in f: f['visibility']=remap_dict(f['visibility'])
        if 'display_order' in f: f['display_order']=remap_list(f['display_order'])
    for scene in data.get('scenes',{}).values(): migrate_scene(scene)
    for preset in data.get('presets',{}).values():
        for fid,target in preset['targets'].items():
            if fid in affected: migrate(target,False)
    for effect in data.get('effects',{}).values():
        if effect.get('model_name')==old_name: migrate_effect(effect)
    if snapshot is not None: migrate_scene(snapshot['scene'])

def parse_choices(text):
    result={}
    for item in text.split(';'):
        if not item.strip():continue
        name,span=item.split(':',1); parts=span.split('-'); lo=int(parts[0]); hi=int(parts[-1]);
        if len(parts)>2 or name.strip() in result or not name.strip() or not 0<=lo<=hi<=255:raise ValueError('Ugyldig verdiområde')
        result[name.strip()]=(lo+hi)//2
    return result


