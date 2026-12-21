"""Headless regression tests for independent 3D emitters and Strobe."""
import ast
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import rig_model as rig
from fixture_profiles import default_profile
from light_groups import new_group, default_lenses, mapped_group_lenses
from model_exchange import export_model, import_model, validate_for_channels, fixture_values, remap_profile
from strobe_preview import StrobeClock, FAST_PREVIEW_HZ, MAX_PREVIEW_HZ, evaluate_strobes

def profile():
    p=default_profile('RGBW-test','custom')
    p['parts']=rig.template('ufo')
    for part in p['parts']:
        for motion in part['motions']:
            motion['channel']=0
            motion['fine']=0
    p['light_groups']=[
        new_group('a','A',dict(dimmer=1,red=2,green=3,blue=4,white=5)),
        new_group('b','B',dict(dimmer=6,red=7,green=8,blue=9,white=10)),
    ]
    optics=[x for x in p['parts'] if x['optical']]
    assert len(optics)>=2
    for i,part in enumerate(optics):
        part['light_group']='a' if i%2==0 else 'b'
    return validate_for_channels(p,11)

def frame():
    data=bytearray(512)
    data[39:50]=bytes([200,255,0,0,0,100,0,0,255,25,255])
    return data

class RGBWStrobeTests(unittest.TestCase):
    def test_export_import_and_channel_mapping(self):
        p=profile()
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'test.elcmodel'
            export_model(path,p);new=import_model(path)
        self.assertEqual(new['light_groups'],p['light_groups'])
        self.assertEqual(new['parts'],p['parts'])
        self.assertEqual(remap_profile(p,[None,*range(11)])['light_groups'][1]['channels']['dimmer'],7)
        with self.assertRaises(ValueError):validate_for_channels(p,9)
        with self.assertRaises(ValueError):remap_profile(p,list(range(9))+[10])

    def test_groups_at_fixture_address_and_local_strobe(self):
        p=profile();data=frame();before=bytes(data)
        vals,_=fixture_values(p,data,40)
        groups=p['light_groups'];incoming=vals['light_groups']
        self.assertEqual(mapped_group_lenses(groups,incoming),{'a':((255,0,0),200),'b':((25,25,255),100)})
        self.assertEqual(mapped_group_lenses(groups,incoming,{0:0}),{'a':((255,0,0),0),'b':((25,25,255),100)})
        self.assertEqual(mapped_group_lenses(groups,incoming,{5:0})['b'],((25,25,255),0))
        self.assertEqual(mapped_group_lenses(groups,incoming,{0:0,5:0})['a'][1],0)
        self.assertEqual(bytes(data),before)

    def test_shared_and_manual_dimmer(self):
        p=profile();g=p['light_groups']
        g[1]['channels']['dimmer']=1
        vals,_=fixture_values(p,frame(),40)
        self.assertTrue(all(dim==0 for rgb,dim in mapped_group_lenses(g,vals['light_groups'],{0:0}).values()))
        g[1]['channels']['dimmer']=0
        vals,_=fixture_values(p,frame(),40)
        self.assertEqual(mapped_group_lenses(g,vals['light_groups'],{0:0})['b'][1],255)

    def test_cache_invalidated_on_group_gate_only(self):
        source=ROOT/'ui'/'simulator_visual.py'
        tree=ast.parse(source.read_text())
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='CardModel')
        method=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='sample')
        ns=dict(rig=rig,fixture_values=fixture_values,mapped_group_lenses=mapped_group_lenses)
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method],type_ignores=[])),str(source),'exec'),ns)
        p=profile();parts=p['parts'];groups=p['light_groups']
        card=SimpleNamespace(profile=p,parts=parts,groups=groups,words=rig.defaults(parts),
            angles=rig.advance_spin(parts,rig.defaults(parts),{},0.),last=None,
            values={},lens=(None,255),group_lenses=default_lenses(groups),cache_key=(10,10))
        data=frame();sample=ns['sample']
        sample(card,data,40,{'strobe_gates':{0:1}},0.)
        card.cache_key=(10,10)
        self.assertTrue(sample(card,data,40,{'strobe_gates':{0:0}},.3))
        self.assertIsNone(card.cache_key)
        self.assertEqual(card.group_lenses['a'][1],0)
        self.assertEqual(card.group_lenses['b'][1],100)
        # A non-strobing group must still respond when only its RGB channels change.
        data[45]=50
        self.assertTrue(sample(card,data,40,{'strobe_gates':{0:0}},.4))
        self.assertEqual(card.group_lenses['b'][0],(75,25,255))

    def test_fast_clock_uses_requested_speed_up_to_cap(self):
        def rate(requested,cap):
            clock=StrobeClock(cap)
            samples=[clock.gate(0,requested,i*.016) for i in range(625)]
            return sum(a and not b for a,b in zip(samples,samples[1:]))/10
        self.assertAlmostEqual(rate(10,FAST_PREVIEW_HZ),10,delta=.2)
        self.assertAlmostEqual(rate(100,FAST_PREVIEW_HZ),15,delta=.2)
        self.assertLessEqual(rate(100,MAX_PREVIEW_HZ),2.)
        model=[{'role':'Dimmer'},{'role':'Strobe','strobe_preview':dict(target=0,lo=1,hi=255,hz_lo=1,hz_hi=25)}]
        gates,rows=evaluate_strobes(model,[200,255],0.,clock=StrobeClock(FAST_PREVIEW_HZ))
        self.assertEqual(rows[0]['hz'],25)
        self.assertEqual(gates,{0:1})

if __name__=='__main__':unittest.main()
