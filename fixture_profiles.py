"""Persistent model profiles and DMX patching for the Elektra simulator."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import uuid
from copy import deepcopy
from rig_model import template, validate_rig
from light_groups import validate_groups, decode_group_frame
from channel_effects import validate_rules, decode_rules

FUNCTIONS = (
    ("pan", "Pan"), ("pan_fine", "Pan fine"),
    ("tilt", "Tilt"), ("tilt_fine", "Tilt fine"),
    ("dimmer", "Dimmer"), ("red", "Rød (R)"),
    ("green", "Grønn (G)"), ("blue", "Blå (B)"),
)
SHAPES = {
    "spot": ("Spot – original", 100, 100),
    "beam": ("Beam – smal", 83, 95),
    "wash": ("Wash – bred front", 100, 66),
    "custom": ("Egendefinert 3D", 100, 100),
}


def default_profile(name="Standard movinghead", shape="spot"):
    _, width, length = SHAPES[shape]
    profile=dict(id=uuid.uuid4().hex, name=name, shape=shape,
                width=width, length=length, universe=0, start=1,
                channels=dict(pan=1, pan_fine=2, tilt=3, tilt_fine=4,
                              dimmer=0, red=0, green=0, blue=0),
                pan=dict(travel=540, offset=0, invert=False),
                tilt=dict(travel=270, offset=0, invert=False))
    if shape=="custom":
        profile["parts"]=template("movinghead")
        profile["channels"].update(pan=0,pan_fine=0,tilt=0,tilt_fine=0)
    return profile


def validate_profile(raw):
    if not isinstance(raw, dict):
        raise ValueError("Ugyldig modellprofil.")
    profile = deepcopy(raw)
    if not isinstance(profile.get("id"), str) or not profile["id"]:
        raise ValueError("Modellen mangler ID.")
    if not isinstance(profile.get("name"), str) or not profile["name"].strip():
        raise ValueError("Gi modellen et navn.")
    profile["name"] = profile["name"].strip()
    if len(profile["name"]) > 80:
        raise ValueError("Modellnavnet kan ikke være lengre enn 80 tegn.")
    if profile.get("shape") not in SHAPES:
        raise ValueError("Ukjent 3D-form.")

    def integer(container, key, lo, hi):
        value = container.get(key)
        if type(value) is not int or not lo <= value <= hi:
            raise ValueError(f"{key}: bruk en heltallsverdi fra {lo} til {hi}.")
        return value

    integer(profile, "width", 65, 100)
    integer(profile, "length", 50, 100)
    integer(profile, "universe", 0, 32767)
    start = integer(profile, "start", 1, 512)
    mapping = profile.get("channels")
    if not isinstance(mapping, dict):
        raise ValueError("DMX-mapping mangler.")
    for key, label in FUNCTIONS:
        channel = integer(mapping, key, 0, 512)
        if channel and start + channel - 1 > 512:
            raise ValueError(f"{label}: startadresse + kanal overstiger 512.")
    for axis in ("pan", "tilt"):
        if mapping[axis + "_fine"] and not mapping[axis]:
            raise ValueError(f"{axis.title()} fine krever en hovedkanal.")
        if mapping[axis + "_fine"] and mapping[axis] == mapping[axis + "_fine"]:
            raise ValueError(f"{axis.title()} og fine må ha ulike kanaler.")
        cfg = profile.get(axis)
        if not isinstance(cfg, dict):
            raise ValueError("Aksekalibrering mangler.")
        integer(cfg, "travel", 1, 1080)
        integer(cfg, "offset", -1080, 1080)
        if type(cfg.get("invert")) is not bool:
            raise ValueError("Reversering må være av eller på.")
    if profile["shape"]=="custom":
        profile["parts"]=validate_rig(profile.get("parts"),start)
        groups=validate_groups(profile.get("light_groups",[]),profile["parts"],start)
        if "light_groups" in profile or groups:profile["light_groups"]=groups
        # Articulated parts define their own independent DMX mapping.
        mapping.update(pan=0,pan_fine=0,tilt=0,tilt_fine=0)
    if "channel_rules" in profile:
        profile["channel_rules"]=validate_rules(profile["channel_rules"],profile)
    return profile


def absolute_mapping(profile):
    start = profile["start"]
    return {key: start + channel - 1 if channel else 0
            for key, channel in profile["channels"].items()}


def decode_frame(frame, profile):
    """Translate one ArtDmx frame using the active model's relative channels."""
    mapping = absolute_mapping(profile)
    for key, label in FUNCTIONS:
        if mapping[key] > len(frame):
            raise ValueError(f"{label}: kanal {mapping[key]} mangler i mottatt pakke.")
    def read(key, fallback=0):
        channel = mapping[key]
        return int(frame[channel-1]) if channel else fallback

    def word(axis):
        if not mapping[axis]:
            return None
        coarse = read(axis)
        return (coarse << 8) | read(axis + "_fine", coarse)

    rgb_keys = ("red", "green", "blue")
    rgb = tuple(read(key) for key in rgb_keys) if any(mapping[k] for k in rgb_keys) else None
    result=dict(pan=word("pan"), tilt=word("tilt"),dimmer=read("dimmer",255),rgb=rgb)
    if profile.get("shape")=="custom" and profile.get("light_groups"):
        result["light_groups"]=decode_group_frame(frame,profile["light_groups"],profile["start"])
    if profile.get("channel_rules"):
        result["rule_values"]=decode_rules(frame,profile["channel_rules"],profile["start"])
    return result


def profile_path():
    base = Path(os.getenv("LOCALAPPDATA", str(Path.home() / ".local" / "share")))
    return base / "Elektra" / "Movinghead Simulator" / "modeller.json"


def starter_profiles():
    first = default_profile()
    return [first, default_profile("Beam", "beam"), default_profile("Wash", "wash")], first["id"]


def load_profiles(path=None):
    path = Path(path or profile_path())
    if not path.exists():
        return starter_profiles()
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != 1 or not isinstance(data.get("profiles"), list):
        raise ValueError("Ukjent format for lagrede modeller.")
    models = [validate_profile(item) for item in data["profiles"]]
    if not models or len({p["id"] for p in models}) != len(models):
        raise ValueError("Modellfilen er tom eller har duplikate ID-er.")
    selected = data.get("selected")
    if selected not in {p["id"] for p in models}:
        selected = models[0]["id"]
    return models, selected


def save_profiles(models, selected, path=None):
    path = Path(path or profile_path())
    checked = [validate_profile(model) for model in models]
    if not checked or len({p["id"] for p in checked}) != len(checked):
        raise ValueError("Modeller må ha unike ID-er.")
    if selected not in {p["id"] for p in checked}:
        raise ValueError("Valgt modell finnes ikke.")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="modeller-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(dict(schema=1, selected=selected, profiles=checked),
                      f, indent=2, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
