"""ELC card adapter for the simulator's shared channel_rules engine.

The rules only change the sampled pose/light. No DMX bytes are written.
"""
from channel_effects import EffectEngine, active_rules
from light_groups import mapped_group_lenses
from strobe_preview import StrobeClock
import rig_model as rig

TEMPORAL = {"spin", "random_angle", "color_cycle", "random_color"}

class IntervalPreview:
    def __init__(self, profile):
        self.profile = profile
        self.rules = profile.get("channel_rules", [])
        self.engine = EffectEngine()
        self.clock = None
        self.clock_keys = set()
        self.strobes = {}
        self.dynamic = False
        self.overrides = {}
        self.groups = profile.get("light_groups", [])
        self.targets = ["light:global"] + ["light:" + g["id"] for g in self.groups]

    def base_pose(self, words, angles, values):
        pose = {}
        if self.profile["shape"] == "custom":
            for part in self.profile["parts"]:
                for m in part["motions"]:
                    key = m["id"]
                    if m["kind"] == "spin":
                        pose["motion:" + key] = ("rotate", angles.get(key, 0.))
                    else:
                        pose["motion:" + key] = (m["kind"], rig.motion_value(m, words.get(key, m["default"])))
        else:
            for axis in ("pan", "tilt"):
                config = self.profile[axis]
                word = values.get(axis)
                word = 32768 if word is None else word
                angle = (word / 65535. - .5) * config["travel"] * (-1 if config["invert"] else 1) + config["offset"]
                pose["axis:" + axis] = ("rotate", angle)
        return pose

    def sample(self, words, angles, values, view, now, max_hz, animate):
        # Resolve lights BEFORE shutters. An imported active shutter takes
        # precedence for its destination, preventing double-strobing.
        dim_ch = self.profile["channels"]["dimmer"]
        rgb = values["rgb"]
        if rgb is None:
            rgb = view.get("wheel_rgb")
        raw_brightness = view.get("brightness")
        dim = values["dimmer"] if dim_ch else round(255 * raw_brightness) if raw_brightness is not None else 255
        if rgb is None and view.get("rgb") is not None:
            # ELC's representative RGB already contains the DMX dimmer.
            # Recover the tint when possible, so interval dimmer remains separate.
            rgb = view["rgb"]
            if raw_brightness and raw_brightness > 0:
                rgb = tuple(min(255, round(v / raw_brightness)) for v in rgb)
        lights = {"light:global": (rgb, dim)}
        lights.update({"light:" + k: v for k, v in
                       mapped_group_lenses(self.groups, values.get("light_groups", {})).items()})
        rule_values = values.get("rule_values", {})
        active = active_rules(self.rules, rule_values, self.targets)
        overrides, output, strobes = self.engine.update(
            self.rules, rule_values, self.base_pose(words, angles, values),
            lights, now, flash=False)
        # Use the same fixed-pulse display clock as ordinary ELC strobes,
        # retaining the user's normal/opt-in fast preview cap.
        if self.clock is None or self.clock.max_hz != max_hz:
            self.clock = StrobeClock(max_hz)
            self.clock_keys.clear()
        self.strobes = strobes
        self.dynamic = animate and any(r["action"] in TEMPORAL for r in active.values())
        gate_keys = set()
        gates = view.get("strobe_gates", {})
        group_channels = {"light:" + g["id"]: g["channels"]["dimmer"] for g in self.groups}
        for target, (color, brightness) in output.items():
            shutter = active.get((target, "shutter"))
            if target in strobes:
                key = shutter["id"]
                gate_keys.add(key)
                pulse = self.clock.gate(key, strobes[target], now, animate)
                self.dynamic |= animate and brightness > 0
                brightness *= int(pulse)
            elif shutter is None:
                ch = dim_ch if target == "light:global" else group_channels[target]
                if ch:
                    brightness *= gates.get(ch - 1, 1)
                elif target == "light:global" and raw_brightness and view.get("visual_brightness") is not None:
                    brightness *= min(1., view["visual_brightness"] / raw_brightness)
            output[target] = (color, round(brightness))
        # Reset inactive phases, so a newly selected interval starts on a pulse.
        for key in self.clock_keys - gate_keys:
            self.clock.gate(key, None, now)
        self.clock_keys = gate_keys
        self.overrides = overrides
        return output["light:global"], {k[6:]: v for k, v in output.items() if k != "light:global"}
