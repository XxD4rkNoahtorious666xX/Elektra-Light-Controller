"""Project persistence shared by the native Qt UI and ELC runtime."""
from core import *
from simulation_library import prepare_visuals, project_data_for_disk

PROJECT_DIR=Path(__file__).resolve().parent
SIMULATE=os.environ.get('ELC_SIMULATE')=='1'
if os.environ.get('ELC_DATA_DIR'):
    ROOT=Path(os.environ['ELC_DATA_DIR']).expanduser().resolve()
elif getattr(sys,'frozen',False):
    ROOT=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'Elektra'/('Light Controller Qt Test' if SIMULATE else 'Light Controller Qt')
else:
    ROOT=PROJECT_DIR/'simulering' if SIMULATE else PROJECT_DIR
ROOT.mkdir(parents=True,exist_ok=True)
DATA=ROOT/'data.json'
SHOW_SNAPSHOT=ROOT/'show_snapshot.json'
API_CONFIG=ROOT/'api_config.json'
WEB_CONFIG=ROOT/'web_config.json'
ARTNET_CONFIG=ROOT/'artnet_config.json'

def load():
    d=json.loads(DATA.read_text(encoding='utf-8')) if DATA.exists() else {'models':{},'fixtures':[]}
    d.setdefault('presets',{}); d.setdefault('show_buttons',[]); d.setdefault('scenes',{}); d.setdefault('model_groups',{})
    d.setdefault('effects',{}); d.setdefault('wled_devices',[])
    prepare_visuals(d)
    for f in d['fixtures']: f.setdefault('id',uuid.uuid4().hex)
    validate_wled_devices(d); validate_scene_layout(d); validate_sequence_layout(d)
    repair_legacy_effects(d)
    return d


def write_project_json(path,payload):
    if isinstance(payload,dict) and payload.get('format')=='elektra-light-project':
        payload=dict(payload,data=project_data_for_disk(payload['data']))
    elif isinstance(payload,dict) and path.resolve()==DATA.resolve() and 'models' in payload:
        payload=project_data_for_disk(payload)
    tmp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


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
    prepare_visuals(d)
    validate(d['models'],d['fixtures']); validate_wled_devices(d); validate_scene_layout(d); validate_sequence_layout(d)
    if snapshot is not None and (not isinstance(snapshot,dict) or not isinstance(snapshot.get('scene'),dict) or not isinstance(snapshot.get('saved'),str)):
        raise ValueError('Ugyldig lagret lysoppsett')
    repair_legacy_effects(d)
    return d,snapshot


