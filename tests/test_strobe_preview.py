"""Core and DMX-preview regression; runnable without PySide6/Windows."""
import ast
import sys
import unittest
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import core
from strobe_preview import (StrobeClock,strobe_frequency,strobe_links,
                            evaluate_strobes,effective_color_state,validate_strobe_model,
                            PULSE_SECONDS,MAX_PREVIEW_HZ,FAST_PREVIEW_HZ,card_light_state)

def channel(role,**extra):
    return dict(role=role,name=role,min=0,max=255,off=0,**extra)

def config(target,**extra):
    return dict(target=target,lo=20,hi=220,hz_lo=1.,hz_hi=21.,**extra)

class StrobeTests(unittest.TestCase):
    def test_frequency_reverse_and_range(self):
        c=config(0)
        self.assertIsNone(strobe_frequency(19,c));self.assertIsNone(strobe_frequency(221,c))
        self.assertEqual(strobe_frequency(20,c),1)
        self.assertEqual(strobe_frequency(120,c),11)
        self.assertEqual(strobe_frequency(220,c),21)
        c.update(hz_lo=21.,hz_hi=1.)
        self.assertEqual(strobe_frequency(20,c),21)
        self.assertEqual(strobe_frequency(220,c),1)

    def test_single_dimmer_preserves_dmx(self):
        m=[channel('Dimmer'),channel('Strobe',strobe_preview=config(0))]
        values=bytearray([200,220]);original=values[:]
        gates,rows=evaluate_strobes(m,values,.375)
        self.assertEqual(gates,{0:0});self.assertEqual(rows[0]['hz'],21)
        self.assertEqual(rows[0]['level'],200);self.assertEqual(rows[0]['visual_level'],0)
        light=effective_color_state(m,values,core.rgb_groups(m),core.rgb_global_dimmer(m),gates)
        self.assertEqual(light['brightness'],200/255);self.assertEqual(light['visual_brightness'],0.)
        self.assertEqual(values,original)
        gates,rows=evaluate_strobes(m,values,.02)
        self.assertEqual(rows[0]['visual_level'],200)

    def test_independent_dimmers(self):
        m=[channel('Dimmer'),channel('Dimmer'),channel('Strobe',strobe_preview=config(1))]
        gates,rows=evaluate_strobes(m,[120,240,220],.375)
        self.assertEqual(gates,{1:0})
        self.assertEqual(rows[0]['dimmer'],1)
        self.assertEqual(effective_color_state(m,[120,240,220],[],0,gates)['visual_brightness'],120/255)

    def test_rgb_group_gate_is_local(self):
        m=[channel('Dimmer'),channel('Dimmer',rgb_group='A'),channel('Rød',rgb_group='A'),
           channel('Dimmer',rgb_group='B'),channel('Blå',rgb_group='B'),
           channel('Strobe',strobe_preview=config(1))]
        values=[255,200,255,100,255,220]
        gates,_=evaluate_strobes(m,values,.375)
        light=effective_color_state(m,values,core.rgb_groups(m),0,gates)
        self.assertEqual(light['rgb_zones'],(('A',(200,0,0)),('B',(0,0,100))))
        self.assertEqual(light['visual_rgb_zones'],(('A',(0,0,0)),('B',(0,0,100))))
        m[-1]['strobe_preview']['target']=0
        gates,_=evaluate_strobes(m,values,.375)
        light=effective_color_state(m,values,core.rgb_groups(m),0,gates)
        self.assertEqual(light['visual_rgb_zones'],(('A',(0,0,0)),('B',(0,0,0))))

    def test_all_and_off_range(self):
        m=[channel('Dimmer'),channel('Dimmer'),channel('Strobe',strobe_preview=config('all'))]
        g,rows=evaluate_strobes(m,[70,80,0],.375)
        self.assertEqual(g,{0:1,1:1});self.assertTrue(all(r['hz'] is None for r in rows))
        g,rows=evaluate_strobes(m,[0,80,220],.375)
        self.assertEqual(g,{0:0,1:0});self.assertEqual(rows[0]['visual_level'],0)
        g,rows=evaluate_strobes(m,[70,80,220],.375,animate=False)
        self.assertEqual(g,{0:1,1:1});self.assertEqual(rows[1]['hz'],21)

    def test_invalid_target_duplicates_and_bad_range(self):
        for bad in [config(1),config('all')|{'lo':250,'hi':20},config(0)|{'hz_hi':float('nan')}]:
            with self.assertRaises(ValueError):validate_strobe_model([channel('Dimmer'),channel('Strobe',strobe_preview=bad)])
        m=[channel('Dimmer'),channel('Strobe',strobe_preview=config(0)),channel('Strobe',strobe_preview=config('all'))]
        with self.assertRaises(ValueError):validate_strobe_model(m)

    def test_clock_limits_rising_edges_with_fast_input_changes(self):
        clock=StrobeClock();last=False;starts=[]
        for i in range(1000):
            t=i*.01;hz=1. if i%3 else 100.
            val=clock.gate(0,hz,t)
            if val and not last:starts.append(t)
            last=val
        self.assertGreater(len(starts),5)
        self.assertTrue(all(b-a>=.49-1e-9 for a,b in zip(starts,starts[1:])))

    def test_fixed_pulse_width_and_variable_interval(self):
        for hz,cap in [(0.1,MAX_PREVIEW_HZ),(1.,MAX_PREVIEW_HZ),(2.,MAX_PREVIEW_HZ),
                       (5.,FAST_PREVIEW_HZ),(15.,FAST_PREVIEW_HZ)]:
            clock=StrobeClock(cap);starts=[];widths=[];last=False
            for i in range(round(2.1/hz/.001)):
                t=i*.001
                val=clock.gate(0,hz,t)
                if val and not last:starts.append(t)
                if not val and last:widths.append(t-starts[-1])
                last=val
            self.assertGreaterEqual(len(starts),3)
            self.assertTrue(all(abs(w-PULSE_SECONDS)<=.0011 for w in widths),(hz,widths))
            self.assertTrue(all(abs(b-a-1/hz)<=.0011 for a,b in zip(starts,starts[1:])))

    def test_pulse_width_unchanged_when_hz_changes_mid_flash(self):
        clock=StrobeClock(FAST_PREVIEW_HZ)
        self.assertTrue(clock.gate(0,.1,0.))
        self.assertTrue(clock.gate(0,15.,.02))
        self.assertFalse(clock.gate(0,15.,.041))
        self.assertTrue(clock.gate(0,None,.05))
        self.assertTrue(clock.gate(0,.1,.051,animate=False))

    def test_border_uses_same_resolved_gate_and_group_colors(self):
        m=[channel('Dimmer'),channel('Strobe',strobe_preview=config(0))]
        clock=StrobeClock()
        values=[200,20]
        for now,expected in [(0.,200),(.041,0),(.5,0),(1.,200)]:
            gates,rows=evaluate_strobes(m,values,now,clock=clock)
            view=effective_color_state(m,values,core.rgb_groups(m),core.rgb_global_dimmer(m),gates)
            light=card_light_state(view)
            self.assertEqual(round(light['brightness']*255),expected)
            self.assertEqual(rows[0]['visual_level'],expected)
        light=card_light_state(view,{'a':((255,0,0),0),'b':((0,0,255),100)})
        self.assertEqual(light['rgb_zones'],(('a',(0,0,0)),('b',(0,0,100))))
        self.assertEqual(light['rgb'],(0,0,50))

    def test_legacy_and_electrical_layout_unchanged(self):
        m=[channel('Dimmer'),channel('Strobe')]
        self.assertEqual(strobe_links(m),())
        updated=[m[0],dict(m[1],strobe_preview=config(0))]
        self.assertEqual(core.electrical_model(m),core.electrical_model(updated))
        core.validate({'A':updated},[dict(model='A',address=1,universe=1)])

    def test_final_frame_reader(self):
        # Run the actual function without importing its Qt drawing classes.
        source=Path(__file__).resolve().parents[1]/'ui'/'live_preview.py'
        tree=ast.parse(source.read_text())
        m=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='dmx_visual_state')
        ns=dict(vars(core));ns.update(monotonic=monotonic,evaluate_strobes=evaluate_strobes,
             effective_color_state=effective_color_state,theme=SimpleNamespace(UI_ANIMATIONS=True),
             resolve_wheel=lambda channel,value:(None,None))
        exec(compile(ast.fix_missing_locations(ast.Module(body=[m],type_ignores=[])),str(source),'exec'),ns)
        render=ns['dmx_visual_state']
        model=[channel('Dimmer'),channel('Strobe',strobe_preview=config(0))]
        frame=bytearray(512);frame[87:89]=bytes([155,220])
        controller=SimpleNamespace(frames={2:frame},sequence_takeover={'states':{}},states={},preset_flash={},flashes={})
        fixture=dict(universe=2,address=88)
        before=bytes(frame)
        view=render(controller,0,fixture,model,now=.375)
        self.assertEqual(view['source'],'TAKEOVER');self.assertEqual(view['brightness'],155/255)
        self.assertEqual(view['visual_brightness'],0.);self.assertEqual(view['strobe_rows'][0]['hz'],21)
        self.assertEqual(bytes(frame),before)

if __name__=='__main__':unittest.main()
