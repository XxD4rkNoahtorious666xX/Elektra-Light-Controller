"""Native Qt ELC+ pages."""
import theme
from storage import *
from ui import widgets as q
from ui.widgets import messagebox, colorchooser, filedialog
from ui.wheel_colors import valid_map
from ui.fixture_overview import DMXOverview, WLEDOverview, host_overview, draft_dmx, references
from ui.model_overview import ModelOverview, model_draft, model_usage, placement_preview


class FixturePages:
    def models(self):
        if not self.require_dev(): return
        p=self.page('Armaturmodeller')
        models=self.data['models']
        fixtures=self.data['fixtures']
        groups=self.data.get('model_groups',{})

        toolbar=q.Frame(p,fg_color='transparent'); toolbar.pack(fill='x',padx=6,pady=(4,8))
        search=q.Entry(toolbar,placeholder_text='Søk etter modell eller kanal …',height=38)
        search.pack(side='left',fill='x',expand=True,padx=(0,8))
        q.Button(toolbar,text='+ Opprett armaturmodell',command=self.model_editor,height=38,
                 fg_color=theme.SUCCESS).pack(side='right')
        summary=q.Label(p,text='',text_color=theme.MUTED,anchor='w')
        summary.pack(fill='x',padx=10,pady=(2,4))
        grid=q.Frame(p,fg_color='transparent'); grid.pack(fill='x',padx=6,pady=(0,8))
        empty=q.Label(p,text='Ingen modeller funnet.',text_color=theme.MUTED)
        cards=[]
        # Sort the presentation only; project data, references and channel order
        # are deliberately left untouched.
        for name,channels in sorted(models.items(),key=lambda item:item[0].casefold()):
            used=sum(f['model']==name for f in fixtures)
            menus=len(groups.get(name,[]))
            card=q.Frame(grid,fg_color=theme.PANEL,corner_radius=10,border_width=1,border_color=theme.BORDER)
            title=q.Label(card,text=name,font=('Arial',18,'bold'),anchor='w',justify='left',wraplength=235)
            title.pack(fill='x',padx=12,pady=(12,3))
            title.setToolTip(name)
            q.Label(card,text=f'{len(channels)} DMX-kanaler',font=('Arial',15,'bold'),anchor='w').pack(fill='x',padx=12,pady=(2,3))
            q.Label(card,text=f'{used} armaturer  ·  {menus} egne menyer',text_color=theme.MUTED,anchor='w').pack(fill='x',padx=12,pady=(0,4))
            q.Button(card,text='Rediger modell',command=lambda n=name:self.model_editor(n),height=36).pack(fill='x',padx=10,pady=(8,10))
            searchable=' '.join([name]+[channel_name(c) for c in channels]+[c['role'] for c in channels]).casefold()
            cards.append((card,searchable))

        layout=[None]
        def reflow(*_):
            cols=max(1,min(3,grid.winfo_width()//278))
            terms=search.get().casefold().split()
            visible=[i for i,(_,key) in enumerate(cards) if all(term in key for term in terms)]
            key=(cols,tuple(visible))
            if key==layout[0]: return
            layout[0]=key
            for col in range(3): grid.grid_columnconfigure(col,weight=1 if col<cols else 0)
            for i,(card,_) in enumerate(cards):
                if i not in visible: card.grid_remove()
            for pos,i in enumerate(visible):
                cards[i][0].grid(row=pos//cols,column=pos%cols,sticky='nsew',padx=5,pady=5)
            summary.configure(text=f'Viser {len(visible)} av {len(models)} armaturmodeller')
            if not visible: empty.pack(anchor='w',padx=10,pady=10,before=grid)
            else: empty.pack_forget()

        grid.bind('<Configure>',reflow,add='+')
        search.textChanged.connect(reflow)
        reflow()
        if models:
            q.Button(p,text='Gjenopprett låste modellkoblinger',command=self.repair_model_select,
                     fg_color=theme.WARNING,height=36).pack(anchor='w',padx=10,pady=(10,6))


    def backup_before_model_change(self,snapshot):
        directory=ROOT/'model_backups'
        directory.mkdir(parents=True,exist_ok=True)
        path=directory/('Modellendring_'+time.strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]+'.elcproject')
        write_project_json(path,dict(format='elektra-light-project',version=1,data=self.data,snapshot=snapshot))
        return path


    def repair_model_select(self):
        if not self.require_dev(): return
        try:
            snapshot=json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8')) if SHOW_SNAPSHOT.exists() else None
            names=[n for n in self.data['models'] if saved_reference_groups(self.data,n,snapshot)]
        except Exception as e: return self.error(e)
        p=self.page('Gjenopprett modellkoblinger')
        self.btn(p,'Tilbake til armaturmodeller',self.models)
        if not names:
            q.Label(p,text='Ingen låste modellkoblinger funnet.').pack(pady=10)
            return
        q.Label(p,text='Velg modellen med låste scener, makroer eller lagrede oppsett.',wraplength=630).pack(pady=8)
        for n in names: self.btn(p,n,lambda n=n:self.repair_model_references(n))


    def repair_model_references(self,name):
        if not self.require_dev(): return
        try:
            data=copy.deepcopy(self.data)
            snapshot=json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8')) if SHOW_SNAPSHOT.exists() else None
            old_snapshot=copy.deepcopy(snapshot)
            groups=saved_reference_groups(data,name,snapshot)
            new_model=data['models'][name]
            if not groups: return self.repair_model_select()
        except Exception as e: return self.error(e)
        p=self.page('Gjenopprett: '+name)
        self.btn(p,'Tilbake',self.repair_model_select)
        q.Label(p,text='Velg hvilken DMX-kanal hver gammel kanal skal knyttes til. Forslagene må kontrolleres mot armaturets DMX-tabell. Verdier og kurver som ikke kan overføres, brukes ikke i det nye oppsettet. Originalene sikkerhetskopieres.',wraplength=700,justify='left').pack(anchor='w',padx=8,pady=8)
        panels=[]
        skip='Ikke overfør'
        for group in groups:
            box=q.Frame(p,fg_color=theme.PANEL); box.pack(fill='x',padx=8,pady=6)
            q.Label(box,text=f"{len(group['entries'])} lagrede koblinger · {len(group['model'])} gamle kanaler",font=('Arial',17,'bold')).pack(anchor='w',padx=8,pady=6)
            q.Label(box,text='; '.join(label for label,_,_ in group['entries'][:6])+(' …' if len(group['entries'])>6 else ''),wraplength=670,justify='left',text_color=theme.MUTED).pack(anchor='w',padx=8)
            rows=[]
            for j,c in enumerate(group['model']):
                row=q.Frame(box); row.pack(fill='x',padx=8,pady=3)
                q.Label(row,text=f"Gammel {j+1}: {channel_name(c)} ({c['role']})").pack(side='left',padx=5)
                options={f"{k+1}: {channel_name(ch)} ({ch['role']})":k for k,ch in enumerate(new_model) if ch['role']==c['role']}
                opt=q.OptionMenu(row,values=[skip]+list(options)); opt.pack(side='right',fill='x',expand=True,padx=5)
                # Only propose a positional role match, or a unique role match.
                # Never commit guesses without explicit user review.
                same=next((label for label,k in options.items() if k==j),None)
                opt.set(same or (next(iter(options)) if len(options)==1 and sum(x['role']==c['role'] for x in group['model'])==1 else skip))
                rows.append((j,opt,options))
            panels.append((group,rows))
        def commit():
            try:
                # Validate all maps before altering the working copy.
                maps=[]
                for group,rows in panels:
                    mapping={j:options[opt.get()] for j,opt,options in rows if opt.get()!=skip}
                    if len(set(mapping.values()))!=len(mapping): raise ValueError('To gamle kanaler har samme nye kanal. Velg unike kanaler.')
                    maps.append((group,mapping))
                if not messagebox.askyesno('Bekreft kanalreferanser','Sikker på at kanalene stemmer med den fysiske DMX-tabellen? Makroverdier som er utelatt vil ikke lenger styre noe. Scener får nye standard-/av-verdier på kanaler som ikke overføres. Effekter med uavklarte kurver kan endres. En sikkerhetskopi lagres først.',parent=self): return
                for group,mapping in maps:
                    for _,entry,is_scene in group['entries']:
                        migrate_saved_reference(entry,new_model,mapping,is_scene,name)
                path=self.backup_before_model_change(old_snapshot)
                self.save(data)
                if snapshot is not None:
                    write_project_json(SHOW_SNAPSHOT,snapshot)
                messagebox.showinfo('Koblinger gjenopprettet','Kontroller resultatet i DMX-monitor. Originalene ligger i:\n'+str(path),parent=self)
                self.models()
            except Exception as e: self.error(e)
        self.btn(p,'Bekreft og gjenopprett',commit,fg_color=theme.SUCCESS)


    def model_editor(self,old=None):
        if not self.require_dev(): return
        p=self.page('Opprett armaturmodell' if old is None else 'Rediger armaturmodell')
        host=q.Frame(p,fg_color=theme.PANEL,corner_radius=12,border_width=1,border_color=theme.BORDER)
        host.pack(anchor='w',padx=8,pady=(2,10))
        overview=ModelOverview(host);host.layout().addWidget(overview,0,0);overview.fit_viewport(host,p)
        name=self.entry(p,'Modellnavn',old or ''); rows=[]; area=q.Frame(p,fg_color='transparent'); area.pack(fill='x',pady=8)
        q.Label(area,text='DMX-kanaler · bruk pilene for å endre kanalrekkefølge',font=('Arial',15,'bold')).pack(anchor='w',padx=8,pady=(0,4))
        groups=copy.deepcopy(self.data.get('model_groups',{}).get(old,[])); placements=[]
        group_area=q.Frame(p); group_area.pack(fill='x',before=area,pady=6)
        usage=model_usage(self.data,old); placement_cache=[None,()]; ready=False
        def refresh_overview(*_):
            if not ready:return
            count=len(rows)
            if placement_cache[0]!=count:
                placement_cache[:]=[count,placement_preview(self.data,old,count)]
            channels=[dict(role=item[1].get(),name=item[7].get(),effect_category=item[6].get(),
                           control_count=len(item[5])) for item in rows]
            overview.update_draft(model_draft(self.data,old,name.get(),channels,[item[11] for item in rows],
                                              len(groups),usage,placement_cache[1]))
        def go_to_channel(index):
            if 0<=index<len(rows):p.ensureWidgetVisible(rows[index][3],12,16)
        overview.channel_requested.connect(go_to_channel)
        name.textChanged.connect(refresh_overview)
        def locations(): return VIS+[g['name'] for g in groups]
        def refresh_groups():
            for opt in placements:
                if opt.winfo_exists(): opt.configure(values=locations())
            for w in group_area.winfo_children(): w.destroy()
            q.Label(group_area,text='Menyer og grupper').pack(anchor='w')
            for g in groups:
                row=q.Frame(group_area); row.pack(fill='x')
                e=q.Entry(row); e.insert(0,g['name']); e.pack(side='left',fill='x',expand=True)
                def rename(g=g,e=e):
                    n=e.get().strip(); oldname=g['name']
                    if not n or n in VIS or any(x is not g and x['name']==n for x in groups): return self.error('Velg et unikt menynavn')
                    g['name']=n
                    for opt in placements:
                        if opt.winfo_exists() and opt.get()==oldname: opt.set(n)
                    refresh_groups()
                q.Button(row,text='Endre navn',width=90,command=rename).pack(side='left')
                var=q.BoolVar(value=g.get('open',False)); q.CheckBox(row,text='Åpen',variable=var,command=lambda g=g,v=var:g.update(open=v.get())).pack(side='left')
                def move(g,delta):
                    i=groups.index(g); j=i+delta
                    if 0<=j<len(groups): groups[i],groups[j]=groups[j],groups[i]; refresh_groups()
                for t,d in [('↑',-1),('↓',1)]: q.Button(row,text=t,width=28,command=lambda g=g,d=d:move(g,d)).pack(side='left')
                def delete(g=g):
                    groups.remove(g)
                    for opt in placements:
                        if opt.winfo_exists() and opt.get()==g['name']: opt.set('Sammenleggbar')
                    refresh_groups()
                q.Button(row,text='−',width=28,command=delete).pack(side='left')
            def add_group():
                n=1
                while 'Meny '+str(n) in locations(): n+=1
                groups.append(dict(name='Meny '+str(n),id=uuid.uuid4().hex,open=False)); refresh_groups()
            self.btn(group_area,'+ Opprett meny',add_group)
            refresh_overview()
        refresh_groups()
        def refresh_channels():
            for item in rows: item[8].pack_forget()
            for i,item in enumerate(rows):
                item[8].pack(fill='x',padx=4,pady=10)
                item[3].configure(text=f'Kanal {i+1}')
                item[9].configure(state='normal' if i>0 else 'disabled')
                item[10].configure(state='normal' if i+1<len(rows) else 'disabled')
            refresh_overview()
        def move_channel(item,delta):
            i=rows.index(item); j=i+delta
            if 0<=j<len(rows):
                rows[i],rows[j]=rows[j],rows[i]
                refresh_channels()
        def add(c=None,original=None):
            c=c or {'role':'Ubrukt','min':0,'max':255,'off':0,'choices':''}
            card=q.Frame(area,fg_color=theme.PANEL,corner_radius=10,border_width=1,border_color=theme.BORDER)
            header=q.Frame(card,fg_color='transparent'); header.pack(fill='x',padx=12,pady=(10,4))
            lab=q.Label(header,text=f'Kanal {len(rows)+1}',font=('Arial',19,'bold')); lab.pack(side='left')
            r=q.Frame(card,fg_color='transparent')
            q.Label(card,text='Funksjon | Kanalnavn | Min | Maks | Av-verdi | Valg | Effektkategori',text_color=theme.MUTED).pack(anchor='w',padx=12)
            r.pack(fill='x',padx=10,pady=(2,8))
            role=q.OptionMenu(r,values=ROLES,width=145); role.set(c['role']); role.pack(side='left'); es=[]
            channel_label=q.Entry(r,width=125,placeholder_text='Kanalnavn'); channel_label.insert(0,c.get('name','')); channel_label.pack(side='left',padx=3)
            for key,width in [('min',45),('max',45),('off',45),('choices',150)]:
                e=q.Entry(r,width=width); e.insert(0,str(c.get(key,''))); e.pack(side='left',padx=3,fill='x',expand=key=='choices'); es.append(e)
            extra=q.Frame(card); extra.pack(fill='x',padx=10,pady=(0,10)); widgets=[]
            def add_control(ctrl=None):
                ctrl=ctrl or {}; wrapper=q.Frame(extra); wrapper.pack(fill='x',pady=2); line=q.Frame(wrapper); line.pack(fill='x')
                kind=q.OptionMenu(line,values=['Slider','Verdi-knapp','Tallfelt','Toggle','Flash','Nedtrekksmeny','Skjult'],width=125); kind.set('Verdi-knapp' if ctrl.get('control','Verdi')=='Verdi' else ctrl['control']); kind.pack(side='left')
                fields=[]
                for key,default,width in [('label','',110),('button_off',c['off'],55),('button_on',c['max'],55),('color',theme.BUTTON,85)]:
                    e=q.Entry(line,width=width,placeholder_text=key); e.insert(0,str(ctrl.get(key,default))); e.pack(side='left',padx=2); fields.append(e)
                color_entry=fields[-1]
                def pick_color():
                    initial=color_entry.get().strip()
                    try: self.winfo_rgb(initial)
                    except q.ColorError: initial=theme.BUTTON
                    _, chosen=colorchooser.askcolor(color=initial,parent=self,title='Velg knappens farge')
                    if chosen:
                        color_entry.delete(0,'end'); color_entry.insert(0,chosen); update_swatch()
                swatch=q.Button(line,text='Velg',width=52,height=34,command=pick_color)
                swatch.pack(side='left',padx=2)
                def update_swatch(event=None):
                    value=color_entry.get().strip()
                    if len(value)==7 and value.startswith('#'):
                        try:
                            rgb=[int(value[k:k+2],16) for k in (1,3,5)]
                            swatch.configure(fg_color=value,text_color=theme.ON_LIGHT if sum(a*b for a,b in zip(rgb,(.299,.587,.114)))>145 else theme.ON_COLOR)
                        except ValueError: pass
                color_entry.bind('<KeyRelease>',update_swatch); update_swatch()
                restore=q.BoolVar(value=ctrl.get('restore',True)); q.CheckBox(line,text='Gjenopprett',variable=restore,width=100).pack(side='left')
                vis=q.OptionMenu(line,values=locations(),width=125); placements.append(vis); vis.set(ctrl.get('visibility','Sammenleggbar')); vis.pack(side='left')
                options=q.Frame(wrapper); option_rows=[]
                def add_option(n='',v=0):
                    row=q.Frame(options); row.pack(fill='x'); a=q.Entry(row,placeholder_text='Navn'); a.insert(0,n); a.pack(side='left',fill='x',expand=True); b=q.Entry(row,width=80); b.insert(0,str(v)); b.pack(side='left'); item=(a,b); option_rows.append(item)
                    q.Button(row,text='−',width=28,command=lambda:(option_rows.remove(item),row.destroy())).pack(side='left')
                self.btn(options,'+ Legg til alternativ',add_option)
                choice_text=ctrl.get('choices',c.get('choices',''))
                parse_choices(choice_text)
                for choice in choice_text.split(';'):
                    if choice.strip():
                        n,span=choice.split(':',1);add_option(n.strip(),span.strip())
                def show_options(mode):
                    if mode=='Nedtrekksmeny': options.pack(fill='x')
                    else: options.pack_forget()
                kind.configure(command=show_options); show_options(kind.get())
                item=(wrapper,kind,fields,restore,vis,ctrl.get('id',uuid.uuid4().hex),option_rows); widgets.append(item)
                def delete(): widgets.remove(item); wrapper.destroy(); refresh_overview()
                q.Button(line,text='−',width=28,command=delete).pack(side='right')
                refresh_overview()
            q.Label(extra,text='Kontrolltype | Navn | Av/slipp | På/verdi | Farge | Flash | Synlighet').pack(anchor='w')
            for ctrl in controls(c): add_control(ctrl)
            self.btn(extra,'+ Legg til kontroll',add_control)
            cat=q.OptionMenu(r,values=['Bevegelse','Lys','Ingen'],width=100); cat.set(category(c)); cat.pack(side='left')
            # Optional optical mapping; independent of control button colors.
            wheel_box=q.Frame(card,fg_color=theme.CANVAS,corner_radius=6)
            q.Label(wheel_box,text='Fargekart for animasjon',font=('Arial',14,'bold')).pack(anchor='w',padx=8,pady=(8,2))
            q.Label(wheel_box,text='Oppgi DMX-området for hver farge i armaturens DMX-tabell. Navngitte kanalvalg brukes hvis ingen regel treffer.',wraplength=580,text_color=theme.MUTED).pack(anchor='w',padx=8,pady=(0,6))
            wheel_area=q.Frame(wheel_box,fg_color='transparent');wheel_area.pack(fill='x',padx=8)
            wheel_rows=[]
            def add_wheel(entry=None):
                entry=entry or {}
                line=q.Frame(wheel_area,fg_color='transparent');line.pack(fill='x',pady=3)
                lo=q.Entry(line,width=65,placeholder_text='Fra');lo.insert(0,str(entry.get('lo',0)));lo.pack(side='left',padx=3)
                hi=q.Entry(line,width=65,placeholder_text='Til');hi.insert(0,str(entry.get('hi',0)));hi.pack(side='left',padx=3)
                color=[str(entry.get('color','#ffffff'))]
                button=q.Button(line,text=color[0].upper(),width=110,height=32)
                def refresh():
                    try:rgb=self.winfo_rgb(color[0]);fg=theme.ON_LIGHT if sum(a*b for a,b in zip(rgb,(.299,.587,.114)))>145*257 else theme.ON_COLOR
                    except q.ColorError:fg=theme.TEXT
                    button.configure(text=color[0].upper(),fg_color=color[0],text_color=fg)
                def pick():
                    _,chosen=colorchooser.askcolor(color=color[0],parent=self,title='Velg farge i fargehjulet')
                    if chosen:color[0]=chosen;refresh()
                button.configure(command=pick);refresh();button.pack(side='left',padx=5)
                row=(lo,hi,color);wheel_rows.append(row)
                q.Button(line,text='−',width=30,command=lambda:(wheel_rows.remove(row),line.destroy())).pack(side='left')
            q.Label(wheel_area,text='Fra DMX  |  Til DMX  |  Farge',text_color=theme.MUTED).pack(anchor='w')
            try: existing_wheel=valid_map(c.get('wheel_colors',[]))
            except (TypeError,ValueError,KeyError,AttributeError): existing_wheel=[]
            for entry in existing_wheel:add_wheel(entry)
            self.btn(wheel_box,'+ Legg til fargeområde',add_wheel)
            def show_wheel(value):
                if value=='Fargehjul':wheel_box.pack(fill='x',padx=10,pady=(0,10))
                else:wheel_box.pack_forget()
            role.configure(command=show_wheel);show_wheel(role.get())

            def remove():
                rows.remove(item); card.destroy(); refresh_channels()
            q.Button(header,text='Slett kanal',width=90,height=32,fg_color=theme.DANGER,command=remove).pack(side='right',padx=(8,0))
            down=q.Button(header,text='↓',width=42,height=32,command=lambda:move_channel(item,1)); down.pack(side='right',padx=3)
            up=q.Button(header,text='↑',width=42,height=32,command=lambda:move_channel(item,-1)); up.pack(side='right',padx=3)
            item=(r,role,es,lab,extra,widgets,cat,channel_label,card,up,down,original,wheel_rows); rows.append(item)
            card.pack(fill='x',padx=4,pady=10)
            if len(rows)>1: rows[-2][10].configure(state='normal')
            up.configure(state='normal' if len(rows)>1 else 'disabled')
            down.configure(state='disabled')
            role.currentTextChanged.connect(refresh_overview)
            cat.currentTextChanged.connect(refresh_overview)
            channel_label.textChanged.connect(refresh_overview)
            refresh_overview()
        for j,c in enumerate(self.data['models'].get(old,[])): add(c,j)
        if old is None:
            for role in ['Pan','Tilt','Dimmer']:
                add(dict(role=role,min=0,max=255,off=0,choices=''))
        self.btn(p,'+ Legg til DMX-kanal',add)
        ready=True;refresh_overview()
        def save():
            try:
                n=name.get().strip(); assert n and rows and len(rows)<=512,'Oppgi navn og 1–512 kanaler'; assert n==old or n not in self.data['models'],'Modellnavnet finnes allerede'; channels=[]
                for _,role,es,_,extra,widgets,cat,channel_label,_,_,_,_,wheel_rows in rows:
                    lo,hi,off=map(lambda e:int(e.get()),es[:3]); assert 0<=lo<=hi<=255 and 0<=off<=255,'Ugyldig kanalverdi'; choices=es[3].get(); parse_choices(choices); channel=dict(role=role.get(),min=lo,max=hi,off=off,choices=choices,controls=[])
                    channel['effect_category']=cat.get(); channel['name']=channel_label.get().strip()
                    if channel['role']=='Fargehjul' and wheel_rows:
                        channel['wheel_colors']=valid_map([dict(lo=a.get(),hi=b.get(),color=c[0]) for a,b,c in wheel_rows])
                    for _,kind,fields,restore,visibility,ident,option_rows in widgets:
                        mode=kind.get(); mode='Verdi' if mode=='Verdi-knapp' else mode; color=fields[3].get().strip() or theme.BUTTON; self.winfo_rgb(color)
                        ctrl=dict(id=ident,control=mode,label=fields[0].get().strip(),visibility=visibility.get(),color=color,restore=restore.get())
                        if mode in ('Verdi','Toggle','Flash'):
                            a,b=int(fields[1].get()),int(fields[2].get()); assert 0<=a<=255 and 0<=b<=255,'Ugyldig knappverdi'; ctrl.update(button_off=a,button_on=b)
                        if mode=='Nedtrekksmeny':
                            pairs=[(a.get().strip(),b.get().strip()) for a,b in option_rows]; assert pairs and all(n and ':' not in n and ';' not in n and ':' not in v and ';' not in v for n,v in pairs),'Ugyldige alternativer'; assert len(dict(pairs))==len(pairs),'Duplikatnavn'; choices_text=';'.join(f'{n}:{v}' for n,v in pairs); parse_choices(choices_text); ctrl['choices']=choices_text
                        channel['controls'].append(ctrl)
                    channels.append(channel)
                assert all(sum(c['role']==r for c in channels)<=1 for r in ('Pan','Tilt','Pan Fine','Tilt Fine')),'Maks én kanal per motorfunksjon'
                d=copy.deepcopy(self.data); snapshot=None
                old_model=d['models'].get(old,[])
                order=[item[11] for item in rows]
                reordered=old is not None and order!=list(range(len(old_model)))
                # A color map is presentation-only metadata. Do not migrate
                # electrical scene references or reset active output for just that.
                def without_wheel(model):
                    return [{k:v for k,v in c.items() if k!='wheel_colors'} for c in model]
                only_wheel=old is not None and not reordered and n==old and without_wheel(old_model)==without_wheel(channels) and self.data.get('model_groups',{}).get(old,[])==groups
                migrate=old is not None and not only_wheel and (reordered or n!=old or old_model!=channels)
                affected_change=old is not None and (reordered or any(
                    old_model[j]['role']!=channels[i]['role'] or category(old_model[j])!=category(channels[i])
                    for i,j in enumerate(order) if j is not None))
                if affected_change:
                    prompt=('Sceneverdier, makroer og lagrede oppsett følger eksisterende kanaler. '
                            'Verdier for fjernede eller endrede kanalfunksjoner overføres ikke. Nye kanaler bruker modellens standard-/av-verdi '
                            '(motorer bruker senter). Custom-effekter beholder kompatible kurver; kurver som ikke kan overføres må gjennomgås. '
                            'Makroer og innebygde effekter kan miste de berørte verdiene. En sikkerhetskopi av originalene lagres.')
                    if not messagebox.askyesno('Endre DMX-kanaler',prompt+'\n\nKontroller at kanalene stemmer med armaturens DMX-tabell. Fortsette?',parent=self): return
                if migrate:
                    if SHOW_SNAPSHOT.exists(): snapshot=json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8'))
                    original_snapshot=copy.deepcopy(snapshot)
                    remap_model_channels(d,old,n,old_model,channels,order,snapshot)
                    # Preserve the original project before committing migration.
                    self.backup_before_model_change(original_snapshot)
                d['models'].pop(old,None); d['models'][n]=channels; d.setdefault('model_groups',{}).pop(old,None); d['model_groups'][n]=groups
                for f in d['fixtures']:
                    if f['model']==old:f['model']=n
                self.save(d,reset=not only_wheel)
                if migrate and snapshot is not None:
                    try: write_project_json(SHOW_SNAPSHOT,snapshot)
                    except Exception as e: self.error('Modellen er lagret, men det lagrede showoppsettet kunne ikke oppdateres. Lagre et nytt oppsett. '+str(e))
                self.models()
            except Exception as e:self.error(e)
        self.btn(p,'Lagre modell',save)
        if old:
            def delete():
                if not self.require_dev(): return
                if any(f['model']==old for f in self.data['fixtures']):return self.error('Modellen er i bruk')
                d=json.loads(json.dumps(self.data)); del d['models'][old]; self.save(d); self.models()
            self.btn(p,'Slett modell',delete,fg_color=theme.DANGER)


    def wled_status_color(self,info):
        if info.get('identity') in ('mismatch','no_mac'): return theme.DANGER_TEXT
        return theme.SUCCESS_TEXT if info.get('online') else theme.WARNING_TEXT


    def fixtures(self):
        if not self.require_dev(): return
        p=self.page('Armaturer')
        fixtures=self.data['fixtures']; devices=self.data.get('wled_devices',[])
        # Two clearly separated sections with responsive cards.
        def section(title,count,add_label,add_command):
            header=q.Frame(p,fg_color='transparent')
            header.pack(fill='x',padx=6,pady=(12,4))
            q.Label(header,text=f'{title}  ({count})',font=('Arial',20,'bold')).pack(side='left',padx=4)
            q.Button(header,text=add_label,command=add_command,height=38,width=150,fg_color=theme.SUCCESS).pack(side='right',padx=4)
            grid=q.Frame(p,fg_color='transparent'); grid.pack(fill='x',padx=6,pady=(0,12))
            cards=[]; layout=[0]
            def reflow(event=None):
                cols=max(1,min(3,grid.winfo_width()//278))
                if layout[0]==cols: return
                layout[0]=cols
                for col in range(3): grid.grid_columnconfigure(col,weight=1 if col<cols else 0,uniform='armatur' if col<cols else '')
                for i,card in enumerate(cards):
                    card.grid(row=i//cols,column=i%cols,sticky='nsew',padx=5,pady=5)
            def add_card():
                card=q.Frame(grid,fg_color=theme.PANEL,corner_radius=10,border_width=1,border_color=theme.BORDER)
                cards.append(card); return card
            def finish():
                if not cards: q.Label(grid,text='Ingen armaturer lagt til',text_color=theme.MUTED).pack(anchor='w',padx=10,pady=8)
                else:
                    grid.bind('<Configure>',reflow,add='+'); reflow()
            return add_card,finish
        add,finish=section('DMX-armaturer',len(fixtures),'+ Legg til DMX',lambda:self.fixture_editor())
        for i,f in enumerate(fixtures):
            card=add()
            q.Label(card,text=f['name'],font=('Arial',18,'bold'),anchor='w',wraplength=235).pack(fill='x',padx=12,pady=(12,2))
            q.Label(card,text=f['model'],text_color=theme.MUTED,wraplength=235,justify='left').pack(anchor='w',padx=12)
            count=len(self.data['models'][f['model']]); end=f['address']+count-1
            q.Label(card,text=f"Univers {f['universe']}  ·  DMX {f['address']:03}–{end:03}",font=('Arial',14,'bold')).pack(anchor='w',padx=12,pady=(5,0))
            q.Label(card,text=f'{count} kanaler',text_color=theme.MUTED).pack(anchor='w',padx=12,pady=(0,6))
            actions=q.Frame(card,fg_color='transparent'); actions.pack(fill='x',padx=10,pady=(2,10))
            q.Button(actions,text='Rediger',command=lambda i=i:self.fixture_editor(i),height=36,width=90).pack(side='left',fill='x',expand=True,padx=(0,3))
            q.Button(actions,text='Synlighet',command=lambda i=i:self.visibility_editor(i),height=36,width=90,fg_color=theme.BUTTON).pack(side='left',fill='x',expand=True,padx=(3,0))
        finish()
        add,finish=section('WLED-armaturer',len(devices),'+ Legg til WLED',self.wled_editor)
        for device in devices:
            card=add()
            q.Label(card,text=device['name'],font=('Arial',18,'bold'),anchor='w',wraplength=235).pack(fill='x',padx=12,pady=(12,2))
            q.Label(card,text=device['host'],text_color=theme.MUTED,wraplength=235).pack(anchor='w',padx=12)
            q.Label(card,text='MAC: '+format_mac(device.get('mac')),text_color=theme.MUTED,font=('Arial',12)).pack(anchor='w',padx=12)
            status=q.Label(card,text='Kobler til …',font=('Arial',14,'bold'),wraplength=235,justify='left')
            status.pack(anchor='w',padx=12,pady=(6,0))
            detail=q.Label(card,text='',font=('Arial',12),text_color=theme.MUTED,wraplength=235,justify='left')
            detail.pack(anchor='w',padx=12,pady=(0,6))
            self.btn(card,'Rediger / bekreft MAC' if not device.get('mac') else 'Rediger',lambda ident=device['id']:self.wled_editor(ident),height=36)
            def update(device=device,status=status,detail=detail,cache=[None]):
                info=self.wled_workers[wled_key(device)].status()
                seen=info.get('observed_mac'); state=info.get('state')
                if info.get('identity')=='mismatch':
                    desc='Funnet: '+format_mac(seen)
                elif not device.get('mac') and seen:
                    desc='Funnet: '+format_mac(seen)
                    if info.get('device_name'): desc+=' · '+info['device_name']
                elif state is not None:
                    desc=f"{len(state.get('seg',[]))} segmenter"
                else: desc=''
                value=(info['message'],self.wled_status_color(info),desc)
                if value!=cache[0]:
                    status.configure(text=value[0],text_color=value[1]); detail.configure(text=value[2]); cache[0]=value
            self.wled_card_updates.append(update); update()
        finish()


    def wled_editor(self,ident=None):
        if not self.require_dev(): return
        device=next((d for d in self.data.get('wled_devices',[]) if d['id']==ident),{})
        p=self.page('Rediger WLED-armatur' if device else 'Legg til WLED-armatur')
        overview=host_overview(p,WLEDOverview,references(self.data,device.get('id')))
        name=self.entry(p,'Navn',device.get('name',''))
        host=self.entry(p,'IP-adresse eller vertsnavn',device.get('host',''))
        mac=self.entry(p,'Forventet MAC-adresse',format_mac(device['mac']) if device.get('mac') else '')
        def refresh_overview(*_):
            worker=self.wled_workers.get(wled_key(device)) if device else None
            overview.set_details(name.get(),host.get(),mac.get(),device,worker.status() if worker is not None else {})
        for field in (name,host,mac):field.textChanged.connect(refresh_overview)
        refresh_overview()
        q.Label(p,text='MAC identifiserer den fysiske ESP32-en. Behold MAC når IP-adressen endres. Uten bekreftet MAC sendes ingen lyskommandoer.',wraplength=480,justify='left').pack(anchor='w',padx=8,pady=6)
        if device:
            key=wled_key(device); worker=self.wled_workers[key]
            ident_box=q.Frame(p,fg_color=theme.PANEL); ident_box.pack(fill='x',padx=8,pady=8)
            q.Label(ident_box,text='Enhet funnet på lagret adresse',font=('Arial',16,'bold')).pack(anchor='w',padx=10,pady=(8,2))
            detected=q.Label(ident_box,text='',wraplength=480,justify='left'); detected.pack(anchor='w',padx=10,pady=4)
            def use_detected():
                try:
                    if normalize_host(host.get())!=device['host']:
                        raise ValueError('Lagre den nye IP-adressen først, eller skriv inn kjent MAC manuelt.')
                    info=worker.status(); observed=info.get('observed_mac')
                    if not observed: raise ValueError('Ingen MAC funnet på den lagrede adressen ennå.')
                    mac.delete(0,'end'); mac.insert(0,format_mac(observed))
                except Exception as e: self.error(e)
            use_button=self.btn(ident_box,'Bruk funnet MAC',use_detected,fg_color=theme.BUTTON)
            cache=[None]
            def update():
                info=worker.status(); seen=info.get('observed_mac')
                overview.set_details(name.get(),host.get(),mac.get(),device,info)
                msg=info['message']
                if seen:
                    msg+='\n'+(info.get('device_name') or 'WLED')+' · '+format_mac(seen)
                value=(msg,self.wled_status_color(info),bool(seen))
                if value!=cache[0]:
                    detected.configure(text=value[0],text_color=value[1]); use_button.configure(state='normal' if value[2] else 'disabled'); cache[0]=value
            self.wled_card_updates.append(update); update()
        else:
            q.Label(p,text='Du kan lagre uten MAC og bekrefte enheten etter at den er funnet. Kontroller at det er riktig ESP32 før du godkjenner den.',wraplength=480,justify='left').pack(anchor='w',padx=8,pady=6)
        def save():
            try:
                n=name.get().strip()
                if not n: raise ValueError('Oppgi navn')
                addr=normalize_host(host.get()); expected=normalize_mac(mac.get()) if mac.get().strip() else None
                previous=device.get('mac')
                if expected!=previous:
                    if previous:
                        question='Å endre eller fjerne MAC innebærer at dette armaturet kan knyttes til en annen fysisk enhet. Eksisterende scener og makroer beholder armatur-ID-en. Fortsette?'
                    else:
                        question=f'Bekreft at {format_mac(expected)} tilhører riktig ESP32 ({n}). Sammenlign med MAC-adressen i WLED eller ruteren før du godkjenner.'
                    if not messagebox.askyesno('Bekreft fysisk WLED-enhet',question,parent=self): return
                d=copy.deepcopy(self.data); devices=d.setdefault('wled_devices',[])
                new=dict(id=ident or uuid.uuid4().hex,name=n,host=addr)
                if expected: new['mac']=expected
                if device: devices[devices.index(device)]=new
                else: devices.append(new)
                self.stop_sequence_takeover(); self.stop_playback(restore=True); self.release_flashes()
                self.save(d,reset=False); self.fixtures()
            except Exception as e: self.error(e)
        self.btn(p,'Lagre WLED-armatur',save,fg_color=theme.SUCCESS)
        if device:
            def delete():
                if not messagebox.askyesno('Slett WLED-armatur','Fjerne armaturet fra ELC+? WLED-enheten beholder sitt siste lysoppsett.',parent=self): return
                d=copy.deepcopy(self.data); d['wled_devices']=[x for x in d['wled_devices'] if x['id']!=ident]
                try:
                    self.stop_sequence_takeover(); self.stop_playback(restore=True); self.release_flashes()
                    self.save(d,reset=False); self.fixtures()
                except Exception as e: self.error(e)
            self.btn(p,'Slett WLED-armatur',delete,fg_color=theme.DANGER)


    def fixture_editor(self,i=None,duplicate=False):
        if not self.require_dev(): return
        if not self.data['models']:return self.model_editor()
        f=self.data['fixtures'][i] if i is not None else {}
        p=self.page('Legg til armatur' if i is None else 'Rediger armatur')
        edited_id=f.get('id') if not duplicate else None
        overview=host_overview(p,DMXOverview,references(self.data,edited_id))
        n=self.entry(p,'Navn',(f.get('name','')+' kopi') if duplicate else f.get('name',''))
        m=q.OptionMenu(p,values=list(self.data['models'])); m.set(f.get('model',next(iter(self.data['models'])))); m.pack(fill='x',padx=8)
        u=self.entry(p,'Univers (1–8)',f.get('universe',1)); a=self.entry(p,'Startadresse (1–512)',f.get('address',1)); inv=[]
        def refresh_overview(*_):
            overview.update_draft(draft_dmx(self.data,n.get(),m.get(),u.get(),a.get(),i if not duplicate else None))
        for field in (n,u,a):field.textChanged.connect(refresh_overview)
        m.currentTextChanged.connect(refresh_overview)
        refresh_overview()
        for axis in ['pan','tilt']:
            v=q.BoolVar(value=f.get('invert_'+axis,False)); q.CheckBox(p,text='Inverter '+axis,variable=v).pack(anchor='w',pady=5); inv.append(v)
        def save():
            try:
                assert n.get().strip(),'Navn mangler'; d=json.loads(json.dumps(self.data)); new=dict(id=uuid.uuid4().hex if i is None or duplicate else f['id'],name=n.get().strip(),model=m.get(),universe=int(u.get()),address=int(a.get()),invert_pan=inv[0].get(),invert_tilt=inv[1].get());
                if f.get('model')==m.get():
                    for key in ('visibility','display_order'):
                        if key in f: new[key]=copy.deepcopy(f[key])
                if i is None or duplicate:d['fixtures'].append(new)
                else:d['fixtures'][i]=new
                self.save(d); self.fixtures()
            except Exception as e:self.error(e)
        self.btn(p,'Lagre armatur',save)
        if i is not None and not duplicate:
            self.btn(p,'Synlighet og rekkefølge',lambda:self.visibility_editor(i))
            self.btn(p,'Dupliser armatur',lambda:self.fixture_editor(i,True))
            def delete():
                if not self.require_dev(): return
                d=json.loads(json.dumps(self.data)); d['fixtures'].pop(i); self.save(d); self.fixtures()
            self.btn(p,'Slett armatur',delete,fg_color=theme.DANGER)


    def visibility_editor(self,i):
        if not self.require_dev(): return
        f=self.data['fixtures'][i]; p=self.page('Synlighet – '+f['name']); model=self.data['models'][f['model']]
        items={k:(label,default) for k,label,default in display_items(model)}
        order=[k for k in f.get('display_order',[]) if k in items]; order += [k for k in items if k not in order]
        values={k:f.get('visibility',{}).get(k,'Arv fra modell') for k in items}
        area=q.Frame(p); area.pack(fill='x')
        def render():
            for w in area.winfo_children(): w.destroy()
            for k in order:
                row=q.Frame(area); row.pack(fill='x',pady=3)
                label,default=items[k]; q.Label(row,text=label+' ('+default+')').pack(side='left',padx=6)
                opt=q.OptionMenu(row,values=['Arv fra modell']+VIS+[g['name'] for g in self.data.get('model_groups',{}).get(f['model'],[])],command=lambda v,k=k:values.__setitem__(k,v)); opt.set(values[k]); opt.pack(side='right',padx=4)
                for text,delta in [('↓',1),('↑',-1)]:
                    q.Button(row,text=text,width=32,command=lambda k=k,d=delta:move(k,d)).pack(side='right',padx=2)
        def move(k,d):
            a=order.index(k); b=a+d
            if 0<=b<len(order): order[a],order[b]=order[b],order[a]; render()
        def save():
            if not self.require_dev(): return
            d=copy.deepcopy(self.data); target=d['fixtures'][i]; target['visibility']={k:v for k,v in values.items() if v!='Arv fra modell'}; target['display_order']=order
            try: self.save(d,reset=False); self.fixtures()
            except Exception as e: self.error(e)
        render(); self.btn(p,'Lagre visning',save)


