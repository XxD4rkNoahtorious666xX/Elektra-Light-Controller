"""Native Qt ELC+ pages."""
from html import escape
import theme
from storage import *
from ui import widgets as q
from ui.widgets import messagebox, colorchooser, filedialog
from ui.sequence_timeline import SequenceTimeline, valid_seconds
from ui.snapshot_card import SnapshotCard


class SceneSequencePages:
    def save_scene(self, existing=None):
        if not self.require_dev(): return
        if not self.data['fixtures'] and not self.data.get('wled_devices'): return self.error('Ingen armaturer å lagre')
        name=existing
        if name is None:
            name=q.InputDialog(text='Navn på scenen:',title='Lagre som scene').get_input()
        if not name or not name.strip(): return
        name=name.strip()
        if name in self.data['scenes'] and not messagebox.askyesno('Overskriv scene',f'Erstatt {name} med nåværende lysoppsett?',parent=self): return
        try:
            notes=[]
            d=copy.deepcopy(self.data); d['scenes'][name]=self.capture_scene(notes,previous=self.data['scenes'].get(name))
            self.save(d,reset=False)
        except Exception as e: return self.error(e)
        detail=self.scene_note_text(notes)
        messagebox.showinfo('Scene lagret',f'{name} er tilgjengelig under Scener.'+('\n\n'+detail if detail else ''),parent=self)
        self.scenes_page()


    def delete_scene(self,name):
        if not self.require_dev(): return
        if not messagebox.askyesno('Slett scene',f'Slette {name}?',parent=self): return
        if any(step.get('scene')==name for b in self.data['show_buttons'] for step in b.get('steps',[])): return self.error('Scenen brukes av en showknapp. Fjern koblingen først.')
        d=copy.deepcopy(self.data); del d['scenes'][name]; d['scene_meta'].pop(name,None)
        try: self.save(d,reset=False)
        except Exception as e: return self.error(e)
        self.scenes_page()


    def scenes_page(self):
        p=self.page('Scener')
        # Fixed, read-only summary plus existing single-slot snapshot actions.
        self.snapshot_card=SnapshotCard(self.body,SHOW_SNAPSHOT,self.save_show_snapshot,self.restore_show_snapshot)
        self.snapshot_card.pack(fill='x',padx=10,pady=4,before=p._parent_frame)
        q.Label(p,text='Makroknapper',font=('Arial',20,'bold')).pack(anchor='w',padx=8,pady=(16,4))
        if self.dev_mode: self.btn(p,'+ Ny makroknapp',self.preset_button_editor)
        presets=[(i,b) for i,b in enumerate(self.data['show_buttons']) if 'preset' in b]
        if presets:
            add_card=self.compact_grid(p,transparent=True)
            for i,b in presets: self.panel_button_card(add_card(),i,b)
        else: q.Label(p,text='Ingen makroknapper ennå.').pack(anchor='w',padx=8,pady=6)
        q.Label(p,text='Lagrede scener',font=('Arial',20,'bold')).pack(anchor='w',padx=8,pady=(12,4))
        if self.dev_mode:
            row=q.Frame(p,fg_color='transparent'); row.pack(fill='x',padx=8,pady=4)
            q.Button(row,text='+ Lagre scene',command=self.save_scene,fg_color=theme.SUCCESS,height=36).pack(side='left',expand=True,fill='x',padx=(0,4))
            q.Button(row,text='Administrer scenemapper',command=self.scene_folder_manager,height=36).pack(side='left',expand=True,fill='x',padx=(4,0))
        groups=scene_groups(self.data,self.dev_mode)
        for fid,title,hidden,items in groups:
            if fid is None:
                target=p
            else:
                title+=f' ({len(items)})'
                if self.dev_mode and hidden: title+=' · SKJULT I BRUKERMODUS'
                target=self.fold_section(p,('scene-folder',fid),title,default=True)
            if not items:
                q.Label(target,text='Ingen scener i mappen.').pack(anchor='w',padx=12,pady=8)
                continue
            add_card=self.compact_grid(target,transparent=True)
            for i,name,scene in items:
                card=add_card()
                self.panel_tile(card,name,lambda n=name:self.activate_scene(n),'scene',
                                f'{len(scene)} '+('armatur' if len(scene)==1 else 'armaturer'),definition=name)
                if any(f['id'] in scene and not scene_model_compatible(scene[f['id']],self.data['models'][f['model']]) for f in self.data['fixtures']):
                    q.Label(card,text='Eldre modell · tilpasses',text_color=theme.WARNING_TEXT,wraplength=180).pack(pady=2)
                if self.dev_mode:
                    if scene_is_hidden(self.data,name):
                        text='Skjult via mappe' if hidden else 'Skjult i brukermodus'
                        q.Label(card,text=text,text_color=theme.WARNING_SOFT,font=('Arial',12,'bold')).pack(pady=(2,0))
                    self.btn(card,'Mappe / synlighet',lambda n=name:self.scene_settings(n))
                    self.btn(card,'Oppdater scene',lambda n=name:self.save_scene(n))
                    self.btn(card,'Slett scene',lambda n=name:self.delete_scene(n),fg_color=theme.DANGER)
                    self.panel_order_controls(card,'scenes',i)
        if not any(items for _,_,_,items in groups):
            q.Label(p,text='Ingen lagrede scener ennå.' if self.dev_mode or not self.data['scenes'] else 'Ingen synlige scener.').pack(anchor='w',padx=8,pady=6)
        self.refresh_panel_tiles()


    def scene_settings(self,name):
        if not self.require_dev(): return
        if name not in self.data['scenes']: return self.scenes_page()
        p=self.page('Sceneinnstillinger')
        self.btn(p,'Tilbake til scener',self.scenes_page)
        q.Label(p,text=name,font=('Arial',20,'bold'),wraplength=520).pack(anchor='w',padx=8,pady=8)
        options={'Uten mappe':None}
        options.update({'Mappe: '+f['name']:f['id'] for f in self.data['scene_folders']})
        info=self.data['scene_meta'].get(name,{})
        q.Label(p,text='Plasser i mappe').pack(anchor='w',padx=8)
        opt=q.OptionMenu(p,values=list(options))
        opt.set(next(label for label,fid in options.items() if fid==info.get('folder')))
        opt.pack(fill='x',padx=8,pady=5)
        hidden=q.BoolVar(value=info.get('hidden',False))
        q.CheckBox(p,text='Skjul denne scenen i brukermodus',variable=hidden).pack(anchor='w',padx=8,pady=12)
        q.Label(p,text='En skjult mappe skjuler alle scenene i den. Skjulte scener kan fortsatt brukes i sekvenser.',wraplength=520,justify='left').pack(anchor='w',padx=8,pady=5)
        def save():
            if not self.require_dev(): return
            try:
                d=copy.deepcopy(self.data)
                d['scene_meta'][name]=dict(folder=options[opt.get()],hidden=bool(hidden.get()))
                self.save(d,reset=False)
            except Exception as e: return self.error(e)
            self.scenes_page()
        self.btn(p,'Lagre sceneinnstillinger',save,fg_color=theme.SUCCESS)


    def scene_folder_manager(self):
        self.folder_manager('scene')


    def sequence_folder_manager(self):
        self.folder_manager('sequence')


    def folder_manager(self,kind):
        if not self.require_dev(): return
        scene=kind=='scene'
        plural='scener' if scene else 'sekvenser'
        key='scene_folders' if scene else 'sequence_folders'
        p=self.page('Scenemapper' if scene else 'Sekvensmapper')
        self.btn(p,'Tilbake til '+plural,self.scenes_page if scene else self.show_page)
        self.btn(p,'+ Ny mappe',lambda:self.folder_editor(kind),fg_color=theme.SUCCESS)
        folders=self.data[key]
        for i,folder in enumerate(folders):
            fid=folder['id']
            count=(sum(scene_folder_id(self.data,name)==fid for name in self.data['scenes']) if scene else
                   sum('preset' not in b and b.get('sequence_folder')==fid for b in self.data['show_buttons']))
            row=q.Frame(p,fg_color=theme.PANEL); row.pack(fill='x',padx=8,pady=5)
            info=q.Frame(row,fg_color='transparent'); info.pack(side='left',fill='x',expand=True,padx=8,pady=8)
            q.Label(info,text=folder['name'],font=('Arial',16,'bold'),wraplength=360,justify='left').pack(anchor='w')
            q.Label(info,text=f'{count} {plural} · '+('Skjult i brukermodus' if folder['hidden'] else 'Synlig i brukermodus'),text_color=theme.WARNING_SOFT if folder['hidden'] else theme.MUTED).pack(anchor='w')
            q.Button(row,text='Rediger',width=95,command=lambda fid=fid:self.folder_editor(kind,fid)).pack(side='right',padx=8)
            for label,delta in [('↓',1),('↑',-1)]:
                q.Button(row,text=label,width=34,state='normal' if 0<=i+delta<len(folders) else 'disabled',command=lambda fid=fid,delta=delta:self.move_folder(kind,fid,delta)).pack(side='right',padx=2)
        if not folders: q.Label(p,text='Ingen mapper ennå.').pack(anchor='w',padx=8,pady=8)


    def move_folder(self,kind,fid,delta):
        if not self.require_dev(): return
        key='scene_folders' if kind=='scene' else 'sequence_folders'
        d=copy.deepcopy(self.data); folders=d[key]
        i=next((i for i,f in enumerate(folders) if f['id']==fid),None)
        if i is None or not 0<=i+delta<len(folders): return
        folders[i],folders[i+delta]=folders[i+delta],folders[i]
        try: self.save(d,reset=False)
        except Exception as e: return self.error(e)
        self.folder_manager(kind)


    def folder_editor(self,kind,fid=None):
        if not self.require_dev(): return
        scene=kind=='scene'
        key='scene_folders' if scene else 'sequence_folders'
        singular='scenemappe' if scene else 'sekvensmappe'
        old=next((f for f in self.data[key] if f['id']==fid),{})
        if fid is not None and not old: return self.folder_manager(kind)
        p=self.page(('Rediger ' if old else 'Ny ')+singular)
        self.btn(p,'Tilbake til mapper',lambda:self.folder_manager(kind))
        name=self.entry(p,'Mappenavn',old.get('name',''))
        hidden=q.BoolVar(value=old.get('hidden',False))
        q.CheckBox(p,text='Skjul hele mappen i brukermodus',variable=hidden).pack(anchor='w',padx=8,pady=12)
        note=('Alle scener i mappen skjules fra sceneoversikten i brukermodus, men de kan fortsatt spilles av i sekvenser.' if scene else
              'Alle sekvenser i mappen skjules fra sekvensoversikten i brukermodus. API- og webtilgang styres fortsatt separat.')
        q.Label(p,text=note,wraplength=520,justify='left').pack(anchor='w',padx=8,pady=5)
        def save():
            if not self.require_dev(): return
            try:
                n=name.get().strip()
                if not n: raise ValueError('Oppgi et mappenavn')
                d=copy.deepcopy(self.data); folders=d[key]
                if any(f['id']!=fid and f['name'].strip().casefold()==n.casefold() for f in folders):
                    raise ValueError('Det finnes allerede en mappe med dette navnet')
                if old:
                    next(f for f in folders if f['id']==fid).update(name=n,hidden=bool(hidden.get()))
                else:
                    folders.append(dict(id=uuid.uuid4().hex,name=n,hidden=bool(hidden.get())))
                self.save(d,reset=False)
            except Exception as e: return self.error(e)
            self.folder_manager(kind)
        self.btn(p,'Lagre mappe',save,fg_color=theme.SUCCESS)
        if old:
            def delete():
                if not self.require_dev(): return
                text=('Slette mappen? Scenene flyttes ut av mappen og beholdes. Scener fra en skjult mappe forblir skjult.' if scene else
                      'Slette mappen? Sekvensene flyttes ut av mappen og beholdes. Sekvenser fra en skjult mappe forblir skjult.')
                if not messagebox.askyesno('Slett mappe',text,parent=self): return
                try:
                    d=copy.deepcopy(self.data)
                    (remove_scene_folder if scene else remove_sequence_folder)(d,fid)
                    self.save(d,reset=False)
                except Exception as e: return self.error(e)
                self.folder_manager(kind)
            self.btn(p,'Slett mappe',delete,fg_color=theme.DANGER)


    def sequence_folder_fields(self,p,button):
        box=q.Frame(p,fg_color=theme.PANEL); box.pack(fill='x',padx=8,pady=8)
        options={'Uten mappe':None}
        options.update({'Mappe: '+f['name']:f['id'] for f in self.data['sequence_folders']})
        q.Label(box,text='Plasser i mappe',font=('Arial',15,'bold')).pack(anchor='w',padx=8,pady=(8,3))
        opt=q.OptionMenu(box,values=list(options))
        opt.set(next(label for label,fid in options.items() if fid==button.get('sequence_folder')))
        opt.pack(fill='x',padx=8,pady=5)
        hidden=q.BoolVar(value=button.get('sequence_hidden',False))
        q.CheckBox(box,text='Skjul sekvensen i brukermodus',variable=hidden).pack(anchor='w',padx=8,pady=8)
        q.Label(box,text='En skjult mappe skjuler alle sekvensene i den. API- og webtilgang styres separat.',wraplength=520,justify='left').pack(anchor='w',padx=8,pady=(0,8))
        return lambda:dict(sequence_folder=options[opt.get()],sequence_hidden=bool(hidden.get()))


    def sequence_settings(self,index):
        if not self.require_dev(): return
        if not 0<=index<len(self.data['show_buttons']): return self.show_page()
        button=self.data['show_buttons'][index]
        if 'preset' in button: return self.show_page()
        p=self.page('Sekvensinnstillinger')
        self.btn(p,'Tilbake til sekvenser',self.show_page)
        q.Label(p,text=button.get('name','Sekvens'),font=('Arial',20,'bold'),wraplength=520).pack(anchor='w',padx=8,pady=8)
        read_fields=self.sequence_folder_fields(p,button)
        def save():
            if not self.require_dev(): return
            try:
                d=copy.deepcopy(self.data); d['show_buttons'][index].update(read_fields())
                self.save(d,reset=False)
            except Exception as e: return self.error(e)
            self.show_page()
        self.btn(p,'Lagre sekvensinnstillinger',save,fg_color=theme.SUCCESS)


    def save_show_snapshot(self):
        if not self.data['fixtures'] and not self.data.get('wled_devices'): return self.error('Ingen armaturer å lagre')
        if self.preset_flash or self.flashes:
            return self.error('Slipp Flash før du lagrer oppsettet.')
        try:
            notes=[]; previous={}
            try:
                previous=json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8')).get('scene',{})
                if not isinstance(previous,dict): previous={}
            except (OSError,ValueError,AttributeError): pass
            snapshot=dict(scene=self.capture_scene(notes,previous=previous), saved=time.strftime('%d.%m.%Y %H:%M:%S'))
            tmp=SHOW_SNAPSHOT.with_suffix('.tmp')
            tmp.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2),encoding='utf-8')
            tmp.replace(SHOW_SNAPSHOT)
        except Exception as e: return self.error(e)
        card=getattr(self,'snapshot_card',None)
        if self.current_page=='Scener' and q._valid(card):
            card.set_snapshot(snapshot,action='save',notes=self.scene_note_text(notes))
        detail=self.scene_note_text(notes)
        self.playback_message('Nåværende oppsett lagret'+(' · '+detail if detail else ''))


    def restore_show_snapshot(self):
        try:
            snapshot=json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8'))
            scene=snapshot['scene']; new={}; notes=[]
            for i,f in enumerate(self.data['fixtures']):
                entry=scene.get(f['id'])
                if entry is None: raise ValueError('Armaturkonfigurasjonen er endret. Lagre et nytt oppsett først.')
                new[i]=self.scene_fixture_state(entry,f,self.data['models'][f['model']],notes)
            if len(new)!=sum(1 for x in scene.values() if x.get('type')!='wled'):
                raise ValueError('Armaturkonfigurasjonen er endret. Bruk Armaturmodeller → Gjenopprett låste modellkoblinger, eller lagre et nytt oppsett.')
            self.add_wled_scene_states(scene,new,self.states,notes)
            if not new and not notes:
                raise ValueError('Armaturkonfigurasjonen er endret. Bruk Armaturmodeller → Gjenopprett låste modellkoblinger, eller lagre et nytt oppsett.')
        except Exception as e: return self.error(e)
        self.stop_playback()
        self.states=new; self.frames={u:bytearray(512) for u in range(1,9)}
        detail=self.scene_note_text(notes)
        self.player_source=('snapshot','Lagret oppsett','Gjenopprettet fra '+str(snapshot.get('saved','lagring'))+(' · '+detail if detail else ''))
        self.playback_message('Lagret oppsett gjenopprettet'+(' · '+detail if detail else ''))
        card=getattr(self,'snapshot_card',None)
        if self.current_page=='Scener' and q._valid(card):
            card.set_snapshot(snapshot,action='restore',notes=detail)


    def show_page(self):
        p=self.page('Sekvenser')
        if self.dev_mode:
            row=q.Frame(p,fg_color='transparent'); row.pack(fill='x',padx=8,pady=4)
            q.Button(row,text='+ Ny sekvens (scene/makro)',command=self.show_editor,fg_color=theme.SUCCESS,height=36).pack(side='left',expand=True,fill='x',padx=(0,4))
            q.Button(row,text='Administrer sekvensmapper',command=self.sequence_folder_manager,height=36).pack(side='left',expand=True,fill='x',padx=(4,0))
        groups=sequence_groups(self.data,self.dev_mode)
        for fid,title,hidden,items in groups:
            if fid is None:
                target=p
            else:
                title+=f' ({len(items)})'
                if self.dev_mode and hidden: title+=' · SKJULT I BRUKERMODUS'
                target=self.fold_section(p,('sequence-folder',fid),title,default=True)
            if not items:
                q.Label(target,text='Ingen sekvenser i mappen.').pack(anchor='w',padx=12,pady=8)
                continue
            add_card=self.compact_grid(target,transparent=True)
            for i,b in items: self.panel_button_card(add_card(),i,b)
        if not any(items for _,_,_,items in groups):
            any_sequences=any('preset' not in b for b in self.data['show_buttons'])
            q.Label(p,text='Ingen synlige sekvenser.' if any_sequences and not self.dev_mode else 'Ingen sekvenser ennå.').pack(pady=12)
        self.refresh_panel_tiles()


    def sequence_card_settings(self,card,index,button):
        if not self.dev_mode or 'preset' in button: return
        if sequence_is_hidden(self.data,button):
            text='Skjult via mappe' if any(f['id']==button.get('sequence_folder') and f['hidden'] for f in self.data['sequence_folders']) else 'Skjult i brukermodus'
            q.Label(card,text=text,text_color=theme.WARNING_SOFT,font=('Arial',12,'bold')).pack(pady=(2,0))
        self.btn(card,'Mappe / synlighet',lambda:self.sequence_settings(index))


    def panel_button_card(self,card,i,b):
        if 'preset' not in b and not b.get('steps'):
            self.btn(card,b.get('name','Ukjent knapp'),lambda:self.error('Knappen mangler scene eller makro. Rediger knappen først.'),width=190,height=55)
            q.Label(card,text='Mangler scene eller makro').pack()
            if self.dev_mode: self.btn(card,'Rediger',lambda i=i:self.show_editor(i))
            self.sequence_card_settings(card,i,b)
            self.panel_order_controls(card,'show_buttons',i)
            return
        if 'preset' in b and b.get('mode')=='Flash':
            level=max(0,min(4,int(b.get('takeover',0))))
            key=str(len(self.flash_keys)+1) if len(self.flash_keys)<9 else None
            button=self.panel_tile(card,b['name'],lambda:None,'flash',
                                   (f'Hold {key} · ' if key else 'Hold inne · ')+f'Prioritet {level}',b.get('color',theme.BUTTON),b)
            preset_name=self.data['presets'].get(b['preset'],{}).get('name','Mangler')
            button.setToolTip(button.toolTip()+'<p>Makro: '+escape(preset_name)+'</p>')
            args=(b['preset'],button,b.get('color',theme.BUTTON),level,False,b['name'])
            if (b.get('api_enabled') or b.get('web_enabled')) and isinstance(b.get('api_name'),str): self.api_flash_cards[b['api_name'].casefold()]=(button,b.get('color',theme.BUTTON))
            if key:
                self.flash_keys[key]=args
            def press(event,args=args):
                self.start_preset_flash('mouse',*args)
                return 'break'
            button.pressed.connect(lambda:press(None))
            button.released.connect(lambda:self.release_flashes(True))
        else:
            kind='macro' if 'preset' in b else 'takeover' if b.get('sequence_takeover',b.get('scene_takeover',False)) else 'sequence'
            details=("Makro: "+self.data["presets"].get(b["preset"],{}).get("name","Mangler") if "preset" in b else f"{len(b['steps'])} trinn · "+('Loop' if b.get('loop',False) else 'Én gang'))
            self.panel_tile(card,b['name'],lambda b=b:self.activate_preset(b['preset']) if 'preset' in b else self.start_playback(b),
                            kind,details,b.get('color',theme.ACCENT),b)
        if self.dev_mode:
            if b.get('api_enabled') or b.get('web_enabled'):
                access='API + Web' if b.get('api_enabled') and b.get('web_enabled') else 'Web' if b.get('web_enabled') else 'API'
                q.Label(card,text=access+': '+str(b.get('api_name','')),text_color=theme.MUTED,wraplength=190).pack()
            self.btn(card,'Rediger',lambda i=i,b=b:self.preset_button_editor(i) if 'preset' in b else self.show_editor(i))
        self.sequence_card_settings(card,i,b)
        self.panel_order_controls(card,'show_buttons',i)


    def show_editor(self,index=None):
        if not self.require_dev(): return
        options={f'Scene {i+1}: {scene_option_label(self.data,n)}':('scene',n) for i,n in enumerate(self.data['scenes'])}
        options.update({f"Makro {i+1}: {v['name']}":('preset',k) for i,(k,v) in enumerate(self.data['presets'].items())})
        names=list(options)
        if not names: return self.error('Lagre minst én scene eller én makro først')
        b=self.data['show_buttons'][index] if index is not None else {}
        p=self.page('Rediger sekvensknapp'); name=self.entry(p,'Knappnavn',b.get('name','')); color=self.entry(p,'Knappfarge (hex)',b.get('color',theme.BUTTON))
        timeline_host=q.Frame(p,fg_color='transparent');timeline_host.pack(fill='x',padx=8,pady=(12,6))
        area=q.Frame(p); area.pack(fill='x'); rows=[]
        add_host=q.Frame(p,fg_color='transparent');add_host.pack(fill='x')
        loop=q.BoolVar(value=b.get('loop',False)); q.CheckBox(p,text='Gjenta sekvens (loop)',variable=loop).pack(anchor='w',padx=8,pady=8)
        takeover=q.BoolVar(value=b.get('sequence_takeover', b.get('scene_takeover', False))); q.CheckBox(p,text='Takeover-sekvens – eksklusiv lysutgang',variable=takeover).pack(anchor='w',padx=8,pady=8)
        read_folder=self.sequence_folder_fields(p,b)
        api_enabled,api_name,web_enabled=self.api_button_fields(p,b)
        def refresh_timeline(*args):
            items=[]
            for _,sc,sec in rows:
                choice=options.get(sc.get())
                label=sc.get().split(': ',1)[-1] if choice else sc.get()
                items.append((label,choice[0] if choice else 'missing',valid_seconds(sec.get())))
            timeline.set_items(items)
        def move_to(i,j):
            if 0<=i<len(rows) and 0<=j<len(rows) and i!=j:
                rows.insert(j,rows.pop(i));reorder()
        def move(item,delta):
            i=rows.index(item);move_to(i,i+delta)
        def resize_step(i,seconds):
            if 0<=i<len(rows):
                rows[i][2].setText(f'{seconds:.2f}'.rstrip('0').rstrip('.'))
        def select_step(i):
            if 0<=i<len(rows):
                p.ensureWidgetVisible(rows[i][0],0,20)
                rows[i][2].setFocus()
        timeline=SequenceTimeline(timeline_host,move_to,resize_step,select_step)
        timeline_host.layout().addWidget(timeline,0,0)
        self.sequence_timeline=timeline
        def reorder():
            for row,_,_ in rows: row.pack_forget()
            for row,_,_ in rows: row.pack(fill='x',pady=3)
            refresh_timeline()
        def remove(item):
            rows.remove(item);item[0].destroy();refresh_timeline()
        def add(step=None):
            step=step or {}; row=q.Frame(area); scene=q.OptionMenu(row,values=names); scene.set(next((label for label,(kind,key) in options.items() if step.get(kind)==key), names[0] if not step else 'Mangler – velg på nytt')); scene.pack(side='left',fill='x',expand=True,padx=4)
            seconds=q.Entry(row,width=90); seconds.insert(0,str(step.get('seconds',5))); seconds.pack(side='left',padx=4)
            item=(row,scene,seconds); rows.append(item)
            scene.currentTextChanged.connect(refresh_timeline);seconds.textChanged.connect(refresh_timeline)
            for t,d in [('↑',-1),('↓',1)]: q.Button(row,text=t,width=30,command=lambda d=d:move(item,d)).pack(side='left')
            q.Button(row,text='−',width=30,command=lambda:remove(item)).pack(side='left'); reorder()
        q.Label(area,text='Scene / makro | Varighet (sekunder) | Rekkefølge').pack(anchor='w')
        for step in (b.get('steps') or [{}]): add(step)
        self.btn(add_host,'+ Legg til trinn',add)
        def save():
            try:
                n=name.get().strip(); col=color.get().strip(); assert n and rows,'Oppgi navn og minst ett trinn'; assert len(col)==7 and col.startswith('#'),'Bruk hex-farge'; int(col[1:],16)
                steps=[{options[sc.get()][0]:options[sc.get()][1], 'seconds':float(sec.get().replace(',','.'))} for _,sc,sec in rows]
                assert all(math.isfinite(x['seconds']) and .1<=x['seconds']<=86400 for x in steps),'Varighet må være 0,1–86400 sekunder'
                d=copy.deepcopy(self.data); item=dict(name=n,color=col,loop=loop.get(),steps=steps,sequence_takeover=takeover.get())
                item.update(read_folder())
                self.set_api_button_fields(item,index,api_enabled,api_name,web_enabled)
                if index is None: d['show_buttons'].append(item)
                else: d['show_buttons'][index]=item
                self.save(d,reset=False); self.show_page()
            except Exception as e: self.error(e)
        self.btn(p,'Lagre knapp',save)
        if index is not None:
            def delete():
                if not messagebox.askyesno('Slett','Slette showknappen?',parent=self): return
                d=copy.deepcopy(self.data); d['show_buttons'].pop(index); self.save(d,reset=False); self.show_page()
            self.btn(p,'Slett knapp',delete,fg_color=theme.DANGER)


