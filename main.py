import customtkinter as ctk
import tkinter as tk
from tkinter import messagebox, colorchooser, filedialog
import json, math, time, random, copy, uuid
from pathlib import Path
import os, sys
from dmx_output import DMXOutput

ROOT=Path(__file__).resolve().parent
if getattr(sys, 'frozen', False):
    ROOT = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'Elektra' / 'Moving Head Control'
    ROOT.mkdir(parents=True, exist_ok=True)
DATA=ROOT/'data.json'
SHOW_SNAPSHOT=ROOT/'show_snapshot.json'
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
            items.append((key,ctrl.get('label') or channel_name(c)+' · kanal '+str(j+1),ctrl.get('visibility','Alltid synlig' if c['role']=='Dimmer' else 'Sammenleggbar')))
    return items

def channel_name(c):
    return c.get('name','').strip() or c['role']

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

EFFECT_KEYS={'Bevegelse':'movement_effect','Lys':'light_effect'}
WAVES=['Sinus','Trekant','Firkant','Sagtenn','Random','Konstant','Kurve','Trinn']
def category(c):
    return c.get('effect_category','Bevegelse' if c['role'] in ('Pan','Pan Fine','Tilt','Tilt Fine','Motorhastighet') else 'Ingen' if c['role'] in ('Ubrukt','Egendefinert') else 'Lys')
def effect_compatible(e,model,kind):
    if not isinstance(e,dict) or e.get('kind')!=kind or e.get('model')!=electrical_model(model): return False
    try:
        return all(0<=int(j)<len(model) and category(model[int(j)])==kind and (kind=='Bevegelse' or model[int(j)]['role'] not in ('Pan','Tilt')) and model[int(j)]['role'] not in ('Pan Fine','Tilt Fine','Ubrukt') for j in e['tracks'])
    except (KeyError,TypeError,ValueError): return False

def wave_value(track,t):
    cycles=t*track['hz']+track['phase']/360; x=cycles%1; w=track['wave']
    if w=='Sinus': y=(1-math.cos(2*math.pi*x))/2
    elif w=='Trekant': y=1-abs(2*x-1)
    elif w=='Firkant': y=float(x<.5)
    elif w=='Sagtenn': y=x
    elif w=='Random': y=random.Random(math.floor(cycles)).random()
    elif w=='Konstant': y=0
    else:
        points=track['points']; q=x*len(points); i=int(q)%len(points); y=points[i] if w=='Trinn' else points[i]+(points[(i+1)%len(points)]-points[i])*(q-int(q))
    if track.get('invert'): y=1-y
    return track['lo']+(track['hi']-track['lo'])*y

def effect_values(e,model,f,st,t,kind):
    if not effect_compatible(e,model,kind): return {}
    out={}
    for key,track in e['tracks'].items():
        j=int(key); role=model[j]['role']; v=wave_value(track,t)
        if role in ('Pan','Tilt'):
            axis=role.lower(); v=max(0,min(255,st[axis]+(v/255*2-1)*st['width' if axis=='pan' else 'height']))
            if f.get('invert_'+axis): v=255-v
            q=round(v/255*65535); out[j]=q//256
            for k,c in enumerate(model):
                if c['role']==role+' Fine': out[k]=q%256
        else: out[j]=round(v)
    return out

def load():
    d=json.loads(DATA.read_text(encoding='utf-8')) if DATA.exists() else {'models':{},'fixtures':[]}
    d.setdefault('presets',{}); d.setdefault('show_buttons',[]); d.setdefault('scenes',{}); d.setdefault('model_groups',{})
    d.setdefault('effects',{})
    for f in d['fixtures']: f.setdefault('id',uuid.uuid4().hex)
    return d

def write_project_json(path,payload):
    tmp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)

def read_project(path):
    p=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(p,dict) or p.get('format')!='elektra-light-project' or p.get('version')!=1:
        raise ValueError('Ukjent prosjektformat eller versjon.')
    d=p['data']; snapshot=p.get('snapshot'); d.setdefault('effects',{})
    if not isinstance(d['effects'],dict): raise ValueError('Ugyldige effekter')
    for key,kind in [('models',dict),('fixtures',list),('scenes',dict),('presets',dict),('show_buttons',list),('model_groups',dict)]:
        if not isinstance(d.get(key),kind): raise ValueError('Ugyldig prosjektfelt: '+key)
    ids=set()
    for f in d['fixtures']:
        if not isinstance(f.get('id'),str) or f['id'] in ids: raise ValueError('Ugyldig eller duplisert armatur-ID')
        ids.add(f['id'])
        if not isinstance(f['address'],int) or not isinstance(f['universe'],int): raise ValueError('Ugyldig DMX-adresse')
    for model in d['models'].values():
        if not isinstance(model,list) or not 1<=len(model)<=512: raise ValueError('Ugyldig armaturmodell')
        for c in model:
            if not isinstance(c,dict) or not all(k in c for k in ('role','min','max','off')): raise ValueError('Ugyldig kanalmodell')
    validate(d['models'],d['fixtures'])
    if snapshot is not None and (not isinstance(snapshot,dict) or not isinstance(snapshot.get('scene'),dict) or not isinstance(snapshot.get('saved'),str)):
        raise ValueError('Ugyldig lagret lysoppsett')
    return d,snapshot

