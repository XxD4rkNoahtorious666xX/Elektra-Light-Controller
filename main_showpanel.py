import customtkinter as ctk
import tkinter as tk
from tkinter import messagebox, colorchooser
import json, math, time, random, copy, uuid
from pathlib import Path
import os, sys
from dmx_output import DMXOutput

ROOT=Path(__file__).resolve().parent
if getattr(sys, 'frozen', False):
    ROOT = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'Elektra' / 'Moving Head Control'
    ROOT.mkdir(parents=True, exist_ok=True)
DATA=ROOT/'data.json'
ROLES=['Pan','Pan Fine','Tilt','Tilt Fine','Dimmer','Fargehjul','Gobo','Shutter','Strobe','Motorhastighet','Rød','Grønn','Blå','Hvit','Prisme','Fokus','Zoom','Gobo-rotasjon','Egendefinert','Ubrukt']
PATTERNS=['Statisk','Sirkel','Åttetall','Horisontalt sveip','Vertikalt sveip','Random']

VIS=['Alltid synlig','Sammenleggbar','Skjult']
PARAMS=[('pan','Pan-senter',0,255),('tilt','Tilt-senter',0,255),('width','Bredde',0,127),('height','Høyde',0,127),('speed','Hastighet (Hz)',.02,2)]
def axes(model):
    return {c['role'] for c in model} & {'Pan','Tilt'}

def patterns(model):
    a=axes(model)
    return ['Statisk']+(['Sirkel','Åttetall'] if len(a)==2 else [])+(['Horisontalt sveip'] if 'Pan' in a else [])+(['Vertikalt sveip'] if 'Tilt' in a else [])+(['Random'] if a else [])

def controls(c):
    if 'controls' in c: return c['controls']
    return [dict(c,id='legacy')]

def display_items(model):
    a=axes(model); items=[]
    if a: items=[('preview','Motorvisualisering','Alltid synlig'),('pattern','Effektvalg','Alltid synlig')]
    items += [(k,l,'Sammenleggbar') for k,l,_,_ in PARAMS if (k in ('pan','width') and 'Pan' in a) or (k in ('tilt','height') and 'Tilt' in a) or (k=='speed' and a)]
    for j,c in enumerate(model):
        if c['role'] in ['Pan','Tilt','Pan Fine','Tilt Fine','Ubrukt']: continue
        for ctrl in controls(c):
            if ctrl.get('control')=='Skjult': continue
            key=str(j) if ctrl['id']=='legacy' else str(j)+':'+ctrl['id']
            items.append((key,ctrl.get('label') or c['role']+' · kanal '+str(j+1),ctrl.get('visibility','Alltid synlig' if c['role']=='Dimmer' else 'Sammenleggbar')))
    return items

def electrical_model(model):
    return [{k:c.get(k) for k in ('role','min','max','off')} for c in model]

def validate(models,fixtures):
    used=set()
    for f in fixtures:
        n=len(models[f['model']]); a=f['address']; u=f['universe']
        if not 1<=u<=8 or not 1<=a<=513-n: raise ValueError('Adresse eller univers utenfor området')
        slots={(u,i) for i in range(a,a+n)}
        if used & slots: raise ValueError('Overlappende DMX-adresser')
        used |= slots

def load():
    d=json.loads(DATA.read_text(encoding='utf-8')) if DATA.exists() else {'models':{},'fixtures':[]}
    d.setdefault('show_buttons',[]); d.setdefault('scenes',{}); d.setdefault('model_groups',{})
    for f in d['fixtures']: f.setdefault('id',uuid.uuid4().hex)
    return d

