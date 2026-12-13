import customtkinter as ctk
import tkinter as tk
from tkinter import messagebox
import json, math, time, random, copy, uuid
from pathlib import Path
import os, sys

ROOT=Path(__file__).resolve().parent
if getattr(sys, 'frozen', False):
    ROOT = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'Elektra' / 'Moving Head Control'
    ROOT.mkdir(parents=True, exist_ok=True)
DATA=ROOT/'data.json'
ROLES=['Pan','Pan Fine','Tilt','Tilt Fine','Dimmer','Fargehjul','Gobo','Shutter','Strobe','Motorhastighet','Rød','Grønn','Blå','Hvit','Prisme','Fokus','Zoom','Gobo-rotasjon','Egendefinert','Ubrukt']
PATTERNS=['Statisk','Sirkel','Åttetall','Horisontalt sveip','Vertikalt sveip','Random']

VIS=['Alltid synlig','Sammenleggbar','Skjult']
PARAMS=[('pan','Pan-senter',0,255),('tilt','Tilt-senter',0,255),('width','Bredde',0,127),('height','Høyde',0,127),('speed','Hastighet (Hz)',.02,2)]
def display_items(model):
    items=[('preview','Motorvisualisering','Alltid synlig'),('pattern','Effektvalg','Alltid synlig')]
    items += [(k,l,'Sammenleggbar') for k,l,_,_ in PARAMS]
    items += [(str(j),c.get('label') or c['role']+' · kanal '+str(j+1),c.get('visibility','Alltid synlig' if c['role']=='Dimmer' else 'Sammenleggbar')) for j,c in enumerate(model) if c['role'] not in ['Pan','Tilt','Pan Fine','Tilt Fine','Ubrukt'] and c.get('control')!='Skjult']
    return items

def electrical_model(model):
    return [{k:v for k,v in c.items() if k!='visibility'} for c in model]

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
    d.setdefault('scenes',{})
    for f in d['fixtures']: f.setdefault('id',uuid.uuid4().hex)
    return d