class App(ctk.CTk):
    def __init__(self):
        super().__init__(); self.title('Elektra Moving Head Control'); self.geometry('1200x800'); self.minsize(850,600)
        self.sequence_takeover=None; self.preset_flash={}; self.flash_keys={}; self.flash_serial=0; self.playback=None; self.play_status=None; self.flashes={}; self.dev_mode=False; self.data=load(); self.expanded_sections=set(); self.states={}; self.frames={u:bytearray(512) for u in range(1,9)}; self.selected=set(); self.monitor=None; self.monitor_window=None; self.external_monitor=None; self.external_universe=None; self.last=time.monotonic()
        self.takeover_border=ctk.CTkFrame(self,fg_color='transparent',corner_radius=0); self.takeover_border.pack(fill='both',expand=True)
        self.window_content=ctk.CTkFrame(self.takeover_border,corner_radius=0); self.window_content.pack(fill='both',expand=True,padx=5,pady=5)
        self.nav=ctk.CTkFrame(self.window_content,width=210,fg_color='#20334B'); self.nav.pack(side='left',fill='y',padx=8,pady=8)
        ctk.CTkLabel(self.nav,text='ELEKTRA\nMoving Head Control',font=('Arial',20,'bold')).pack(pady=12,padx=10)
        self.nav_items=ctk.CTkScrollableFrame(self.nav,width=210,height=100,fg_color='transparent')
        self.rebuild_nav()
        self.blackout_button=self.btn(self.nav,'SLÅ AV ALT',self.zero,fg_color='#a83232',height=46,font=('Arial',16,'bold')); self.blackout_button.pack_forget(); self.dmx_status=ctk.CTkLabel(self.nav,text='Kobler til uDMX ...',wraplength=185); self.dmx_status.pack(side='bottom',pady=8); self.blackout_button.pack(side='bottom',fill='x',padx=8,pady=4)
        self.takeover_status=ctk.CTkLabel(self.nav,text='',wraplength=185,fg_color='#a83232',corner_radius=6)
        self.takeover_stop=ctk.CTkButton(self.nav,text='Stopp Takeover-sekvens',command=self.stop_sequence_takeover,fg_color='#826334')
        self.nav_items.pack(fill='both',expand=True,padx=2,pady=4)
        self.bind_class('ElektraSliderWheel', '<MouseWheel>', self.scroll_slider_wheel)
        self.bind_class('ElektraSliderWheel', '<Button-4>', self.scroll_slider_wheel)
        self.bind_class('ElektraSliderWheel', '<Button-5>', self.scroll_slider_wheel)
        self.bind_all('<ButtonRelease-1>',self.release_flashes,add='+'); self.bind_all('<KeyPress>',self.flash_key_press,add='+'); self.bind_all('<KeyRelease>',self.flash_key_release,add='+'); self.bind('<FocusOut>',self.check_flash_focus,add='+'); self.body=ctk.CTkFrame(self.window_content); self.body.pack(side='left',fill='both',expand=True,padx=8,pady=8); self.control(); self.after(25,self.tick)

        BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        self.iconbitmap(os.path.join(BASE_DIR, "ELC+.ico"))

        self.title('Elektra Moving Head Control')
        self.geometry('1200x800')
        self.minsize(850,600)
        self.dmx_output = DMXOutput(hz=25)
        self.closing = False
        self.protocol('WM_DELETE_WINDOW', self.close_app)
        self.dmx_output.start()
        self.after(100,self.channel_ui_tick)

    def close_app(self):
        self.stop_effect_test()
        if self.closing: return
        self.closing = True
        self.release_flashes()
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
        items=[('Lysstyring',self.control),('Sekvenser',self.show_page)]
        if self.dev_mode:
            items += [('Scener',self.scenes_page),('Presets',self.presets_page),('Bevegelseseffekter',lambda:self.effects_page('Bevegelse')),('Lyseffekter',lambda:self.effects_page('Lys')),('Armaturer',self.fixtures),('Armaturmodeller',self.models),('Kanalstyring',self.channel_page),('DMX Monitor',self.monitor_page),('Innstillinger',self.settings)]
        for name,fn in items:
            self.btn(self.nav_items,name,fn,height=42,font=('Arial',15,'bold'),fg_color='#405f83',hover_color='#537ba5',border_width=1,border_color='#7894b5',anchor='w')
        self.btn(self.nav_items,'Deaktiver Dev-mode' if self.dev_mode else 'Aktiver Dev-mode',self.toggle_dev,height=34,font=('Arial',13,'bold'),fg_color='#826334' if self.dev_mode else '#344e6c')
    def toggle_dev(self):
        self.dev_mode=not self.dev_mode
        if not self.dev_mode: self.close_monitor_window()
        self.rebuild_nav(); self.control()
    def compact_grid(self,p):
        grid=ctk.CTkFrame(p,fg_color='transparent'); grid.pack(fill='x',pady=8)
        cards=[]
        def reflow(event=None):
            cols=max(1,grid.winfo_width()//220)
            for i,card in enumerate(cards):
                card.grid(row=i//cols,column=i%cols,sticky='nw',padx=5,pady=5)
        grid.bind('<Configure>',reflow,add='+')
        def add_card():
            card=ctk.CTkFrame(grid,width=210,fg_color='#20334B')
            cards.append(card); reflow(); return card
        return add_card
    def move_panel_item(self, collection, index, delta):
        if not self.require_dev(): return
        d=copy.deepcopy(self.data)
        items=list(d[collection].items()) if collection=='scenes' else d[collection]
        target=index+delta
        if not (0<=index<len(items) and 0<=target<len(items)): return
        items[index],items[target]=items[target],items[index]
        if collection=='scenes': d[collection]=dict(items)
        try: self.save(d,reset=False)
        except Exception as e: return self.error(e)
        if collection=='scenes': self.scenes_page()
        else: self.show_page()
    def panel_order_controls(self, card, collection, index):
        if not self.dev_mode: return
        row=ctk.CTkFrame(card,fg_color='transparent'); row.pack(fill='x',padx=8,pady=4)
        count=len(self.data[collection])
        for text,delta in [('←',-1),('→',1)]:
            ctk.CTkButton(row,text=text,width=45,height=28,
                state='normal' if 0<=index+delta<count else 'disabled',
                command=lambda delta=delta:self.move_panel_item(collection,index,delta)).pack(side='left',expand=True,fill='x',padx=2)
    def require_dev(self):
        if self.dev_mode: return True
        self.error('Aktiver Dev-mode under Innstillinger først.')
        return False
    def btn(self,p,t,fn,**kw):
        if getattr(self,"large_editor_buttons",False):
            kw.setdefault("height",40); kw.setdefault("font",("Arial",15))
        b=ctk.CTkButton(p,text=t,command=fn,**kw); b.pack(fill='x',padx=8,pady=4); return b
    def page(self,title):
        self.stop_effect_test()
        self.current_page=title; self.channel_rows=[]
        self.play_status=None
        self.large_editor_buttons=title in ("Armaturmodeller","Armaturer","Opprett armaturmodell","Rediger armaturmodell","Legg til armatur","Rediger armatur"); self.release_flashes(); self.monitor=None; self.previews={}; self.control_refresh=[]
        for w in self.body.winfo_children():
            if w is getattr(self,"channel_cache",None): w.pack_forget()
            else: w.destroy()
        ctk.CTkLabel(self.body,text=title,font=('Arial',26,'bold')).pack(anchor='w',padx=20,pady=12)
        p=ctk.CTkScrollableFrame(self.body); p.pack(fill='both',expand=True,padx=10,pady=10); self.scroll_page=p; return p
    def save(self,d,reset=True):
        if not self.dev_mode: raise PermissionError("Dev-mode kreves for å endre konfigurasjon")
        validate(d['models'],d['fixtures']); tmp=DATA.with_suffix('.tmp'); tmp.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(DATA); self.data=d
        if reset:
            cache=getattr(self,"channel_cache",None)
            if cache is not None: cache.destroy(); self.channel_cache=None; self.channel_rows=[]
        if reset: self.stop_sequence_takeover(); self.release_flashes(); self.stop_playback(); self.states.clear(); self.selected.clear()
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
        ctk.CTkLabel(area,text='Funksjon | Kanalnavn | Min | Maks | Av-verdi | Valg | Effektkategori').pack(anchor='w')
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
            channel_label=ctk.CTkEntry(r,width=125,placeholder_text='Kanalnavn'); channel_label.insert(0,c.get('name','')); channel_label.pack(side='left',padx=3)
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
            cat=ctk.CTkOptionMenu(r,values=['Bevegelse','Lys','Ingen'],width=100); cat.set(category(c)); cat.pack(side='left')
            item=(r,role,es,lab,extra,widgets,cat,channel_label); rows.append(item)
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
                for _,role,es,_,extra,widgets,cat,channel_label in rows:
                    lo,hi,off=map(lambda e:int(e.get()),es[:3]); assert 0<=lo<=hi<=255 and 0<=off<=255,'Ugyldig kanalverdi'; choices=es[3].get(); parse_choices(choices); channel=dict(role=role.get(),min=lo,max=hi,off=off,choices=choices,controls=[])
                    channel['effect_category']=cat.get(); channel['name']=channel_label.get().strip()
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
        messagebox.showinfo('Scene lagret',f'{name} er tilgjengelig under Scener.',parent=self)
        self.scenes_page()
    def activate_scene(self,name,show=True):
        if show: self.stop_playback()
        if name not in self.data['scenes']: return False
        scene=self.data['scenes'][name]; new={}; skipped=[]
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
        if any(step.get('scene')==name for b in self.data['show_buttons'] for step in b.get('steps',[])): return self.error('Scenen brukes av en showknapp. Fjern koblingen først.')
        d=copy.deepcopy(self.data); del d['scenes'][name]
        try: self.save(d,reset=False)
        except Exception as e: return self.error(e)
        self.scenes_page()
    def scenes_page(self):
        if not self.require_dev(): return
        p=self.page('Scener')
        self.scene_status=ctk.CTkLabel(p,text='Velg en scene for å hente frem lysoppsettet.'); self.scene_status.pack(pady=8)
        self.btn(p,'Til lysstyring',self.control)
        if self.dev_mode: self.btn(p,'+ Lagre nåværende lysoppsett',self.save_scene,fg_color='#28734e')
        add_card=self.compact_grid(p)
        for i,(name,scene) in enumerate(self.data['scenes'].items()):
            card=add_card()
            self.btn(card,name if len(name)<=22 else name[:21]+'…',lambda n=name:self.activate_scene(n),width=190,height=52,font=('Arial',15,'bold'))
            ctk.CTkLabel(card,text=f'{len(scene)} armaturer').pack()
            if self.dev_mode: self.btn(card,'Oppdater scene',lambda n=name:self.save_scene(n))
            if self.dev_mode: self.btn(card,'Slett scene',lambda n=name:self.delete_scene(n),fg_color='#a83232')
            self.panel_order_controls(card,'scenes',i)
        if not self.data['scenes']: ctk.CTkLabel(p,text='Ingen lagrede scener ennå.').pack(pady=20)
    def playback_message(self,text):
        self.playback_text=text
        if self.play_status is not None and self.play_status.winfo_exists():
            self.play_status.configure(text=text)
    def stop_playback(self,restore=False,message=None):
        p=self.playback
        if p is None: return
        self.playback=None
        if restore:
            self.states=copy.deepcopy(p['previous_states'])
            self.playback_message(message or 'Stoppet – tidligere oppsett gjenopprettet')
            if self.current_page=='Lysstyring': self.control()
        else:
            self.playback_message(message or 'Stoppet – siste scene beholdes')
    def save_show_snapshot(self):
        if not self.data['fixtures']: return self.error('Ingen armaturer å lagre')
        if self.preset_flash or self.flashes:
            return self.error('Slipp Flash før du lagrer oppsettet.')
        try:
            snapshot=dict(scene=self.capture_scene(), saved=time.strftime('%d.%m.%Y %H:%M:%S'))
            tmp=SHOW_SNAPSHOT.with_suffix('.tmp')
            tmp.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2),encoding='utf-8')
            tmp.replace(SHOW_SNAPSHOT)
        except Exception as e: return self.error(e)
        self.snapshot_status.configure(text='Lagret: '+snapshot['saved'])
        self.snapshot_restore.configure(state='normal')
        self.playback_message('Nåværende oppsett lagret')

    def restore_show_snapshot(self):
        try:
            snapshot=json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8'))
            scene=snapshot['scene']; new={}
            for i,f in enumerate(self.data['fixtures']):
                entry=scene.get(f['id'])
                if entry is None or electrical_model(entry['model'])!=electrical_model(self.data['models'][f['model']]):
                    raise ValueError('Armaturkonfigurasjonen er endret. Lagre et nytt oppsett først.')
                st=copy.deepcopy(entry['state']); st['values']={int(k):v for k,v in st['values'].items()}; new[i]=st
            if not new or len(new)!=len(scene):
                raise ValueError('Armaturkonfigurasjonen er endret. Lagre et nytt oppsett først.')
        except Exception as e: return self.error(e)
        self.stop_playback()
        self.states=new; self.frames={u:bytearray(512) for u in range(1,9)}
        self.playback_message('Lagret oppsett gjenopprettet')

    def show_page(self):
        p=self.page('Sekvenser'); self.flash_keys={}
        # Fixed toolbar outside the scrolling show grid.
        toolbar=ctk.CTkFrame(self.body,fg_color='#20334B'); toolbar.pack(fill='x',padx=10,pady=4,before=p._parent_frame)
        ctk.CTkButton(toolbar,text='Lagre nåværende oppsett',command=self.save_show_snapshot,fg_color='#28734e',height=42).pack(side='left',expand=True,fill='x',padx=6,pady=8)
        self.snapshot_restore=ctk.CTkButton(toolbar,text='Gjenopprett oppsett',command=self.restore_show_snapshot,height=42,state='normal' if SHOW_SNAPSHOT.exists() else 'disabled')
        self.snapshot_restore.pack(side='left',expand=True,fill='x',padx=6,pady=8)
        try: status='Lagret: '+json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8'))['saved']
        except Exception: status='Ingen gyldig lagring ennå'
        self.snapshot_status=ctk.CTkLabel(self.body,text=status); self.snapshot_status.pack(before=p._parent_frame,anchor='w',padx=18)
        self.play_status=ctk.CTkLabel(p,text=getattr(self,'playback_text','Velg en showknapp')); self.play_status.pack(pady=8)
        self.btn(p,'Stopp sekvens',self.stop_show_sequences,fg_color='#a83232')
        if self.dev_mode:
            self.btn(p,'+ Ny sekvens (scene/preset)',self.show_editor)
            self.btn(p,'+ Ny presetknapp',self.preset_button_editor)
        add_card=self.compact_grid(p)
        for i,b in enumerate(self.data['show_buttons']):
            card=add_card()
            if 'preset' not in b and not b.get('steps'):
                self.btn(card,b.get('name','Ukjent knapp'),lambda:self.error('Knappen mangler scene eller preset. Rediger knappen først.'),width=190,height=55)
                ctk.CTkLabel(card,text='Mangler scene eller preset').pack()
                if self.dev_mode: self.btn(card,'Rediger',lambda i=i:self.show_editor(i))
                self.panel_order_controls(card,'show_buttons',i)
                continue
            if 'preset' in b and b.get('mode')=='Flash':
                level=max(0,min(4,int(b.get('takeover',0))))
                key=str(len(self.flash_keys)+1) if len(self.flash_keys)<9 else None
                button=self.btn(card,b['name'][:16]+f' · F{level}',lambda:None,width=190,height=55,font=('Arial',15,'bold'),fg_color=b.get('color','#344e6c'))
                args=(b['preset'],button,b.get('color','#344e6c'),level)
                if key:
                    self.flash_keys[key]=args
                    ctk.CTkLabel(card,text=f'Hold {key} · Takeover {level}').pack()
                def press(event,args=args):
                    self.start_preset_flash('mouse',*args)
                    return 'break'
                def bind_press(w):
                    w.bind('<ButtonPress-1>',press,add='+')
                    for child in w.winfo_children(): bind_press(child)
                for child in button.winfo_children(): bind_press(child)
            else:
                self.btn(card,b['name'] if len(b['name'])<=22 else b['name'][:21]+'…',lambda b=b:self.activate_preset(b['preset']) if 'preset' in b else self.start_playback(b),width=190,height=55,font=('Arial',15,'bold'),fg_color=b.get('color','#344e6c'))
            ctk.CTkLabel(card,text=("Preset: "+self.data["presets"].get(b["preset"],{}).get("name","Mangler") if "preset" in b else f"{len(b['steps'])} trinn · "+('Loop' if b.get('loop',False) else 'Én gang')+(' · TAKEOVER-SEKVENS' if b.get('sequence_takeover', b.get('scene_takeover', False)) else '')),wraplength=190).pack()
            if self.dev_mode: self.btn(card,'Rediger',lambda i=i,b=b:self.preset_button_editor(i) if 'preset' in b else self.show_editor(i))
            self.panel_order_controls(card,'show_buttons',i)
    def show_editor(self,index=None):
        if not self.require_dev(): return
        options={f'Scene: {n}':('scene',n) for n in self.data['scenes']}
        options.update({f"Preset {i+1}: {v['name']}":('preset',k) for i,(k,v) in enumerate(self.data['presets'].items())})
        names=list(options)
        if not names: return self.error('Lagre minst én scene eller ett preset først')
        b=self.data['show_buttons'][index] if index is not None else {}
        p=self.page('Rediger sekvensknapp'); name=self.entry(p,'Knappnavn',b.get('name','')); color=self.entry(p,'Knappfarge (hex)',b.get('color','#344e6c'))
        loop=tk.BooleanVar(value=b.get('loop',False)); ctk.CTkCheckBox(p,text='Gjenta sekvens (loop)',variable=loop).pack(anchor='w',padx=8,pady=8)
        takeover=tk.BooleanVar(value=b.get('sequence_takeover', b.get('scene_takeover', False))); ctk.CTkCheckBox(p,text='Takeover-sekvens – eksklusiv DMX-utgang',variable=takeover).pack(anchor='w',padx=8,pady=8)
        area=ctk.CTkFrame(p); area.pack(fill='x'); rows=[]
        def move(item,delta):
            i=rows.index(item); j=i+delta
            if 0<=j<len(rows): rows[i],rows[j]=rows[j],rows[i]; reorder()
        def reorder():
            for row,_,_ in rows: row.pack_forget()
            for row,_,_ in rows: row.pack(fill='x',pady=3)
        def add(step=None):
            step=step or {}; row=ctk.CTkFrame(area); scene=ctk.CTkOptionMenu(row,values=names); scene.set(next((label for label,(kind,key) in options.items() if step.get(kind)==key), names[0] if not step else 'Mangler – velg på nytt')); scene.pack(side='left',fill='x',expand=True,padx=4)
            seconds=ctk.CTkEntry(row,width=90); seconds.insert(0,str(step.get('seconds',5))); seconds.pack(side='left',padx=4)
            item=(row,scene,seconds); rows.append(item)
            for t,d in [('↑',-1),('↓',1)]: ctk.CTkButton(row,text=t,width=30,command=lambda d=d:move(item,d)).pack(side='left')
            ctk.CTkButton(row,text='−',width=30,command=lambda:(rows.remove(item),row.destroy())).pack(side='left'); reorder()
        ctk.CTkLabel(area,text='Scene / preset | Varighet (sekunder) | Rekkefølge').pack(anchor='w')
        for step in (b.get('steps') or [{}]): add(step)
        self.btn(p,'+ Legg til trinn',add)
        def save():
            try:
                n=name.get().strip(); col=color.get().strip(); assert n and rows,'Oppgi navn og minst ett trinn'; assert len(col)==7 and col.startswith('#'),'Bruk hex-farge'; int(col[1:],16)
                steps=[{options[sc.get()][0]:options[sc.get()][1], 'seconds':float(sec.get().replace(',','.'))} for _,sc,sec in rows]
                assert all(math.isfinite(x['seconds']) and .1<=x['seconds']<=86400 for x in steps),'Varighet må være 0,1–86400 sekunder'
                d=copy.deepcopy(self.data); item=dict(name=n,color=col,loop=loop.get(),steps=steps,sequence_takeover=takeover.get())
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
    def stop_show_sequences(self):
        self.stop_playback(restore=True); self.stop_sequence_takeover()

    def stop_sequence_takeover(self):
        self.sequence_takeover=None
        self.takeover_border.configure(fg_color='transparent')
        self.takeover_status.pack_forget()
        self.takeover_stop.pack_forget()

    def start_sequence_takeover(self,b):
        self.stop_effect_test()
        # Freeze scene definitions, not the underlying manual state.
        try:
            steps=[]
            for step in b['steps']:
                if 'preset' in step:
                    item=self.data['presets'][step['preset']]
                    fixtures={f['id']:f for f in self.data['fixtures']}
                    for fid,target in item['targets'].items():
                        if fid not in fixtures or electrical_model(self.data['models'][fixtures[fid]['model']])!=target['model']: raise ValueError('Inkompatibelt preset: '+item['name'])
                    seconds=float(step['seconds'])
                    if not math.isfinite(seconds) or seconds<=0: raise ValueError('Ugyldig varighet')
                    steps.append((item['name'],seconds,{'preset':copy.deepcopy(item)})); continue
                scene=self.data['scenes'][step['scene']]; states={}
                for i,f in enumerate(self.data['fixtures']):
                    entry=scene[f['id']]
                    if electrical_model(entry['model'])!=electrical_model(self.data['models'][f['model']]):
                        raise ValueError('Inkompatibel armaturmodell: '+f['name'])
                    st=copy.deepcopy(entry['state']); st['values']={int(k):v for k,v in st['values'].items()}
                    if st.pop('on',True) is False:
                        for j,c in enumerate(self.data['models'][f['model']]):
                            if c['role'] in ['Dimmer','Shutter','Rød','Grønn','Blå','Hvit']: st['values'][j]=c['off']
                    states[i]=st
                seconds=float(step['seconds'])
                if not math.isfinite(seconds) or seconds<=0: raise ValueError('Ugyldig varighet')
                steps.append((step['scene'],seconds,states))
            if not steps or not self.data['fixtures']: raise ValueError('Ingen scener eller armaturer')
        except Exception as e: return self.error('Takeover kan ikke startes: '+str(e))
        self.sequence_takeover=dict(name=b['name'],steps=steps,loop=b.get('loop',False),index=0,deadline=0,states=copy.deepcopy(self.states))
        self.advance_sequence_takeover()

    def advance_sequence_takeover(self):
        p=self.sequence_takeover
        if p is None or time.monotonic()<p['deadline']: return
        i=p['index']
        if i>=len(p['steps']):
            if not p['loop']: self.stop_sequence_takeover(); return
            i=0
        name,seconds,states=p['steps'][i]
        if 'preset' in states: self.apply_preset_states(states['preset'],p['states'])
        else: p['states']=copy.deepcopy(states)
        p['index']=i+1; p['deadline']=time.monotonic()+seconds
        self.takeover_border.configure(fg_color='#FF2020')
        if not self.takeover_status.winfo_manager():
            self.takeover_status.pack(fill='x',padx=8,pady=6,before=self.nav_items._parent_frame)
            self.takeover_stop.pack(side='bottom',fill='x',padx=8,pady=4,before=self.nav_items._parent_frame)
        self.takeover_status.configure(text=f"TAKEOVER-SEKVENS AKTIV\n{p['name']}\n{i+1}/{len(p['steps'])}: {name}",fg_color='#a83232')

    def start_playback(self,b):
        if b.get('sequence_takeover', b.get('scene_takeover', False)): return self.start_sequence_takeover(b)
        if not b.get('steps'): return self.error('Knappen mangler scener. Rediger knappen først.')
        self.stop_playback(restore=True); self.playback=dict(button=copy.deepcopy(b),index=0,deadline=0,previous_states=copy.deepcopy(self.states)); self.advance_playback()
    def advance_playback(self):
        p=self.playback
        if p is None or time.monotonic()<p['deadline']: return
        b=p['button']; steps=b.get('steps',[]); i=p['index']
        if not steps:
            self.stop_playback(restore=True); return
        if i>=len(steps):
            if not b.get('loop',False):
                self.stop_playback(restore=True,message='Ferdig – tidligere oppsett gjenopprettet'); return
            i=0
        step=steps[i]
        if 'preset' in step:
            label=self.data['presets'].get(step['preset'],{}).get('name','Mangler preset')
            ok=self.activate_preset(step['preset'],show=False)
        else:
            label=step['scene']; ok=self.activate_scene(label,show=False)
        if not ok:
            self.stop_playback(restore=True,message='Stoppet: inkompatibelt eller manglende trinn '+label+' – tidligere oppsett gjenopprettet'); return
        p['index']=i+1; p['deadline']=time.monotonic()+step['seconds']; self.playback_message(f"{b['name']} · {i+1}/{len(steps)} · {label}")
        if getattr(self,'control_panel',None) is not None and self.control_panel.winfo_exists(): self.control()

    def effect_options(self,model,kind,current=None):
        opts={'Ingen custom-effekt':None}
        for ident,e in self.data.get('effects',{}).items():
            if effect_compatible(e,model,kind): opts[e['name']+' · '+ident[:6]]=e
        if effect_compatible(current,model,kind) and current not in opts.values(): opts['Lagret: '+current['name']]=current
        return opts

    def effects_page(self,kind):
        if not self.require_dev(): return
        p=self.page('Bevegelseseffekter' if kind=='Bevegelse' else 'Lyseffekter')
        for name in self.data['models']:
            self.btn(p,'+ Ny effekt – '+name,lambda name=name:self.effect_editor(kind,name))
        for ident,e in self.data.get('effects',{}).items():
            if e['kind']!=kind: continue
            self.btn(p,e['name'],lambda ident=ident,e=e:self.effect_editor(kind,e['model_name'],ident))

    def effect_editor(self,kind,model_name,ident=None):
        if not self.require_dev(): return
        model=self.data['models'].get(model_name)
        if model is None: return self.error('Armaturmodellen finnes ikke')
        old=self.data.get('effects',{}).get(ident,{})
        p=self.page('Rediger '+kind.lower()+'seffekt'); name=self.entry(p,'Navn',old.get('name',''))
        ctk.CTkLabel(p,text='Pan/Tilt: 0–255 tilsvarer -100 til +100 % av bredde/høyde. Andre kanaler: direkte DMX.\nVelg kanal og kurveform. Grafen viser én periode.').pack(anchor='w',padx=8)
        testbar=ctk.CTkFrame(p); testbar.pack(fill='x',padx=8,pady=8)
        ctk.CTkLabel(testbar,text='Live-test på fysisk armatur',font=('Arial',16,'bold')).pack(anchor='w',padx=8)
        targets={f"{f['name']} · U{f['universe']} / {f['address']}":i for i,f in enumerate(self.data['fixtures']) if f['model']==model_name}
        target=ctk.CTkOptionMenu(testbar,values=list(targets) or ['Ingen kompatible armaturer'],command=lambda _:self.stop_effect_test()); target.pack(fill='x',padx=8,pady=4)
        status=ctk.CTkLabel(testbar,text='Test av'); status.pack(anchor='w',padx=8)
        rows=[]
        for j,c in enumerate(model):
            if category(c)!=kind or c['role'] in ('Pan Fine','Tilt Fine','Ubrukt') or (kind=='Lys' and c['role'] in ('Pan','Tilt')): continue
            tr=old.get('tracks',{}).get(str(j),{})
            rows.append(self.effect_track_editor(p,j,c,tr))
        def read_effect():
                n=name.get().strip(); tracks={}
                for j,on,w,fields,points,inv in rows:
                    if not on.get(): continue
                    lo,hi,hz,phase=[float(x.get().replace(',','.')) for x in fields]
                    pts=[float(x.replace(',','.')) for x in points.get().split(';')] if w.get() in ('Kurve','Trinn') else [0,1]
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
                status.configure(text='LIVE-TEST AKTIV',text_color='#ffbd65')
            except Exception as e: self.error(e)
        self.btn(testbar,'Start live-test',start_test,fg_color='#28734e')
        self.btn(testbar,'Stopp live-test',self.stop_effect_test,fg_color='#a83232')
        def save():
            try:
                effect=read_effect()
                if not effect['name']: raise ValueError('Oppgi navn')
                d=copy.deepcopy(self.data); d.setdefault('effects',{})[ident or uuid.uuid4().hex]=effect
                self.save(d,reset=False); self.effects_page(kind)
            except Exception as e: self.error(e)
        self.btn(p,'Lagre effekt',save,fg_color='#28734e')
        if ident:
            def delete():
                if not messagebox.askyesno('Slett effekt','Slette fra biblioteket? Lagrede scener og presets beholder sine kopier.',parent=self): return
                d=copy.deepcopy(self.data); del d['effects'][ident]; self.save(d,reset=False); self.effects_page(kind)
            self.btn(p,'Slett effekt',delete,fg_color='#a83232')

    def stop_effect_test(self):
        test=getattr(self,'effect_test',None)
        self.effect_test=None
        if test and test['status'].winfo_exists():
            test['status'].configure(text='Test av',text_color=('gray10','gray90'))

    def apply_effect_test(self,dt):
        test=getattr(self,'effect_test',None)
        if not test: return
        if not self.dev_mode or self.sequence_takeover is not None:
            self.stop_effect_test(); return
        try:
            effect=test['read'](); i=test['index']; f=self.data['fixtures'][i]
            model=self.data['models'][f['model']]
            if not effect_compatible(effect,model,effect['kind']): raise ValueError('Inkompatibel modell')
            test['time']+=dt
            values=effect_values(effect,model,f,self.fixture_state(i),test['time'],effect['kind'])
        except (ValueError,TypeError,IndexError,KeyError,tk.TclError):
            test['status'].configure(text='Test pauset – kontroller verdiene',text_color='#ffbd65'); return
        test['status'].configure(text='LIVE-TEST AKTIV',text_color='#ffbd65')
        for j,v in values.items():
            self.frames[f['universe']][f['address']-1+j]=max(0,min(255,int(v)))

    def effect_track_editor(self,p,j,c,tr):
        box=ctk.CTkFrame(p); box.pack(fill='x',pady=5)
        enabled=tk.BooleanVar(value=bool(tr))
        check=ctk.CTkCheckBox(box,text=f"Kanal {j+1}: {channel_name(c)}",variable=enabled); check.pack(anchor='w',padx=8,pady=8)
        panel=ctk.CTkFrame(box,fg_color='transparent')
        labels={k:k for k in WAVES}; labels.update(Kurve='Egendefinert kurve',Trinn='Egendefinerte trinn')
        reverse={v:k for k,v in labels.items()}; w=tk.StringVar(value=tr.get('wave','Sinus'))
        ctk.CTkLabel(panel,text='Kurveform').pack(anchor='w',padx=8)
        menu=ctk.CTkOptionMenu(panel,values=list(labels.values()),command=lambda v:(w.set(reverse[v]),refresh())); menu.set(labels[w.get()]); menu.pack(fill='x',padx=8)
        hint=ctk.CTkLabel(panel,text=''); hint.pack(anchor='w',padx=8)
        graph=tk.Canvas(panel,height=180,bg='#172638',highlightthickness=0); graph.pack(fill='x',padx=8,pady=6)
        settings=ctk.CTkFrame(panel,fg_color='transparent'); settings.pack(fill='x'); fields=[]
        for k,(key,label,default) in enumerate([('lo','Minimum',0),('hi','Maksimum',255),('hz','Hastighet (Hz)',.2),('phase','Fase (grader)',0)]):
            cell=ctk.CTkFrame(settings,fg_color='transparent'); cell.grid(row=k//2,column=k%2,sticky='ew'); settings.grid_columnconfigure(k%2,weight=1); fields.append(self.entry(cell,label,tr.get(key,default)))
        inv=tk.BooleanVar(value=tr.get('invert',False)); ctk.CTkCheckBox(panel,text='Inverter kurve',variable=inv,command=lambda:refresh()).pack(anchor='w',padx=8,pady=5)
        custom=ctk.CTkFrame(panel); points=self.entry(custom,'Knutepunkter (0–1, semikolon)',';'.join(map(str,tr.get('points',[0,1]))))
        ctk.CTkLabel(custom,text='Dra oransje punkter opp/ned. Punktene har lik tidsavstand.').pack(anchor='w',padx=8)
        def pts():
            v=[float(x.replace(',','.')) for x in points.get().split(';')]
            if not v or not all(0<=x<=1 for x in v): raise ValueError()
            return v
        def put(v):
            points.delete(0,'end'); points.insert(0,';'.join(map(str,v))); refresh()
        def count(d):
            try: v=pts()
            except ValueError: v=[0,1]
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
                v=pts() if editable else [0,1]; track=dict(wave=kind,lo=lo,hi=hi,hz=hz,phase=phase,points=v,invert=inv.get())
                def xy(x,y): return x0+x*(x1-x0),y1-y/255*(y1-y0)
                for n in (0,64,128,192,255):
                    _,y=xy(0,n); graph.create_line(x0,y,x1,y,fill='#34485e'); graph.create_text(x0-5,y,text=str(n),anchor='e',fill='white')
                graph.create_text(x0,y1+12,text='0 s',anchor='w',fill='white'); graph.create_text(x1,y1+12,text=f'{1/hz:.3g} s',anchor='e',fill='white')
                coords=[]
                for i in range(401): coords.extend(xy(i/400,wave_value(track,i/400/hz)))
                graph.create_line(*coords,fill='#75c7ff',width=2)
                if editable:
                    for i,n in enumerate(v):
                        x,y=xy(i/len(v),255*n); graph.create_oval(x-4,y-4,x+4,y+4,fill='#ffbd65',outline='')
                    graph.create_text(x1,y0+7,text='Oransje: kildepunkter før skalering/fase',anchor='ne',fill='#ffbd65')
            except (ValueError,OverflowError,ZeroDivisionError): graph.create_text((x0+x1)/2,(y0+y1)/2,text='Kontroller verdiene',fill='white')
        drag=[None]
        def move(e):
            if drag[0] is None: return
            try: v=pts()
            except ValueError: return
            x0,y0,x1,y1=bounds(); v[drag[0]]=round(max(0,min(1,(y1-e.y)/(y1-y0))),4); put(v)
        def start(e):
            if w.get() not in ('Kurve','Trinn'): return
            try: v=pts()
            except ValueError: return
            x0,y0,x1,y1=bounds(); drag[0]=max(0,min(len(v)-1,round((e.x-x0)/(x1-x0)*len(v)))); move(e)
        graph.bind('<Button-1>',start); graph.bind('<B1-Motion>',move); graph.bind('<ButtonRelease-1>',lambda e:drag.__setitem__(0,None)); graph.bind('<Configure>',refresh)
        for f in fields+[points]: f.bind('<KeyRelease>',refresh)
        def toggle():
            if enabled.get(): panel.pack(fill='x',padx=4,pady=4); refresh()
            else: panel.pack_forget()
        check.configure(command=toggle); toggle()
        return j,enabled,w,fields,points,inv

    def select_effect(self,i,key,e):
        self.stop_playback(); st=self.fixture_state(i); st[key]=copy.deepcopy(e); st[key+'_time']=0

    def presets_page(self):
        if not self.require_dev(): return
        p=self.page('Presets')
        ctk.CTkLabel(p,text='Endrer bare valgte kanaler og bevegelsesparametere.').pack(pady=8)
        if self.dev_mode: self.btn(p,'+ Nytt preset',self.preset_editor)
        add_card=self.compact_grid(p)
        for ident,item in self.data['presets'].items():
            card=add_card()
            self.btn(card,item['name'] if len(item['name'])<=22 else item['name'][:21]+'…',lambda ident=ident:self.activate_preset(ident),width=190,height=52,font=('Arial',15,'bold'))
            ctk.CTkLabel(card,text=f"{len(item['targets'])} armaturer").pack()
            if self.dev_mode: self.btn(card,'Rediger',lambda ident=ident:self.preset_editor(ident))

    def preset_editor(self,ident=None):
        if not self.require_dev(): return
        old=self.data['presets'].get(ident,{})
        p=self.page('Rediger preset')
        name=self.entry(p,'Navn',old.get('name',''))
        ctk.CTkLabel(p,text='Huk av bare verdiene som skal endres. Verdiene kan redigeres før lagring.').pack()
        rows=[]
        for i,f in enumerate(self.data['fixtures']):
            model=self.data['models'][f['model']]
            saved=old.get('targets',{}).get(f['id'],{})
            st=self.fixture_state(i)
            box=self.fold_section(p,('preset',f['id']),f"{f['name']} · {f['model']}")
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
                row=ctk.CTkFrame(box); row.pack(fill='x',pady=2)
                enabled=tk.BooleanVar(value=key in values)
                ctk.CTkCheckBox(row,text=label,variable=enabled).pack(side='left',padx=5)
                if key in EFFECT_KEYS.values():
                    opts=self.effect_options(model,next(k for k,v in EFFECT_KEYS.items() if v==key),values.get(key,default)); e=ctk.CTkOptionMenu(row,values=list(opts)); e.set(next((n for n,v in opts.items() if v==values.get(key,default)),next(iter(opts)))); e.effect_options=opts
                elif key=='pattern':
                    e=ctk.CTkOptionMenu(row,values=patterns(model)); e.set(values.get(key,default))
                else:
                    e=ctk.CTkEntry(row,width=90); e.insert(0,str(values.get(key,default)))
                e.pack(side='right',padx=5)
                rows.append((f,model,kind,key,enabled,e,lo,hi))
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
                if not targets: raise ValueError('Velg minst én verdi')
                d=copy.deepcopy(self.data); d['presets'][ident or uuid.uuid4().hex]=dict(name=n,targets=targets)
                self.save(d,reset=False); self.presets_page()
            except Exception as e: self.error(e)
        self.btn(p,'Lagre preset',save)
        if ident:
            def delete():
                if any(b.get('preset')==ident or any(step.get('preset')==ident for step in b.get('steps',[])) for b in self.data['show_buttons']): return self.error('Preset brukes av en showknapp. Fjern koblingen først.')
                if not messagebox.askyesno('Slett preset','Slette preset?',parent=self): return
                d=copy.deepcopy(self.data); del d['presets'][ident]; self.save(d,reset=False); self.presets_page()
            self.btn(p,'Slett preset',delete,fg_color='#a83232')

    def flash_key_press(self,event):
        if self.current_page=='Sekvenser' and event.keysym in self.flash_keys:
            self.start_preset_flash('key:'+event.keysym,*self.flash_keys[event.keysym])
            return 'break'

    def flash_key_release(self,event):
        self.release_preset_flash('key:'+event.keysym)

    def start_preset_flash(self,source,ident,button,color,level):
        if source in self.preset_flash: return
        item=self.data['presets'].get(ident)
        if not item: return self.error('Preset finnes ikke')
        fixtures={f['id']:(i,f) for i,f in enumerate(self.data['fixtures'])}
        targets={}
        for fid,target in item['targets'].items():
            if fid not in fixtures or electrical_model(self.data['models'][fixtures[fid][1]['model']])!=target['model']:
                return self.error('Armatur mangler eller modellen er endret. Rediger preset først.')
            i,f=fixtures[fid]; targets[i]=copy.deepcopy(target)
        self.flash_serial+=1
        self.preset_flash[source]=dict(targets=targets,button=button,color=color,level=level,serial=self.flash_serial,motion={})
        button.configure(fg_color='#28734e')

    def release_preset_flash(self,source=None):
        for key in list(self.preset_flash) if source is None else [source]:
            flash=self.preset_flash.pop(key,None)
            if flash is None: continue
            button=flash['button']
            if button.winfo_exists() and not any(x['button'] is button for x in self.preset_flash.values()):
                button.configure(fg_color=flash['color'])

    def apply_takeover(self,dt):
        # Overlay only the selected DMX channels; base state is never overwritten.
        for flash in sorted(self.preset_flash.values(),key=lambda x:(x['level'],x['serial'])):
            for i,target in flash['targets'].items():
                f=self.data['fixtures'][i]; model=self.data['models'][f['model']]
                values={int(k):v for k,v in target['channel'].items()}
                params=dict(target['param'])
                if 'pattern' in params and 'movement_effect' not in params: params['movement_effect']=None
                if params:
                    base=self.fixture_state(i)
                    motion=flash['motion'].setdefault(i,{k:copy.deepcopy(base[k]) for k in ('phase','elapsed','random','target')})
                    st={**base,**motion,**params}
                    pos=self.motion_position(st,f,dt)
                    motion.update({k:st[k] for k in ('phase','elapsed','random','target')})
                    for j,c in enumerate(model):
                        role=c['role']
                        for axis,keys in [('Pan',{'pan','width','pattern','speed'}),('Tilt',{'tilt','height','pattern','speed'})]:
                            if role in (axis,axis+' Fine') and keys & params.keys():
                                q=round(pos[axis=='Tilt']/255*65535)
                                values[j]=q%256 if role.endswith('Fine') else q//256
                for kind,key in EFFECT_KEYS.items():
                    if key not in params: continue
                    base=self.fixture_state(i); old=effect_values(base.get(key),model,f,base,base.get(key+'_time',0),kind)
                    clock=flash['motion'].setdefault(i,{})
                    clock[key+'_time']=clock.get(key+'_time',0)+dt
                    new=effect_values(params[key],model,f,{**base,**params},clock[key+'_time'],kind)
                    for j in old.keys()-new.keys():
                        c=model[j]; role=c['role']; v=base['values'].get(j,c['off']) if base['active'] or str(j) in base.get('partial',[]) else 0
                        if role in ('Pan','Pan Fine','Tilt','Tilt Fine') and (base['active'] or role in base.get('partial_motion',[])):
                            q=round(base.get('base_position',(0,0))[role.startswith('Tilt')]/255*65535); v=q%256 if role.endswith('Fine') else q//256
                        values.setdefault(j,v)
                    values.update(new)
                for j,v in values.items():
                    self.frames[f['universe']][f['address']-1+j]=max(0,min(255,int(v)))

    def activate_preset(self,ident,show=True):
        item=self.data['presets'].get(ident)
        if not item: return self.error('Preset finnes ikke')
        fixtures={f['id']:(i,f) for i,f in enumerate(self.data['fixtures'])}
        for fid,target in item['targets'].items():
            if fid not in fixtures or electrical_model(self.data['models'][fixtures[fid][1]['model']])!=target['model']:
                return self.error('Armatur mangler eller modellen er endret. Rediger preset først.')
        if show: self.stop_playback()
        self.apply_preset_states(item,self.states)
        if show:
            self.playback_message('Preset aktivert: '+item['name'])
            if getattr(self,'control_panel',None) is not None and self.control_panel.winfo_exists(): self.control()
        return True

    def apply_preset_states(self,item,states):
        fixtures={f['id']:(i,f) for i,f in enumerate(self.data['fixtures'])}
        for fid,target in item['targets'].items():
            i,f=fixtures[fid]; st=states.setdefault(i,dict(values={},pattern='Statisk',pan=128,tilt=128,width=40,height=30,speed=.2,phase=0,active=False,random=(0,0),target=(0,0),elapsed=0))
            st['values'].update({int(k):v for k,v in target['channel'].items()})
            if 'pattern' in target['param'] and 'movement_effect' not in target['param']: st['movement_effect']=None
            st.update(copy.deepcopy(target['param']))
            for key in EFFECT_KEYS.values():
                if key in target['param']: st[key+'_time']=0
            if not st['active']:
                st['partial']=list(set(st.get('partial',[])) | set(target['channel']))
                if target['param']:
                    roles=set(st.get('partial_motion',[]))
                    for axis,keys in [('Pan',{'pan','width','pattern','speed'}),('Tilt',{'tilt','height','pattern','speed'})]:
                        if keys & target['param'].keys(): roles.update([axis,axis+' Fine'])
                    st['partial_motion']=list(roles)

    def preset_button_editor(self,index=None):
        if not self.require_dev(): return
        presets=self.data['presets']
        if not presets: return self.error('Opprett minst ett preset først')
        b=self.data['show_buttons'][index] if index is not None else {}
        p=self.page('Rediger presetknapp')
        name=self.entry(p,'Knappnavn',b.get('name',''))
        color=self.entry(p,'Knappfarge (hex)',b.get('color','#344e6c'))
        options={f"{i+1}. {v['name']}":k for i,(k,v) in enumerate(presets.items())}
        opt=ctk.CTkOptionMenu(p,values=list(options)); opt.pack(fill='x',padx=8)
        opt.set(next((n for n,k in options.items() if k==b.get('preset')),next(iter(options))))
        ctk.CTkLabel(p,text='Knappetype').pack(anchor='w',padx=8)
        mode=ctk.CTkOptionMenu(p,values=['Trigger','Flash']); mode.set(b.get('mode','Trigger')); mode.pack(fill='x',padx=8)
        ctk.CTkLabel(p,text='Takeover-level (kun Flash)').pack(anchor='w',padx=8)
        level=ctk.CTkOptionMenu(p,values=['0','1','2','3','4']); level.set(str(b.get('takeover',0))); level.pack(fill='x',padx=8)
        def save():
            try:
                n=name.get().strip(); col=color.get().strip()
                if not n or len(col)!=7 or not col.startswith('#'): raise ValueError('Oppgi navn og hex-farge')
                int(col[1:],16)
                d=copy.deepcopy(self.data); item=dict(name=n,color=col,preset=options[opt.get()],mode=mode.get(),takeover=int(level.get()) if mode.get()=='Flash' else 0)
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

    def head_card(self,p,i,f):
        s=self.fixture_state(i)
        ctk.CTkLabel(p,text=f['name'],font=('Arial',22,'bold')).pack(anchor='w',padx=14,pady=(12,0))
        ctk.CTkLabel(p,text=f"{f['model']}  •  U{f['universe']} / DMX {f['address']}",text_color='#a9bfd8').pack(anchor='w',padx=14)
        status=ctk.CTkLabel(p,text=''); status.pack(anchor='w',padx=14,pady=4)
        self.previews[i]=(None,status)
        model=self.data['models'][f['model']]; items={k:(label,default) for k,label,default in display_items(model)}
        for kind,key in EFFECT_KEYS.items():
            opts=self.effect_options(model,kind,s.get(key))
            if len(opts)>1:
                ctk.CTkLabel(p,text=kind+'seffekt').pack(anchor='w',padx=8)
                menu=ctk.CTkOptionMenu(p,values=list(opts),command=lambda v,key=key,opts=opts:self.select_effect(i,key,opts[v])); menu.set(next((n for n,e in opts.items() if e==s.get(key)),next(iter(opts)))); menu.pack(fill='x',padx=8,pady=4)
        order=[k for k in f.get('display_order',[]) if k in items]; order += [k for k in items if k not in order]
        params={k:(label,lo,hi) for k,label,lo,hi in PARAMS}
        def draw(parent,k):
            if k=='preview':
                canvas=tk.Canvas(parent,width=235,height=80,bg='#142235',highlightthickness=0); canvas.pack(fill='x',padx=12,pady=4); self.previews[i]=(canvas,status)
            elif k=='pattern':
                menu=ctk.CTkOptionMenu(parent,values=patterns(model),command=lambda v:self.head_param(i,'pattern',v)); menu.set(s['pattern']); menu.pack(fill='x',padx=12,pady=4)
            elif k in params:
                label,lo,hi=params[k]
                if k in ('pan','tilt') and any(c['role']==k.capitalize()+' Fine' for c in model):
                    self.precision_slider(parent,i,k,label,s[k])
                else:
                    self.slider(parent,label,lo,hi,s[k],lambda v,k=k:self.head_param(i,k,v))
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
        self.release_preset_flash('mouse' if event is not None else None)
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
        if k=='pattern': s['movement_effect']=None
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
    def precision_slider(self,p,i,k,label,value):
        # Store the complete 16-bit centre on the existing 0–255 scale.
        q=max(0,min(65535,round(float(value)*257)))
        coarse,fine=divmod(q,256)
        current=[coarse,fine]
        def commit():
            self.head_param(i,k,(current[0]*256+current[1])/257)
        def coarse_change(v):
            current[0]=int(v); commit()
        def fine_change(v):
            current[1]=int(v); commit()
        self.slider(p,label,0,255,coarse,coarse_change)
        refresh=self.slider(p,k.capitalize()+' – finjustering',0,255,fine,fine_change)
        row=ctk.CTkFrame(p,fg_color='transparent'); row.pack(fill='x',padx=8,pady=(0,4))
        def nudge(delta):
            current[1]=max(0,min(255,current[1]+delta))
            refresh(current[1]); commit()
        for text,delta in [('−',-1),('+',1)]:
            ctk.CTkButton(row,text=text,width=40,height=26,command=lambda d=delta:nudge(d)).pack(side='left',expand=True,fill='x',padx=2)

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
        s=self.fixture_state(i); s.get('raw',{}).pop(str(j),None); s['active']=True; s['values'][j]=round(v)
        for refresh in self.control_refresh: refresh()
    def set_param(self,k,v):
        for i in self.selected:s=self.fixture_state(i); s[k]=v; s['active']=True
    def zero(self):
        self.stop_effect_test()
        self.stop_sequence_takeover()
        self.stop_playback(); self.release_flashes(); self.states.clear()
        self.frames={u:bytearray(512) for u in range(1,9)}
        self.dmx_output.publish(self.frames[1])
        if self.current_page=='Lysstyring': self.control()
        self.playback_message('Alle DMX-kanaler nullstilt')
    def raw_channel(self,i,j,v):
        if not self.dev_mode: return
        self.stop_playback()
        self.fixture_state(i).setdefault('raw',{})[str(j)]=max(0,min(255,round(float(v))))
    def release_raw(self,i,j=None):
        if not self.dev_mode: return
        raw=self.fixture_state(i).setdefault('raw',{})
        if j is None: raw.clear()
        else: raw.pop(str(j),None)
    def channel_page(self):
        if not self.require_dev(): return
        self.page('Kanalstyring')
        # Keep the channel page in its own container when navigating away.
        self.scroll_page._parent_frame.destroy()
        cache=getattr(self,'channel_cache',None)
        signature=json.dumps([self.data['fixtures'],self.data['models']],sort_keys=True)
        if cache is not None and self.channel_signature!=signature:
            cache.destroy(); cache=None
        if cache is not None:
            cache.pack(fill='both',expand=True,padx=10,pady=10)
            self.channel_rows=self.cached_channel_rows
            self.scroll_page=self.channel_scroll
            self.refresh_channel_rows()
            return
        cache=ctk.CTkFrame(self.body,fg_color='transparent'); self.channel_cache=cache
        self.channel_signature=signature
        cache.pack(fill='both',expand=True,padx=10,pady=10)
        p=ctk.CTkScrollableFrame(cache); p.pack(fill='both',expand=True)
        self.scroll_page=self.channel_scroll=p
        ctk.CTkLabel(p,text='Live DMX 0–255 · Manuell overstyring').pack(anchor='w',padx=8,pady=8)
        self.btn(p,'Frigi alle manuelle kanaler',lambda:[self.release_raw(i) for i in range(len(self.data['fixtures']))])
        bg='#20334B'; fg='#ffffff'
        def button(parent,text,command,**kw):
            return tk.Button(parent,text=text,command=command,bg='#405f83',fg=fg,activebackground='#537ba5',activeforeground=fg,disabledforeground='#8493a5',relief='flat',bd=0,font=('Arial',10),**kw)
        for i,f in enumerate(self.data['fixtures']):
            card=tk.Frame(p,bg=bg); card.pack(anchor='w',padx=5,pady=5)
            tk.Label(card,text=f['name'],bg=bg,fg=fg,font=('Arial',16,'bold')).pack(anchor='w',padx=10,pady=8)
            button(card,'Frigi armaturens kanaler',lambda i=i:self.release_raw(i)).pack(fill='x',padx=8,pady=4)
            for j,c in enumerate(self.data['models'][f['model']]):
                row=tk.Frame(card,bg=bg); row.pack(fill='x',padx=5,pady=2)
                tk.Label(row,text=channel_name(c),width=15,anchor='w',bg=bg,fg=fg,font=('Arial',10)).pack(side='left')
                value=self.frames[f['universe']][f['address']-1+j]
                live=tk.Label(row,text=f'{value:03}',width=3,bg=bg,fg=fg,font=('Consolas',15,'bold')); live.pack(side='left',padx=4)
                entry=tk.Entry(row,width=5,bg='#344e6c',fg=fg,insertbackground=fg,relief='flat',font=('Arial',11)); entry.insert(0,str(value)); entry.pack(side='left',padx=3)
                def commit(event=None,i=i,j=j,entry=entry):
                    try:
                        v=int(entry.get())
                        if not 0<=v<=255: raise ValueError()
                    except ValueError: return self.error('Skriv et heltall fra 0 til 255')
                    self.raw_channel(i,j,v)
                entry.bind('<Return>',commit)
                button(row,'Sett',commit,width=4).pack(side='left',padx=3)
                release=button(row,'Frigi',lambda i=i,j=j:self.release_raw(i,j),width=5); release.pack(side='left',padx=3)
                self.channel_rows.append([i,j,live,release,None,None])
        self.cached_channel_rows=self.channel_rows
        self.refresh_channel_rows()
    def refresh_channel_rows(self):
        for row in self.channel_rows:
            i,j,live,release,last_value,last_manual=row
            f=self.data['fixtures'][i]; v=self.frames[f['universe']][f['address']-1+j]
            manual=str(j) in self.fixture_state(i).get('raw',{})
            if v!=last_value: live.configure(text=f'{v:03}'); row[4]=v
            if manual!=last_manual:
                live.configure(fg='#ffbd65' if manual else '#ffffff')
                release.configure(state='normal' if manual else 'disabled'); row[5]=manual
    def channel_ui_tick(self):
        if self.closing: return
        if self.current_page=='Kanalstyring' and self.dev_mode: self.refresh_channel_rows()
        self.after(100,self.channel_ui_tick)
    def motion_position(self,s,f,dt):
        s['phase']=(s['phase']+dt*s['speed']*2*math.pi)%(2*math.pi); t=s['phase']; p=s['pattern']; x=y=0
        if p in ['Sirkel','Åttetall','Horisontalt sveip']:x=math.cos(t)
        if p in ['Sirkel','Åttetall','Vertikalt sveip']:y=math.sin(t*(2 if p=='Åttetall' else 1))
        if p=='Random':
            s['elapsed']+=dt*s['speed'];
            if s['elapsed']>=1:s['elapsed']=0;s['target']=(random.uniform(-1,1),random.uniform(-1,1))
            s['random']=tuple(a+(b-a)*min(1,dt*3) for a,b in zip(s['random'],s['target'])); x,y=s['random']
        pos=[max(0,min(255,s['pan']+s['width']*x)),max(0,min(255,s['tilt']+s['height']*y))]; pos=[255-v if f.get('invert_'+axis) else v for v,axis in zip(pos,['pan','tilt'])]
        return pos
    def render_states(self,states,frames,dt,flashes):
        for i,f in enumerate(self.data['fixtures']):
            s=states.get(i)
            if s is None: continue
            if not s['active'] and not any(s.get(k) for k in EFFECT_KEYS.values()) and not s.get('partial') and not s.get('partial_motion') and not s.get('raw') and not any(k[0]==i for k in flashes):continue
            pos=self.motion_position(s,f,dt)
            s['base_position']=list(pos); s['position']=pos
            model=self.data['models'][f['model']]; effects={}
            for kind,key in EFFECT_KEYS.items():
                if s.get(key):
                    s[key+'_time']=s.get(key+'_time',0)+dt
                    effects.update(effect_values(s[key],model,f,s,s[key+'_time'],kind))
            for axis in ('Pan','Tilt'):
                coarse=next((j for j,c in enumerate(model) if c['role']==axis),None); fine=next((j for j,c in enumerate(model) if c['role']==axis+' Fine'),None)
                if coarse in effects: pos[axis=='Tilt']=(effects[coarse]*256+effects.get(fine,0))/65535*255 if fine is not None else effects[coarse]
            for j,c in enumerate(self.data['models'][f['model']]):
                role=c['role']; v=s['values'].get(j,next((x['button_off'] for x in controls(c) if x.get('control')=='Toggle'),c['off']))
                if role in ['Pan','Pan Fine','Tilt','Tilt Fine']:
                    q=round(pos[role.startswith('Tilt')]/255*65535); v=q%256 if role.endswith('Fine') else q//256
                if not s['active'] and not (str(j) in s.get('partial',[]) or role in s.get('partial_motion',[])): v=0
                if j in effects: v=effects[j]
                if str(j) in s.get('raw',{}): v=s['raw'][str(j)]
                if (i,j) in flashes: v=flashes[i,j][0]
                frames[f['universe']][f['address']-1+j]=max(0,min(255,int(v)))

    def tick(self):
        if self.closing: return
        self.advance_playback()
        now=time.monotonic(); dt=min(.1,now-self.last); self.last=now; self.frames={u:bytearray(512) for u in range(1,9)}
        for i in range(len(self.data['fixtures'])): self.fixture_state(i)
        self.render_states(self.states,self.frames,dt,self.flashes)
        self.advance_sequence_takeover()
        if self.sequence_takeover is not None:
            self.frames={u:bytearray(512) for u in range(1,9)}
            self.render_states(self.sequence_takeover['states'],self.frames,dt,{})
        else:
            self.apply_effect_test(dt)
            self.apply_takeover(dt)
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
    def project_payload(self):
        return dict(format='elektra-light-project',version=1,
                    data=copy.deepcopy(self.data),
                    snapshot=json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8')) if SHOW_SNAPSHOT.exists() else None)

    def export_project(self):
        if not self.require_dev(): return
        path=filedialog.asksaveasfilename(parent=self,title='Eksporter prosjekt',defaultextension='.elcproject',initialfile='Elektra.elcproject',filetypes=[('Elektra-prosjekt','*.elcproject'),('JSON','*.json')])
        if not path: return
        try:
            target=Path(path)
            if target.resolve() in (DATA.resolve(),SHOW_SNAPSHOT.resolve()): raise ValueError('Velg en separat prosjektfil.')
            write_project_json(target,self.project_payload())
        except Exception as e: return self.error(e)
        messagebox.showinfo('Prosjekt eksportert',str(target),parent=self)

    def import_project(self):
        if not self.require_dev(): return
        path=filedialog.askopenfilename(parent=self,title='Importer prosjekt',filetypes=[('Elektra-prosjekt','*.elcproject'),('JSON','*.json'),('Alle filer','*.*')])
        if not path: return
        try:
            d,snapshot=read_project(Path(path))
            if not messagebox.askyesno('Importer prosjekt',f"Importer {len(d['fixtures'])} armaturer og {len(d['show_buttons'])} showknapper?\n\nDette erstatter nåværende prosjekt og nullstiller lysutgangen. En sikkerhetskopi opprettes først.",parent=self): return
            backup=ROOT/('backup_'+time.strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:8]+'.elcproject')
            write_project_json(backup,self.project_payload())
            old_data=DATA.read_bytes() if DATA.exists() else None
            old_snapshot=SHOW_SNAPSHOT.read_bytes() if SHOW_SNAPSHOT.exists() else None
            self.zero()
            try:
                if snapshot is None: SHOW_SNAPSHOT.unlink(missing_ok=True)
                else: write_project_json(SHOW_SNAPSHOT,snapshot)
                self.save(d)
            except Exception:
                for target,old in ((DATA,old_data),(SHOW_SNAPSHOT,old_snapshot)):
                    if old is None: target.unlink(missing_ok=True)
                    else: target.write_bytes(old)
                self.data=load()
                raise
            self.settings()
            messagebox.showinfo('Prosjekt importert','Prosjektet er lastet inn.\nSikkerhetskopi: '+str(backup),parent=self)
        except Exception as e: self.error(e)

    def settings(self):
        if not self.require_dev(): return
        p=self.page('Innstillinger'); self.btn(p,'Deaktiver Dev-mode' if self.dev_mode else 'Aktiver Dev-mode',self.toggle_dev);  ctk.CTkLabel(p,text='Utgang: uDMX USB – univers 1 (25 Hz)\nUnivers 2–8: simulering. Se tilkoblingsstatus i sidemenyen.\nKonfigurasjon: '+str(DATA),wraplength=700).pack(pady=20)
        self.btn(p,'Eksporter prosjekt',self.export_project,height=42)
        self.btn(p,'Importer prosjekt',self.import_project,height=42)
        ctk.CTkLabel(p,text='Import erstatter prosjektet. Eksport inkluderer lagrede oppsett, ikke aktive effekter.',wraplength=650).pack(pady=12)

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
    
