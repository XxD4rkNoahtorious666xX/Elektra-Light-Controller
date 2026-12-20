"""Native Qt ELC+ pages."""
import theme
from storage import *
from ui import widgets as q
from ui.widgets import messagebox, colorchooser, filedialog


class MonitorPages:
    def dmx_addresses(self):
        if not self.require_dev(): return
        p=self.page('DMX-adresser')
        layouts={u:dmx_address_layout(self.data,u) for u in range(1,9)}
        labels={f"Univers {u}  ·  {d['used']}/512":u for u,d in layouts.items()}
        u=getattr(self,'dmx_address_universe',1)
        if u not in layouts: u=1
        state=dict(layout=layouts[u],selected=None,geometry=None,table_ranges={},address_rows={})
        # Universe selection and usage summary.
        top=q.Frame(p,fg_color=theme.PANEL,corner_radius=10); top.pack(fill='x',padx=4,pady=(0,8))
        toolbar=q.Frame(top,fg_color='transparent'); toolbar.pack(fill='x',padx=12,pady=(9,0))
        q.Label(toolbar,text='Univers',font=('Arial',15,'bold')).pack(side='left',padx=(0,8))
        universe_select=q.OptionMenu(toolbar,values=list(labels),width=210,height=34)
        universe_select.set(next(label for label,n in labels.items() if n==u))
        universe_select.pack(side='left')
        universe_output=q.Label(toolbar,text='',font=('Arial',12),text_color=theme.MUTED)
        universe_output.pack(side='right')
        summary=q.Label(top,text='',font=('Arial',16,'bold'),anchor='w',justify='left')
        summary.pack(fill='x',padx=12,pady=(8,2))
        free_summary=q.Label(top,text='',font=('Arial',12),text_color=theme.MUTED,anchor='w',justify='left')
        free_summary.pack(fill='x',padx=12,pady=(0,6))
        usage=q.ProgressBar(top,height=9,progress_color=theme.PROGRESS_ACCENT,fg_color=DMX_FREE_COLOR)
        usage.pack(fill='x',padx=12,pady=(0,10))
        warning=q.Label(top,text='',text_color=theme.DANGER_SOFT,justify='left',anchor='w',wraplength=500)
        # Address map: one QPainter canvas rather than 512 widgets.
        map_card=q.Frame(p,fg_color=theme.PANEL,corner_radius=10); map_card.pack(fill='x',padx=4,pady=(0,8))
        map_header=q.Frame(map_card,fg_color='transparent'); map_header.pack(fill='x',padx=12,pady=(8,4))
        q.Label(map_header,text='Adressekart  ·  1–512',font=('Arial',16,'bold')).pack(side='left')
        legend=q.Frame(map_card,fg_color='transparent'); legend.pack(fill='x',padx=12,pady=(0,4))
        for color,label in [(DMX_FREE_COLOR,'Ledig'),(theme.DMX_ADDRESS_COLORS[0],'Tildelt (farge per armatur)'),(DMX_CONFLICT_COLOR,'Overlapp')]:
            q.Label(legend,text='■',text_color=color,font=('Arial',16,'bold')).pack(side='left',padx=(0,3))
            q.Label(legend,text=label,font=('Arial',11),text_color=theme.DETAIL_TEXT).pack(side='left',padx=(0,9))
        canvas=q.Canvas(map_card,bg=theme.PROGRESS_BG,highlightthickness=0,height=336)
        canvas.pack(fill='x',padx=10,pady=(0,4))
        detail=q.Label(map_card,text='Klikk på en adresse for å se armatur og kanalnavn.',anchor='w',justify='left',font=('Arial',13,'bold'),wraplength=500)
        detail.pack(fill='x',padx=12,pady=(2,10))
        # The table uses one lightweight native widget; switching modes need
        # not recreate the map. Every row links to the relevant map address.
        table_card=q.Frame(p,fg_color=theme.PANEL,corner_radius=10)
        table_card.pack(fill='x',padx=4,pady=(0,8))
        q.Label(table_card,text='Adresseliste',font=('Arial',16,'bold')).pack(anchor='w',padx=12,pady=(8,4))
        table_modes=['Armaturer','Kanal for kanal','Ledige blokker']
        table_mode=q.Segmented(table_card,values=table_modes)
        table_mode.set('Armaturer'); table_mode.pack(fill='x',padx=12,pady=(0,8))
        table_box=q.Frame(table_card,fg_color='transparent'); table_box.pack(fill='x',padx=10,pady=(0,10))
        tree=q.Tree(table_box,columns=('address','owner','detail','amount'),height=9)
        tree.pack(fill='both',expand=True)
        tree.tag_configure('free',background=theme.FREE_TABLE,foreground=theme.MUTED)
        tree.tag_configure('conflict',background=theme.DANGER,foreground=theme.DMX_TEXT_ON_OWNER)
        q.Label(p,text='Alle kanaler i armaturmodellens adresseområde reserveres, også skjulte og ubrukte kanaler. WLED-armaturer bruker ikke DMX-adresser.',
                     font=('Arial',12),text_color=theme.MUTED,wraplength=500,justify='left').pack(anchor='w',padx=12,pady=(0,8))

        def slot_rect(address):
            width,cols,step,row_h,pad=state['geometry']
            i=address-1; row,col=divmod(i,cols)
            x=pad+col*step; y=pad+row*row_h
            return x,y,x+step-2,y+row_h-2

        def highlight():
            canvas.delete('selection')
            address=state['selected']
            if address is None or state['geometry'] is None: return
            x1,y1,x2,y2=slot_rect(address)
            canvas.create_rectangle(x1+1,y1+1,x2-1,y2-1,outline=theme.MAP_SELECTION,width=2,tags='selection')

        def draw_map(event=None,force=False):
            width=canvas.winfo_width()
            if width<100: return
            cols=32 if width>=820 else 24 if width>=620 else 16
            pad=6; row_h=21
            geom=(width,cols,(width-2*pad)/cols,row_h,pad)
            if not force and state['geometry']==geom: return
            state['geometry']=geom
            height=2*pad+math.ceil(512/cols)*row_h
            if int(float(canvas.cget('height')))!=height: canvas.configure(height=height)
            canvas.delete('all')
            for address,owners in enumerate(state['layout']['slots'],1):
                x1,y1,x2,y2=slot_rect(address)
                color=DMX_FREE_COLOR if not owners else DMX_CONFLICT_COLOR if len(owners)>1 else owners[0]['fixture']['color']
                text_color=theme.MUTED if not owners else theme.DMX_TEXT_ON_OWNER
                canvas.create_rectangle(x1,y1,x2,y2,fill=color,outline='')
                canvas.create_text((x1+x2)/2,(y1+y2)/2,text=f'{address:03}',fill=text_color,font=('Arial',8,'bold'))
            highlight()

        def choose_address(address,sync_table=True):
            if not 1<=address<=512: return
            state['selected']=address
            owners=state['layout']['slots'][address-1]
            if owners:
                parts=[]
                for owner in owners:
                    f=owner['fixture']
                    parts.append(f"{f['name']}  ·  kanal {owner['local']}: {owner['channel']}  ·  DMX {dmx_address_range(f['start'],f['end'])}")
                text=f"DMX {address:03}  ·  "+('OVERLAPP: ' if len(owners)>1 else '')+'  |  '.join(parts)
            else:
                span=next((b for b in state['layout']['free'] if b[0]<=address<=b[1]),(address,address))
                text=f'DMX {address:03}  ·  Ledig  ·  blokk {dmx_address_range(*span)} ({span[1]-span[0]+1} kanaler)'
            detail.configure(text=text,text_color=theme.DANGER_SOFT if len(owners)>1 else theme.TEXT)
            highlight()
            if sync_table:
                iid=state['address_rows'].get(address)
                if iid and tree.exists(iid):
                    if tree.selection()!=(iid,): tree.selection_set(iid)
                    tree.see(iid)
                else:
                    previous=tree.selection()
                    if previous: tree.selection_remove(*previous)

        def click_map(event):
            if state['geometry'] is None: return
            width,cols,step,row_h,pad=state['geometry']
            if event.x<pad or event.y<pad or event.x>=width-pad: return
            col=int((event.x-pad)/step); row=int((event.y-pad)/row_h)
            if col>=cols: return
            choose_address(row*cols+col+1)
        canvas.bind('<Configure>',draw_map)
        canvas.bind('<Button-1>',click_map)

        def fill_table(mode=None):
            mode=mode or table_mode.get()
            layout=state['layout']
            tree.delete(*tree.get_children())
            state['table_ranges']={}; state['address_rows']={}
            headings=('DMX','Armatur','Modell','Kanaler') if mode=='Armaturer' else ('DMX','Armatur','Kanalnavn','Lokal kanal') if mode=='Kanal for kanal' else ('DMX','Status','', 'Kanaler')
            for col,label,width,minimum in zip(('address','owner','detail','amount'),headings,(92,170,180,82),(72,95,95,55)):
                tree.heading(col,text=label)
                tree.column(col,width=width,minwidth=minimum,anchor='center' if col in ('address','amount') else 'w',stretch=col in ('owner','detail'))
            def insert(iid,values,first,last,tag):
                tree.insert('','end',iid=iid,values=values,tags=(tag,))
                state['table_ranges'][iid]=(first,last)
                for address in range(max(1,first),min(512,last)+1): state['address_rows'].setdefault(address,iid)
            if mode=='Armaturer':
                for f in layout['fixtures']:
                    tag=f'f{f["index"]}'
                    tree.tag_configure(tag,background=f['color'],foreground=theme.DMX_TEXT_ON_OWNER)
                    insert(tag,(dmx_address_range(f['start'],f['end']),f['name'],f['model'],f['count']),f['start'],f['end'],tag)
            elif mode=='Kanal for kanal':
                for address,owners in enumerate(layout['slots'],1):
                    if not owners: values=(f'{address:03}','Ledig','—','—'); tag='free'
                    elif len(owners)>1:
                        values=(f'{address:03}',' / '.join(x['fixture']['name'] for x in owners),' / '.join(x['channel'] for x in owners),' / '.join(str(x['local']) for x in owners)); tag='conflict'
                    else:
                        owner=owners[0]; f=owner['fixture']; tag=f'f{f["index"]}'
                        tree.tag_configure(tag,background=f['color'],foreground=theme.DMX_TEXT_ON_OWNER)
                        values=(f'{address:03}',f['name'],owner['channel'],owner['local'])
                    insert(f'a{address}',values,address,address,tag)
            else:
                for start,end in layout['free']:
                    insert(f'free{start}',(dmx_address_range(start,end),'Ledig blokk','',end-start+1),start,end,'free')
            if state['selected'] is not None: choose_address(state['selected'])

        def select_row(event=None):
            selection=tree.selection()
            if not selection: return
            span=state['table_ranges'].get(selection[0])
            if span is None: return
            selected=state['selected']
            # Programmatic selection from the map must not jump to the start
            # of the owning fixture when the user clicked a different channel.
            if selected is None or not span[0]<=selected<=span[1]:
                choose_address(max(1,min(512,span[0])),sync_table=False)
        tree.bind('<<TreeviewSelect>>',select_row)
        table_mode.configure(command=fill_table)

        def select_universe(label):
            u=labels[label]
            self.dmx_address_universe=u
            layout=layouts[u]; state['layout']=layout; state['selected']=None
            largest=max(layout['free'],key=lambda span:span[1]-span[0],default=None)
            universe_output.configure(text='uDMX-utgang' if u==1 else 'Simulert univers')
            summary.configure(text=f"{layout['used']} opptatt   ·   {layout['available']} ledig   ·   {len(layout['fixtures'])} armaturer")
            free_summary.configure(text=('Største ledige blokk: '+dmx_address_range(*largest)+f'  ({largest[1]-largest[0]+1} kanaler)') if largest else 'Ingen ledige DMX-adresser')
            usage.set(layout['used']/512)
            issues=([f"{layout['conflicts']} overlappende adresser"] if layout['conflicts'] else [])+layout['warnings']
            if issues:
                warning.configure(text='  ·  '.join(issues))
                if not warning.winfo_manager(): warning.pack(fill='x',padx=12,pady=(0,8))
            elif warning.winfo_manager(): warning.pack_forget()
            detail.configure(text='Klikk på en adresse for å se armatur og kanalnavn.',text_color=theme.MUTED)
            draw_map(force=True); fill_table()
        universe_select.configure(command=select_universe)
        select_universe(universe_select.get())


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
        cache=q.Frame(self.body,fg_color='transparent'); self.channel_cache=cache
        self.channel_signature=signature
        cache.pack(fill='both',expand=True,padx=10,pady=10)
        p=q.ScrollFrame(cache); p.pack(fill='both',expand=True)
        self.scroll_page=self.channel_scroll=p
        q.Label(p,text='Live DMX 0–255 · Manuell overstyring').pack(anchor='w',padx=8,pady=8)
        self.btn(p,'Frigi alle manuelle kanaler',lambda:[self.release_raw(i) for i in range(len(self.data['fixtures']))])
        bg=theme.PANEL; fg=theme.TEXT
        def button(parent,text,command,**kw):
            return q.Button(parent,text=text,command=command,bg=theme.NAV_BUTTON,fg=fg,activebackground=theme.NAV_HOVER,activeforeground=fg,disabledforeground=theme.DISABLED_TEXT,relief='flat',bd=0,font=('Arial',10),**kw)
        for i,f in enumerate(self.data['fixtures']):
            card=q.Frame(p,bg=bg); card.pack(anchor='w',padx=5,pady=5)
            q.Label(card,text=f['name'],bg=bg,fg=fg,font=('Arial',16,'bold')).pack(anchor='w',padx=10,pady=8)
            button(card,'Frigi armaturens kanaler',lambda i=i:self.release_raw(i)).pack(fill='x',padx=8,pady=4)
            for j,c in enumerate(self.data['models'][f['model']]):
                row=q.Frame(card,bg=bg); row.pack(fill='x',padx=5,pady=2)
                q.Label(row,text=channel_name(c),width=120,anchor='w',bg=bg,fg=fg,font=('Arial',10)).pack(side='left')
                value=self.frames[f['universe']][f['address']-1+j]
                live=q.Label(row,text=f'{value:03}',width=36,bg=bg,fg=fg,font=('Consolas',15,'bold')); live.pack(side='left',padx=4)
                entry=q.Entry(row,width=62,bg=theme.BUTTON,fg=fg,insertbackground=fg,relief='flat',font=('Arial',11)); entry.insert(0,str(value)); entry.pack(side='left',padx=3)
                def commit(event=None,i=i,j=j,entry=entry):
                    try:
                        v=int(entry.get())
                        if not 0<=v<=255: raise ValueError()
                    except ValueError: return self.error('Skriv et heltall fra 0 til 255')
                    self.raw_channel(i,j,v)
                entry.bind('<Return>',commit)
                button(row,'Sett',commit,width=58).pack(side='left',padx=3)
                release=button(row,'Frigi',lambda i=i,j=j:self.release_raw(i,j),width=58); release.pack(side='left',padx=3)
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
                live.configure(fg=theme.WARNING_TEXT if manual else theme.TEXT)
                release.configure(state='normal' if manual else 'disabled'); row[5]=manual


    def channel_ui_tick(self):
        if self.closing: return
        if self.current_page=='Kanalstyring' and self.dev_mode: self.refresh_channel_rows()
        elif self.current_page=='Lysstyring': self.refresh_control_values()
        now=time.monotonic()
        if now>=getattr(self,'wled_ui_time',0):
            self.wled_ui_time=now+(.1 if self.current_page=='Lysstyring' else .3)
            for update in self.wled_card_updates: update()
        self.update_player()
        self.after(100,self.channel_ui_tick)


    def monitor_page(self):
        if not self.require_dev(): return
        p=self.page('DMX Monitor'); self.btn(p,'Åpne DMX Monitor i eget vindu',self.open_monitor_window)
        self.universe=q.OptionMenu(p,values=[str(i) for i in range(1,9)]); self.universe.pack(); self.monitor=q.Label(p,text='',font=('Consolas',14),justify='left'); self.monitor.pack(pady=10)


    def open_monitor_window(self):
        if not self.require_dev(): return
        if self.monitor_window is not None and self.monitor_window.winfo_exists():
            self.monitor_window.deiconify(); self.monitor_window.lift(); self.monitor_window.focus_set(); return
        w=q.Window(self); self.monitor_window=w; w.title('DMX Monitor'); w.geometry('850x700'); w.minsize(600,350)
        w.protocol('WM_DELETE_WINDOW',self.close_monitor_window)
        bar=q.Frame(w); bar.pack(fill='x',padx=10,pady=10)
        q.Label(bar,text='Univers').pack(side='left',padx=8)
        self.external_universe=q.OptionMenu(bar,values=[str(i) for i in range(1,9)]); self.external_universe.pack(side='left'); self.external_universe.set(self.universe.get() if self.monitor is not None else '1')
        q.CheckBox(bar,text='Alltid øverst',command=lambda:w.attributes('-topmost',bool(top.get())),variable=(top:=q.BoolVar(master=w,value=False))).pack(side='right',padx=8)
        area=q.ScrollFrame(w); area.pack(fill='both',expand=True,padx=10,pady=(0,10))
        self.external_monitor=q.Label(area,text='',font=('Consolas',14),justify='left'); self.external_monitor.pack(pady=8); w.show()


    def close_monitor_window(self):
        w=self.monitor_window; self.monitor_window=None; self.external_monitor=None; self.external_universe=None
        if w is not None and w.winfo_exists(): w.destroy()


