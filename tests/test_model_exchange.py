"""Headless test of the shared exchange format (run on both sides)."""
import unittest
import tempfile
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fixture_profiles import default_profile
import rig_model as rig
from model_exchange import export_model, import_model, validate_for_channels, fixture_values, remap_profile, validate_project_visuals

class ModelExchangeTests(unittest.TestCase):
    def test_custom_roundtrip_geometry_and_patch(self):
        source=default_profile('UFO','custom')
        source['parts']=rig.template('ufo')
        source.update(universe=9,start=42)
        source['channels'].update(dimmer=6,red=7,green=8,blue=9)
        house=next(p for p in source['parts'] if p['kind']=='polygon')
        house['sides']=7
        source['parts'].append(rig.new_part('Halvsirkel','semicircle'))
        source['parts'].append(rig.new_part('Halvkule','hemisphere'))
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/'UFO.elcmodel';export_model(target,source)
            profile=validate_for_channels(import_model(target),9)
        self.assertEqual((profile['start'],profile['universe']),(1,0))
        self.assertEqual((source['start'],source['universe']),(42,9))
        self.assertEqual(profile['parts'],rig.validate_rig(source['parts']))
        self.assertEqual(next(p for p in profile['parts'] if p['kind']=='polygon')['sides'],7)
        # Imported profile follows an arbitrary fixture start rather than 42.
        frame=bytearray(512);frame[199:208]=bytes([120,9,32,4,255,90,1,2,3])
        values,words=fixture_values(profile,frame,200)
        motions={m['name']:m for p in profile['parts'] for m in p['motions']}
        self.assertEqual(words[motions['Pan']['id']],120*256+9)
        self.assertEqual(words[motions['Tilt']['id']],32*256+4)
        self.assertEqual(words[motions['Rotor']['id']],65535)
        self.assertEqual(values['dimmer'],90)
        self.assertEqual(values['rgb'],(1,2,3))
        self.assertGreater(rig.advance_spin(profile['parts'],words,{},.1)[motions['Rotor']['id']],0)
        with self.assertRaises(ValueError):validate_for_channels(profile,8)
    def test_standard_reorder(self):
        original=default_profile('Beam','beam')
        profile=remap_profile(original,[3,0,1,2])
        self.assertEqual([profile['channels'][k] for k in ('pan','pan_fine','tilt','tilt_fine')],[2,3,4,1])
        with self.assertRaises(ValueError):remap_profile(original,[0,1,2])
    def test_invalid_file(self):
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/'bad.elcmodel'
            target.write_text(json.dumps(dict(format='elektra-3d-model',version=99,profile=default_profile())))
            with self.assertRaises(ValueError):import_model(target)
            target.write_text('{"format":"elektra-3d-model","version":1,"profile":NaN}')
            with self.assertRaises(ValueError):import_model(target)
    def test_project_keeps_model_visuals_optional(self):
        d={'models':{'A':[{}]*4}}
        validate_project_visuals(d);self.assertEqual(d['model_visuals'],{})
        d['model_visuals']['A']=default_profile()
        validate_project_visuals(d)
        self.assertEqual(d['model_visuals']['A']['start'],1)
        d['model_visuals']['missing']=default_profile()
        with self.assertRaises(ValueError):validate_project_visuals(d)
    def test_empty_model_not_exported(self):
        p=default_profile(shape='custom');p['parts']=[]
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):export_model(Path(d)/'empty.elcmodel',p)

if __name__=='__main__':unittest.main()