class App(ctk.CTk):
    def __init__(self):
        super().__init__(); self.title('Elektra Moving Head Control'); self.geometry('1200x800'); self.minsize(850,600)
        self.flashes={}; self.dev_mode=False; self.data=load(); self.expanded_sections=set(); self.states={}; self.frames={u:bytearray(512) for u in range(1,9)}; self.selected=set(); self.monitor=None; self.last=time.monotonic()
        self.nav=ctk.CTkFrame(self,width=210,fg_color='#20334B'); self.nav.pack(side='left',fill='y',padx=8,pady=8)
        ctk.CTkLabel(self.nav,text='ELEKTRA\nMoving Head Control',font=('Arial',20,'bold')).pack(pady=24,padx=10)
        self.nav_items=ctk.CTkFrame(self.nav,fg_color='transparent'); self.nav_items.pack(fill='x')
        self.rebuild_nav()
        self.btn(self.nav,'SLÅ AV ALT',self.zero,fg_color='#a83232'); ctk.CTkLabel(self.nav,text='● Simuleringsmodus').pack(side='bottom',pady=20)
        self.bind_class('ElektraSliderWheel', '<MouseWheel>', self.scroll_slider_wheel)
        self.bind_class('ElektraSliderWheel', '<Button-4>', self.scroll_slider_wheel)
        self.bind_class('ElektraSliderWheel', '<Button-5>', self.scroll_slider_wheel)
        self.bind_all('<ButtonRelease-1>',self.release_flashes,add='+'); self.bind('<FocusOut>',self.check_flash_focus,add='+'); self.body=ctk.CTkFrame(self); self.body.pack(side='left',fill='both',expand=True,padx=8,pady=8); self.control(); self.after(25,self.tick)
    def rebuild_nav(self):
        for w in self.nav_items.winfo_children(): w.destroy()
        items=[('Lysstyring',self.control),('Custom scener',self.scenes_page)]
        if self.dev_mode:
            ctk.CTkLabel(self.nav_items,text='DEV-MODE',text_color='#ffbd65').pack(pady=4)
            items += [('Moving heads',self.fixtures),('Armaturmodeller',self.models),('DMX Monitor',self.monitor_page)]
        items.append(('Innstillinger',self.settings))
        for name,fn in items: self.btn(self.nav_items,name,fn)
    def toggle_dev(self):
        self.dev_mode=not self.dev_mode
        self.rebuild_nav(); self.settings()
    def require_dev(self):
        if self.dev_mode: return True
        self.error('Aktiver Dev-mode under Innstillinger først.')
        return False
    def btn(self,p,t,fn,**kw):
        b=ctk.CTkButton(p,text=t,command=fn,**kw); b.pack(fill='x',padx=8,pady=4); return b
    def page(self,title):
        self.release_flashes(); self.monitor=None; self.previews={}
        for w in self.body.winfo_children(): w.destroy()
        ctk.CTkLabel(self.body,text=title,font=('Arial',26,'bold')).pack(anchor='w',padx=20,pady=12)
        p=ctk.CTkScrollableFrame(self.body); p.pack(fill='both',expand=True,padx=10,pady=10); self.scroll_page=p; return p
    def save(self,d,reset=True):
        if not self.dev_mode: raise PermissionError("Dev-mode kreves for å endre konfigurasjon")
        validate(d['models'],d['fixtures']); tmp=DATA.with_suffix('.tmp'); tmp.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(DATA); self.data=d
        if reset: self.states.clear(); self.selected.clear()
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
        def add(c=None):
            c=c or {'role':'Ubrukt','min':0,'max':255,'off':0,'choices':''}; r=ctk.CTkFrame(area); r.pack(fill='x',pady=2); lab=ctk.CTkLabel(r,text=str(len(rows)+1)); lab.pack(side='left',padx=4)
            role=ctk.CTkOptionMenu(r,values=ROLES,width=145); role.set(c['role']); role.pack(side='left'); es=[]
            for key,width in [('min',45),('max',45),('off',45),('choices',220)]:
                e=ctk.CTkEntry(r,width=width); e.insert(0,str(c.get(key,''))); e.pack(side='left',padx=3,fill='x',expand=key=='choices'); es.append(e)
            extra=ctk.CTkFrame(area); extra.pack(fill='x',padx=24,pady=(0,5))
            kind=ctk.CTkOptionMenu(extra,values=['Slider','Toggle','Flash','Nedtrekksmeny','Skjult'],width=125); kind.set(c.get('control','Slider')); kind.pack(side='left',padx=3)
            fields=[]
            for key,placeholder,width in [('label','Knappenavn',125),('button_off','Av/slipp',65),('button_on','På/flash',65)]:
                e=ctk.CTkEntry(extra,width=width,placeholder_text=placeholder); value=c.get(key, '' if key=='label' else c['off'] if key=='button_off' else c['max']); e.insert(0,str(value)); e.pack(side='left',padx=3); fields.append(e)
            restore=tk.BooleanVar(value=c.get('restore',True)); ctk.CTkCheckBox(extra,text='Flash: gjenopprett',variable=restore,width=120).pack(side='left',padx=3)
            visibility=ctk.CTkOptionMenu(extra,values=VIS,width=135); visibility.set(c.get('visibility','Alltid synlig' if c['role']=='Dimmer' else 'Sammenleggbar')); visibility.pack(side='left',padx=3)
            item=(r,role,es,lab,extra,kind,fields,restore,visibility); rows.append(item)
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
                for _,role,es,_,extra,kind,fields,restore,visibility in rows:
                    lo,hi,off=map(lambda e:int(e.get()),es[:3]); assert 0<=lo<=hi<=255 and 0<=off<=255,'Ugyldig kanalverdi'; choices=es[3].get(); parse_choices(choices); channel=dict(role=role.get(),min=lo,max=hi,off=off,choices=choices)
                    mode=kind.get()
                    if role.get() in ['Pan','Tilt','Pan Fine','Tilt Fine','Ubrukt']: mode='Slider'
                    if mode=='Nedtrekksmeny' and not parse_choices(choices): raise ValueError('Nedtrekksmeny krever minst ett valg')
                    if mode!='Slider':
                        channel['control']=mode
                        if mode in ['Toggle','Flash']:
                            a,b=int(fields[1].get()),int(fields[2].get())
                            if not 0<=a<=255 or not 0<=b<=255 or a==b: raise ValueError('Knappverdier må være ulike heltall fra 0 til 255')
                            channel.update(label=fields[0].get().strip() or role.get(),button_off=a,button_on=b)
                            if mode=='Flash': channel['restore']=restore.get()
                    channel['visibility']=visibility.get(); channels.append(channel)
                assert sum(c['role']=='Pan' for c in channels)==1 and sum(c['role']=='Tilt' for c in channels)==1,'En moving head må ha én Pan- og én Tilt-kanal'; d=json.loads(json.dumps(self.data)); d['models'].pop(old,None); d['models'][n]=channels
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
        p=self.page('Moving heads'); self.btn(p,'+ Legg til moving head',lambda:self.fixture_editor())
        for i,f in enumerate(self.data['fixtures']):self.btn(p,f"{f['name']} | {f['model']} | U{f['universe']} / {f['address']}",lambda i=i:self.fixture_editor(i))
    def fixture_editor(self,i=None,duplicate=False):
        if not self.require_dev(): return
        if not self.data['models']:return self.model_editor()
        f=self.data['fixtures'][i] if i is not None else {}; p=self.page('Legg til moving head' if i is None else 'Rediger moving head'); n=self.entry(p,'Navn',(f.get('name','')+' kopi') if duplicate else f.get('name','')); m=ctk.CTkOptionMenu(p,values=list(self.data['models'])); m.set(f.get('model',next(iter(self.data['models'])))); m.pack(fill='x',padx=8); u=self.entry(p,'Univers (1–8)',f.get('universe',1)); a=self.entry(p,'Startadresse (1–512)',f.get('address',1)); inv=[]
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
        self.btn(p,'Lagre moving head',save)
        if i is not None and not duplicate:
            self.btn(p,'Synlighet og rekkefølge',lambda:self.visibility_editor(i))
            self.btn(p,'Dupliser moving head',lambda:self.fixture_editor(i,True))
            def delete():
                if not self.require_dev(): return
                d=json.loads(json.dumps(self.data)); d['fixtures'].pop(i); self.save(d); self.fixtures()
            self.btn(p,'Slett moving head',delete,fg_color='#a83232')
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
                opt=ctk.CTkOptionMenu(row,values=['Arv fra modell']+VIS,command=lambda v,k=k:values.__setitem__(k,v)); opt.set(values[k]); opt.pack(side='right',padx=4)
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
        return self.states.setdefault(i,dict(values={},pattern='Statisk',pan=128,tilt=128,width=40,height=30,speed=.2,phase=0,active=False,on=False,random=(0,0),target=(0,0),elapsed=0))
    def control(self):
        p=self.page('Lysstyring'); self.control_panel=p; self.previews={}
        if not self.data['fixtures']:
            ctk.CTkLabel(p,text='Ingen moving heads lagt til ennå.').pack(pady=20)
            if self.dev_mode:
                self.btn(p,'Opprett armaturmodell',lambda:self.model_editor())
                self.btn(p,'Legg til moving head',lambda:self.fixture_editor())
            else: ctk.CTkLabel(p,text='Aktiver Dev-mode under Innstillinger for å legge til moving heads.').pack()
            return
        if self.dev_mode: self.btn(p,'+ Lagre som scene',self.save_scene,fg_color='#28734e')
        bar=ctk.CTkFrame(p,fg_color='#20334B'); bar.pack(fill='x',pady=(0,12))
        ctk.CTkLabel(bar,text='Alle moving heads',font=('Arial',18,'bold')).pack(anchor='w',padx=12,pady=8)
        actions=ctk.CTkFrame(bar,fg_color='transparent'); actions.pack(fill='x',padx=8,pady=(0,8))
        for text,fn,color in [('Alle på',lambda:self.all_lights(True),'#28734e'),('Alle av',lambda:self.all_lights(False),'#a83232'),('Stopp bevegelse',self.stop_all,'#405675')]:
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
        if not self.data['fixtures']: return self.error('Ingen moving heads å lagre')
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
    def activate_scene(self,name):
        self.release_flashes(); scene=self.data['scenes'][name]; new={}; skipped=[]
        for i,f in enumerate(self.data['fixtures']):
            entry=scene.get(f['id'])
            if entry is None or electrical_model(entry['model'])!=electrical_model(self.data['models'][f['model']]):
                skipped.append(f['name']); continue
            st=copy.deepcopy(entry['state']); st['values']={int(k):v for k,v in st['values'].items()}; new[i]=st
        if not new: return self.error('Ingen kompatible moving heads i scenen')
        if skipped and not messagebox.askyesno('Endret armaturkonfigurasjon','Disse moving headene nullstilles fordi de ikke finnes i scenen eller modellen er endret:\n'+', '.join(skipped)+'\nFortsette?',parent=self): return
        self.states=new; self.frames={u:bytearray(512) for u in range(1,9)}
        self.scenes_page(); self.scene_status.configure(text='Sist aktivert: '+name)
    def delete_scene(self,name):
        if not self.require_dev(): return
        if not messagebox.askyesno('Slett scene',f'Slette {name}?',parent=self): return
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
            ctk.CTkLabel(card,text=f'{len(scene)} moving heads').pack()
            if self.dev_mode: self.btn(card,'Oppdater fra nåværende lysoppsett',lambda n=name:self.save_scene(n))
            if self.dev_mode: self.btn(card,'Slett scene',lambda n=name:self.delete_scene(n),fg_color='#a83232')
        if not self.data['scenes']: ctk.CTkLabel(p,text='Ingen lagrede scener ennå.').pack(pady=20)
    def head_card(self,p,i,f):
        s=self.fixture_state(i)
        ctk.CTkLabel(p,text=f['name'],font=('Arial',22,'bold')).pack(anchor='w',padx=14,pady=(12,0))
        ctk.CTkLabel(p,text=f"{f['model']}  •  U{f['universe']} / DMX {f['address']}",text_color='#a9bfd8').pack(anchor='w',padx=14)
        status=ctk.CTkLabel(p,text=''); status.pack(anchor='w',padx=14,pady=4)
        self.previews[i]=(None,status)
        row=ctk.CTkFrame(p,fg_color='transparent'); row.pack(fill='x',padx=8,pady=4)
        for text,on,color in [('Lys på',True,'#28734e'),('Lys av',False,'#a83232')]:
            ctk.CTkButton(row,text=text,width=90,fg_color=color,command=lambda on=on:self.head_light(i,on)).pack(side='left',fill='x',expand=True,padx=4)
        model=self.data['models'][f['model']]; items={k:(label,default) for k,label,default in display_items(model)}
        order=[k for k in f.get('display_order',[]) if k in items]; order += [k for k in items if k not in order]
        params={k:(label,lo,hi) for k,label,lo,hi in PARAMS}
        def draw(parent,k):
            if k=='preview':
                canvas=tk.Canvas(parent,width=235,height=80,bg='#142235',highlightthickness=0); canvas.pack(fill='x',padx=12,pady=4); self.previews[i]=(canvas,status)
            elif k=='pattern':
                menu=ctk.CTkOptionMenu(parent,values=PATTERNS,command=lambda v:self.head_param(i,'pattern',v)); menu.set(s['pattern']); menu.pack(fill='x',padx=12,pady=4)
            elif k in params:
                label,lo,hi=params[k]; self.slider(parent,label,lo,hi,s[k],lambda v,k=k:self.head_param(i,k,v))
            else:
                j=int(k); self.channel_control(parent,i,j,model[j],items[k][0])
        folded=[]
        for k in order:
            vis=f.get('visibility',{}).get(k,items[k][1])
            if vis=='Alltid synlig': draw(p,k)
            elif vis=='Sammenleggbar': folded.append(k)
        if folded:
            body=self.fold_section(p,(f['id'],'details'),'Flere innstillinger')
            for k in folded: draw(body,k)
        ctk.CTkLabel(p,text='',height=4).pack()
    def channel_control(self,p,i,j,c,label):
        mode=c.get('control','Slider'); st=self.fixture_state(i); value=st['values'].get(j,c['off']); name=c.get('label',label)
        if mode=='Skjult': return
        if mode=='Toggle':
            def refresh():
                active=self.fixture_state(i)['values'].get(j,c['button_off'])==c['button_on']
                b.configure(text=name+(' – PÅ' if active else ' – AV'),fg_color='#28734e' if active else '#344e6c')
            def toggle():
                active=self.fixture_state(i)['values'].get(j,c['button_off'])==c['button_on']
                self.set_channel(i,j,c['button_off'] if active else c['button_on']); refresh()
            b=self.btn(p,name,toggle); refresh(); return
        if mode=='Flash':
            b=self.btn(p,name+' · FLASH',lambda:None,fg_color='#344e6c')
            def press(event):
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
        if mode=='Slider': self.slider(p,label,c['min'],c['max'],value,lambda v:self.set_channel(i,j,v))
        choices=parse_choices(c.get('choices',''))
        if choices:
            opt=ctk.CTkOptionMenu(p,values=list(choices),command=lambda v:self.choose_channel(i,j,choices[v])); opt.set(next((n for n,v in choices.items() if v==value),'Velg verdi')); opt.pack(fill='x',padx=8,pady=4)
    def release_flashes(self,event=None):
        for (i,j),(_,release,b) in list(self.flashes.items()):
            if release is not None: self.set_channel(i,j,release)
            if b.winfo_exists(): b.configure(fg_color='#344e6c')
        self.flashes.clear()
    def check_flash_focus(self,event=None):
        self.after_idle(lambda: self.release_flashes() if self.focus_displayof() is None else None)
    def fold_section(self,parent,key,title):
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
        s=self.fixture_state(i); s[k]=v; s['active']=True
    def head_light(self,i,on,refresh=True):
        s=self.fixture_state(i); s['active']=True; s['on']=on
        if on:
            for j,c in enumerate(self.data['models'][self.data['fixtures'][i]['model']]):
                if c['role'] in ['Dimmer','Shutter'] and s['values'].get(j,c['off'])==c['off']:s['values'][j]=c['max']
        if refresh:self.control()
    def all_lights(self,on):
        for i in range(len(self.data['fixtures'])):self.head_light(i,on,False)
        self.control()
    def all_pattern(self,v):
        for i in range(len(self.data['fixtures'])):self.head_param(i,'pattern',v)
        self.control()
    def stop_all(self):self.all_pattern('Statisk')
    def update_previews(self):
        for i,(canvas,status) in getattr(self,'previews',{}).items():
            s=self.fixture_state(i); status.configure(text=('● Lys på' if s['on'] else '○ Lys av')+'  |  '+s['pattern'],text_color='#80d6a3' if s['on'] else '#a9bfd8')
            if canvas is None: continue
            w=max(1,canvas.winfo_width()); h=max(1,canvas.winfo_height()); canvas.delete('all')
            canvas.create_line(w/2,8,w/2,h-8,fill='#405675'); canvas.create_line(8,h/2,w-8,h/2,fill='#405675')
            x,y=s.get('position',(0,0)); x=8+x/255*max(0,w-16); y=8+y/255*max(0,h-16)
            canvas.create_oval(x-5,y-5,x+5,y+5,fill='#73b7ff' if s['on'] else '#8291a5',outline='')
            status.configure(text=('● Lys på' if s['on'] else '○ Lys av')+'  |  '+s['pattern'],text_color='#80d6a3' if s['on'] else '#a9bfd8')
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
        if lo==hi:return
        s=ctk.CTkSlider(p,width=220,from_=lo,to=hi,number_of_steps=steps,command=change); s.set(max(lo,min(hi,quantize(value)))); s.pack(fill='x',padx=8,pady=3); self.protect_slider_wheel(s)
    def set_channel(self,i,j,v):
        s=self.fixture_state(i); s['active']=True; s['values'][j]=round(v)
        c=self.data['models'][self.data['fixtures'][i]['model']][j]
        if c.get('control')=='Toggle' and c['role'] in ['Dimmer','Shutter','Rød','Grønn','Blå','Hvit'] and v!=c['off']:
            s['on']=True
    def set_param(self,k,v):
        for i in self.selected:s=self.fixture_state(i); s[k]=v; s['active']=True
    def set_on(self,on):
        for i in self.selected:
            s=self.fixture_state(i); s['active']=True;s['on']=on
            for j,c in enumerate(self.data['models'][self.data['fixtures'][i]['model']]):
                if c['role'] in ['Dimmer','Shutter'] and on and s['values'].get(j,c['off'])==c['off']:s['values'][j]=c['max']
        self.control()
    def zero(self):self.release_flashes(); self.states.clear(); self.frames={u:bytearray(512) for u in range(1,9)}; self.control()
    def tick(self):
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
                role=c['role']; v=s['values'].get(j,c.get('button_off',c['off']) if c.get('control')=='Toggle' else c['off'])
                if role in ['Pan','Pan Fine','Tilt','Tilt Fine']:
                    q=round(pos[role.startswith('Tilt')]/255*65535); v=q%256 if role.endswith('Fine') else q//256
                elif role in ['Dimmer','Shutter','Rød','Grønn','Blå','Hvit'] and not s['on']:v=c['off']
                if not s['active']: v=0
                if (i,j) in self.flashes: v=self.flashes[i,j][0]
                self.frames[f['universe']][f['address']-1+j]=max(0,min(255,int(v)))
        self.update_previews()
        if self.monitor is not None:
            u=int(self.universe.get()); b=self.frames[u]; self.monitor.configure(text='\n'.join('  '.join(f'{j+1:03}: {b[j]:03}' for j in range(k,k+8)) for k in range(0,512,8)))
        self.after(25,self.tick)
    def monitor_page(self):
        if not self.require_dev(): return
        p=self.page('DMX Monitor'); self.universe=ctk.CTkOptionMenu(p,values=[str(i) for i in range(1,9)]); self.universe.pack(); self.monitor=ctk.CTkLabel(p,text='',font=('Consolas',14),justify='left'); self.monitor.pack(pady=10)
    def settings(self):
        p=self.page('Innstillinger'); self.btn(p,'Deaktiver Dev-mode' if self.dev_mode else 'Aktiver Dev-mode',self.toggle_dev);  ctk.CTkLabel(p,text='Utgang: Simulering (ingen fysisk DMX sendes)\nUSB-DMX legges til når adaptermodell er kjent.\nKonfigurasjon: '+str(DATA),wraplength=700).pack(pady=20)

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
