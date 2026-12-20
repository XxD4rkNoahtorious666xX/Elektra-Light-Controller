"""Regression tests for model edits. No GUI or hardware dependencies."""
import os, sys, tempfile, unittest
from copy import deepcopy
from pathlib import Path
tmp=tempfile.TemporaryDirectory()
os.environ['ELC_DATA_DIR']=tmp.name
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import *
from engine import EngineMixin

def ch(role,off=0,**kw):
    return dict(role=role,min=0,max=255,off=off,choices='',**kw)

def track(lo,hi):
    return dict(wave='Konstant',lo=lo,hi=hi,hz=.2,phase=0,points=[0,1],invert=False)

class Controller(EngineMixin):
    def __init__(self):
        self.states={}
        self.data=dict(models={'A':[ch('Dimmer'), ch('Rød'), ch('Gobo',12),ch('Pan'),ch('Tilt')]},
                       fixtures=[dict(id='f1',name='Spot',model='A',address=1,universe=1)],
                       scenes={},presets={},effects={},wled_devices=[],show_buttons=[])
        m=self.data['models']['A']
        self.fixture_state(0).update(active=True,values={0:210,1:87},raw={'2':32},pattern='Sirkel')
        light=dict(name='Pulse',model_name='A',kind='Lys',model=electrical_model(m),tracks={'1':track(90,90),'2':track(50,50)})
        self.fixture_state(0)['light_effect']=deepcopy(light)
        self.data['effects']['pulse']=light
        self.data['scenes']['scene']=self.capture_scene()
        self.data['presets']['macro']=dict(name='Macro',targets={'f1':dict(model=electrical_model(m),channel={'0':199,'1':88,'2':31},param={'pan':100,'tilt':60,'pattern':'Sirkel','light_effect':deepcopy(light)})})
        self.data['show_buttons']=[dict(name='Sequence',steps=[dict(scene='scene',seconds=1),dict(preset='macro',seconds=1)])]
        self.snapshot=dict(scene=deepcopy(self.data['scenes']['scene']),saved='test')

    def edit(self,new,order,name='A'):
        remap_model_channels(self.data,'A',name,self.data['models']['A'],new,order,self.snapshot)
        self.data['models'].pop('A'); self.data['models'][name]=new
        self.data['fixtures'][0]['model']=name

    def check_playable(self):
        m=self.data['models'][self.data['fixtures'][0]['model']]
        self.assert_valid(self.data['scenes']['scene']['f1'],m,True)
        self.assert_valid(self.snapshot['scene']['f1'],m,True)
        self.assert_valid(self.data['presets']['macro']['targets']['f1'],m,False)
        states=self.scene_states('scene')
        frames={1:bytearray(512)}
        self.render_states(states,frames,.02,{})
        self.apply_preset_states(self.data['presets']['macro'],states)
        for takeover in (True,False):
            assert len(self.prepare_sequence_steps(self.data['show_buttons'][0],takeover=takeover))==2
        return states,frames

    @staticmethod
    def assert_valid(entry,m,is_scene):
        assert (scene_model_compatible if is_scene else preset_model_compatible)(entry,m),entry

