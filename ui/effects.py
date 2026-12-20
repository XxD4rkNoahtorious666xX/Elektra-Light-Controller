"""Native Qt ELC+ pages."""
import theme
from decimal import Decimal, InvalidOperation
from storage import *
from ui import widgets as q
from ui.widgets import messagebox, colorchooser, filedialog


def parse_effect_points(text):
    """Read the editor's 0–255 scale without changing the stored 0–1 schema."""
    try:
        values=[Decimal(part.strip().replace(',','.')) for part in text.split(';')]
    except InvalidOperation:
        raise ValueError('Punkter må være tall fra 0 til 255, skilt med semikolon.') from None
    if not values or any(not v.is_finite() or not 0<=v<=255 for v in values):
        raise ValueError('Punkter må være mellom 0 og 255.')
    return values


def normalized_effect_points(values):
    return [float(Decimal(v)/255) for v in values]


def format_point_values(values):
    def format_value(v):
        text=format(Decimal(v),'f')
        return text.rstrip('0').rstrip('.') if '.' in text else text
    return ';'.join(format_value(v) for v in values)


def effect_points_text(points):
    # Use decimal conversion so opening/saving a legacy effect preserves its
    # original normalized floats, including fractional DMX-scale positions.
    def display_value(value):
        scaled=Decimal(str(value))*255
        if not scaled.is_finite(): return scaled
        for places in range(17):
            candidate=Decimal(format(scaled,f'.{places}f'))
            if float(candidate/255)==float(value):
                return candidate
        return scaled
    return format_point_values(display_value(v) for v in points)


