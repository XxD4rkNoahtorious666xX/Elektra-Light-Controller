"""Canonical project-local library of portable 3D models and fixture bindings.

The existing model_visuals dictionary is derived in memory for the renderer.
Only the library and channel links are persisted, never derived geometry.
"""
from copy import deepcopy
import hashlib
import json
import uuid
from model_exchange import portable_profile, channel_mapping, remap_profile, validate_for_channels

LIBRARY = 'simulation_library'
LINKS = 'simulation_links'
CACHE = 'model_visuals'


def source_channels(profile):
    return sorted({ch for _, ch in channel_mapping(profile)})


def identity_link(identifier, profile, count):
    validate_for_channels(profile, count)
    return {'simulation': identifier, 'channels': {str(ch): ch for ch in source_channels(profile)}}


def resolved_profile(profile, link, count):
    """Translate a binding's original simulator channel numbers to ELC channels."""
    mapping = link.get('channels')
    expected = {str(ch) for ch in source_channels(profile)}
    if not isinstance(mapping, dict) or set(mapping) != expected:
        raise ValueError('3D-koblingen mangler relative DMX-kanaler.')
    order = [None] * count
    for key, value in mapping.items():
        if type(value) is not int or not 1 <= value <= count:
            raise ValueError(f'3D-koblingen bruker ugyldig DMX-kanal {value}.')
        if order[value-1] is not None:
            raise ValueError('To 3D-kanaler er koblet til samme DMX-kanal.')
        order[value-1] = int(key)-1
    return remap_profile(profile, order)


def _legacy_id(profile):
    # Same full legacy profile -> same independent library item on repeated loads.
    return hashlib.sha256(json.dumps(profile, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def prepare_visuals(data):
    """Migrate old inline profiles, validate bindings, rebuild runtime cache."""
    models = data['models']
    if LIBRARY not in data and LINKS not in data:
        legacy = data.get(CACHE, {})
        if not isinstance(legacy, dict):
            raise ValueError('Ugyldig 3D-modellsamling.')
        library, links = {}, {}
        for name, raw in legacy.items():
            profile = portable_profile(raw)
            identifier = _legacy_id(profile)
            library[identifier] = profile
            # An already orphaned old visual is still usable as a library item.
            if name in models:
                links[name] = identity_link(identifier, profile, len(models[name]))
    else:
        raw_library = data.get(LIBRARY, {})
        links = deepcopy(data.get(LINKS, {}))
        if not isinstance(raw_library, dict) or not isinstance(links, dict):
            raise ValueError('Ugyldig simuleringsbibliotek eller 3D-koblinger.')
        library = {}
        for identifier, raw in raw_library.items():
            if not isinstance(identifier, str) or not identifier:
                raise ValueError('Ugyldig simulerings-ID.')
            library[identifier] = portable_profile(raw)
    effective = {}
    for name, link in links.items():
        if name not in models:
            raise ValueError(f'3D-koblingen refererer til ukjent armaturmodell: {name}.')
        if not isinstance(link, dict) or not isinstance(link.get('simulation'), str) or link['simulation'] not in library:
            raise ValueError(f'3D-koblingen for {name} refererer til en ukjent simulering.')
        effective[name] = resolved_profile(library[link['simulation']], link, len(models[name]))
    data[LIBRARY], data[LINKS], data[CACHE] = library, links, effective
    return data


def project_data_for_disk(data):
    """Return a snapshot containing the independent profiles and links only."""
    result = prepare_visuals(deepcopy(data))
    result.pop(CACHE, None)
    return result


def register_simulation(data, profile):
    """Register independently of fixture types; identical reimports are reused."""
    profile = portable_profile(profile)
    for identifier, existing in data[LIBRARY].items():
        if existing == profile:
            return identifier, False
    identifier = uuid.uuid4().hex
    while identifier in data[LIBRARY]:
        identifier = uuid.uuid4().hex
    data[LIBRARY][identifier] = profile
    return identifier, True


def linked_models(data, identifier):
    return sorted((name for name, link in data.get(LINKS, {}).items()
                   if link['simulation'] == identifier), key=str.casefold)


def bind_simulation(data, name, identifier):
    existing = data[LINKS].get(name)
    if existing and existing['simulation'] == identifier:
        # Preserve a prior channel remapping when reselecting the same simulation.
        return
    profile = data[LIBRARY][identifier]
    data[LINKS][name] = identity_link(identifier, profile, len(data['models'][name]))


def unbind_simulation(data, name):
    data[LINKS].pop(name, None)


def delete_simulation(data, identifier):
    used = linked_models(data, identifier)
    if used:
        raise ValueError('Koble simuleringen fra armaturmodellene først: ' + ', '.join(used))
    del data[LIBRARY][identifier]


def remap_binding(data, old, new, order):
    """Move the binding's channels, preserving the library profile untouched.

    Called before the fixture editor writes its new channel layout. On failure
    leave the link unchanged so the caller can cancel or explicitly unlink.
    """
    link = data[LINKS].get(old)
    if link is None:
        return
    channel_positions = {old_index+1:new_index+1 for new_index,old_index in enumerate(order)
                         if old_index is not None}
    mapping = {}
    for original, current in link['channels'].items():
        if current not in channel_positions:
            raise ValueError(f'3D-modellen bruker fjernet DMX-kanal {current}.')
        mapping[original] = channel_positions[current]
    updated = {'simulation': link['simulation'], 'channels': mapping}
    resolved_profile(data[LIBRARY][updated['simulation']], updated, len(order))
    data[LINKS].pop(old)
    data[LINKS][new] = updated
