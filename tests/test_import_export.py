"""Exercise the actual page/controller without starting Qt or physical outputs."""
import ast
import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import theme
from core import channel_name
from fixture_profiles import default_profile
from channel_effects import new_rule
from model_exchange import export_model, import_model, validate_for_channels, channel_mapping
from storage import read_project, write_project_json
from simulation_library import *

SOURCE = ROOT/'ui'/'import_export.py'

class Widget:
    instances = []
    def __init__(self,parent=None,**opts):
        self.parent=parent; self.opts=opts; self.visible=False; self.value=''
        self.textChanged=SimpleNamespace(connect=lambda fn:setattr(self,'change',fn))
        self.change=lambda *_:None
        self.instances.append(self)
    def pack(self,**opts): self.visible=True;return self
    def pack_forget(self):self.visible=False
    grid_remove=pack_forget
    def grid(self,**kw):self.visible=True
    def grid_columnconfigure(self,*a,**kw):pass
    def winfo_width(self):return 900
    def bind(self,*a,**kw):pass
    def setToolTip(self,text):self.opts['tooltip']=text
    def configure(self,**opts):self.opts.update(opts)
    def get(self):return self.value
    def insert(self,_index,text):self.value=text;self.change(text)
    def delete(self,_start,_end):self.value='';self.change('')
    def click(self):
        if self.opts.get('state')!='disabled':return self.opts['command']()

def channel(role='Ubrukt'):
    return dict(role=role,name=role,min=0,max=255,off=0,choices='',control='Slider')

def project(name='UFO',count=8):
    return prepare_visuals(dict(models={name:[channel() for _ in range(count)]},fixtures=[],
                scenes={},presets={},show_buttons=[],model_groups={},model_visuals={}))

def profile():
    p=default_profile('Testmodell')
    p['id']='test-model'
    p['channels'].update(dimmer=5)
    p['channel_rules']=[new_rule(8,'axis:pan','angle',0,127,minimum=0,maximum=180),
                        new_rule(8,'axis:pan','spin',128,255,minimum=-90,maximum=-90)]
    for i, rule in enumerate(p['channel_rules']): rule['id']=f'test-rule-{i}'
    return validate_for_channels(p,8)

class TransferTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.dialogs=SimpleNamespace(open='',save='',calls=[],confirm=True,infos=[],prompts=[])
        d=self.dialogs
        def opened(**kw):d.calls.append(('open',kw));return d.open
        def saved(**kw):d.calls.append(('save',kw));return d.save
        def confirm(title,text,**kw):d.prompts.append((title,text));return d.confirm
        def info(title,text,**kw):d.infos.append((title,text))
        import re,time,uuid
        self.ns=dict(copy=copy,json=json,re=re,time=time,uuid=uuid,Path=Path,theme=theme,
                DATA=self.root/'data.json',SHOW_SNAPSHOT=self.root/'snapshot.json',
                ROOT=self.root,API_CONFIG=self.root/'api.json',WEB_CONFIG=self.root/'web.json',
                ARTNET_CONFIG=self.root/'artnet.json',
                read_project=read_project,write_project_json=write_project_json,
                load=lambda:prepare_visuals(json.loads((self.root/'data.json').read_text())),
                channel_name=channel_name,import_model=import_model,export_model=export_model,
                validate_for_channels=validate_for_channels,channel_mapping=channel_mapping,
                q=SimpleNamespace(Frame=Widget,Label=Widget,Button=Widget,Entry=Widget),
                SimulationThumbnail=lambda parent,profile,**kw:Widget(parent,profile=profile,**kw),
                LIBRARY=LIBRARY,LINKS=LINKS,prepare_visuals=prepare_visuals,project_data_for_disk=project_data_for_disk,
                register_simulation=register_simulation,bind_simulation=bind_simulation,unbind_simulation=unbind_simulation,
                delete_simulation=delete_simulation,linked_models=linked_models,source_channels=source_channels,
                filedialog=SimpleNamespace(askopenfilename=opened,asksaveasfilename=saved),
                messagebox=SimpleNamespace(askyesno=confirm,showinfo=info))
        # Remove imports only, so the original functions and UI callbacks are tested.
        tree=ast.parse(SOURCE.read_text())
        tree.body=[node for node in tree.body if not isinstance(node,(ast.Import,ast.ImportFrom))]
        exec(compile(ast.fix_missing_locations(tree),str(SOURCE),'exec'),self.ns)
        mixin=self.ns['ImportExportPages']
        outer=self
        class App(mixin):
            def __init__(self):
                self.dev_mode=True;self.data=project();self.errors=[];self.saves=[];self.zeros=[]
                self.pages=[];self.syncs=0;self.fail=False;self.created=0
            def require_dev(self):return self.dev_mode
            def error(self,e):self.errors.append(str(e))
            def save(self,d,reset=True):
                self.saves.append(reset)
                prepare_visuals(d)
                outer.ns['DATA'].write_text(json.dumps(project_data_for_disk(d)))
                self.data=d
                if self.fail:raise RuntimeError('Lagring mislyktes')
            def zero(self,**kw):self.zeros.append(kw)
            def sync_wled_workers(self):self.syncs+=1
            def page(self,title):
                self.pages.append(title)
                return Widget()
            def btn(self,p,t,fn,**kw):return Widget(p,text=t,command=fn,**kw)
            def model_editor(self):self.created+=1
            def _choose_armatur(self,title,text,names):return names[0] if names else None
        self.app=App()
        Widget.instances=[]
        self.model_file=self.root/'incoming.elcmodel'
        export_model(self.model_file,profile())
        self.dialogs.open=str(self.model_file)

    def tearDown(self):
        self.tmp.cleanup()

    def add(self):
        self.app.import_simulation()
        self.assertEqual(len(self.app.data[LIBRARY]),1)
        return next(iter(self.app.data[LIBRARY]))

    def test_import_without_armatur_and_export_original(self):
        a=self.app;a.data['models']={}
        ident=self.add()
        self.assertEqual(a.data[LINKS],{})
        self.assertEqual(a.data[CACHE],{})
        self.assertEqual(a.saves,[False])
        self.assertEqual(a.zeros,[])
        self.assertEqual(a.pages,['Import / eksport'])
        self.assertEqual(a.data[LIBRARY][ident],profile())
        target=self.root/'out.elcmodel';self.dialogs.save=str(target)
        a.export_simulation(ident)
        self.assertEqual(import_model(target),profile())
        self.assertEqual(a.errors,[])

    def test_same_import_reuses_library_entry(self):
        ident=self.add();self.app.import_simulation()
        self.assertEqual(list(self.app.data[LIBRARY]),[ident])
        self.assertEqual(self.app.saves,[False])

    def test_one_model_many_bindings_and_independent_unlink(self):
        a=self.app;ident=self.add()
        a.data['models']['B']=[channel()]*8
        a.link_simulation(ident,'UFO')
        a.link_simulation(ident,'B')
        self.assertEqual(linked_models(a.data,ident),['B','UFO'])
        self.assertEqual(a.data[CACHE]['UFO'],a.data[CACHE]['B'])
        a.unlink_simulation(ident,'UFO')
        self.assertEqual(linked_models(a.data,ident),['B'])
        self.assertIn(ident,a.data[LIBRARY])
        self.assertEqual(a.zeros,[])
        a.remove_simulation(ident)
        self.assertIn(ident,a.data[LIBRARY]);self.assertIn('Koble',a.errors[-1])
        a.unlink_simulation(ident,'B');a.remove_simulation(ident)
        self.assertEqual(a.data[LIBRARY],{})
        self.assertEqual(a.data[LINKS],{})

    def test_incompatible_target_imports_but_cannot_link(self):
        self.app.data=project(count=7)
        ident=self.add()
        self.app.link_simulation(ident,'UFO')
        self.assertIn('kanal 8',self.app.errors[-1])
        self.assertEqual(self.app.data[LINKS],{})
        self.assertIn(ident,self.app.data[LIBRARY])

    def test_cancel_link_and_delete(self):
        ident=self.add()
        self.dialogs.confirm=False
        self.app.link_simulation(ident,'UFO')
        self.app.remove_simulation(ident)
        self.assertIn(ident,self.app.data[LIBRARY])
        self.assertEqual(self.app.data[LINKS],{})
        self.assertEqual(self.app.saves,[False])

    def test_project_export_and_import_includes_unlinked(self):
        a=self.app;ident=self.add()
        a.link_simulation(ident,'UFO')
        other=copy.deepcopy(profile());other['name']='Unlinked'
        second,_=register_simulation(a.data,other)
        prepare_visuals(a.data)
        target=self.root/'whole.elcproject';self.dialogs.save=str(target)
        a.export_project()
        raw=json.loads(target.read_text())['data']
        self.assertNotIn(CACHE,raw)
        self.assertEqual(set(raw[LIBRARY]),{ident,second})
        self.assertEqual(raw[LINKS]['UFO']['simulation'],ident)
        data,_=read_project(target)
        self.assertEqual(data[CACHE]['UFO'],profile())
        a.data=project('Tidligere');a.save(a.data)
        self.dialogs.open=str(target)
        a.import_project()
        self.assertEqual(set(a.data[LIBRARY]),{ident,second})
        self.assertEqual(a.zeros,[{'use_model_defaults':False}]*2)
        self.assertEqual(a.pages[-1],'Import / eksport')
        backup=list(self.root.glob('backup_*.elcproject'))
        self.assertEqual(len(backup),1)
        self.assertIn('Tidligere',read_project(backup[0])[0]['models'])
        self.assertEqual(a.errors,[])

    def test_project_failure_rolls_back(self):
        a=self.app;a.save(a.data)
        old=self.ns['DATA'].read_bytes()
        path=self.root/'new.elcproject'
        write_project_json(path,dict(format='elektra-light-project',version=1,data=project('Ny'),snapshot=None))
        self.dialogs.open=str(path);a.fail=True
        a.import_project()
        self.assertEqual(self.ns['DATA'].read_bytes(),old)
        self.assertIn('UFO',a.data['models'])
        self.assertEqual(a.syncs,1)

    def test_dev_guard_and_file_cancel(self):
        a=self.app;ident=self.add()
        a.dev_mode=False;self.dialogs.calls.clear()
        a.import_simulation();a.export_simulation(ident);a.link_simulation(ident,'UFO')
        a.unlink_simulation(ident);a.remove_simulation(ident);a.import_project();a.export_project()
        self.assertEqual(self.dialogs.calls,[])
        self.assertEqual(a.saves,[False])
        a.dev_mode=True;self.dialogs.open='';a.import_simulation()
        self.assertEqual(a.saves,[False])

    def test_page_renders_unlinked_preview_and_controls(self):
        a=self.app;a.data['models']={}
        ident=self.add()
        Widget.instances.clear();a.import_export_page()
        thumbs=[w for w in Widget.instances if 'profile' in w.opts]
        self.assertEqual([w.opts['profile'] for w in thumbs],[profile()])
        buttons=[w for w in Widget.instances if 'command' in w.opts]
        self.assertTrue(any(w.opts['text']=='+ Importer simulering …' for w in buttons))
        self.assertTrue(any(w.opts.get('state')=='disabled' and 'kompatibel' in w.opts['text'] for w in buttons))
        export=next(w for w in buttons if w.opts['text']=='Eksporter …')
        self.dialogs.save=str(self.root/'via_button.elcmodel');export.click()
        self.assertEqual(import_model(self.dialogs.save),profile())
        self.assertEqual(a.errors,[])

    def test_legacy_migration_is_deterministic_and_deduplicated(self):
        legacy=dict(models={'A':[channel()]*8,'B':[channel()]*8},model_visuals={'A':profile(),'B':profile()})
        old=copy.deepcopy(legacy)
        a=prepare_visuals(legacy);b=prepare_visuals(old)
        self.assertEqual(a[LIBRARY],b[LIBRARY])
        self.assertEqual(len(a[LIBRARY]),1)
        self.assertEqual(a[LINKS]['A']['simulation'],a[LINKS]['B']['simulation'])
        self.assertEqual(a[CACHE]['A'],profile())
        persisted=project_data_for_disk(a)
        self.assertNotIn(CACHE,persisted)
        self.assertEqual(prepare_visuals(persisted)[CACHE],a[CACHE])

    def test_remap_only_binding_and_delete_fixture_type(self):
        a=project();a['models']['B']=[channel()]*8
        ident,_=register_simulation(a,profile())
        bind_simulation(a,'UFO',ident);bind_simulation(a,'B',ident)
        # Insert new channel before original channels, then rename fixture type.
        remap_binding(a,'UFO','UFO 9',[None,*range(8)])
        a['models']['UFO 9']=[channel()]*9;del a['models']['UFO']
        prepare_visuals(a)
        self.assertEqual(a[CACHE]['UFO 9']['channel_rules'][0]['channel'],9)
        self.assertEqual(a[CACHE]['B']['channel_rules'][0]['channel'],8)
        self.assertEqual(a[LIBRARY][ident],profile())
        # Re-selecting the same library entry keeps the adapted map.
        bind_simulation(a,'UFO 9',ident);prepare_visuals(a)
        self.assertEqual(a[CACHE]['UFO 9']['channel_rules'][0]['channel'],9)
        snapshot=copy.deepcopy(a[LINKS])
        with self.assertRaises(ValueError):
            remap_binding(a,'UFO 9','UFO 9',list(range(8)))
        self.assertEqual(a[LINKS],snapshot)
        unbind_simulation(a,'UFO 9');del a['models']['UFO 9'];prepare_visuals(a)
        self.assertEqual(linked_models(a,ident),['B'])
        self.assertEqual(a[LIBRARY][ident],profile())

    def test_cache_not_authoritative_and_dangling_reference_rejected(self):
        d=project();ident,_=register_simulation(d,profile())
        bind_simulation(d,'UFO',ident);prepare_visuals(d)
        d[CACHE].clear();prepare_visuals(d)
        self.assertEqual(d[CACHE]['UFO'],profile())
        del d[LIBRARY][ident]
        with self.assertRaises(ValueError):prepare_visuals(d)

    def test_storage_data_write_strips_derived_cache(self):
        import storage
        from unittest.mock import patch
        a=project();ident,_=register_simulation(a,profile());bind_simulation(a,'UFO',ident)
        prepare_visuals(a)
        target=self.root/'live.json'
        with patch.object(storage,'DATA',target):
            storage.write_project_json(target,a)
            raw=json.loads(target.read_text())
            self.assertNotIn(CACHE,raw)
            self.assertEqual(storage.load()[CACHE]['UFO'],profile())

    def test_actual_model_exports_in_library(self):
        # Previous interval update includes real simulator export samples.
        examples=ROOT/'tests'/'eksempelmodeller'
        if not examples.is_dir():self.skipTest('Installer eksempelmodellene fra intervalloppdateringen.')
        d=project();d['models']={}
        for path in examples.glob('*.elcmodel'):
            p=import_model(path);identifier,_=register_simulation(d,p)
            self.assertEqual(d[LIBRARY][identifier],p)
        self.assertEqual(len(d[LIBRARY]),3)
        self.assertEqual(prepare_visuals(d)[CACHE],{})

if __name__=='__main__':unittest.main()
