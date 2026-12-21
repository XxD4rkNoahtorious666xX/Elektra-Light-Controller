"""Optional independent RGBW emitter groups for custom fixture profiles.

The legacy global RGB/dimmer remains available for unassigned optical parts.
A group stores relative DMX channels and defaults; 0 means manually controlled.
"""
from copy import deepcopy

KEYS = ("dimmer", "red", "green", "blue", "white")
LABELS = {"dimmer":"Dimmer", "red":"Rød", "green":"Grønn", "blue":"Blå", "white":"Hvit"}
MAX_GROUPS = 32


def new_group(identifier, name, channels=None, defaults=None):
    values = dict(dimmer=255, red=255, green=255, blue=255, white=0)
    values.update(defaults or {})
    mapping = dict.fromkeys(KEYS, 0)
    mapping.update(channels or {})
    return dict(id=identifier, name=name, channels=mapping, defaults=values)


def validate_groups(raw, parts, start=1):
    if not isinstance(raw, list) or len(raw) > MAX_GROUPS:
        raise ValueError(f"Maksimalt {MAX_GROUPS} RGBW-lysgrupper.")
    groups = deepcopy(raw)
    ids = set()
    for g in groups:
        if not isinstance(g, dict):
            raise ValueError("Ugyldig RGBW-lysgruppe.")
        key, name = g.get("id"), g.get("name")
        if not isinstance(key, str) or not key or key in ids:
            raise ValueError("Ugyldig eller duplisert lysgruppe-ID.")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
            raise ValueError("Lysgruppen må ha et navn på 1–80 tegn.")
        ids.add(key);g["name"] = name.strip()
        for field, limit in (("channels",512),("defaults",255)):
            if not isinstance(g.get(field),dict):
                raise ValueError(f"{name}: mangler {field}.")
            for k in KEYS:
                n=g[field].get(k)
                if type(n) is not int or not 0 <= n <= limit:
                    raise ValueError(f"{name} / {LABELS[k]}: bruk 0–{limit}.")
                if field=="channels" and n and start+n-1>512:
                    raise ValueError(f"{name} / {LABELS[k]}: DMX-adressen overstiger 512.")
            g[field]={k:g[field][k] for k in KEYS}
    for part in parts:
        link=part.get("light_group")
        if link is not None and (not isinstance(link,str) or link not in ids):
            raise ValueError(f"{part['name']}: ukjent RGBW-lysgruppe.")
    return groups


def decode_group_frame(frame, groups, start):
    """Only return mapped fields so unmapped manual values are retained."""
    output={}
    for group in groups:
        values={}
        for k,ch in group["channels"].items():
            if ch:
                address=start+ch-1
                if address>len(frame):
                    raise ValueError(f"{group['name']} / {LABELS[k]}: kanal {address} mangler.")
                values[k]=int(frame[address-1])
        output[group["id"]]=values
    return output


def group_lens(values):
    """Approximate RGBW by additive white on the RGB display; dimmer is separate."""
    w=values["white"]
    return tuple(min(255,values[k]+w) for k in ("red","green","blue")),values["dimmer"]


def default_lenses(groups):
    return {g["id"]:group_lens(g["defaults"]) for g in groups}

def mapped_group_lenses(groups, incoming, gates=None):
    """Apply preview gates only to each group's mapped relative dimmer.

    Group DMX channels are one-based; ELC strobe gate indices are zero-based.
    Manual/unmapped group dimmers have no strobe target.
    """
    gates = gates or {}
    lenses = {}
    for group in groups:
        identifier = group["id"]
        rgb, dim = group_lens({**group["defaults"], **incoming.get(identifier, {})})
        channel = group["channels"]["dimmer"]
        lenses[identifier] = (rgb, round(dim * gates.get(channel - 1, 1)) if channel else dim)
    return lenses