class App(ctk.CTk):
    def __init__(self):
        super().__init__(); self.title('Elektra Moving Head Control'); self.geometry('1200x800'); self.minsize(850,600)
        self.playback=None; self.play_status=None; self.flashes={}; self.dev_mode=False; self.data=load(); self.expanded_sections=set(); self.states={}; self.frames={u:bytearray(512) for u in range(1,9)}; self.selected=set(); self.monitor=None; self.monitor_window=None; self.external_monitor=None; self.external_universe=None; self.last=time.monotonic()
        self.nav=ctk.CTkFrame(self,width=210,fg_color='#20334B'); self.nav.pack(side='left',fill='y',padx=8,pady=8)
        ctk.CTkLabel(self.nav,text='ELEKTRA\nMoving Head Control',font=('Arial',20,'bold')).pack(pady=24,padx=10)
        self.nav_items=ctk.CTkFrame(self.nav,fg_color='transparent'); self.nav_items.pack(fill='x')
        self.rebuild_nav()
        self.btn(self.nav,'SLÅ AV ALT',self.zero,fg_color='#a83232'); self.dmx_status=ctk.CTkLabel(self.nav,text='Kobler til uDMX ...',wraplength=185); self.dmx_status.pack(side='bottom',pady=20)
        self.bind_class('ElektraSliderWheel', '<MouseWheel>', self.scroll_slider_wheel)
        self.bind_class('ElektraSliderWheel', '<Button-4>', self.scroll_slider_wheel)
        self.bind_class('ElektraSliderWheel', '<Button-5>', self.scroll_slider_wheel)
        self.bind_all('<ButtonRelease-1>',self.release_flashes,add='+'); self.bind('<FocusOut>',self.check_flash_focus,add='+'); self.body=ctk.CTkFrame(self); self.body.pack(side='left',fill='both',expand=True,padx=8,pady=8); self.control(); self.after(25,self.tick)

        BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        self.iconbitmap(os.path.join(BASE_DIR, "ElektraLogo-01.ico"))

        self.title('Elektra Moving Head Control')
        self.geometry('1200x800')
        self.minsize(850,600)
        self.dmx_output = DMXOutput(hz=25)
        self.closing = False
        self.protocol('WM_DELETE_WINDOW', self.close_app)
        self.dmx_output.start()

    def close_app(self):
        if self.closing: return
        self.closing = True
        self.stop_playback()
        self.dmx_output.stop()
        self.dmx_status.configure(text='Stopper DMX ...')
        self.wait_for_dmx()

    def wait_for_dmx(self):
        if self.dmx_output.is_alive():
            self.after(50, self.wait_for_dmx)
        else:
            self.destroy()

    
    
    def rebuild_nav(self):
        for w in self.nav_items.winfo_children(): w.destroy()
        items=[('Lysstyring',self.control),('Custom scener',self.scenes_page),('Showpanel',self.show_page)]
        if self.dev_mode:
            ctk.CTkLabel(self.nav_items,text='DEV-MODE',text_color='#ffbd65').pack(pady=4)
            items += [('Armaturer',self.fixtures),('Armaturmodeller',self.models),('DMX Monitor',self.monitor_page)]
        items.append(('Innstillinger',self.settings))
        for name,fn in items: self.btn(self.nav_items,name,fn)
    def toggle_dev(self):
        self.dev_mode=not self.dev_mode
        if not self.dev_mode: self.close_monitor_window()
        self.rebuild_nav(); self.settings()
    def require_dev(self):
        if self.dev_mode: return True
        self.error('Aktiver Dev-mode under Innstillinger først.')
        return False
    def btn(self,p,t,fn,**kw):
        if getattr(self,"large_editor_buttons",False):
            kw.setdefault("height",40); kw.setdefault("font",("Arial",15))
        b=ctk.CTkButton(p,text=t,command=fn,**kw); b.pack(fill='x',padx=8,pady=4); return b
    def page(self,title):
        self.play_status=None
        self.large_editor_buttons=title in ("Armaturmodeller","Armaturer","Opprett armaturmodell","Rediger armaturmodell","Legg til armatur","Rediger armatur"); self.release_flashes(); self.monitor=None; self.previews={}; self.control_refresh=[]
        for w in self.body.winfo_children(): w.destroy()
        ctk.CTkLabel(self.body,text=title,font=('Arial',26,'bold')).pack(anchor='w',padx=20,pady=12)
        p=ctk.CTkScrollableFrame(self.body); p.pack(fill='both',expand=True,padx=10,pady=10); self.scroll_page=p; return p
    def save(self,d,reset=True):
        if not self.dev_mode: raise PermissionError("Dev-mode kreves for å endre konfigurasjon")
        validate(d['models'],d['fixtures']); tmp=DATA.with_suffix('.tmp'); tmp.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(DATA); self.data=d
        if reset: self.stop_playback(); self.states.clear(); self.selected.clear()
    def error(self,e): messagebox.showerror('Feil',str(e),parent=self)
    def entry(self,p,label,value=''):
        ctk.CTkLabel(p,text=label).pack(anchor='w',padx=8); e=ctk.CTkEntry(p); e.insert(0,str(value)); e.pack(fill='x',padx=8,pady=3); return e
    def models(self):
        if not self.require_dev(): return
        p=self.page('Armaturmodeller'); self.btn(p,'+ Opprett armaturmodell',lambda:self.model_editor())
        for n,ch in self.data['models'].items(): self.btn(p,f'{n} – {len(ch)} kanaler',lambda n=n:self.model_editor(n))
    def model_editor(self,old=None):
        if not self.require_dev(): return
        p=self.page('Opprett armaturmodell' if old is None else 'Rediger armaturmodell'); name=self.entry(p,'Modellnavn',old or ''); rows=[]; area=ctk.CTkFrame(p); area.pack(fill='x',pady=8)
        ctk.CTkLabel(area,text='Funksjon | Min | Maks | Av-verdi | Valg: navn:fra-til; ...').pack(anchor='w')
        groups=copy.deepcopy(self.data.get('model_groups',{}).get(old,[])); placements=[]
        group_area=ctk.CTkFrame(p); group_area.pack(fill='x',before=area,pady=6)
        def locations(): return VIS+[g['name'] for g in groups]
        def refresh_groups():
            for opt in placements:
                if opt.winfo_exists(): opt.configure(values=locations())
            for w in group_area.winfo_children(): w.destroy()
            ctk.CTkLabel(group_area,text='Menyer og grupper').pack(anchor='w')
            for g in groups:
                row=ctk.CTkFrame(group_area); row.pack(fill='x')
                e=ctk.CTkEntry(row); e.insert(0,g['name']); e.pack(side='left',fill='x',expand=True)
                def rename(g=g,e=e):
                    n=e.get().strip(); oldname=g['name']
                    if not n or n in VIS or any(x is not g and x['name']==n for x in groups): return self.error('Velg et unikt menynavn')
                    g['name']=n
                    for opt in placements:
                        if opt.winfo_exists() and opt.get()==oldname: opt.set(n)
                    refresh_groups()
                ctk.CTkButton(row,text='Endre navn',width=90,command=rename).pack(side='left')
                var=tk.BooleanVar(value=g.get('open',False)); ctk.CTkCheckBox(row,text='Åpen',variable=var,command=lambda g=g,v=var:g.update(open=v.get())).pack(side='left')
                def move(g,delta):
                    i=groups.index(g); j=i+delta
                    if 0<=j<len(groups): groups[i],groups[j]=groups[j],groups[i]; refresh_groups()
                for t,d in [('↑',-1),('↓',1)]: ctk.CTkButton(row,text=t,width=28,command=lambda g=g,d=d:move(g,d)).pack(side='left')
                def delete(g=g):
                    groups.remove(g)
                    for opt in placements:
                        if opt.winfo_exists() and opt.get()==g['name']: opt.set('Sammenleggbar')
                    refresh_groups()
                ctk.CTkButton(row,text='−',width=28,command=delete).pack(side='left')
            def add_group():
                n=1
                while 'Meny '+str(n) in locations(): n+=1
                groups.append(dict(name='Meny '+str(n),id=uuid.uuid4().hex,open=False)); refresh_groups()
            self.btn(group_area,'+ Opprett meny',add_group)
        refresh_groups()
        def add(c=None):
            c=c or {'role':'Ubrukt','min':0,'max':255,'off':0,'choices':''}; r=ctk.CTkFrame(area); r.pack(fill='x',pady=2); lab=ctk.CTkLabel(r,text=str(len(rows)+1)); lab.pack(side='left',padx=4)
            role=ctk.CTkOptionMenu(r,values=ROLES,width=145); role.set(c['role']); role.pack(side='left'); es=[]
            for key,width in [('min',45),('max',45),('off',45),('choices',220)]:
                e=ctk.CTkEntry(r,width=width); e.insert(0,str(c.get(key,''))); e.pack(side='left',padx=3,fill='x',expand=key=='choices'); es.append(e)
            extra=ctk.CTkFrame(area); extra.pack(fill='x',padx=24,pady=(0,5)); widgets=[]
            def add_control(ctrl=None):
                ctrl=ctrl or {}; wrapper=ctk.CTkFrame(extra); wrapper.pack(fill='x',pady=2); line=ctk.CTkFrame(wrapper); line.pack(fill='x')
                kind=ctk.CTkOptionMenu(line,values=['Slider','Verdi-knapp','Tallfelt','Toggle','Flash','Nedtrekksmeny','Skjult'],width=125); kind.set('Verdi-knapp' if ctrl.get('control','Verdi')=='Verdi' else ctrl['control']); kind.pack(side='left')
                fields=[]
                for key,default,width in [('label','',110),('button_off',c['off'],55),('button_on',c['max'],55),('color','#344e6c',85)]:
                    e=ctk.CTkEntry(line,width=width,placeholder_text=key); e.insert(0,str(ctrl.get(key,default))); e.pack(side='left',padx=2); fields.append(e)
                color_entry=fields[-1]
                def pick_color():
                    initial=color_entry.get().strip()
                    try: self.winfo_rgb(initial)
                    except tk.TclError: initial='#344e6c'
                    _, chosen=colorchooser.askcolor(color=initial,parent=self,title='Velg knappens farge')
                    if chosen:
                        color_entry.delete(0,'end'); color_entry.insert(0,chosen); update_swatch()
                swatch=ctk.CTkButton(line,text='Velg',width=52,height=34,command=pick_color)
                swatch.pack(side='left',padx=2)
                def update_swatch(event=None):
                    value=color_entry.get().strip()
                    if len(value)==7 and value.startswith('#'):
                        try:
                            rgb=[int(value[k:k+2],16) for k in (1,3,5)]
                            swatch.configure(fg_color=value,text_color='#000000' if sum(a*b for a,b in zip(rgb,(.299,.587,.114)))>145 else '#ffffff')
                        except ValueError: pass
                color_entry.bind('<KeyRelease>',update_swatch); update_swatch()
                restore=tk.BooleanVar(value=ctrl.get('restore',True)); ctk.CTkCheckBox(line,text='Gjenopprett',variable=restore,width=100).pack(side='left')
                vis=ctk.CTkOptionMenu(line,values=locations(),width=125); placements.append(vis); vis.set(ctrl.get('visibility','Sammenleggbar')); vis.pack(side='left')
                options=ctk.CTkFrame(wrapper); option_rows=[]
                def add_option(n='',v=0):
                    row=ctk.CTkFrame(options); row.pack(fill='x'); a=ctk.CTkEntry(row,placeholder_text='Navn'); a.insert(0,n); a.pack(side='left',fill='x',expand=True); b=ctk.CTkEntry(row,width=80); b.insert(0,str(v)); b.pack(side='left'); item=(a,b); option_rows.append(item)
                    ctk.CTkButton(row,text='−',width=28,command=lambda:(option_rows.remove(item),row.destroy())).pack(side='left')
                self.btn(options,'+ Legg til alternativ',add_option)
                for n,v in parse_choices(ctrl.get('choices',c.get('choices',''))).items(): add_option(n,v)
                def show_options(mode):
                    if mode=='Nedtrekksmeny': options.pack(fill='x')
                    else: options.pack_forget()
                kind.configure(command=show_options); show_options(kind.get())
                item=(wrapper,kind,fields,restore,vis,ctrl.get('id',uuid.uuid4().hex),option_rows); widgets.append(item)
                def delete(): widgets.remove(item); wrapper.destroy()
                ctk.CTkButton(line,text='−',width=28,command=delete).pack(side='right')
            ctk.CTkLabel(extra,text='Kontrolltype | Navn | Av/slipp | På/verdi | Farge | Flash | Synlighet').pack(anchor='w')
            for ctrl in controls(c): add_control(ctrl)
            self.btn(extra,'+ Legg til kontroll',add_control)
            item=(r,role,es,lab,extra,widgets); rows.append(item)
            def remove():
                rows.remove(item); r.destroy(); extra.destroy()
                for i,x in enumerate(rows): x[3].configure(text=str(i+1))
            ctk.CTkButton(r,text='−',width=30,command=remove).pack(side='right')
        for c in self.data['models'].get(old,[]): add(c)
        if old is None:
            for role in ['Pan','Tilt','Dimmer']:
                add(dict(role=role,min=0,max=255,off=0,choices=''))
        self.btn(p,'+ Legg til DMX-kanal',add)
        def save():
            try:
                n=name.get().strip(); assert n and rows and len(rows)<=512,'Oppgi navn og 1–512 kanaler'; assert n==old or n not in self.data['models'],'Modellnavnet finnes allerede'; channels=[]
                for _,role,es,_,extra,widgets in rows:
                    lo,hi,off=map(lambda e:int(e.get()),es[:3]); assert 0<=lo<=hi<=255 and 0<=off<=255,'Ugyldig kanalverdi'; choices=es[3].get(); parse_choices(choices); channel=dict(role=role.get(),min=lo,max=hi,off=off,choices=choices,controls=[])
                    for _,kind,fields,restore,visibility,ident,option_rows in widgets:
                        mode=kind.get(); mode='Verdi' if mode=='Verdi-knapp' else mode; color=fields[3].get().strip() or '#344e6c'; self.winfo_rgb(color)
                        ctrl=dict(id=ident,control=mode,label=fields[0].get().strip(),visibility=visibility.get(),color=color,restore=restore.get())
                        if mode in ('Verdi','Toggle','Flash'):
                            a,b=int(fields[1].get()),int(fields[2].get()); assert 0<=a<=255 and 0<=b<=255,'Ugyldig knappverdi'; ctrl.update(button_off=a,button_on=b)
                        if mode=='Nedtrekksmeny':
                            pairs=[(a.get().strip(),int(b.get())) for a,b in option_rows]; assert pairs and all(n and ':' not in n and ';' not in n and 0<=v<=255 for n,v in pairs),'Ugyldige alternativer'; assert len(dict(pairs))==len(pairs),'Duplikatnavn'; ctrl['choices']=';'.join(f'{n}:{v}' for n,v in pairs)
                        channel['controls'].append(ctrl)
                    channels.append(channel)
                assert all(sum(c['role']==r for c in channels)<=1 for r in ('Pan','Tilt','Pan Fine','Tilt Fine')),'Maks én kanal per motorfunksjon'
                d=copy.deepcopy(self.data); d['models'].pop(old,None); d['models'][n]=channels; d.setdefault('model_groups',{}).pop(old,None); d['model_groups'][n]=groups
                for f in d['fixtures']:
                    if f['model']==old:f['model']=n
                self.save(d); self.models()
            except Exception as e:self.error(e)
        self.btn(p,'Lagre modell',save)
        if old:
            def delete():
                if not self.require_dev(): return
                if any(f['model']==old for f in self.data['fixtures']):return self.error('Modellen er i bruk')
                d=json.loads(json.dumps(self.data)); del d['models'][old]; self.save(d); self.models()
            self.btn(p,'Slett modell',delete,fg_color='#a83232')
    def fixtures(self):
        if not self.require_dev(): return
        p=self.page('Armaturer'); self.btn(p,'+ Legg til armatur',lambda:self.fixture_editor())
        for i,f in enumerate(self.data['fixtures']):self.btn(p,f"{f['name']} | {f['model']} | U{f['universe']} / {f['address']}",lambda i=i:self.fixture_editor(i))
    def fixture_editor(self,i=None,duplicate=False):
        if not self.require_dev(): return
        if not self.data['models']:return self.model_editor()
        f=self.data['fixtures'][i] if i is not None else {}; p=self.page('Legg til armatur' if i is None else 'Rediger armatur'); n=self.entry(p,'Navn',(f.get('name','')+' kopi') if duplicate else f.get('name','')); m=ctk.CTkOptionMenu(p,values=list(self.data['models'])); m.set(f.get('model',next(iter(self.data['models'])))); m.pack(fill='x',padx=8); u=self.entry(p,'Univers (1–8)',f.get('universe',1)); a=self.entry(p,'Startadresse (1–512)',f.get('address',1)); inv=[]
        for axis in ['pan','tilt']:
            v=tk.BooleanVar(value=f.get('invert_'+axis,False)); ctk.CTkCheckBox(p,text='Inverter '+axis,variable=v).pack(anchor='w',pady=5); inv.append(v)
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
            self.btn(p,'Slett armatur',delete,fg_color='#a83232')
    def visibility_editor(self,i):
        if not self.require_dev(): return
        f=self.data['fixtures'][i]; p=self.page('Synlighet – '+f['name']); model=self.data['models'][f['model']]
        items={k:(label,default) for k,label,default in display_items(model)}
        order=[k for k in f.get('display_order',[]) if k in items]; order += [k for k in items if k not in order]
        values={k:f.get('visibility',{}).get(k,'Arv fra modell') for k in items}
        area=ctk.CTkFrame(p); area.pack(fill='x')
        def render():
            for w in area.winfo_children(): w.destroy()
            for k in order:
                row=ctk.CTkFrame(area); row.pack(fill='x',pady=3)
                label,default=items[k]; ctk.CTkLabel(row,text=label+' ('+default+')').pack(side='left',padx=6)
                opt=ctk.CTkOptionMenu(row,values=['Arv fra modell']+VIS+[g['name'] for g in self.data.get('model_groups',{}).get(f['model'],[])],command=lambda v,k=k:values.__setitem__(k,v)); opt.set(values[k]); opt.pack(side='right',padx=4)
                for text,delta in [('↓',1),('↑',-1)]:
                    ctk.CTkButton(row,text=text,width=32,command=lambda k=k,d=delta:move(k,d)).pack(side='right',padx=2)
        def move(k,d):
            a=order.index(k); b=a+d
            if 0<=b<len(order): order[a],order[b]=order[b],order[a]; render()
        def save():
            if not self.require_dev(): return
            d=copy.deepcopy(self.data); target=d['fixtures'][i]; target['visibility']={k:v for k,v in values.items() if v!='Arv fra modell'}; target['display_order']=order
            try: self.save(d,reset=False); self.fixtures()
            except Exception as e: self.error(e)
        render(); self.btn(p,'Lagre visning',save)
    def fixture_state(self,i):
        return self.states.setdefault(i,dict(values={},pattern='Statisk',pan=128,tilt=128,width=40,height=30,speed=.2,phase=0,active=False,random=(0,0),target=(0,0),elapsed=0))
    def control(self):
        p=self.page('Lysstyring'); self.control_panel=p; self.previews={}
        if not self.data['fixtures']:
            ctk.CTkLabel(p,text='Ingen armaturer lagt til ennå.').pack(pady=20)
            if self.dev_mode:
                self.btn(p,'Opprett armaturmodell',lambda:self.model_editor())
                self.btn(p,'Legg til armatur',lambda:self.fixture_editor())
            else: ctk.CTkLabel(p,text='Aktiver Dev-mode under Innstillinger for å legge til armaturer.').pack()
            return
        if self.dev_mode: self.btn(p,'+ Lagre som scene',self.save_scene,fg_color='#28734e')
        bar=ctk.CTkFrame(p,fg_color='#20334B'); bar.pack(fill='x',pady=(0,12))
        ctk.CTkLabel(bar,text='Alle armaturer',font=('Arial',18,'bold')).pack(anchor='w',padx=12,pady=8)
        actions=ctk.CTkFrame(bar,fg_color='transparent'); actions.pack(fill='x',padx=8,pady=(0,8))
        for text,fn,color in [('Stopp bevegelse',self.stop_all,'#405675')]:
            ctk.CTkButton(actions,text=text,command=fn,fg_color=color).pack(side='left',expand=True,fill='x',padx=4)
        opt=ctk.CTkOptionMenu(bar,values=PATTERNS,command=self.all_pattern); opt.set('Felles effekt'); opt.pack(fill='x',padx=12,pady=(0,10))
        grid=ctk.CTkFrame(p,fg_color='transparent'); grid.pack(fill='both',expand=True)
        cards=[]
        for i,f in enumerate(self.data['fixtures']):
            card=ctk.CTkFrame(grid,fg_color='#20334B',corner_radius=12,width=275); cards.append(card)
            self.head_card(card,i,f)
        layout=[0]
        def reflow(event=None):
            cols=max(1,grid.winfo_width()//300)
            if cols==layout[0]: return
            layout[0]=cols
            for i,card in enumerate(cards): card.grid(row=i//cols,column=i%cols,sticky='nw',padx=5,pady=5)
        grid.bind('<Configure>',reflow,add='+'); reflow()
    def capture_scene(self):
        return {f['id']: {'model': copy.deepcopy(self.data['models'][f['model']]),
                          'name': f['name'], 'state': copy.deepcopy(self.fixture_state(i))}
                for i,f in enumerate(self.data['fixtures'])}
    def save_scene(self, existing=None):
        if not self.require_dev(): return
        if not self.data['fixtures']: return self.error('Ingen armaturer å lagre')
        name=existing
        if name is None:
            name=ctk.CTkInputDialog(text='Navn på scenen:',title='Lagre som scene').get_input()
        if not name or not name.strip(): return
        name=name.strip()
        if name in self.data['scenes'] and not messagebox.askyesno('Overskriv scene',f'Erstatt {name} med nåværende lysoppsett?',parent=self): return
        d=copy.deepcopy(self.data); d['scenes'][name]=self.capture_scene()
        try: self.save(d,reset=False)
        except Exception as e: return self.error(e)
        messagebox.showinfo('Scene lagret',f'{name} er tilgjengelig under Custom scener.',parent=self)
        self.scenes_page()
    def activate_scene(self,name,show=True):
        if show: self.stop_playback()
        if name not in self.data['scenes']: return False
        self.release_flashes(); scene=self.data['scenes'][name]; new={}; skipped=[]
        for i,f in enumerate(self.data['fixtures']):
            entry=scene.get(f['id'])
            if entry is None or electrical_model(entry['model'])!=electrical_model(self.data['models'][f['model']]):
                skipped.append(f['name']); continue
            st=copy.deepcopy(entry['state']); st['values']={int(k):v for k,v in st['values'].items()}
            # Preserve the visible output of legacy scenes with light gating.
            if st.pop('on',True) is False:
                for j,c in enumerate(self.data['models'][f['model']]):
                    if c['role'] in ['Dimmer','Shutter','Rød','Grønn','Blå','Hvit']: st['values'][j]=c['off']
            new[i]=st
        if not new:
            if show: self.error('Ingen kompatible armaturer i scenen')
            return False
        if skipped and not show: return False
        if skipped and not messagebox.askyesno('Endret armaturkonfigurasjon','Disse armaturene nullstilles fordi de ikke finnes i scenen eller modellen er endret:\n'+', '.join(skipped)+'\nFortsette?',parent=self): return
        self.states=new; self.frames={u:bytearray(512) for u in range(1,9)}
        if show: self.scenes_page(); self.scene_status.configure(text='Sist aktivert: '+name)
        return True
    def delete_scene(self,name):
        if not self.require_dev(): return
        if not messagebox.askyesno('Slett scene',f'Slette {name}?',parent=self): return
        if any(step['scene']==name for b in self.data['show_buttons'] for step in b['steps']): return self.error('Scenen brukes av en showknapp. Fjern koblingen først.')
        d=copy.deepcopy(self.data); del d['scenes'][name]
        try: self.save(d,reset=False)
        except Exception as e: return self.error(e)
        self.scenes_page()
    def scenes_page(self):
        p=self.page('Custom scener')
        self.scene_status=ctk.CTkLabel(p,text='Velg en scene for å hente frem lysoppsettet.'); self.scene_status.pack(pady=8)
        self.btn(p,'Til lysstyring',self.control)
        if self.dev_mode: self.btn(p,'+ Lagre nåværende lysoppsett',self.save_scene,fg_color='#28734e')
        grid=ctk.CTkFrame(p,fg_color='transparent'); grid.pack(fill='both',expand=True,pady=12)
        for col in range(2): grid.grid_columnconfigure(col,weight=1,uniform='scenes')
        for i,(name,scene) in enumerate(self.data['scenes'].items()):
            card=ctk.CTkFrame(grid,fg_color='#20334B'); card.grid(row=i//2,column=i%2,sticky='nsew',padx=6,pady=6)
            self.btn(card,name,lambda n=name:self.activate_scene(n),height=70,font=('Arial',20,'bold'))
            ctk.CTkLabel(card,text=f'{len(scene)} armaturer').pack()
            if self.dev_mode: self.btn(card,'Oppdater fra nåværende lysoppsett',lambda n=name:self.save_scene(n))
            if self.dev_mode: self.btn(card,'Slett scene',lambda n=name:self.delete_scene(n),fg_color='#a83232')
        if not self.data['scenes']: ctk.CTkLabel(p,text='Ingen lagrede scener ennå.').pack(pady=20)
    def playback_message(self,text):
        self.playback_text=text
        if self.play_status is not None and self.play_status.winfo_exists():
            self.play_status.configure(text=text)
    def stop_playback(self):
        if self.playback is not None:
            self.playback=None; self.playback_message('Stoppet – siste scene beholdes')
    def show_page(self):
        p=self.page('Showpanel')
        self.play_status=ctk.CTkLabel(p,text=getattr(self,'playback_text','Velg en showknapp')); self.play_status.pack(pady=8)
        self.btn(p,'Stopp sekvens',self.stop_playback,fg_color='#a83232')
        if self.dev_mode: self.btn(p,'+ Ny showknapp',self.show_editor)
        grid=ctk.CTkFrame(p,fg_color='transparent'); grid.pack(fill='x')
        for col in range(2): grid.grid_columnconfigure(col,weight=1,uniform='show')
        for i,b in enumerate(self.data['show_buttons']):
            card=ctk.CTkFrame(grid); card.grid(row=i//2,column=i%2,sticky='nsew',padx=6,pady=6)
            self.btn(card,b['name'],lambda b=b:self.start_playback(b),height=80,font=('Arial',20,'bold'),fg_color=b.get('color','#344e6c'))
            ctk.CTkLabel(card,text=f"{len(b['steps'])} scene(r) · "+('Loop' if b['loop'] else 'Én gang')).pack()
            if self.dev_mode: self.btn(card,'Rediger',lambda i=i:self.show_editor(i))
    def show_editor(self,index=None):
        if not self.require_dev(): return
        names=list(self.data['scenes'])
        if not names: return self.error('Lagre minst én scene først')
        b=self.data['show_buttons'][index] if index is not None else {}
        p=self.page('Rediger showknapp'); name=self.entry(p,'Knappnavn',b.get('name','')); color=self.entry(p,'Knappfarge (hex)',b.get('color','#344e6c'))
        loop=tk.BooleanVar(value=b.get('loop',False)); ctk.CTkCheckBox(p,text='Gjenta sekvens (loop)',variable=loop).pack(anchor='w',padx=8,pady=8)
        area=ctk.CTkFrame(p); area.pack(fill='x'); rows=[]
        def move(item,delta):
            i=rows.index(item); j=i+delta
            if 0<=j<len(rows): rows[i],rows[j]=rows[j],rows[i]; reorder()
        def reorder():
            for row,_,_ in rows: row.pack_forget()
            for row,_,_ in rows: row.pack(fill='x',pady=3)
        def add(step=None):
            step=step or {}; row=ctk.CTkFrame(area); scene=ctk.CTkOptionMenu(row,values=names); scene.set(step.get('scene',names[0])); scene.pack(side='left',fill='x',expand=True,padx=4)
            seconds=ctk.CTkEntry(row,width=90); seconds.insert(0,str(step.get('seconds',5))); seconds.pack(side='left',padx=4)
            item=(row,scene,seconds); rows.append(item)
            for t,d in [('↑',-1),('↓',1)]: ctk.CTkButton(row,text=t,width=30,command=lambda d=d:move(item,d)).pack(side='left')
            ctk.CTkButton(row,text='−',width=30,command=lambda:(rows.remove(item),row.destroy())).pack(side='left'); reorder()
        ctk.CTkLabel(area,text='Scene | Varighet (sekunder) | Rekkefølge').pack(anchor='w')
        for step in b.get('steps',[{}]): add(step)
        self.btn(p,'+ Legg til scene',add)
        def save():
            try:
                n=name.get().strip(); col=color.get().strip(); assert n and rows,'Oppgi navn og minst én scene'; assert len(col)==7 and col.startswith('#'),'Bruk hex-farge'; int(col[1:],16)
                steps=[dict(scene=sc.get(),seconds=float(sec.get().replace(',','.'))) for _,sc,sec in rows]
                assert all(x['scene'] in names and math.isfinite(x['seconds']) and .1<=x['seconds']<=86400 for x in steps),'Varighet må være 0,1–86400 sekunder'
                d=copy.deepcopy(self.data); item=dict(name=n,color=col,loop=loop.get(),steps=steps)
                if index is None: d['show_buttons'].append(item)
                else: d['show_buttons'][index]=item
                self.save(d,reset=False); self.show_page()
            except Exception as e: self.error(e)
        self.btn(p,'Lagre knapp',save)
        if index is not None:
            def delete():
                if not messagebox.askyesno('Slett','Slette showknappen?',parent=self): return
                d=copy.deepcopy(self.data); d['show_buttons'].pop(index); self.save(d,reset=False); self.show_page()
            self.btn(p,'Slett knapp',delete,fg_color='#a83232')
    def start_playback(self,b):
        self.stop_playback(); self.release_flashes(); self.playback=dict(button=copy.deepcopy(b),index=0,deadline=0); self.advance_playback()
    def advance_playback(self):
        p=self.playback
        if p is None or time.monotonic()<p['deadline']: return
        b=p['button']; steps=b['steps']; i=p['index']
        if i>=len(steps):
            if not b['loop']:
                self.playback=None; self.playback_message('Ferdig – siste scene beholdes'); return
            i=0
        step=steps[i]
        if not self.activate_scene(step['scene'],show=False):
            self.playback=None; self.playback_message('Stoppet: inkompatibel eller manglende scene '+step['scene']); return
        p['index']=i+1; p['deadline']=time.monotonic()+step['seconds']; self.playback_message(f"{b['name']} · {i+1}/{len(steps)} · {step['scene']}")
        if getattr(self,'control_panel',None) is not None and self.control_panel.winfo_exists(): self.control()
    def head_card(self,p,i,f):
        s=self.fixture_state(i)
        ctk.CTkLabel(p,text=f['name'],font=('Arial',22,'bold')).pack(anchor='w',padx=14,pady=(12,0))
        ctk.CTkLabel(p,text=f"{f['model']}  •  U{f['universe']} / DMX {f['address']}",text_color='#a9bfd8').pack(anchor='w',padx=14)
        status=ctk.CTkLabel(p,text=''); status.pack(anchor='w',padx=14,pady=4)
        self.previews[i]=(None,status)
        model=self.data['models'][f['model']]; items={k:(label,default) for k,label,default in display_items(model)}
        order=[k for k in f.get('display_order',[]) if k in items]; order += [k for k in items if k not in order]
        params={k:(label,lo,hi) for k,label,lo,hi in PARAMS}
        def draw(parent,k):
            if k=='preview':
                canvas=tk.Canvas(parent,width=235,height=80,bg='#142235',highlightthickness=0); canvas.pack(fill='x',padx=12,pady=4); self.previews[i]=(canvas,status)
            elif k=='pattern':
                menu=ctk.CTkOptionMenu(parent,values=patterns(model),command=lambda v:self.head_param(i,'pattern',v)); menu.set(s['pattern']); menu.pack(fill='x',padx=12,pady=4)
            elif k in params:
                label,lo,hi=params[k]; self.slider(parent,label,lo,hi,s[k],lambda v,k=k:self.head_param(i,k,v))
            else:
                j=int(k.split(':')[0]); ident=k.split(':',1)[1] if ':' in k else 'legacy'; ctrl=next(x for x in controls(model[j]) if x['id']==ident); self.channel_control(parent,i,j,{**model[j],**ctrl},items[k][0])
        folded=[]; grouped={}; groups=self.data.get('model_groups',{}).get(f['model'],[])
        for k in order:
            vis=f.get('visibility',{}).get(k,items[k][1])
            if vis=='Alltid synlig': draw(p,k)
            elif vis=='Sammenleggbar': folded.append(k)
            elif vis!='Skjult': grouped.setdefault(vis,[]).append(k)
        if folded:
            body=self.fold_section(p,(f['id'],'details'),'Flere innstillinger')
            for k in folded: draw(body,k)
        for g in groups:
            if g['name'] in grouped:
                body=self.fold_section(p,(f['id'],g['id']),g['name'],g.get('open',False))
                for k in grouped.pop(g['name']): draw(body,k)
        for name,keys in grouped.items():
            body=self.fold_section(p,(f['id'],name),name)
            for k in keys: draw(body,k)
        ctk.CTkLabel(p,text='',height=4).pack()
    def channel_control(self,p,i,j,c,label):
        mode=c.get('control','Slider'); st=self.fixture_state(i); value=st['values'].get(j,next((x['button_off'] for x in controls(c) if x.get('control')=='Toggle'),c['off'])); name=c.get('label') or label
        if mode=='Skjult': return
        if mode in ('Toggle','Verdi'):
            def refresh():
                active=self.fixture_state(i)['values'].get(j,c['button_off'])==c['button_on']
                b.configure(text=name+(' – PÅ' if active else ' – AV') if mode=='Toggle' else name+(' ✓' if active else ''),fg_color='#28734e' if active else c.get('color','#344e6c'))
            def toggle():
                active=self.fixture_state(i)['values'].get(j,c['button_off'])==c['button_on']
                self.set_channel(i,j,c['button_off'] if active and mode=='Toggle' else c['button_on']); refresh()
            b=self.btn(p,name,toggle); self.control_refresh.append(refresh); refresh(); return
        if mode=='Flash':
            b=self.btn(p,name+' · FLASH',lambda:None,fg_color='#344e6c')
            def press(event):
                self.stop_playback()
                if (i,j) not in self.flashes:
                    self.flashes[i,j]=(c['button_on'],None if c.get('restore',True) else c['button_off'],b)
                    b.configure(fg_color='#28734e')
                return 'break'
            def bind_press(w):
                w.bind('<ButtonPress-1>',press,add='+')
                for child in w.winfo_children(): bind_press(child)
            # Bind native children, avoiding CTkButton's restricted bind API.
            for child in b.winfo_children(): bind_press(child)
            return
        if mode=='Slider':
            refresh=self.slider(p,name,c['min'],c['max'],value,lambda v:self.set_channel(i,j,v)); self.control_refresh.append(lambda:refresh(self.fixture_state(i)['values'].get(j,c['off']))); return
        if mode=='Tallfelt':
            e=self.entry(p,name,value)
            def commit(event=None):
                try: self.set_channel(i,j,max(c['min'],min(c['max'],int(e.get()))))
                except ValueError: self.error('Skriv inn et heltall')
            e.bind('<Return>',commit); self.btn(p,'Sett verdi',commit)
            return
        choices=parse_choices(c.get('choices',''))
        if choices:
            opt=ctk.CTkOptionMenu(p,values=list(choices),command=lambda v:self.set_channel(i,j,choices[v])); opt.set(next((n for n,v in choices.items() if v==value),'Velg verdi')); opt.pack(fill='x',padx=8,pady=4)
            self.control_refresh.append(lambda:opt.set(next((n for n,v in choices.items() if v==self.fixture_state(i)['values'].get(j,c['off'])), 'Velg verdi')))
    def release_flashes(self,event=None):
        for (i,j),(_,release,b) in list(self.flashes.items()):
            if release is not None:
                st=self.fixture_state(i); st['active']=True; st['values'][j]=round(release)
            if b.winfo_exists(): b.configure(fg_color='#344e6c')
        self.flashes.clear()
    def check_flash_focus(self,event=None):
        self.after_idle(lambda: self.release_flashes() if self.focus_displayof() is None else None)
    def fold_section(self,parent,key,title,default=False):
        if not hasattr(self,"seen_sections"): self.seen_sections=set()
        if key not in self.seen_sections:
            self.seen_sections.add(key)
            if default: self.expanded_sections.add(key)
        shell=ctk.CTkFrame(parent,fg_color='#293f59'); shell.pack(fill='x',padx=12,pady=4)
        body=ctk.CTkFrame(shell,fg_color='transparent')
        def refresh():
            opened=key in self.expanded_sections
            button.configure(text=('▼  ' if opened else '▶  ')+title)
            if opened: body.pack(fill='x',padx=4,pady=(0,6))
            else: body.pack_forget()
        def toggle():
            if key in self.expanded_sections: self.expanded_sections.remove(key)
            else: self.expanded_sections.add(key)
            refresh()
        button=ctk.CTkButton(shell,text=title,anchor='w',fg_color='#344e6c',command=toggle)
        button.pack(fill='x',padx=4,pady=4); refresh()
        return body
    def choose_channel(self,i,j,v):
        self.set_channel(i,j,v); self.control()
    def head_param(self,i,k,v):
        self.stop_playback()
        s=self.fixture_state(i); s[k]=v; s['active']=True
    def all_pattern(self,v):
        for i,f in enumerate(self.data['fixtures']):
            if v in patterns(self.data['models'][f['model']]): self.head_param(i,'pattern',v)
        self.control()
    def stop_all(self):self.all_pattern('Statisk')
    def update_previews(self):
        for i,(canvas,status) in getattr(self,'previews',{}).items():
            s=self.fixture_state(i); status.configure(text=s['pattern'])
            if canvas is None: continue
            w=max(1,canvas.winfo_width()); h=max(1,canvas.winfo_height()); canvas.delete('all')
            canvas.create_line(w/2,8,w/2,h-8,fill='#405675'); canvas.create_line(8,h/2,w-8,h/2,fill='#405675')
            x,y=s.get('position',(0,0)); x=8+x/255*max(0,w-16); y=8+y/255*max(0,h-16)
            canvas.create_oval(x-5,y-5,x+5,y+5,fill='#73b7ff',outline='')
    def scroll_slider_wheel(self,event):
        # Run before the slider's own widget/class bindings, and stop propagation.
        canvas=self.scroll_page._parent_canvas
        if getattr(event,'num',None)==4: steps=-1
        elif getattr(event,'num',None)==5: steps=1
        else:
            delta=event.delta
            steps=-(max(1,abs(delta)//120) if delta>0 else -max(1,abs(delta)//120)) if delta else 0
        if steps: canvas.yview_scroll(steps,'units')
        return 'break'
    def protect_slider_wheel(self,widget):
        tag='ElektraSliderWheel'
        widget.bindtags((tag,)+tuple(t for t in widget.bindtags() if t!=tag))
        for child in widget.winfo_children(): self.protect_slider_wheel(child)
    def slider(self,p,label,lo,hi,value,fn):
        integer=float(lo).is_integer() and float(hi).is_integer()
        steps=int(hi-lo) if integer else max(1,round((hi-lo)/.01))
        def quantize(v): return int(round(v)) if integer else round(v,2)
        def fmt(v): return str(quantize(v)) if integer else f'{v:.2f}'
        l=ctk.CTkLabel(p,text=f'{label}: {fmt(value)}'); l.pack(anchor='w',padx=8)
        def change(v):
            v=quantize(v); l.configure(text=f'{label}: {fmt(v)}'); fn(v)
        if lo==hi:return lambda v:None
        s=ctk.CTkSlider(p,width=220,from_=lo,to=hi,number_of_steps=steps,command=change); s.set(max(lo,min(hi,quantize(value)))); s.pack(fill='x',padx=8,pady=3); self.protect_slider_wheel(s)
        def refresh(v):
            s.set(max(lo,min(hi,quantize(v)))); l.configure(text=f'{label}: {fmt(v)}')
        return refresh
    def set_channel(self,i,j,v):
        self.stop_playback()
        s=self.fixture_state(i); s['active']=True; s['values'][j]=round(v)
        for refresh in self.control_refresh: refresh()
    def set_param(self,k,v):
        for i in self.selected:s=self.fixture_state(i); s[k]=v; s['active']=True
    def zero(self):self.stop_playback(); self.release_flashes(); self.states.clear(); self.frames={u:bytearray(512) for u in range(1,9)}; self.control()
    def tick(self):
        if self.closing: return
        self.advance_playback()
        now=time.monotonic(); dt=min(.1,now-self.last); self.last=now; self.frames={u:bytearray(512) for u in range(1,9)}
        for i,f in enumerate(self.data['fixtures']):
            s=self.fixture_state(i)
            if not s['active'] and not any(k[0]==i for k in self.flashes):continue
            s['phase']=(s['phase']+dt*s['speed']*2*math.pi)%(2*math.pi); t=s['phase']; p=s['pattern']; x=y=0
            if p in ['Sirkel','Åttetall','Horisontalt sveip']:x=math.cos(t)
            if p in ['Sirkel','Åttetall','Vertikalt sveip']:y=math.sin(t*(2 if p=='Åttetall' else 1))
            if p=='Random':
                s['elapsed']+=dt*s['speed'];
                if s['elapsed']>=1:s['elapsed']=0;s['target']=(random.uniform(-1,1),random.uniform(-1,1))
                s['random']=tuple(a+(b-a)*min(1,dt*3) for a,b in zip(s['random'],s['target'])); x,y=s['random']
            pos=[max(0,min(255,s['pan']+s['width']*x)),max(0,min(255,s['tilt']+s['height']*y))]; pos=[255-v if f.get('invert_'+axis) else v for v,axis in zip(pos,['pan','tilt'])]
            s['position']=pos
            for j,c in enumerate(self.data['models'][f['model']]):
                role=c['role']; v=s['values'].get(j,next((x['button_off'] for x in controls(c) if x.get('control')=='Toggle'),c['off']))
                if role in ['Pan','Pan Fine','Tilt','Tilt Fine']:
                    q=round(pos[role.startswith('Tilt')]/255*65535); v=q%256 if role.endswith('Fine') else q//256
                if not s['active']: v=0
                if (i,j) in self.flashes: v=self.flashes[i,j][0]
                self.frames[f['universe']][f['address']-1+j]=max(0,min(255,int(v)))
        self.dmx_output.publish(self.frames[1])
        status = self.dmx_output.get_status()
        self.dmx_status.configure(text=status, text_color="#80d6a3" if status.startswith("uDMX tilkoblet") else "#ffbd65")
        self.update_previews()
        for label, selector in ((self.monitor,getattr(self,'universe',None)),(self.external_monitor,self.external_universe)):
            if label is not None and label.winfo_exists():
                b=self.frames[int(selector.get())]
                label.configure(text='\n'.join('  '.join(f'{j+1:03}: {b[j]:03}' for j in range(k,k+8)) for k in range(0,512,8)))
        self.after(25,self.tick)
    def monitor_page(self):
        if not self.require_dev(): return
        p=self.page('DMX Monitor'); self.btn(p,'Åpne DMX Monitor i eget vindu',self.open_monitor_window)
        self.universe=ctk.CTkOptionMenu(p,values=[str(i) for i in range(1,9)]); self.universe.pack(); self.monitor=ctk.CTkLabel(p,text='',font=('Consolas',14),justify='left'); self.monitor.pack(pady=10)
    def open_monitor_window(self):
        if not self.require_dev(): return
        if self.monitor_window is not None and self.monitor_window.winfo_exists():
            self.monitor_window.deiconify(); self.monitor_window.lift(); self.monitor_window.focus_set(); return
        w=ctk.CTkToplevel(self); self.monitor_window=w; w.title('DMX Monitor'); w.geometry('850x700'); w.minsize(600,350)
        w.protocol('WM_DELETE_WINDOW',self.close_monitor_window)
        bar=ctk.CTkFrame(w); bar.pack(fill='x',padx=10,pady=10)
        ctk.CTkLabel(bar,text='Univers').pack(side='left',padx=8)
        self.external_universe=ctk.CTkOptionMenu(bar,values=[str(i) for i in range(1,9)]); self.external_universe.pack(side='left'); self.external_universe.set(self.universe.get() if self.monitor is not None else '1')
        ctk.CTkCheckBox(bar,text='Alltid øverst',command=lambda:w.attributes('-topmost',bool(top.get())),variable=(top:=tk.BooleanVar(master=w,value=False))).pack(side='right',padx=8)
        area=ctk.CTkScrollableFrame(w); area.pack(fill='both',expand=True,padx=10,pady=(0,10))
        self.external_monitor=ctk.CTkLabel(area,text='',font=('Consolas',14),justify='left'); self.external_monitor.pack(pady=8)
    def close_monitor_window(self):
        w=self.monitor_window; self.monitor_window=None; self.external_monitor=None; self.external_universe=None
        if w is not None and w.winfo_exists(): w.destroy()
    def settings(self):
        p=self.page('Innstillinger'); self.btn(p,'Deaktiver Dev-mode' if self.dev_mode else 'Aktiver Dev-mode',self.toggle_dev);  ctk.CTkLabel(p,text='Utgang: uDMX USB – univers 1 (25 Hz)\nUnivers 2–8: simulering. Se tilkoblingsstatus i sidemenyen.\nKonfigurasjon: '+str(DATA),wraplength=700).pack(pady=20)

def parse_choices(text):
    result={}
    for item in text.split(';'):
        if not item.strip():continue
        name,span=item.split(':',1); parts=span.split('-'); lo=int(parts[0]); hi=int(parts[-1]);
        if len(parts)>2 or name.strip() in result or not name.strip() or not 0<=lo<=hi<=255:raise ValueError('Ugyldig verdiområde')
        result[name.strip()]=(lo+hi)//2
    return result

if __name__=='__main__':
    ctk.set_appearance_mode('dark'); ctk.set_default_color_theme('blue'); App().mainloop()
    
