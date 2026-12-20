"""Native Qt ELC+ pages."""
import theme
from storage import *
from ui import widgets as q
from ui.widgets import messagebox, colorchooser, filedialog


class MacroPages:
    def presets_page(self):
        if not self.require_dev(): return
        p=self.page('Makroer')
        q.Label(p,text='Endrer bare valgte DMX-kanaler, bevegelsesparametere og WLED-innstillinger.').pack(pady=8)
        if self.dev_mode: self.btn(p,'+ Ny makro',self.preset_editor)
        add_card=self.compact_grid(p)
        for ident,item in self.data['presets'].items():
            card=add_card()
            self.btn(card,item['name'] if len(item['name'])<=22 else item['name'][:21]+'…',lambda ident=ident:self.activate_preset(ident),width=190,height=52,font=('Arial',15,'bold'))
            q.Label(card,text=f"{len(item['targets'])} armaturer").pack()
            if self.dev_mode: self.btn(card,'Rediger',lambda ident=ident:self.preset_editor(ident))


    def wled_preset_fields(self,p,old):
        # Shared editor layout: checkbox for each parameter, with its own value.
        rows=[]; retained=[]
        for device in self.data.get('wled_devices',[]):
            fid=device['id']; key=wled_key(device)
            saved_target=old.get('targets',{}).get(fid,{})
            saved=saved_target.get('values',{}) if saved_target.get('type')=='wled' else {}
            box=self.fold_section(p,('preset-wled',fid),device['name']+' · WLED',bool(saved))
            state=self.states.get(key)
            if not device.get('mac') or state is None or 'seg' not in state:
                q.Label(box,text='Bekreft MAC og koble til WLED. Åpne deretter editoren på nytt for å velge verdier.',wraplength=450,justify='left').pack(anchor='w',padx=8,pady=5)
                if saved:
                    keep=q.BoolVar(value=True)
                    q.CheckBox(box,text='Behold tidligere lagrede WLED-verdier',variable=keep).pack(anchor='w',padx=8,pady=5)
                    retained.append((fid,keep,copy.deepcopy(saved_target)))
                continue
            info=self.wled_workers[key].status()
            available=set()
            def add(parent,path,label,default,kind='int',lo=0,names=None):
                available.add(path)
                value=saved.get(path,default)
                row=q.Frame(parent); row.pack(fill='x',pady=2)
                enabled=q.BoolVar(value=path in saved)
                q.CheckBox(row,text=label,variable=enabled).pack(side='left',padx=5)
                if kind=='bool':
                    entry=q.OptionMenu(row,values=['På','Av'],width=140)
                    entry.set('På' if value else 'Av'); entry.pack(side='right',padx=5)
                    read=lambda:entry.get()=='På'
                elif kind=='choice' and names:
                    opts={f'{j}: {n}':j for j,n in enumerate(names) if isinstance(n,str) and n not in ('RSVD','-','')}
                    if value not in opts.values(): opts[f'{value}: Lagret verdi']=value
                    entry=q.OptionMenu(row,values=list(opts),width=200)
                    entry.set(next(n for n,v in opts.items() if v==value)); entry.pack(side='right',padx=5)
                    read=lambda:opts[entry.get()]
                elif kind=='color':
                    entry=q.Entry(row,width=120); entry.insert(0,'#'+''.join(f'{v:02X}' for v in value)); entry.pack(side='right',padx=5)
                    def read():
                        h=entry.get().strip().lstrip('#')
                        if len(h) not in (6,8): raise ValueError('Farge må være #RRGGBB eller #RRGGBBWW')
                        return [int(h[i:i+2],16) for i in range(0,len(h),2)]
                    def pick():
                        try: rgb=read()
                        except ValueError: rgb=list(default)
                        _,chosen=colorchooser.askcolor(color='#%02x%02x%02x'%tuple(rgb[:3]),parent=self,title='Velg makrofarge')
                        if chosen:
                            entry.delete(0,'end'); entry.insert(0,chosen.upper()+(''.join(f'{v:02X}' for v in rgb[3:]))); enabled.set(True)
                    q.Button(row,text='Velg farge',width=85,command=pick).pack(side='right',padx=4)
                else:
                    entry=q.Entry(row,width=90); entry.insert(0,str(value)); entry.pack(side='right',padx=5)
                    def read():
                        v=int(entry.get())
                        if not lo<=v<=255: raise ValueError(f'{label}: må være {lo}–255')
                        return v
                rows.append((fid,path,enabled,read))
            add(box,'on','WLED av/på',state['on'],'bool')
            add(box,'bri','Total lysstyrke',state['bri'],lo=1)
            for segment in state['seg']:
                sid=str(segment['id']); prefix='seg:'+sid+':'
                sub=self.fold_section(box,('preset-wled-segment',fid,sid),wled_segment_label(sid,info),len(state['seg'])==1 or any(k.startswith(prefix) for k in saved))
                add(sub,prefix+'on','Segment av/på',segment['on'],'bool')
                add(sub,prefix+'bri','Segmentlysstyrke',segment['bri'],lo=1)
                for i,co in enumerate(segment['col']):
                    add(sub,prefix+'col:'+str(i),'Farge '+str(i+1),co,'color')
                add(sub,prefix+'fx','Effekt',segment['fx'],'choice',names=info['effects'])
                add(sub,prefix+'pal','Fargepalett',segment['pal'],'choice',names=info['palettes'])
                add(sub,prefix+'sx','Hastighet',segment['sx'])
                add(sub,prefix+'ix','Intensitet',segment['ix'])
            missing=set(saved)-available
            if missing:
                q.Label(box,text='Lagrede verdier for segmenter som ikke lenger finnes, fjernes når du lagrer.',wraplength=450,text_color=theme.WARNING_TEXT).pack(anchor='w',padx=8,pady=4)
        return rows,retained


    def preset_editor(self,ident=None):
        if not self.require_dev(): return
        old=self.data['presets'].get(ident,{})
        p=self.page('Rediger makro')
        name=self.entry(p,'Navn',old.get('name',''))
        q.Label(p,text='Huk av bare verdiene som skal endres. Verdiene kan redigeres før lagring.').pack()
        rows=[]
        for i,f in enumerate(self.data['fixtures']):
            model=self.data['models'][f['model']]
            saved=old.get('targets',{}).get(f['id'],{})
            st=self.fixture_state(i)
            box=self.fold_section(p,('preset',f['id']),f"{f['name']} · {f['model']}")
            if saved and not preset_model_compatible(saved,model):
                q.Label(box,text='Armaturmodellen er endret. '+('Velg kanalene på nytt.' if saved.get('model_review_required') else 'Kontroller kanalene og verdiene før lagring.'),text_color=theme.WARNING_TEXT,wraplength=460).pack(anchor='w',padx=8,pady=4)
                if saved.get('model_review_required'): saved={}
            fields=[]
            for j,c in enumerate(model):
                if c['role'] in ('Pan','Pan Fine','Tilt','Tilt Fine','Ubrukt'): continue
                labels=', '.join(x.get('label','') for x in controls(c) if x.get('label'))
                fields.append(('channel',str(j),f"Kanal {j+1}: {channel_name(c)} {labels}",st['values'].get(j,0 if not st['active'] else c['off']),0,255))
            a=axes(model)
            for k,label,lo,hi in PARAMS:
                if (k in ('pan','width') and 'Pan' in a) or (k in ('tilt','height') and 'Tilt' in a) or (k=='speed' and a):
                    fields.append(('param',k,label,st[k],lo,hi))
            if a: fields.append(('param','pattern','Effekt',st['pattern'],None,None))
            for kind,key in EFFECT_KEYS.items():
                fields.append(('param',key,kind+'seffekt',st.get(key),None,None))
            for kind,key,label,default,lo,hi in fields:
                values=saved.get(kind,{})
                row=q.Frame(box); row.pack(fill='x',pady=2)
                enabled=q.BoolVar(value=key in values)
                q.CheckBox(row,text=label,variable=enabled).pack(side='left',padx=5)
                if key in EFFECT_KEYS.values():
                    opts=self.effect_options(model,next(k for k,v in EFFECT_KEYS.items() if v==key),values.get(key,default)); e=q.OptionMenu(row,values=list(opts)); e.set(next((n for n,v in opts.items() if v==values.get(key,default)),next(iter(opts)))); e.effect_options=opts
                elif key=='pattern':
                    e=q.OptionMenu(row,values=patterns(model)); e.set(values.get(key,default))
                else:
                    e=q.Entry(row,width=90); e.insert(0,str(values.get(key,default)))
                e.pack(side='right',padx=5)
                rows.append((f,model,kind,key,enabled,e,lo,hi))
        wled_rows,retained_wled=self.wled_preset_fields(p,old)
        def save():
            try:
                n=name.get().strip()
                if not n: raise ValueError('Oppgi navn')
                targets={}
                for f,model,kind,key,enabled,e,lo,hi in rows:
                    if not enabled.get(): continue
                    if key in EFFECT_KEYS.values(): v=copy.deepcopy(e.effect_options[e.get()])
                    elif key=='pattern': v=e.get()
                    else:
                        v=float(e.get().replace(',','.')) if key=='speed' or (kind=='param' and key in ('pan','tilt') and any(c['role']==key.capitalize()+' Fine' for c in model)) else int(e.get())
                        if not math.isfinite(v) or not lo<=v<=hi: raise ValueError(f'Ugyldig verdi: {f["name"]} / {key}')
                    target=targets.setdefault(f['id'],dict(model=electrical_model(model),channel={},param={}))
                    target[kind][key]=v
                for fid,path,enabled,read in wled_rows:
                    if enabled.get():
                        targets.setdefault(fid,dict(type='wled',values={} ))['values'][path]=read()
                for fid,keep,saved_target in retained_wled:
                    if keep.get(): targets[fid]=saved_target
                # Validate new values against the current known state. Existing offline targets
                # may be retained without changing any of their saved parameters.
                for device in self.data.get('wled_devices',[]):
                    target=targets.get(device['id']); state=self.states.get(wled_key(device))
                    if target and state is not None and 'seg' in state:
                        apply_wled_values(state,target['values'])
                if not targets: raise ValueError('Velg minst én verdi')
                d=copy.deepcopy(self.data); d['presets'][ident or uuid.uuid4().hex]=dict(name=n,targets=targets)
                self.save(d,reset=False); self.presets_page()
            except Exception as e: self.error(e)
        self.btn(p,'Lagre makro',save)
        if ident:
            def delete():
                if any(b.get('preset')==ident or any(step.get('preset')==ident for step in b.get('steps',[])) for b in self.data['show_buttons']): return self.error('Makro brukes av en showknapp. Fjern koblingen først.')
                if not messagebox.askyesno('Slett makro','Slette makro?',parent=self): return
                d=copy.deepcopy(self.data); del d['presets'][ident]; self.save(d,reset=False); self.presets_page()
            self.btn(p,'Slett makro',delete,fg_color=theme.DANGER)


    def preset_button_editor(self,index=None):
        if not self.require_dev(): return
        presets=self.data['presets']
        if not presets: return self.error('Opprett minst én makro først')
        b=self.data['show_buttons'][index] if index is not None else {}
        p=self.page('Rediger makroknapp')
        name=self.entry(p,'Knappnavn',b.get('name',''))
        color=self.entry(p,'Knappfarge (hex)',b.get('color',theme.BUTTON))
        options={f"{i+1}. {v['name']}":k for i,(k,v) in enumerate(presets.items())}
        opt=q.OptionMenu(p,values=list(options)); opt.pack(fill='x',padx=8)
        opt.set(next((n for n,k in options.items() if k==b.get('preset')),next(iter(options))))
        q.Label(p,text='Knappetype').pack(anchor='w',padx=8)
        mode=q.OptionMenu(p,values=['Trigger','Flash']); mode.set(b.get('mode','Trigger')); mode.pack(fill='x',padx=8)
        q.Label(p,text='Takeover-level (kun Flash)').pack(anchor='w',padx=8)
        level=q.OptionMenu(p,values=['0','1','2','3','4']); level.set(str(b.get('takeover',0))); level.pack(fill='x',padx=8)
        api_enabled,api_name,web_enabled=self.api_button_fields(p,b)
        def save():
            try:
                n=name.get().strip(); col=color.get().strip()
                if not n or len(col)!=7 or not col.startswith('#'): raise ValueError('Oppgi navn og hex-farge')
                int(col[1:],16)
                d=copy.deepcopy(self.data); item=dict(name=n,color=col,preset=options[opt.get()],mode=mode.get(),takeover=int(level.get()) if mode.get()=='Flash' else 0)
                self.set_api_button_fields(item,index,api_enabled,api_name,web_enabled)
                if index is None: d['show_buttons'].append(item)
                else: d['show_buttons'][index]=item
                self.save(d,reset=False); self.scenes_page()
            except Exception as e: self.error(e)
        self.btn(p,'Lagre knapp',save)
        if index is not None:
            def delete():
                if not messagebox.askyesno('Slett','Slette makroknappen?',parent=self): return
                d=copy.deepcopy(self.data); d['show_buttons'].pop(index); self.save(d,reset=False); self.scenes_page()
            self.btn(p,'Slett knapp',delete,fg_color=theme.DANGER)


