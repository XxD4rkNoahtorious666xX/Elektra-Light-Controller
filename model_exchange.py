"""Versioned, portable model exchange for Elektra Simulator and ELC+."""
from pathlib import Path
from copy import deepcopy
import json
import os
import tempfile
from fixture_profiles import validate_profile, FUNCTIONS, decode_frame
from rig_model import decode_motion_frame
from channel_effects import ACTIONS, targets

FORMAT = 'elektra-3d-model'
VERSION = 1
MAX_BYTES = 2_000_000

def portable_profile(profile):
    # Universe and start address belong to a fixture instance, never to a model.
    if not isinstance(profile, dict):
        raise ValueError('Ugyldig modellprofil.')
    model = deepcopy(profile)
    model.update(universe=0, start=1)
    model = validate_profile(model)
    model['channels']={key:model['channels'][key] for key,_ in FUNCTIONS}
    if model['shape']!='custom':
        model.pop('parts',None);model.pop('light_groups',None)
    if model['shape'] == 'custom' and not any(p['kind'] != 'group' for p in model['parts']):
        raise ValueError('3D-modellen må inneholde minst én synlig del.')
    return model

def channel_mapping(profile):
    result = [(label, profile['channels'][key]) for key, label in FUNCTIONS if profile['channels'][key]]
    if profile['shape'] == 'custom':
        for group in profile.get('light_groups',[]):
            for key,ch in group['channels'].items():
                if ch:result.append((group['name']+' / '+key,ch))
        for part in profile['parts']:
            for m in part['motions']:
                if m['channel']: result.append((part['name']+' / '+m['name'], m['channel']))
                if m['fine']: result.append((part['name']+' / '+m['name']+' fine', m['fine']))
    if profile.get("channel_rules"):
        names = targets(profile)
        for rule in profile["channel_rules"]:
            label = f'{names[rule["target"]]} / {ACTIONS[rule["action"]][0]} ({rule["low"]}–{rule["high"]})'
            result.append((label, rule["channel"]))
    return result

def validate_for_channels(profile, count):
    profile = portable_profile(profile)
    missing = [(name, ch) for name,ch in channel_mapping(profile) if ch > count]
    if missing:
        name,ch = missing[0]
        raise ValueError(f'Modellen bruker kanal {ch} ({name}), men armaturmodellen har bare {count} kanaler.')
    return profile

def remap_profile(profile, order):
    """Rebase relative channel mapping after ELC channel insertion/reordering."""
    profile = portable_profile(profile)
    mapping = {j+1:i+1 for i,j in enumerate(order) if j is not None}
    def remap(old):
        if old == 0: return 0
        if old not in mapping: raise ValueError(f'3D-modellen bruker fjernet DMX-kanal {old}.')
        return mapping[old]
    for key in profile['channels']:
        profile['channels'][key] = remap(profile['channels'][key])
    if profile['shape'] == 'custom':
        for group in profile.get('light_groups',[]):
            group['channels']={key:remap(ch) for key,ch in group['channels'].items()}
        for part in profile['parts']:
            for m in part['motions']:
                m['channel'] = remap(m['channel'])
                m['fine'] = remap(m['fine'])
    for rule in profile.get("channel_rules",[]):rule["channel"]=remap(rule["channel"])
    return validate_for_channels(profile, len(order))

def export_model(path, profile):
    target = Path(path)
    payload = dict(format=FORMAT, version=VERSION, profile=portable_profile(profile))
    content = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    if len(content.encode('utf-8'))>MAX_BYTES:raise ValueError('Modellfilen er for stor.')
    fd, temporary = tempfile.mkstemp(prefix='.elcmodel-', dir=target.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f: f.write(content)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)

def import_model(path):
    with Path(path).open('rb') as f: raw = f.read(MAX_BYTES+1)
    if len(raw) > MAX_BYTES: raise ValueError('Modellfilen er for stor.')
    def invalid_constant(value):raise ValueError('Ugyldig tall i modellfilen: '+value)
    data = json.loads(raw.decode('utf-8-sig'),parse_constant=invalid_constant)
    if not isinstance(data, dict) or data.get('format') != FORMAT or type(data.get('version')) is not int or data['version'] != VERSION:
        raise ValueError('Ukjent 3D-modellformat eller versjon.')
    return portable_profile(data.get('profile'))

def fixture_values(profile, frame, start):
    """Read relative mapping at the ELC fixture's address, not the source patch."""
    local = dict(profile, start=start)
    values = decode_frame(frame, local)
    words = decode_motion_frame(frame, profile['parts'], start) if profile['shape'] == 'custom' else {}
    return values, words

def validate_project_visuals(data):
    visuals = data.setdefault('model_visuals', {})
    if not isinstance(visuals, dict): raise ValueError('Ugyldig 3D-modellsamling.')
    for name, profile in list(visuals.items()):
        if name not in data['models']: raise ValueError('3D-modellen refererer til en ukjent armaturmodell.')
        visuals[name] = validate_for_channels(profile, len(data['models'][name]))
