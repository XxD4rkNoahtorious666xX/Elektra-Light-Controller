"""Headless integration of the simulator's actual v0.3.6 exports and ELC card."""
import ast
import copy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import rig_model as rig
from interval_preview import IntervalPreview
from light_groups import default_lenses, mapped_group_lenses
from fixture_profiles import default_profile
from model_exchange import import_model, export_model, fixture_values, channel_mapping, validate_for_channels, remap_profile
from strobe_preview import MAX_PREVIEW_HZ, FAST_PREVIEW_HZ, card_light_state
from storage import write_project_json, read_project
import channel_effects as effects

EXAMPLES = Path(__file__).with_name('eksempelmodeller')

def example(prefix):
    return import_model(next(EXAMPLES.glob(prefix+'*.elcmodel')))

def make_card(profile):
    # Execute the real ELC CardModel.sample(), isolated from Qt mesh drawing.
    path=ROOT/'ui'/'simulator_visual.py'
    tree=ast.parse(path.read_text())
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='CardModel')
    methods=[n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in ('sample','interval_lenses')]
    ns=dict(rig=rig,fixture_values=fixture_values,mapped_group_lenses=mapped_group_lenses)
    exec(compile(ast.fix_missing_locations(ast.Module(body=methods,type_ignores=[])),str(path),'exec'),ns)
    parts=profile.get('parts',[]);groups=profile.get('light_groups',[])
    words=rig.defaults(parts)
    card=SimpleNamespace(profile=profile,custom=profile['shape']=='custom',parts=parts,groups=groups,
        words=words,angles=rig.advance_spin(parts,words,{},0.),last=None,values={},
        lens=(None,255),group_lenses=default_lenses(groups),cache_key=(10,10),interval_preview=IntervalPreview(profile),
        pose_overrides={},axis_overrides={})
    card.sample=lambda *args,**kwargs: ns['sample'](card,*args,**kwargs)
    card.interval_lenses=lambda:ns['interval_lenses'](card)
    return card

def frame(values,start=51):
    f=bytearray(512)
    for ch,v in values.items():f[start+ch-2]=v
    return f

