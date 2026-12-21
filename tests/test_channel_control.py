"""Headless regression tests for the channel catalog and guarded writes."""
import ast
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from channel_control_state import catalog,channel_values,filter_channels,manual_counts,FixtureSection,grouped_rows

def fixtures():
    data=dict(models={'RGB':[dict(role='Dimmer',name='Lysstyrke'),dict(role='Rød',rgb_group='A'),
                              dict(role='Ubrukt'),dict(role='Strobe')],
                      'Pan':[dict(role='Pan'),dict(role='Pan Fine')]},
              fixtures=[dict(id='a',name='Front',model='RGB',universe=1,address=99),
                        dict(id='b',name='Bak',model='Pan',universe=2,address=12)])
    f1=bytearray(512);f1[98:102]=bytes((170,210,0,18))
    f2=bytearray(512);f2[11:13]=bytes((120,30))
    return data,{1:f1,2:f2},{0:{'raw':{'0':100,'2':0}},1:{}}

class ChannelTests(unittest.TestCase):
    def test_catalog_addresses_and_unused(self):
        data,frames,states=fixtures();r=catalog(data)
        self.assertEqual([x.address_label for x in r],['U1:099','U1:100','U1:101','U1:102','U2:012','U2:013'])
        self.assertEqual(r[2].name,'Ubrukt')
        self.assertEqual(r[1].group,'A')
        self.assertEqual(r[0].name,'Lysstyrke')

    def test_live_and_manual_separate(self):
        data,frames,states=fixtures();r=catalog(data);v=channel_values(r,frames,states)
        self.assertEqual(v[(0,0)],(170,100))
        self.assertEqual(v[(0,2)],(0,0))
        self.assertEqual(v[(1,0)],(120,None))
        self.assertEqual(manual_counts(r,v),{0:2})

    def test_combined_filters(self):
        data,frames,states=fixtures();r=catalog(data);v=channel_values(r,frames,states)
        self.assertEqual([x.key for x in filter_channels(r,v,universe=2,query='pan fine')],[(1,1)])
        self.assertEqual([x.key for x in filter_channels(r,v,fixture=0,manual_only=True)],[(0,0),(0,2)])
        self.assertEqual([x.key for x in filter_channels(r,v,query='FRONT u1:102')],[(0,3)])
        self.assertEqual(filter_channels(r,v,universe=1,fixture=1),())

    def test_read_does_not_mutate_and_missing_frame(self):
        data,frames,states=fixtures();r=catalog(data)
        before=repr(states);copy={u:bytes(f) for u,f in frames.items()}
        channel_values(r,frames,states);filter_channels(r,{},query='lys')
        self.assertEqual(states,{0:{'raw':{'0':100,'2':0}},1:{}})
        self.assertEqual(before,repr(states))
        self.assertEqual(copy,{u:bytes(f) for u,f in frames.items()})
        self.assertEqual(channel_values(r,{},{}),{x.key:(0,None) for x in r})

    def test_fixture_sections_and_filtered_range(self):
        data,frames,states=fixtures();r=catalog(data);v=channel_values(r,frames,states)
        rows=grouped_rows(r,r)
        self.assertEqual(len(rows),8)
        self.assertIsInstance(rows[0],FixtureSection)
        self.assertEqual(rows[0].address_range,'099–102')
        self.assertEqual(rows[0].visible_count,4)
        self.assertIsInstance(rows[5],FixtureSection)
        filtered=grouped_rows(r,filter_channels(r,v,query='strobe'))
        self.assertEqual(len(filtered),2)
        self.assertEqual(filtered[0].address_range,'099–102')
        self.assertEqual((filtered[0].visible_count,filtered[0].total_count),(1,4))
        self.assertEqual(filtered[1].key,(0,3))

    def test_overlapping_fixtures_remain_separate(self):
        data,frames,states=fixtures()
        data['fixtures'][1].update(universe=1,address=100)
        r=catalog(data);rows=grouped_rows(r,r)
        self.assertEqual([x.fixture_index for x in rows],[0,0,0,0,0,1,1,1])
        self.assertEqual([x.key for x in rows if not isinstance(x,FixtureSection)],
                         [(0,0),(0,1),(0,2),(0,3),(1,0),(1,1)])
        self.assertEqual(grouped_rows(r,()),())

    def test_controller_guards_raw_and_release(self):
        source=ROOT/'ui'/'channel_control.py'
        tree=ast.parse(source.read_text())
        klass=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='ChannelControlPanel')
        names={'_can_write','_write','release_channel','release_fixture','release_all'}
        body=[n for n in klass.body if isinstance(n,ast.FunctionDef) and n.name in names]
        cls=ast.ClassDef(name='Panel',bases=[],keywords=[],body=body,decorator_list=[])
        ns={};exec(compile(ast.fix_missing_locations(ast.Module(body=[cls],type_ignores=[])),str(source),'exec'),ns)
        calls=[]
        c=SimpleNamespace(dev_mode=True,sequence_takeover=None,current_page='Kanalstyring',
            data={'fixtures':[{},{}]},raw_channel=lambda *x:calls.append(('set',*x)),
            release_raw=lambda *x:calls.append(('release',*x)))
        panel=ns['Panel']();panel.controller=c;panel.selected=(1,2);panel.refresh=lambda:None;panel.counts={0:2}
        panel._write(123);panel.release_channel();panel.release_fixture();panel.release_all()
        self.assertEqual(calls,[('set',1,2,123),('release',1,2),('release',1),('release',0),('release',1)])
        for dev,takeover,page in [(False,None,'Kanalstyring'),(True,{},'Kanalstyring'),(True,None,'Lysstyring')]:
            c.dev_mode=dev;c.sequence_takeover=takeover;c.current_page=page
            panel._write(255);panel.release_all();panel.release_channel();panel.release_fixture()
        self.assertEqual(len(calls),5)

if __name__=='__main__':unittest.main()