class EffectPages:
    def effects_page(self,kind):
        if not self.require_dev(): return
        p=self.page('Bevegelseseffekter' if kind=='Bevegelse' else 'Lyseffekter')
        if not hasattr(self,'effect_library_query'): self.effect_library_query={}
        search=q.Entry(p,placeholder_text='Søk etter effekt, modell eller kanal ...',height=38)
        search.pack(fill='x',padx=8,pady=(0,8))
        previous=self.effect_library_query.get(kind,'')
        if previous: search.insert(0,previous)
        area=q.Frame(p,fg_color='transparent'); area.pack(fill='x',padx=4)
        models=self.data['models']
        library={}
        for ident,e in self.data.get('effects',{}).items():
            if e.get('kind')!=kind: continue
            library.setdefault(e.get('model_name') or 'Ukjent modell',[]).append((ident,e))
        wave_labels={'Kurve':'Egendefinert kurve','Trinn':'Egendefinerte trinn'}

        def details(e,model):
            compatible=model is not None and effect_compatible(e,model,kind)
            # Don't label old tracks with new channel names if the model has changed.
            channels=model if compatible else e.get('model',[])
            tracks=e.get('tracks',{})
            names=[]; waves=[]
            for j,track in tracks.items():
                try:
                    index=int(j)
                    if not 0<=index<len(channels): raise IndexError()
                    names.append(f'{index+1}: {channel_name(channels[index])}')
                except (ValueError,TypeError,IndexError,KeyError,AttributeError):
                    names.append('Kanal '+str(j))
                wave=track.get('wave','Ukjent') if isinstance(track,dict) else 'Ukjent'
                name=wave_labels.get(wave,wave)
                if name not in waves: waves.append(name)
            for pending in e.get('review_tracks',[]):
                names.append(pending.get('label','Ukjent kanal')+' (velg på nytt)')
                wave=pending.get('track',{}).get('wave','Ukjent')
                name=wave_labels.get(wave,wave)
                if name not in waves: waves.append(name)
            return compatible,names,waves

        def render(event=None):
            # Rebuild only the effect list, leaving focus and the search text untouched.
            for child in area.winfo_children(): child.destroy()
            query=search.get().strip().casefold()
            self.effect_library_query[kind]=search.get()
            shown=0
            for model_name in sorted(set(models)|set(library), key=str.casefold):
                model=models.get(model_name)
                can_create=model is not None and any(self.effect_channel_allowed(c,kind) for c in model)
                all_effects=sorted(library.get(model_name,[]),key=lambda pair:pair[1].get('name','').casefold())
                if not can_create and not all_effects: continue
                model_match=not query or query in model_name.casefold()
                effects=[]
                for ident,e in all_effects:
                    compatible,names,waves=details(e,model)
                    if model_match or query in ' '.join([e.get('name',''),*names,*waves]).casefold():
                        effects.append((ident,e,compatible,names,waves))
                if not model_match and not effects: continue
                shown+=1
                shell=q.Frame(area,fg_color=theme.PANEL_ALT,corner_radius=10)
                shell.pack(fill='x',padx=4,pady=6)
                header=q.Frame(shell,fg_color='transparent'); header.pack(fill='x',padx=8,pady=8)
                key=('effect-library',kind,model_name)
                if not hasattr(self,'seen_sections'): self.seen_sections=set()
                if key not in self.seen_sections:
                    self.seen_sections.add(key); self.expanded_sections.add(key)
                body=q.Frame(shell,fg_color='transparent')
                expanded=[bool(query) or key in self.expanded_sections]
                populated=[False]
                count=f'{len(effects)}/{len(all_effects)}' if query and len(effects)!=len(all_effects) else str(len(all_effects))
                heading=f'{model_name}  ·  {count} '+('effekt' if len(all_effects)==1 else 'effekter')
                if can_create:
                    q.Button(header,text='+ Ny effekt',height=36,width=110,fg_color=theme.SUCCESS,
                                  command=lambda name=model_name:self.effect_editor(kind,name)).pack(side='right',padx=(8,0))
                toggle=q.Button(header,text='',anchor='w',font=('Arial',16,'bold'),height=36,fg_color=theme.BUTTON)
                toggle.pack(side='left',fill='x',expand=True)

                def populate(body=body,effects=effects,model=model,model_name=model_name,done=populated):
                    if done[0]: return
                    done[0]=True
                    if model is None:
                        q.Label(body,text='Armaturmodellen mangler. Velg en annen modell for å gjenopprette de lagrede kurvene.',
                                     text_color=theme.WARNING_TEXT,wraplength=490,justify='left').pack(anchor='w',padx=10,pady=4)
                    if not effects:
                        q.Label(body,text='Ingen lagrede effekter' if not query else 'Ingen effekter samsvarer med søket',
                                     text_color=theme.MUTED).pack(anchor='w',padx=10,pady=8)
                        return
                    grid=q.Frame(body,fg_color='transparent'); grid.pack(fill='x',padx=4,pady=(0,5))
                    cards=[]
                    for ident,e,compatible,names,waves in effects:
                        card=q.Frame(grid,fg_color=theme.PANEL,corner_radius=9,border_width=1,border_color=theme.BORDER)
                        cards.append(card)
                        q.Label(card,text=e.get('name','Uten navn'),font=('Arial',17,'bold'),anchor='w',wraplength=210,justify='left').pack(fill='x',padx=12,pady=(10,3))
                        q.Label(card,text=f'{len(names)} '+('kanal' if len(names)==1 else 'kanaler'),text_color=theme.MUTED).pack(anchor='w',padx=12)
                        listed=', '.join(names[:4])
                        if len(names)>4: listed+=f' +{len(names)-4}'
                        q.Label(card,text=listed or 'Ingen kanaler',wraplength=210,justify='left',anchor='w').pack(fill='x',padx=12,pady=(2,4))
                        q.Label(card,text=' · '.join(waves[:3])+ (f' +{len(waves)-3}' if len(waves)>3 else '') if waves else 'Ingen kurveform',
                                     text_color=theme.MUTED,wraplength=210,justify='left',anchor='w').pack(fill='x',padx=12,pady=(0,6))
                        if not compatible:
                            q.Label(card,text='Modellen er endret' if model is not None else 'Modellen mangler',text_color=theme.WARNING_TEXT,wraplength=210).pack(anchor='w',padx=12,pady=(0,4))
                        q.Button(card,text='Rediger' if compatible else 'Gjenopprett / rediger',height=34,
                                      command=lambda ident=ident,name=model_name:self.effect_editor(kind,name,ident)).pack(side='bottom',fill='x',padx=10,pady=(4,10))
                    cols_before=[0]
                    def reflow(event=None):
                        cols=max(1,min(3,grid.winfo_width()//260))
                        if cols==cols_before[0]: return
                        cols_before[0]=cols
                        for col in range(3): grid.grid_columnconfigure(col,weight=1 if col<cols else 0,uniform='effect' if col<cols else '')
                        for i,card in enumerate(cards):
                            card.grid(row=i//cols,column=i%cols,sticky='nsew',padx=4,pady=4)
                    grid.bind('<Configure>',reflow,add='+'); reflow()

                def refresh(body=body,toggle=toggle,heading=heading,expanded=expanded,populate=populate):
                    toggle.configure(text=('▼  ' if expanded[0] else '▶  ')+heading)
                    if expanded[0]:
                        body.pack(fill='x',padx=8,pady=(0,5)); populate()
                    else: body.pack_forget()
                def flip(expanded=expanded,key=key,refresh=refresh):
                    expanded[0]=not expanded[0]
                    if not query:
                        if expanded[0]: self.expanded_sections.add(key)
                        else: self.expanded_sections.discard(key)
                    refresh()
                toggle.configure(command=flip); refresh()
            if not shown:
                msg='Ingen treff' if query else ('Ingen armaturmodeller med kanaler for denne effekttypen.' if models else 'Opprett en armaturmodell før du lager effekter.')
                q.Label(area,text=msg,text_color=theme.MUTED,wraplength=500).pack(anchor='w',padx=10,pady=16)
        search.bind('<KeyRelease>',render)
        render()


    def effect_recovery_page(self,kind,model_name,ident,old):
        model=self.data['models'][model_name]
        kept,pending=effect_review_data(old,model,kind)
        p=self.page('Gjenopprett '+kind.lower()+'seffekt')
        self.btn(p,'‹ Tilbake til effekter',lambda:self.effects_page(kind),fg_color=theme.BUTTON)
        q.Label(p,text=old.get('name','Effekt'),font=('Arial',22,'bold')).pack(anchor='w',padx=8,pady=8)
        q.Label(p,text='De lagrede kurvene er beholdt. Velg den nye kanalen for hver uavklart kurve, eller fjern den eksplisitt. '+str(len(kept))+' kompatible kurver beholdes automatisk.',
                     wraplength=620,justify='left').pack(anchor='w',padx=8,pady=5)
        options={f'Kanal {j+1}: {channel_name(c)}':str(j) for j,c in enumerate(model) if effect_channel_allowed(c,kind) and str(j) not in kept}
        choices=['Velg kanal …','Fjern denne kurven']+list(options)
        rows=[]
        for entry in pending:
            row=q.Frame(p,fg_color=theme.PANEL); row.pack(fill='x',padx=8,pady=5)
            q.Label(row,text=entry.get('label','Ukjent kanal')+' · '+entry.get('reason','Kontroller kanalen'),wraplength=620,justify='left',text_color=theme.WARNING_TEXT).pack(anchor='w',padx=8,pady=4)
            tr=entry['track']
            q.Label(row,text=f"{tr.get('wave','Kurve')} · {tr.get('lo',0)}–{tr.get('hi',255)} · {tr.get('hz',.2)} Hz · fase {tr.get('phase',0)}°",wraplength=620,justify='left').pack(anchor='w',padx=8)
            opt=q.OptionMenu(row,values=choices); opt.set(choices[0]); opt.pack(fill='x',padx=8,pady=6)
            rows.append((entry,opt))
        def proceed():
            tracks=copy.deepcopy(kept)
            for entry,opt in rows:
                selected=opt.get()
                if selected==choices[0]: return self.error('Velg kanal eller fjern hver uavklart kurve.')
                if selected==choices[1]: continue
                j=options[selected]
                if j in tracks: return self.error('To kurver kan ikke bruke samme kanal. Velg forskjellige kanaler.')
                tracks[j]=copy.deepcopy(entry['track'])
            draft=dict(old,name=old.get('name',''),model_name=model_name,model=electrical_model(model),tracks=tracks)
            draft.pop('model_review_required',None); draft.pop('review_tracks',None)
            self.effect_editor(kind,model_name,ident,draft=draft)
        self.btn(p,'Fortsett til effekteditor',proceed,fg_color=theme.SUCCESS)


    def effect_editor(self,kind,model_name,ident=None,draft=None):
        if not self.require_dev(): return
        old=self.data.get('effects',{}).get(ident,{}) if draft is None else draft
        model=self.data['models'].get(model_name)
        if model is None:
            options=[name for name,m in self.data['models'].items() if any(effect_channel_allowed(c,kind) for c in m)]
            if not options: return self.error('Ingen modeller med kompatible kanaler finnes.')
            p=self.page('Velg armaturmodell'); self.btn(p,'‹ Tilbake til effekter',lambda:self.effects_page(kind))
            q.Label(p,text='Velg ny armaturmodell for «'+old.get('name','Effekt')+'». Kurvene beholdes til du lagrer.',wraplength=560).pack(anchor='w',padx=8,pady=8)
            opt=q.OptionMenu(p,values=options); opt.pack(fill='x',padx=8)
            self.btn(p,'Velg modell',lambda:self.effect_editor(kind,opt.get(),ident),fg_color=theme.SUCCESS)
            return
        if old and draft is None and (not effect_compatible(old,model,kind) or old.get('model_name')!=model_name):
            return self.effect_recovery_page(kind,model_name,ident,old)
        p=self.page('Rediger '+kind.lower()+'seffekt'); self.btn(p,'‹ Tilbake til effekter',lambda:self.effects_page(kind),fg_color=theme.BUTTON); name=self.entry(p,'Navn',old.get('name',''))
        q.Label(p,text='Pan/Tilt: 0–255 tilsvarer -100 til +100 % av bredde/høyde. Andre kanaler: direkte DMX.\nVelg kanal og kurveform. Grafen viser én periode.').pack(anchor='w',padx=8)
        if draft is not None:
            q.Label(p,text='Kontroller kurvene på de nye kanalene. Endringene lagres først når du trykker Lagre effekt.',text_color=theme.WARNING_TEXT,wraplength=550).pack(anchor='w',padx=8,pady=5)
        testbar=q.Frame(p); testbar.pack(fill='x',padx=8,pady=8)
        q.Label(testbar,text='Live-test på fysisk armatur',font=('Arial',16,'bold')).pack(anchor='w',padx=8)
        targets={f"{f['name']} · U{f['universe']} / {f['address']}":i for i,f in enumerate(self.data['fixtures']) if f['model']==model_name}
        target=q.OptionMenu(testbar,values=list(targets) or ['Ingen kompatible armaturer'],command=lambda _:self.stop_effect_test()); target.pack(fill='x',padx=8,pady=4)
        status=q.Label(testbar,text='Test av'); status.pack(anchor='w',padx=8)
        rows=[]
        for j,c in enumerate(model):
            if not self.effect_channel_allowed(c,kind): continue
            tr=old.get('tracks',{}).get(str(j),{})
            rows.append(self.effect_track_editor(p,j,c,tr))
        def read_effect():
                n=name.get().strip(); tracks={}
                for j,on,w,fields,points,inv in rows:
                    if not on.get(): continue
                    lo,hi,hz,phase=[float(x.get().replace(',','.')) for x in fields]
                    pts=normalized_effect_points(parse_effect_points(points.get())) if w.get() in ('Kurve','Trinn') else [0,1]
                    if not all(math.isfinite(x) for x in [lo,hi,hz,phase,*pts]) or not (0<=lo<=hi<=255 and .001<=hz<=20 and 0<=phase<=360 and pts and all(0<=x<=1 for x in pts)): raise ValueError('Ugyldig effektverdi')
                    tracks[str(j)]=dict(wave=w.get(),lo=lo,hi=hi,hz=hz,phase=phase,points=pts,invert=inv.get())
                if not tracks: raise ValueError('Velg minst én kanal')
                return dict(name=n,kind=kind,model_name=model_name,model=electrical_model(model),tracks=tracks)
        def start_test():
            try:
                if self.sequence_takeover is not None: raise ValueError('Stopp Takeover først')
                if target.get() not in targets: raise ValueError('Velg en armatur')
                read_effect()
                self.stop_effect_test()
                self.effect_test=dict(index=targets[target.get()],read=read_effect,status=status,time=0)
                status.configure(text='LIVE-TEST AKTIV',text_color=theme.WARNING_TEXT)
            except Exception as e: self.error(e)
        self.btn(testbar,'Start live-test',start_test,fg_color=theme.SUCCESS)
        self.btn(testbar,'Stopp live-test',self.stop_effect_test,fg_color=theme.DANGER)
        def save():
            try:
                effect=read_effect()
                if not effect['name']: raise ValueError('Oppgi navn')
                d=copy.deepcopy(self.data); d.setdefault('effects',{})[ident or uuid.uuid4().hex]=effect
                self.save(d,reset=False); self.effects_page(kind)
            except Exception as e: self.error(e)
        self.btn(p,'Lagre effekt',save,fg_color=theme.SUCCESS)
        if ident:
            def delete():
                if not messagebox.askyesno('Slett effekt','Slette fra biblioteket? Lagrede scener og makroer beholder sine kopier.',parent=self): return
                d=copy.deepcopy(self.data); del d['effects'][ident]; self.save(d,reset=False); self.effects_page(kind)
            self.btn(p,'Slett effekt',delete,fg_color=theme.DANGER)


    def effect_track_editor(self,p,j,c,tr):
        box=q.Frame(p); box.pack(fill='x',pady=5)
        enabled=q.BoolVar(value=bool(tr))
        check=q.CheckBox(box,text=f"Kanal {j+1}: {channel_name(c)}",variable=enabled); check.pack(anchor='w',padx=8,pady=8)
        panel=q.Frame(box,fg_color='transparent')
        labels={k:k for k in WAVES}; labels.update(Kurve='Egendefinert kurve',Trinn='Egendefinerte trinn')
        reverse={v:k for k,v in labels.items()}; w=q.StringVar(value=tr.get('wave','Sinus'))
        q.Label(panel,text='Kurveform').pack(anchor='w',padx=8)
        menu=q.OptionMenu(panel,values=list(labels.values()),command=lambda v:(w.set(reverse[v]),refresh())); menu.set(labels[w.get()]); menu.pack(fill='x',padx=8)
        hint=q.Label(panel,text=''); hint.pack(anchor='w',padx=8)
        graph=q.Canvas(panel,height=180,bg=theme.PLOT_BACKGROUND,highlightthickness=0); graph.pack(fill='x',padx=8,pady=6)
        settings=q.Frame(panel,fg_color='transparent'); settings.pack(fill='x'); fields=[]
        for k,(key,label,default) in enumerate([('lo','Minimum',0),('hi','Maksimum',255),('hz','Hastighet (Hz)',.2),('phase','Fase (grader)',0)]):
            cell=q.Frame(settings,fg_color='transparent'); cell.grid(row=k//2,column=k%2,sticky='ew'); settings.grid_columnconfigure(k%2,weight=1); fields.append(self.entry(cell,label,tr.get(key,default)))
        inv=q.BoolVar(value=tr.get('invert',False)); q.CheckBox(panel,text='Inverter kurve',variable=inv,command=lambda:refresh()).pack(anchor='w',padx=8,pady=5)
        custom=q.Frame(panel); points=self.entry(custom,'Knutepunkter (0–255, semikolon)',effect_points_text(tr.get('points',[0,1])))
        points.setProperty('effect_points',True)
        points.setToolTip('0 tilsvarer Minimum, 255 tilsvarer Maksimum. Eksempel: 0;128;255;64.')
        q.Label(custom,text='Dra oransje punkter opp/ned (0–255). 0 = Minimum, 255 = Maksimum. Lik tidsavstand.',wraplength=560,justify='left').pack(anchor='w',padx=8)
        def pts():
            return parse_effect_points(points.get())
        def put(v):
            points.setText(format_point_values(v))
        def count(d):
            try: v=pts()
            except ValueError: v=[0,255]
            if d>0: v.append(v[-1])
            elif len(v)>1: v.pop()
            put(v)
        self.btn(custom,'+ Punkt',lambda:count(1)); self.btn(custom,'− Siste punkt',lambda:count(-1))
        def bounds(): return 38,12,max(39,graph.winfo_width()-12),max(13,graph.winfo_height()-25)
        def refresh(*args):
            kind=w.get(); editable=kind in ('Kurve','Trinn')
            hint.configure(text={'Kurve':'Egendefinert · gradvise overganger','Trinn':'Egendefinert · direkte overganger'}.get(kind,'Forhåndsdefinert kurve'))
            if editable:
                if not custom.winfo_manager(): custom.pack(fill='x',padx=8,pady=5)
            else: custom.pack_forget()
            graph.delete('all'); x0,y0,x1,y1=bounds()
            try:
                lo,hi,hz,phase=[float(f.get().replace(',','.')) for f in fields]
                if not (0<=lo<=hi<=255 and .001<=hz<=20 and 0<=phase<=360): raise ValueError()
                v=pts() if editable else [0,255]; track=dict(wave=kind,lo=lo,hi=hi,hz=hz,phase=phase,points=normalized_effect_points(v),invert=inv.get())
                def xy(x,y): return x0+x*(x1-x0),y1-y/255*(y1-y0)
                for n in (0,64,128,192,255):
                    _,y=xy(0,n); graph.create_line(x0,y,x1,y,fill=theme.GRAPH_GRID); graph.create_text(x0-5,y,text=str(n),anchor='e',fill=theme.TEXT)
                graph.create_text(x0,y1+12,text='0 s',anchor='w',fill=theme.TEXT); graph.create_text(x1,y1+12,text=f'{1/hz:.3g} s',anchor='e',fill=theme.TEXT)
                coords=[]
                for i in range(401): coords.extend(xy(i/400,wave_value(track,i/400/hz)))
                graph.create_line(*coords,fill=theme.ACCENT,width=2)
                if editable:
                    for i,n in enumerate(v):
                        x,y=xy(i/len(v),float(n)); graph.create_oval(x-4,y-4,x+4,y+4,fill=theme.WARNING_TEXT,outline='')
                    graph.create_text(x1,y0+7,text='Oransje: kildepunkter før skalering/fase',anchor='ne',fill=theme.WARNING_TEXT)
            except (ValueError,OverflowError,ZeroDivisionError): graph.create_text((x0+x1)/2,(y0+y1)/2,text='Kontroller verdiene',fill=theme.TEXT)
        drag=[None]
        def move(e):
            if drag[0] is None: return
            try: v=pts()
            except ValueError: return
            x0,y0,x1,y1=bounds(); v[drag[0]]=round(255*max(0,min(1,(y1-e.y)/(y1-y0)))); put(v)
        def start(e):
            if w.get() not in ('Kurve','Trinn'): return
            try: v=pts()
            except ValueError: return
            x0,y0,x1,y1=bounds(); drag[0]=max(0,min(len(v)-1,round((e.x-x0)/(x1-x0)*len(v)))); move(e)
        graph.bind('<Button-1>',start); graph.bind('<B1-Motion>',move); graph.bind('<ButtonRelease-1>',lambda e:drag.__setitem__(0,None)); graph.bind('<Configure>',refresh)
        for f in fields: f.bind('<KeyRelease>',refresh)
        points.textChanged.connect(refresh)
        def toggle():
            if enabled.get(): panel.pack(fill='x',padx=4,pady=4); refresh()
            else: panel.pack_forget()
        check.configure(command=toggle); toggle()
        return j,enabled,w,fields,points,inv