class Intervals(unittest.TestCase):
    def test_actual_exports_roundtrip_project(self):
        for prefix,n in [('Strobe',2),('Movinghead',7),('UFO',19)]:
            with self.subTest(prefix=prefix):
                p=example(prefix)
                self.assertEqual(validate_for_channels(p,n),p)
                with self.assertRaises(ValueError):validate_for_channels(p,n-1)
                q=remap_profile(p,[None,*range(n)])
                self.assertEqual([r['channel'] for r in q['channel_rules']],
                                 [r['channel']+1 for r in p['channel_rules']])
                self.assertEqual(max(ch for _,ch in channel_mapping(q)),n+1)
                with tempfile.TemporaryDirectory() as folder:
                    path=Path(folder)/'model.elcmodel'
                    export_model(path,q);self.assertEqual(import_model(path),q)
                    payload=dict(format='elektra-light-project',version=1,data=dict(
                        models={'A':[dict(role='Annet',min=0,max=255,off=0) for _ in range(n+1)]},
                        fixtures=[],scenes={},presets={},show_buttons=[],model_groups={},
                        model_visuals={'A':q}))
                    path=Path(folder)/'project.elcproject'
                    write_project_json(path,payload)
                    self.assertEqual(read_project(path)[0]['model_visuals']['A'],q)

    def test_ufo_angle_spin_direction_and_random(self):
        p=example('UFO');card=make_card(p)
        key=p['channel_rules'][0]['target'][7:]
        f=frame({3:63,7:200,9:255,15:255})
        before=bytes(f)
        card.sample(f,51,{},0.)
        a=card.pose_overrides[key][1]
        self.assertAlmostEqual(a,63/127*360)
        self.assertEqual(card.group_lenses['center'],((255,0,0),200))
        self.assertEqual(card.group_lenses['outer'],((0,0,255),200))
        self.assertEqual(bytes(f),before)
        card.sample(frame({3:191}),51,{},.1)
        self.assertAlmostEqual(card.pose_overrides[key][1],a)
        card.sample(frame({3:191}),51,{},.2)
        self.assertAlmostEqual(card.pose_overrides[key][1],(a-36)%360)
        card.sample(frame({3:255}),51,{},.3)
        a=card.pose_overrides[key][1]
        card.sample(frame({3:255}),51,{},.4)
        self.assertAlmostEqual(card.pose_overrides[key][1],(a+36)%360)
        self.assertTrue(card.interval_preview.dynamic)
        card.sample(frame({3:0,19:255,7:200}),51,{},1.)
        random_keys=[r['target'][7:] for r in p['channel_rules'] if r['action']=='random_angle']
        self.assertTrue(all(-80<=card.pose_overrides[k][1]<=80 for k in random_keys))
        self.assertEqual(set(card.group_lenses),{'center','outer'})
        self.assertTrue(card.interval_preview.dynamic)
        card.sample(frame({3:0,19:0,7:200,9:255,15:255}),51,{},1.1)
        self.assertTrue(all(k not in card.pose_overrides for k in random_keys))
        self.assertEqual(card.group_lenses['center'],((255,0,0),200))

    def test_colorwheel_and_reverse(self):
        p=example('Movinghead');card=make_card(p)
        colors=p['channel_rules'][0]['colors']
        card.sample(frame({5:255,6:127}),51,{},0.)
        self.assertEqual(card.lens,(effects.rgb(colors[-1]),255))
        card.sample(frame({5:255,6:191}),51,{},.1)
        card.sample(frame({5:255,6:191}),51,{},.3)
        self.assertNotEqual(card.lens[0],effects.rgb(colors[0]))
        self.assertTrue(card.interval_preview.dynamic)

    def test_model_strobe_pulse_and_border(self):
        p=example('Strobe');card=make_card(p)
        f=frame({1:255,2:200});view={'brightness':200/255,'visual_brightness':0,'strobe_gates':{1:0}}
        before=bytes(f)
        for now,expected in [(0,200),(.02,200),(.041,0),(.5,200),(.55,0)]:
            card.sample(f,51,view,now,MAX_PREVIEW_HZ)
            self.assertEqual(card.lens[1],expected)
            self.assertEqual(card_light_state(view,card.interval_lenses())['rgb'],(expected,)*3)
        self.assertEqual(card.interval_preview.strobes,{'light:global':15.})
        self.assertEqual(bytes(f),before)
        card.sample(f,51,view,1.,FAST_PREVIEW_HZ)
        self.assertEqual(card.lens[1],200)
        card.sample(f,51,view,1.05,FAST_PREVIEW_HZ)
        self.assertEqual(card.lens[1],0)
        card.sample(f,51,view,1.051,FAST_PREVIEW_HZ,False)
        self.assertEqual(card.lens[1],200)
        card.sample(frame({1:0,2:200}),51,view,2.)
        self.assertEqual(card.lens[1],200) # imported steady overrides old gate
        self.assertEqual(card.interval_preview.strobes,{})

    def test_group_rules_keep_different_light_colors(self):
        p=example('UFO')
        p['channel_rules'].append(effects.new_rule(18,'light:center','blackout',1,255))
        p=validate_for_channels(p,19)
        card=make_card(p)
        card.sample(frame({7:200,9:255,15:255,18:1}),51,{},0)
        self.assertEqual(card.group_lenses['center'],((255,0,0),0))
        self.assertEqual(card.group_lenses['outer'],((0,0,255),200))

    def test_axis_override_and_fallback(self):
        p=default_profile()
        p['channel_rules']=[effects.new_rule(5,'axis:pan','angle',1,255,minimum=90,maximum=90)]
        p=validate_for_channels(p,5)
        card=make_card(p)
        card.sample(frame({1:0,5:1}),51,{},0)
        self.assertEqual(card.axis_overrides,{'pan':90.})
        card.sample(frame({1:0,5:0}),51,{},.1)
        self.assertEqual(card.axis_overrides,{})

    def test_bad_interval_and_missing_channel(self):
        p=example('UFO')
        p['channel_rules'].append(copy.deepcopy(p['channel_rules'][0]))
        with self.assertRaises(ValueError):validate_for_channels(p,19)
        p=example('UFO')
        with self.assertRaises(ValueError):remap_profile(p,list(range(18)))

if __name__=='__main__':unittest.main()