class Tests(unittest.TestCase):
    def test_limits_and_cosmetic_updates(self):
        c=Controller(); new=deepcopy(c.data['models']['A'])
        new[0].update(min=5,max=230,off=5,name='Dimmer nytt',controls=[dict(control='Slider',id='ui')])
        # Legacy range-only data is still playable, even before it is migrated.
        c.data['models']['A']=deepcopy(new)
        c.check_playable()
        c.data['models']['A'][0]=ch('Dimmer')
        c.edit(new,list(range(5)),name='Ny')
        st,frames=c.check_playable()
        self.assertEqual(frames[1][0],210)
        self.assertEqual(st[0]['values'][0],199)
        self.assertEqual(c.data['effects']['pulse']['model_name'],'Ny')
        self.assertEqual(c.data['models']['Ny'][0]['max'],230)

    def test_add_delete_repurpose_reorder(self):
        c=Controller(); old=c.data['models']['A']
        new=[ch('Blå',off=4),old[0],ch('Shutter',off=15),old[3],old[1]]
        # New blue; move old red; reinterpret gobo as shutter; remove tilt.
        c.edit(new,[None,0,2,3,1])
        st,frames=c.check_playable()
        self.assertEqual(list(frames[1][:5])[:3],[4,210,15])
        self.assertEqual(frames[1][4],90)  # Red curve moved, gobo curve retired.
        self.assertNotIn('2',st[0].get('raw',{}))
        self.assertEqual(st[0]['pattern'],'Statisk')
        self.assertEqual(st[0]['values'][1],199)
        macro=c.data['presets']['macro']['targets']['f1']
        self.assertEqual(macro['channel'],{'1':199,'4':88})
        self.assertNotIn('tilt',macro['param'])
        self.assertEqual(set(macro['param']['light_effect']['tracks']),{'4'})
        self.assertTrue(c.data['effects']['pulse']['model_review_required'])
        self.assertEqual(len(c.data['effects']['pulse']['review_tracks']),1)
        self.assertEqual(c.snapshot['scene']['f1']['state']['values']['1'],210)

    def test_old_locked_entries_recovery(self):
        c=Controller()
        old=deepcopy(c.data['models']['A']); new=[old[1],old[0],old[2],old[3],old[4]]
        for e in (c.data['scenes']['scene']['f1'],c.data['presets']['macro']['targets']['f1'],c.snapshot['scene']['f1']):
            e['model_review_required']=True
        c.data['models']['A']=new
        original=deepcopy(c.data['scenes'])
        notes=[]
        states=c.scene_states('scene',notes=notes)
        self.assertEqual(states[0]['values'][1],210)
        self.assertEqual(states[0]['raw']['2'],32)
        self.assertTrue(notes)
        self.assertEqual(c.data['scenes'],original)
        groups=saved_reference_groups(c.data,'A',c.snapshot)
        self.assertEqual(sum(len(g['entries']) for g in groups),3)
        for group in groups:
            for _,entry,is_scene in group['entries']:
                migrate_saved_reference(entry,new,{0:1,1:0,2:2,3:3,4:4},is_scene,'A')
        c.check_playable()
        self.assertEqual(c.data['presets']['macro']['targets']['f1']['channel']['1'],199)
        self.assertFalse(saved_reference_groups(c.data,'A',c.snapshot))

    def test_cosmetic_change_then_stale_flag(self):
        c=Controller()
        entry=c.data['scenes']['scene']['f1']
        entry['model_review_required']=True
        entry['state']['light_effect']['model_review_required']=True
        original=deepcopy(entry)
        model=deepcopy(c.data['models']['A'])
        model[0].update(name='Ny visning',controls=[dict(id='new',control='Slider',label='Ny slider')])
        c.edit(model,list(range(len(model))))
        notes=[]
        states=c.scene_states('scene',notes=notes)
        self.assertEqual(states[0]['values'][0],210)
        self.assertEqual(states[0]['light_effect']['tracks']['1']['lo'],90)
        self.assertTrue(notes)
        self.assertEqual(entry,original)
        for takeover in (True,False):
            warnings={}
            result=c.prepare_sequence_steps(dict(steps=[dict(scene='scene',seconds=1)]),takeover,notes_by_step=warnings)
            self.assertEqual(result[0][2][0]['values'][0],210)
            self.assertIn('Modellvarsel',warnings[0])

    def test_stale_flag_identical_dmx_layout_keeps_generic_channels(self):
        c=Controller()
        model=[ch('Egendefinert'),ch('Egendefinert')]
        state=dict(c.fixture_state(0),active=True,values={0:90,1:182})
        old={'model':deepcopy(model),'state':state,'model_review_required':True}
        new=deepcopy(model); new[0]['name']='Ny kontroll'
        result,note=scene_entry_for_playback(old,new,'A')
        self.assertEqual(result['state']['values'],{'0':90,'1':182})
        self.assertTrue(note)
        self.assertTrue(old['model_review_required'])

    def test_stale_flag_named_duplicate_rows_follow_names(self):
        old=[ch('Egendefinert',name='A'),ch('Egendefinert',name='B')]
        entry={'model':old,'model_review_required':True}
        self.assertEqual(scene_channel_mapping(entry,list(reversed(old))),{0:1,1:0})

    def test_stale_duplicate_custom_channels_not_guessed(self):
        c=Controller()
        old=[ch('Dimmer'),ch('Egendefinert',name='Speed'),ch('Egendefinert'),ch('Egendefinert')]
        c.data['models']['A']=old
        c.states[0]=dict(c.fixture_state(0),values={0:90,1:160,2:222,3:240},raw={'2':255},light_effect=None,pattern='Statisk')
        c.data['scenes']['old']=c.capture_scene()
        e=c.data['scenes']['old']['f1']; e['model_review_required']=True
        new=[old[0],old[3],old[1],old[2],ch('Strobe',off=3)]
        c.data['models']['A']=new
        notes=[]; states=c.scene_states('old',notes=notes)
        self.assertEqual(states[0]['values'],{0:90,1:0,2:160,3:0,4:3})
        self.assertEqual(states[0]['raw'],{})
        self.assertIn('uavklarte kanaler',notes[0])

    def test_unknown_model_does_not_prevent_other_fixture(self):
        c=Controller()
        c.data['fixtures'].append(dict(id='f2',name='Second',model='A',address=20,universe=1))
        c.data['scenes']['scene']['f2']=deepcopy(c.data['scenes']['scene']['f1'])
        c.data['scenes']['scene']['f1']['model']=[ch('Slettet funksjon')]
        notes=[]; states=c.scene_states('scene',notes=notes)
        self.assertFalse(states[0]['active'])
        self.assertEqual(states[1]['values'][0],210)
        self.assertIn('DMX nullstilt',notes[0])

    def test_effect_category_changes(self):
        c=Controller(); new=deepcopy(c.data['models']['A'])
        new[1]['effect_category']='Ingen'; new[2]['effect_category']='Ingen'
        c.edit(new,list(range(5)))
        c.check_playable()
        self.assertIsNone(c.data['scenes']['scene']['f1']['state']['light_effect'])
        self.assertNotIn('light_effect',c.data['presets']['macro']['targets']['f1']['param'])
        self.assertEqual(len(c.data['effects']['pulse']['review_tracks']),2)

    def test_previously_flagged_unknown_kept_for_review(self):
        c=Controller()
        target=c.data['presets']['macro']['targets']['f1']
        target['model_review_required']=True
        original=deepcopy(target)
        new=deepcopy(c.data['models']['A']); new[0]['max']=200
        c.edit(new,list(range(5)))
        self.assertEqual(target,original)
        self.assertTrue(saved_reference_groups(c.data,'A',c.snapshot))

if __name__=='__main__': unittest.main(verbosity=2)
