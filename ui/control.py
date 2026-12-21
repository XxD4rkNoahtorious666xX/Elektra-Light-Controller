"""Native Qt ELC+ pages."""
import theme
from storage import *
from ui import widgets as q
from ui.widgets import messagebox, colorchooser, filedialog
from PySide6 import QtCore as C, QtWidgets as W
from PySide6.QtCore import Qt
from ui.free_layout import FreeLayoutView, control_layout, LIMIT
from ui.live_preview import FixtureVisual, WLEDVisual, PositionPlot, dmx_visual_state, update_dmx_card_glow
from ui.polish import FixtureGlowCard, FlashButton, dmx_glow, wled_glow, wled_live_palette
from ui.modern import icon
from ui.wheel_colors import resolve_wheel, wheel_palette


def control_fixture_order(data):
    """Presentation-only order, keyed by stable IDs, not DMX addresses or indices."""
    current = ['dmx:'+f['id'] for f in data['fixtures']]
    current += [wled_key(d) for d in data.get('wled_devices',[])]
    valid = set(current)
    saved = data.get('control_fixture_order', [])
    if not isinstance(saved,list):
        saved = []
    order = []
    seen = set()
    for key in [*saved,*current]:
        if isinstance(key,str) and key in valid and key not in seen:
            order.append(key); seen.add(key)
    return order


class _CardDragHandle(q.Label):
    """Only this grip starts a move: sliders and lighting buttons remain independent."""
    def __init__(self,parent,key,hover,drop):
        super().__init__(parent,text='↔  Flytt kort',height=29,fg_color=theme.BUTTON,corner_radius=5,
                         text_color=theme.DRAG_TEXT,font=('Arial',12,'bold'))
        self.fixture_key=key
        self._hover=hover
        self._drop=drop
        self._start=None
        self._position=None
        self._dragging=False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip('Dra kortet til en annen armaturplass. Slipp over kortet du vil flytte til.')
        self._scroll_timer=C.QTimer(self)
        self._scroll_timer.setInterval(40)
        self._scroll_timer.timeout.connect(self._scroll)

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self._start=event.globalPosition().toPoint()
            self._position=self._start
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self._start is None or not event.buttons()&Qt.MouseButton.LeftButton:
            return super().mouseMoveEvent(event)
        self._position=event.globalPosition().toPoint()
        if not self._dragging and (self._position-self._start).manhattanLength()>=W.QApplication.startDragDistance():
            self._dragging=True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.configure(fg_color=theme.NAV_HOVER)
            self._scroll_timer.start()
        if self._dragging:
            self._hover(self.fixture_key,self._position,False)
        event.accept()

    def _scroll(self):
        if self._dragging:
            self._hover(self.fixture_key,self._position,True)

    def _finish(self):
        dragging=self._dragging
        self._start=None
        self._position=None
        self._dragging=False
        self._scroll_timer.stop()
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.configure(fg_color=theme.BUTTON)
        if dragging:
            self._hover(self.fixture_key,None,False)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self._start is not None:
            dragging=self._dragging
            position=event.globalPosition().toPoint()
            self._finish()
            if dragging:
                self._drop(self.fixture_key,position)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def hideEvent(self,event):
        if getattr(self,'_start',None) is not None:
            self._finish()
        super().hideEvent(event)

    def event(self,event):
        if event.type() in (C.QEvent.Type.UngrabMouse,C.QEvent.Type.WindowDeactivate):
            if getattr(self,'_start',None) is not None:
                self._finish()
        return super().event(event)


class ControlPages:
    def control_page_signature(self):
        return (self.dev_mode,self.data['fixtures'],self.data['models'],
                self.data.get('model_groups',{}),self.data.get('model_visuals',{}),self.data.get('wled_devices',[]),
                self.data.get('effects',{}),control_fixture_order(self.data),
                control_layout(self.data,control_fixture_order(self.data)))

    def control(self):
        # Keep the scrollable panel and all its bindings alive across page changes.
        # Only a structural/configuration change requires new widgets.
        signature=self.control_page_signature()
        panel=getattr(self,'control_panel',None)
        reusable=panel is not None and panel.winfo_exists() and signature==getattr(self,'control_signature',None)
        if reusable:
            if getattr(self,'current_page',None)!='Lysstyring':
                self.page('Lysstyring',scroll=False)
                self.control_cache.pack(fill='both',expand=True,padx=10,pady=10)
                self.scroll_page=panel
                self.control_refresh,self.wled_card_updates,self.previews,self.preview_cache=self.cached_control_bindings
            self.refresh_control_values()
            for update in self.wled_card_updates: update()
            self.update_player()
            return
        self.page('Lysstyring',scroll=False)
        cache=getattr(self,'control_cache',None)
        if cache is not None: cache.destroy()
        config=control_layout(self.data,control_fixture_order(self.data))
        free=config['mode']=='free'
        p=q.Frame(self.body,fg_color='transparent') if free else q.ScrollFrame(self.body)
        p.pack(fill='both',expand=True,padx=10,pady=10)
        self.scroll_page=self.control_panel=p; self.control_cache=p if free else p._parent_frame
        self.free_control_view=None
        self.control_signature=copy.deepcopy(signature)
        self.cached_control_bindings=(self.control_refresh,self.wled_card_updates,self.previews,self.preview_cache)
        self.control_cards={}
        if self.dev_mode and (self.data['fixtures'] or self.data.get('wled_devices')):
            self.btn(p,'+ Lagre som scene',self.save_scene,fg_color=theme.SUCCESS)
        if free:
            self.build_free_control(p,config)
            return
        if self.dev_mode:
            row=q.Frame(p,fg_color='transparent'); row.pack(fill='x',padx=5,pady=(0,4))
            q.Button(row,text='Fri plassering',command=lambda:self.change_control_mode('free'),fg_color=theme.NAV_BUTTON,height=30).pack(side='left',padx=3)
        if not self.data['fixtures'] and not self.data.get('wled_devices'):
            q.Label(p,text='Ingen armaturer lagt til ennå.').pack(pady=20)
            if self.dev_mode:
                self.btn(p,'Opprett armaturmodell',lambda:self.model_editor())
                self.btn(p,'Legg til armatur',lambda:self.fixture_editor()); self.btn(p,'Legg til WLED-armatur',self.wled_editor)
            else: q.Label(p,text='Aktiver Dev-mode under Innstillinger for å legge til armaturer.').pack()
            return
        grid=q.Frame(p,fg_color='transparent'); grid.pack(fill='both',expand=True)
        cards=self.control_cards
        order=control_fixture_order(self.data)
        arrows={}
        layout=[0]
        highlighted=[None]

        def can_move():
            return self.dev_mode and self.current_page=='Lysstyring' and self.control_panel is p and q._valid(p)

        def reflow(event=None,force=False):
            if not grid.winfo_exists(): return
            cols=max(1,p.viewport().width()//300)
            if cols==layout[0] and not force: return
            layout[0]=cols
            for index,key in enumerate(order):
                cards[key].grid(row=index//cols,column=index%cols,sticky='nw',padx=5,pady=5)

        def update_arrows():
            for index,key in enumerate(order):
                if key in arrows:
                    prev,nxt=arrows[key]
                    prev.configure(state='normal' if index>0 else 'disabled')
                    nxt.configure(state='normal' if index<len(order)-1 else 'disabled')

        def move(source,target):
            if not can_move() or source==target or source not in order or target not in order: return
            if self.control_page_signature()!=self.control_signature:
                # If a configuration edit invalidated the cached cards, rebuild first.
                self.control()
                return
            new=list(order)
            index=new.index(target)
            new.remove(source); new.insert(index,source)
            # Write only presentation metadata: fixture indices, channel states,
            # active playback, WLED workers and saved scenes stay exactly as they are.
            data=copy.deepcopy(self.data)
            data['control_fixture_order']=new
            try:
                write_project_json(DATA,data)
            except Exception as exc:
                self.error(exc); return
            self.data['control_fixture_order']=new
            order[:]=new
            self.control_signature=copy.deepcopy(self.control_page_signature())
            reflow(force=True); update_arrows()

        def move_adjacent(key,delta):
            index=order.index(key)+delta
            if 0<=index<len(order): move(key,order[index])

        def card_at(position):
            if position is None or not can_move(): return None
            viewport=p.viewport()
            if not viewport.rect().contains(viewport.mapFromGlobal(position)): return None
            for key in order:
                card=cards[key]
                if q._valid(card) and card.isVisible() and card.rect().contains(card.mapFromGlobal(position)):
                    return key
            return None

        def highlight(target):
            if highlighted[0]==target: return
            previous=cards.get(highlighted[0])
            if q._valid(previous): previous.configure(border_color=theme.PANEL)
            highlighted[0]=target
            card=cards.get(target)
            if q._valid(card): card.configure(border_color=theme.FOCUS)

        def hover(source,position,scroll):
            if position is None or not can_move():
                highlight(None); return
            viewport=p.viewport()
            local=viewport.mapFromGlobal(position)
            if scroll and 0<=local.x()<viewport.width():
                bar=p.verticalScrollBar()
                if -25<=local.y()<44:
                    bar.setValue(bar.value()-max(5,min(22,(44-local.y())//2)))
                elif viewport.height()-44<local.y()<=viewport.height()+25:
                    bar.setValue(bar.value()+max(5,min(22,(local.y()-viewport.height()+44)//2)))
            target=card_at(position)
            highlight(target if target!=source else None)

        def drop(source,position):
            target=card_at(position)
            highlight(None)
            if target is not None: move(source,target)

        def add_card(key):
            card=FixtureGlowCard(grid,fg_color=theme.PANEL,corner_radius=12,width=275,
                         border_width=2,border_color=theme.PANEL)
            cards[key]=card
            if self.dev_mode and len(order)>1:
                row=q.Frame(card,fg_color='transparent'); row.pack(fill='x',padx=8,pady=(7,0))
                handle=_CardDragHandle(row,key,hover,drop)
                handle.pack(side='left',fill='x',expand=True,padx=(0,4))
                prev=q.Button(row,text='←',height=28,width=30,command=lambda:move_adjacent(key,-1))
                nxt=q.Button(row,text='→',height=28,width=30,command=lambda:move_adjacent(key,1))
                prev.setToolTip('Flytt én plass tidligere')
                nxt.setToolTip('Flytt én plass senere')
                prev.pack(side='left',padx=2); nxt.pack(side='left',padx=2)
                arrows[key]=(prev,nxt)
            return card

        # Build bindings using the real fixture index, irrespective of the visual order.
        for i,f in enumerate(self.data['fixtures']):
            self.head_card(add_card('dmx:'+f['id']),i,f)
        for device in self.data.get('wled_devices',[]):
            self.wled_card(add_card(wled_key(device)),device)
        update_arrows()
        grid.bind('<Configure>',reflow,add='+'); p.bind('<Configure>',reflow,add='+')
        reflow(); self.after(80,reflow)


    def save_control_layout(self,config):
        """Persist UI metadata only, without rebuilding the light engine or workers."""
        if not self.dev_mode or self.current_page!='Lysstyring': return False
        data=copy.deepcopy(self.data)
        data['control_layout']=control_layout({'control_layout':config},control_fixture_order(data))
        try:
            write_project_json(DATA,data)
        except Exception as exc:
            self.error(exc); return False
        self.data['control_layout']=data['control_layout']
        self.control_signature=copy.deepcopy(self.control_page_signature())
        return True

    def change_control_mode(self,mode):
        if not self.dev_mode: return
        config=control_layout(self.data,control_fixture_order(self.data))
        config['mode']=mode
        if self.save_control_layout(config):
            self.control_signature=None
            self.control()

    def build_free_control(self,p,config):
        order=control_fixture_order(self.data)
        toolbar=q.Frame(p,fg_color=theme.PANEL,corner_radius=6); toolbar.pack(fill='x',pady=(0,4))
        if self.dev_mode:
            q.Button(toolbar,text='Automatisk',height=30,command=lambda:self.change_control_mode('auto')).pack(side='left',padx=5,pady=4)
        q.Label(toolbar,text='Zoom').pack(side='left',padx=(5,2))
        zoom_values=sorted(set([25,40,50,65,80,100,125,150,175,200,config['zoom']]))
        zoom_menu=q.OptionMenu(toolbar,values=[str(n)+' %' for n in zoom_values],width=78)
        zoom_menu.set(str(config['zoom'])+' %'); zoom_menu.pack(side='left',padx=3,pady=4)
        if self.dev_mode:
            snap=q.BoolVar(value=config['snap'])
            snap_box=q.CheckBox(toolbar,text='Fest til rutenett',variable=snap)
            snap_box.pack(side='left',padx=6)
            size_button=q.Button(toolbar,text='Arbeidsflate…',height=30)
            size_button.pack(side='left',padx=4,pady=4)
            status=q.Label(p,text='',text_color=theme.MUTED,anchor='w')
            status.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
            status.setFixedHeight(18); status.pack(fill='x',padx=5)
        else:
            status=None
        host=q.Frame(p,fg_color='transparent'); host.pack(fill='both',expand=True)
        # The holder owns the view; the separate logical owner keeps compatible
        # widget destruction/child bookkeeping intact when using graphics proxies.
        owner=q.Frame(host,fg_color='transparent')
        view=FreeLayoutView(host,order,config,self.dev_mode,self.save_control_layout,
                            lambda text:status.configure(text=text) if status is not None and q._valid(status) else None)
        host.layout().addWidget(view,0,0)
        self.free_control_view=view
        p._parent_canvas=view
        cards=self.control_cards
        def add(key):
            card=FixtureGlowCard(owner,fg_color=theme.PANEL,corner_radius=10,width=275,
                         border_width=2,border_color=theme.PANEL)
            cards[key]=card
            return card
        for i,f in enumerate(self.data['fixtures']):
            key='dmx:'+f['id']; card=add(key)
            self.head_card(card,i,f); view.add_card(key,card)
        for device in self.data.get('wled_devices',[]):
            key=wled_key(device); card=add(key)
            self.wled_card(card,device); view.add_card(key,card)
        if not order:
            note=view.scene().addSimpleText('Ingen armaturer lagt til ennå.')
            note.setBrush(q.G.QColor(theme.MUTED)); note.setPos(15,15)
        def set_zoom(value):
            level=int(value.split()[0])
            if self.dev_mode and not self.save_control_layout(dict(config,zoom=level)):
                zoom_menu.set(str(config['zoom'])+' %'); return
            config['zoom']=level; view.apply_zoom(level)
        zoom_menu.configure(command=set_zoom)
        if self.dev_mode:
            def change_snap():
                value=snap.get()
                if self.save_control_layout(dict(config,snap=value)):
                    config['snap']=value; view.viewport().update()
                else: snap.set(config['snap'])
            snap_box.configure(command=change_snap)
            def resize_surface():
                dialog=W.QDialog(self); dialog.setWindowTitle('Størrelse på arbeidsflaten')
                form=W.QFormLayout(dialog)
                width=W.QSpinBox(dialog); height=W.QSpinBox(dialog)
                for field,value in [(width,config['width']),(height,config['height'])]:
                    field.setRange(300,LIMIT); field.setSingleStep(100); field.setValue(value)
                form.addRow('Bredde',width); form.addRow('Høyde',height)
                note=W.QLabel('Arbeidsflaten utvides automatisk hvis et kort går utenfor.',dialog)
                note.setWordWrap(True); form.addRow(note)
                buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel,dialog)
                buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject); form.addRow(buttons)
                if dialog.exec()==W.QDialog.DialogCode.Accepted:
                    new=dict(config,width=width.value(),height=height.value())
                    if self.save_control_layout(new):
                        config.update(new); view.relayout()
                        status.configure(text='Arbeidsflate oppdatert')
            size_button.configure(command=resize_surface)
        view.activate()

    def open_fixture_inspector(self,key):
        """One overlay, separate refresh bindings; no card reflow or output mutation."""
        if self.current_page!='Lysstyring': return
        previous=getattr(self,'fixture_inspector',None)
        if q._valid(previous) and getattr(previous,'fixture_key',None)==key:
            self.close_fixture_inspector(); return
        self.close_fixture_inspector(immediate=True)
        found=next(((i,f) for i,f in enumerate(self.data['fixtures']) if 'dmx:'+f['id']==key),None)
        device=next((d for d in self.data.get('wled_devices',[]) if wled_key(d)==key),None)
        if found is None and device is None: return
        panel=q.Frame(self.body,fg_color=theme.PANEL,corner_radius=9,border_width=1,border_color=theme.ACCENT)
        panel.layout().setSizeConstraint(W.QLayout.SizeConstraint.SetNoConstraint)
        panel.fixture_key=key; panel.progress=0.
        self.fixture_inspector=panel
        self.inspector_bindings=[];self.inspector_wled=[]
        header=q.Frame(panel,fg_color=theme.CANVAS,corner_radius=6);header.pack(fill='x',padx=6,pady=6)
        title=q.Label(header,text='Armaturinnstillinger',font=('Arial',15,'bold'));title.pack(side='left',padx=8,pady=9)
        q.Button(header,text='✕',width=32,height=30,command=self.close_fixture_inspector).pack(side='right',padx=5,pady=5)
        scroll=q.ScrollFrame(panel);scroll.pack(fill='both',expand=True,padx=5,pady=(0,6))
        if self.sequence_takeover is not None:
            q.Label(scroll,text='Rediger underliggende oppsett under Takeover.',wraplength=250,text_color=theme.WARNING_TEXT).pack(padx=8,pady=5)
        original=(self.control_refresh,self.wled_card_updates)
        self.control_refresh,self.wled_card_updates=self.inspector_bindings,self.inspector_wled
        try:
            if found is not None:self.head_card(scroll,*found,inspector=True)
            else:self.wled_card(scroll,device,inspector=True)
        finally:
            self.control_refresh,self.wled_card_updates=original
        panel.show();panel.raise_()
        self.position_fixture_inspector()
        self.animate_fixture_inspector(panel,1.)

    def position_fixture_inspector(self):
        panel=getattr(self,'fixture_inspector',None);control=getattr(self,'control_panel',None)
        if not q._valid(panel) or not q._valid(control) or self.current_page!='Lysstyring': return
        root=control.mapTo(self.body,C.QPoint(0,0))
        right=min(self.body.width()-3,root.x()+control.width())
        top=max(0,root.y());height=max(1,self.body.height()-top-9)
        width=max(1,min(345,right-5))
        x=round(right-width*panel.progress)
        geometry=C.QRect(x,top,width,height)
        if panel.geometry()!=geometry:
            panel.setGeometry(geometry);panel.raise_()

    def animate_fixture_inspector(self,panel,target):
        if not q._valid(panel):return
        old=getattr(panel,'animation',None)
        if old is not None:old.stop();old.deleteLater();panel.animation=None
        if not getattr(theme,'UI_ANIMATIONS',True):
            panel.progress=target;self.position_fixture_inspector()
            if target==0:self.finish_fixture_inspector(panel)
            return
        anim=C.QVariantAnimation(panel);panel.animation=anim
        anim.setDuration(170);anim.setStartValue(float(panel.progress));anim.setEndValue(float(target))
        anim.setEasingCurve(C.QEasingCurve.Type.OutCubic)
        def frame(value):
            if q._valid(panel) and getattr(self,'fixture_inspector',None) is panel:
                panel.progress=float(value);self.position_fixture_inspector()
        anim.valueChanged.connect(frame)
        if target==0:anim.finished.connect(lambda:self.finish_fixture_inspector(panel))
        anim.finished.connect(anim.deleteLater)
        # Disconnect the stale animation reference before it is deleted.
        anim.finished.connect(lambda:setattr(panel,'animation',None) if q._valid(panel) and panel.animation is anim else None)
        anim.start()

    def finish_fixture_inspector(self,panel):
        if getattr(self,'fixture_inspector',None) is panel:
            self.fixture_inspector=None;self.inspector_bindings=[];self.inspector_wled=[]
        if q._valid(panel):panel.destroy()

    def close_fixture_inspector(self,immediate=False):
        panel=getattr(self,'fixture_inspector',None)
        if not q._valid(panel):return
        # A held local flash must never survive destruction of its widget.
        self.release_flashes(include_api=False)
        self.inspector_bindings=[];self.inspector_wled=[]
        if immediate:
            anim=getattr(panel,'animation',None)
            if anim is not None:anim.stop()
            self.finish_fixture_inspector(panel)
        else:
            panel.setEnabled(False);self.animate_fixture_inspector(panel,0.)

    def visual_host(self,card,widget):
        widget._host.pack(fill='x',padx=10,pady=(3,4))
        widget._host.layout().addWidget(widget,0,0)

    def fixture_heading(self,card,name,key,size,inspector):
        header=q.Frame(card,fg_color='transparent')
        header.pack(fill='x',padx=10,pady=(8,0))
        if inspector:
            label=q.Label(header,text=name,font=('Arial',size,'bold'),wraplength=190)
            label.setMinimumWidth(0)
            label.pack(side='left',fill='x',expand=True)
            reset=q.Button(header,text='Nullstill',height=30,width=76,
                           command=lambda:self.reset_from_inspector(key),fg_color=theme.BUTTON,
                           hover_color=theme.NAV_BUTTON,font=('Arial',12,'bold'))
            reset.setProperty('fixture_reset_key',key)
            reset.setToolTip(('Slår av dette WLED-armaturet, men beholder segmentinnstillingene.'
                              if key.startswith('wled:') else 'Gjenopprett Av-verdi fra armaturmodellen og stopp armaturets effekter.')
                             +' Flash og Takeover beholder prioritet.')
            reset.pack(side='right',padx=(5,0))
            return reset
        button=q.Button(header,text='›  '+name,height=32,font=('Arial',size,'bold'),
                        command=lambda:self.open_fixture_inspector(key),fg_color=theme.PANEL,
                        hover_color=theme.NAV_BUTTON,anchor='w')
        button.setStyleSheet(button.styleSheet()+f'#{button.objectName()} {{border:0;padding:2px 3px;}}')
        button.setMinimumWidth(0);button.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
        button.setToolTip(name+' · Åpne armaturinnstillinger')
        button.pack(side='left',fill='x',expand=True)
        return None

    def reset_from_inspector(self,key):
        # Clear entry focus so a number field's normal editing guard doesn't
        # leave an old value visible after a reset.
        focus=self.focus_get()
        if q._valid(focus): focus.clearFocus()
        if self.reset_fixture(key):
            self.refresh_control_values()

    def wled_card(self,card,device,inspector=False):
        key=wled_key(device); worker=self.wled_workers[key]
        reset=self.fixture_heading(card,device['name'],key,18,inspector)
        # Unavailable WLED devices cannot be reset, and never block DMX.
        def refresh_reset(info):
            state=self.states.get(key)
            enabled=bool(device.get('mac') and info.get('identity')=='verified'
                         and info.get('online') and isinstance(state,dict) and 'seg' in state
                         and isinstance(info.get('state'),dict))
            if reset is not None and reset.isEnabled()!=enabled: reset.setEnabled(enabled)
        q.Label(card,text='WLED · '+device['host'],text_color=theme.MUTED,wraplength=245).pack(anchor='w',padx=12)
        status=q.Label(card,text='Kobler til …'); status.pack(anchor='w',padx=12)
        visual=None
        if not inspector:
            host=q.Frame(card,fg_color='transparent')
            visual=WLEDVisual(host,self,device);visual._host=host
            visual.clicked.connect(lambda:self.open_fixture_inspector(key));self.visual_host(card,visual)
            status_cache=[None]
            def update_glow():
                if not q._valid(card):return
                frame=visual.active_live_frame()
                if frame is not None:
                    card.set_light_palette(wled_live_palette(frame))
                else:
                    card.set_light_glow(wled_glow(visual.sampled or ('Venter',())))
            visual.output_changed.connect(update_glow)
            def update_preview():
                info=worker.status()
                visual.sample(info)
                value=(info['message'],self.wled_status_color(info))
                if value!=status_cache[0]:
                    status.configure(text=value[0],text_color=value[1]);status_cache[0]=value
            self.wled_card_updates.append(update_preview);update_preview()
            return
        body=q.Frame(card,fg_color='transparent'); body.pack(fill='x',padx=4,pady=(0,8))
        selected=[None]; signature=[None]; status_cache=[None]; bindings=[]
        def render():
            # Only called for a different segment, identity or segment structure.
            bindings.clear()
            for widget in body.winfo_children(): widget.destroy()
            state=self.states.get(key); info=worker.status()
            if self.wled_blocked(device,info):
                q.Label(body,text='Styring blokkert',text_color=theme.DANGER_TEXT,font=('Arial',15,'bold')).pack(padx=8,pady=(5,2))
                reason='MAC må bekreftes under Armaturer i Dev-mode.' if not device.get('mac') else 'Kontroller IP og MAC under Armaturer.'
                q.Label(body,text=reason,wraplength=230,justify='left').pack(padx=8,pady=(0,7))
                if info.get('identity')=='mismatch':
                    q.Label(body,text='Funnet: '+format_mac(info.get('observed_mac')),wraplength=230,text_color=theme.DANGER_TEXT).pack(padx=8,pady=(0,6))
                return
            if state is None or 'seg' not in state:
                q.Label(body,text='Venter på lysoppsett fra WLED',wraplength=240).pack(padx=8,pady=8); return
            def current_state(): return self.states[key]
            def change(attr,val):
                self.wled_change(key,lambda st:st.__setitem__(attr,val))
            def power():
                change('on',not current_state()['on'])
            def power_style(button,value,on,off):
                button.configure(text=on if value else off,fg_color=theme.SUCCESS if value else theme.BUTTON)
            power_button=self.btn(body,'WLED',power)
            self.watch_control(lambda:current_state()['on'],lambda v:power_style(power_button,v,'WLED PÅ','WLED AV'),bindings)
            refresh=self.slider(body,'Lysstyrke',1,255,state['bri'],lambda v:change('bri',v))
            bindings.append(lambda refresh=refresh:refresh(current_state()['bri']))
            segments={str(seg['id']):seg for seg in state['seg']}
            if not segments:
                q.Label(body,text='Ingen aktive WLED-segmenter').pack(pady=4); return
            if selected[0] not in segments: selected[0]=next(iter(segments))
            segment_options={wled_segment_label(sid,info):sid for sid in segments}
            def select_segment(value):
                selected[0]=segment_options[value]; render()
            if len(segments)>1:
                q.Label(body,text='Segment').pack(anchor='w',padx=8)
                menu=q.OptionMenu(body,values=list(segment_options),command=select_segment)
                menu.set(wled_segment_label(selected[0],info)); menu.pack(fill='x',padx=8,pady=3)
            else:
                q.Label(body,text=wled_segment_label(selected[0],info)).pack(anchor='w',padx=8,pady=(3,2))
            sid=selected[0]
            def current_segment():
                return next((item for item in self.states.get(key,{}).get('seg',[]) if str(item['id'])==sid),None)
            seg=segments[sid]
            def seg_change(attr,val):
                def apply(st):
                    for item in st['seg']:
                        if str(item['id'])==sid: item[attr]=val; break
                self.wled_change(key,apply)
            def seg_power():
                current=current_segment()
                if current is not None: seg_change('on',not current['on'])
            if len(segments)>1:
                button=self.btn(body,'Segment',seg_power)
                self.watch_control(lambda:current_segment()['on'],lambda v:power_style(button,v,'Segment på','Segment av'),bindings)
                refresh=self.slider(body,'Segmentlysstyrke',1,255,seg['bri'],lambda v:seg_change('bri',v))
                bindings.append(lambda refresh=refresh:refresh(current_segment()['bri']))
            def pick_color(slot):
                current=current_segment()
                if current is None: return
                rgb=current['col'][slot][:3]
                _,chosen=colorchooser.askcolor(color='#%02x%02x%02x'%tuple(rgb),parent=self,title='Velg WLED-farge')
                if chosen:
                    # A scene may have changed the state while the color dialog was open.
                    current=current_segment()
                    if current is None: return
                    colors=copy.deepcopy(current['col'])
                    colors[slot]=[int(chosen[i:i+2],16) for i in (1,3,5)]+colors[slot][3:]
                    seg_change('col',colors)
            def color_button(parent,slot,label):
                button=self.btn(parent,label,lambda:pick_color(slot))
                def update_color(rgb):
                    hexcolor='#%02x%02x%02x'%tuple(rgb)
                    button.configure(text=label+' · '+hexcolor.upper(),fg_color=hexcolor,text_color=theme.ON_LIGHT if sum(rgb)>480 else theme.ON_COLOR)
                self.watch_control(lambda:tuple(current_segment()['col'][slot][:3]),update_color,bindings)
            color_button(body,0,'Farge')
            def selector(parent,label,attr,names):
                opts={f'{j}: {n}':j for j,n in enumerate(names) if isinstance(n,str) and n not in ('RSVD','-','')}
                if seg[attr] not in opts.values(): opts[f'{seg[attr]}: Lagret verdi']=seg[attr]
                q.Label(parent,text=label).pack(anchor='w',padx=8)
                opt=q.OptionMenu(parent,values=list(opts),command=lambda v:seg_change(attr,opts[v])); opt.pack(fill='x',padx=8,pady=3)
                def refresh():
                    value=current_segment()[attr]
                    if opts.get(opt.get())==value: return
                    name=next((n for n,v in opts.items() if v==value),None)
                    if name is None:
                        name=f'{value}: Lagret verdi'; opts[name]=value; opt.configure(values=list(opts))
                    if opt.get()!=name: opt.set(name)
                bindings.append(refresh); refresh()
            selector(body,'Effekt','fx',info['effects'])
            extra=self.fold_section(body,('wled-inspector' if inspector else 'wled',key),'Effektinnstillinger',default=inspector)
            for label,attr in [('Hastighet','sx'),('Intensitet','ix')]:
                refresh=self.slider(extra,label,0,255,seg[attr],lambda v,attr=attr:seg_change(attr,v))
                bindings.append(lambda refresh=refresh,attr=attr:refresh(current_segment()[attr]))
            selector(extra,'Fargepalett','pal',info['palettes'])
            color_button(extra,1,'Farge 2'); color_button(extra,2,'Farge 3')
        def update():
            info=worker.status(); refresh_reset(info); value=(info['message'],self.wled_status_color(info))
            if visual is not None:visual.sample(info)
            if value!=status_cache[0]:
                status.configure(text=value[0],text_color=value[1]); status_cache[0]=value
            st=self.states.get(key); sig=(self.wled_blocked(device,info),info.get('identity'),info.get('observed_mac'),None if st is None or 'seg' not in st else tuple(str(x['id']) for x in st['seg']),tuple(info['effects']),tuple(info['palettes']),tuple(sorted(info.get('segment_names',{}).items())))
            if sig!=signature[0]:
                signature[0]=sig; render()
            else:
                for refresh in bindings: refresh()
        self.wled_card_updates.append(update); update()


    def watch_control(self,read,write,bindings=None,ready=None):
        # Read from the current state, not the dict that existed when the card was built.
        # Programmatic widget setters never invoke their user commands.
        cache=[object()]
        def refresh():
            value=read()
            if value==cache[0] or (ready is not None and not ready()): return
            write(value)
            cache[0]=copy.deepcopy(value)
        (self.control_refresh if bindings is None else bindings).append(refresh)
        refresh()
        return refresh


    def refresh_control_values(self):
        if self.current_page!='Lysstyring': return
        for refresh in self.control_refresh: refresh()
        for refresh in getattr(self,'inspector_bindings',[]): refresh()
        for refresh in getattr(self,'inspector_wled',[]): refresh()
        self.update_previews()
        if q._valid(getattr(self,'fixture_inspector',None)):self.position_fixture_inspector()


    def head_card(self,p,i,f,inspector=False):
        s=self.fixture_state(i)
        self.fixture_heading(p,f['name'],'dmx:'+f['id'],19,inspector)
        q.Label(p,text=f"{f['model']}  •  U{f['universe']} / DMX {f['address']}",text_color=theme.MUTED).pack(anchor='w',padx=14)
        status=None
        model=self.data['models'][f['model']]; items={k:(label,default) for k,label,default in display_items(model)}
        fixture_key='dmx:'+f['id']
        if not inspector:
            if axes(model):
                status=q.Label(p,text=''); status.pack(anchor='w',padx=14,pady=(1,2))
            self.previews[i]=(None,status)
        def visual(parent):
            host=q.Frame(parent,fg_color='transparent')
            widget=FixtureVisual(host,self,i,f,model);widget._host=host
            widget.clicked.connect(lambda:self.open_fixture_inspector(fixture_key));self.visual_host(parent,widget)
            self.previews[i]=(widget,status)
            # Both the 16-ms strobe timer and the regular DMX update publish
            # one shared sampled state. Never compute another strobe phase
            # for the outer card.
            def update_glow():
                if q._valid(parent) and q._valid(widget):
                    update_dmx_card_glow(parent,widget.sampled,widget.model_renderer)
            widget.output_changed.connect(update_glow)
            update_glow()
        if not inspector:
            # Cards are read-only; all controls are created only when the
            # selected armature's settings panel opens.
            if f.get('visibility',{}).get('preview')!='Skjult':visual(p)
            return
        for kind,key in EFFECT_KEYS.items():
            # An effect stored in a scene may no longer be in the effect library.
            # Reserve an anchor so this menu can appear/disappear without rebuilding the card.
            anchor=q.Frame(p,height=1,fg_color='transparent'); anchor.pack(fill='x')
            row=q.Frame(p,fg_color='transparent')
            q.Label(row,text=kind+'seffekt').pack(anchor='w',padx=8)
            opts={}
            menu=q.OptionMenu(row,values=['Ingen custom-effekt'],command=lambda v,key=key,opts=opts:self.select_effect(i,key,opts[v])); menu.pack(fill='x',padx=8,pady=4)
            def refresh_effect(current,kind=kind,opts=opts,menu=menu,row=row,anchor=anchor):
                new=self.effect_options(model,kind,current)
                if list(new)!=list(opts): menu.configure(values=list(new))
                opts.clear(); opts.update(new)
                label=next((n for n,e in opts.items() if e==current),next(iter(opts)))
                if menu.get()!=label: menu.set(label)
                if len(opts)>1:
                    if not row.winfo_manager(): row.pack(fill='x',before=anchor)
                elif row.winfo_manager(): row.pack_forget()
            refresh_selection=self.watch_control(lambda key=key:self.fixture_state(i).get(key),refresh_effect)
            def sync_selection(key=key,refresh_selection=refresh_selection,opts=opts,menu=menu):
                refresh_selection()
                current=self.fixture_state(i).get(key)
                if opts.get(menu.get())!=current:
                    label=next((n for n,e in opts.items() if e==current),next(iter(opts)))
                    if menu.get()!=label: menu.set(label)
            self.control_refresh[-1]=sync_selection
        order=[k for k in f.get('display_order',[]) if k in items]; order += [k for k in items if k not in order]
        params={k:(label,lo,hi) for k,label,lo,hi in PARAMS}
        rgb_pickers={g['picker_key']:g for g in rgb_groups(model) if g['picker_key'] is not None}
        def draw(parent,k):
            if k=='preview':
                if inspector:
                    host=q.Frame(parent,fg_color='transparent')
                    plot=PositionPlot(host,self,i,f,model);plot._host=host
                    self.visual_host(parent,plot)
                    # These callbacks belong to the popup, not the main card.
                    self.control_refresh.append(plot.sample)
                else:visual(parent)
            elif k=='pattern':
                menu=q.OptionMenu(parent,values=patterns(model),command=lambda v:self.head_param(i,'pattern',v)); menu.set(s['pattern']); menu.pack(fill='x',padx=12,pady=4)
                self.control_refresh.append(lambda:menu.set(v) if menu.get()!=(v:=self.fixture_state(i)['pattern']) else None)
            elif k in params:
                label,lo,hi=params[k]
                if k in ('pan','tilt') and any(c['role']==k.capitalize()+' Fine' for c in model):
                    self.precision_slider(parent,i,k,label,s[k])
                else:
                    refresh=self.slider(parent,label,lo,hi,s[k],lambda v,k=k:self.head_param(i,k,v))
                    self.control_refresh.append(lambda k=k,refresh=refresh:refresh(self.fixture_state(i)[k]))
            elif k in rgb_pickers:
                self.rgb_color_picker(parent,i,model,rgb_pickers[k])
            elif k.endswith(':wheel-picker'):
                self.wheel_color_picker(parent,i,int(k.split(':')[0]),model)
            else:
                j=int(k.split(':')[0]); ident=k.split(':',1)[1] if ':' in k else 'legacy'; ctrl=next(x for x in controls(model[j]) if x['id']==ident); self.channel_control(parent,i,j,{**model[j],**ctrl},items[k][0])
        folded=[]; grouped={}; groups=self.data.get('model_groups',{}).get(f['model'],[])
        for k in order:
            vis=f.get('visibility',{}).get(k,items[k][1])
            if vis=='Alltid synlig': draw(p,k)
            elif vis=='Sammenleggbar': folded.append(k)
            elif vis!='Skjult': grouped.setdefault(vis,[]).append(k)
        if folded:
            body=self.fold_section(p,(f['id'],'inspector-details' if inspector else 'details'),'Flere innstillinger',default=inspector)
            for k in folded: draw(body,k)
        for g in groups:
            if g['name'] in grouped:
                body=self.fold_section(p,(f['id'],'inspector-'+g['id'] if inspector else g['id']),g['name'],inspector or g.get('open',False))
                for k in grouped.pop(g['name']): draw(body,k)
        for name,keys in grouped.items():
            body=self.fold_section(p,(f['id'],'inspector-'+name if inspector else name),name,default=inspector)
            for k in keys: draw(body,k)
        q.Label(p,text='',height=4).pack()


    def rgb_color_picker(self,parent,i,model,group):
        """Edit only the group's three RGB channel values on the manual layer."""
        indices=tuple(group['channels'][r] for r in RGB_ROLES)
        defaults=tuple(next((c['button_off'] for c in controls(model[j])
                             if c.get('control')=='Toggle'),model[j]['off']) for j in indices)
        def current_rgb():
            state=self.fixture_state(i)
            return tuple(max(0,min(255,int(state['values'].get(j,default)))) for j,default in zip(indices,defaults))
        def choose():
            _,color=colorchooser.askcolor(color='#%02x%02x%02x'%current_rgb(),parent=self,
                                          title='Velg farge · '+group['name'])
            if not color:return
            rgb=q.G.QColor(color)
            if not rgb.isValid():return
            # The manual controls use raw DMX values. Respect configured
            # slider limits and never change a dimmer or white separately.
            for j,v in zip(indices,(rgb.red(),rgb.green(),rgb.blue())):
                self.set_channel(i,j,max(model[j]['min'],min(model[j]['max'],v)))
            refresh()
        button=self.btn(parent,'Farge · '+group['name'],choose)
        button.setProperty('rgb_picker_key',group['picker_key'])
        button.setToolTip('RGB-gruppe '+group['name']+' · DMX-kanaler '+', '.join(str(j+1) for j in indices)+
                          '. Dimmer, Hvit og andre RGB-grupper endres ikke.')
        def paint(rgb):
            color='#%02x%02x%02x'%rgb
            foreground=theme.ON_LIGHT if sum(a*b for a,b in zip(rgb,(.299,.587,.114)))>145 else theme.ON_COLOR
            button.configure(text=group['name']+' · '+color.upper(),fg_color=color,text_color=foreground)
        refresh=self.watch_control(current_rgb,paint)
        return button


    def wheel_color_picker(self,parent,i,j,model):
        """Inline fixed-color palette inside the fixture inspector or its menu."""
        channel=model[j]
        palette=wheel_palette(channel)
        default=next((ctrl['button_off'] for ctrl in controls(channel)
                      if ctrl.get('control')=='Toggle'),channel['off'])
        def current_value():
            return int(self.fixture_state(i)['values'].get(j,default))
        panel=q.Frame(parent,fg_color='transparent')
        panel.setProperty('wheel_picker_key',str(j)+':wheel-picker')
        panel.pack(fill='x',padx=8,pady=6)
        status=q.Label(panel,text='Fargehjul',anchor='w',justify='left',
                       wraplength=225,font=('Arial',13,'bold'))
        status.setProperty('wheel_picker_status',True)
        status.pack(fill='x',anchor='w',pady=(0,4))
        if not palette:
            q.Label(panel,text='Ingen tilgjengelige farger. Legg til fargeområder i armaturmodellen.',
                    text_color=theme.MUTED,wraplength=225,justify='left').pack(fill='x',anchor='w')
        grid=q.Frame(panel,fg_color='transparent')
        grid.pack(fill='x')
        for column in range(2):grid.grid_columnconfigure(column,weight=1)
        swatches=[]
        def choose(span):
            now=current_value()
            value=now if span['lo']<=now<=span['hi'] else span['value']
            self.set_channel(i,j,value)
            refresh()
        for n,span in enumerate(palette):
            rgb=span['rgb'];color='#%02x%02x%02x'%rgb
            fg=theme.ON_LIGHT if sum(a*b for a,b in zip(rgb,(.299,.587,.114)))>145 else theme.ON_COLOR
            swatch=q.Button(grid,text=span['label'],fg_color=color,text_color=fg,
                            border_width=2,border_color=theme.BORDER,height=44,
                            font=('Arial',12),command=lambda span=span:choose(span))
            swatch.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
            swatch.setProperty('wheel_swatch_value',span['value'])
            swatch.setToolTip(f"{span['label']} · DMX {span['lo']}–{span['hi']}")
            swatch.grid(row=n//2,column=n%2,sticky='ew',padx=2,pady=2)
            swatches.append((span,swatch,fg))
        def paint(value):
            rgb,label=resolve_wheel(channel,value)
            name=label if rgb is not None else 'Ingen valgt farge'
            status.configure(text=f'Fargehjul · {name}  |  DMX {value}')
            for span,swatch,fg in swatches:
                active=span['lo']<=value<=span['hi']
                swatch.setProperty('wheel_swatch_active',active)
                swatch.configure(text=('✓ ' if active else '')+span['label']+'\nDMX '+str(span['value']),
                                 border_color=fg if active else theme.BORDER)
        refresh=self.watch_control(current_value,paint)
        return panel


    def channel_control(self,p,i,j,c,label):
        mode=c.get('control','Slider'); name=c.get('label') or label
        fixture=self.data['fixtures'][i]; channel=self.data['models'][fixture['model']][j]
        default=next((x['button_off'] for x in controls(channel) if x.get('control')=='Toggle'),channel['off'])
        def get_value(): return self.fixture_state(i)['values'].get(j,default)
        value=get_value()
        if mode=='Skjult': return
        if mode in ('Toggle','Verdi'):
            def active(): return get_value()==c['button_on']
            def draw(on):
                b.configure(text=name+(' – PÅ' if on else ' – AV') if mode=='Toggle' else name+(' ✓' if on else ''),fg_color=theme.SUCCESS if on else c.get('color',theme.BUTTON))
            def toggle():
                self.set_channel(i,j,c['button_off'] if active() and mode=='Toggle' else c['button_on']); refresh()
            b=self.btn(p,name,toggle); refresh=self.watch_control(active,draw); return
        if mode=='Flash':
            b=FlashButton(p,self,text=name+' · FLASH',command=lambda:None,fg_color=theme.BUTTON)
            b.pack(fill='x',padx=8,pady=4)
            def press(event):
                if (i,j) not in self.flashes:
                    self.flashes[i,j]=(c['button_on'],None if c.get('restore',True) else c['button_off'],b)
                    # Register Flash before the playback status update: the
                    # visible player must classify this as a momentary action.
                    self.stop_playback()
                    b.configure(fg_color=theme.SUCCESS)
                return 'break'
            b.pressed.connect(lambda:press(None))
            b.released.connect(lambda:self.release_flashes(True))
            return
        if mode=='Slider':
            refresh=self.slider(p,name,c['min'],c['max'],value,lambda v:self.set_channel(i,j,v)); self.control_refresh.append(lambda:refresh(get_value())); return
        if mode=='Tallfelt':
            e=self.entry(p,name,value)
            def display(v):
                if e.get()!=str(v): e.delete(0,'end'); e.insert(0,str(v))
            # Do not overwrite a number the user is in the middle of typing.
            def ready():
                focus=self.focus_get()
                return focus is not e and not str(focus).startswith(str(e)+'.')
            def commit(event=None):
                try:
                    v=max(c['min'],min(c['max'],int(e.get())))
                    self.set_channel(i,j,v); display(v)
                except ValueError: self.error('Skriv inn et heltall')
            e.bind('<Return>',commit); self.btn(p,'Sett verdi',commit)
            self.watch_control(get_value,display,ready=ready)
            return
        choices=parse_choices(c.get('choices',''))
        if choices:
            opt=q.OptionMenu(p,values=list(choices),command=lambda v:self.set_channel(i,j,choices[v])); opt.set(next((n for n,v in choices.items() if v==value),'Velg verdi')); opt.pack(fill='x',padx=8,pady=4)
            def refresh_choice():
                value=get_value()
                if choices.get(opt.get())==value: return
                label=next((n for n,nv in choices.items() if nv==value),'Velg verdi')
                if opt.get()!=label: opt.set(label)
            self.control_refresh.append(refresh_choice)


    def update_previews(self):
        active=self.sequence_takeover
        for i,(canvas,status) in getattr(self,'previews',{}).items():
            st=(active['states'] if active is not None else self.states).get(i,{})
            text=('TAKEOVER · ' if active is not None else '')+str(st.get('pattern','Statisk'))
            cache=self.preview_cache.setdefault(i,{})
            if cache.get('pattern')!=text:
                if status is not None:status.configure(text=text)
                cache['pattern']=text
            if q._valid(canvas):
                canvas.sample()
                # The preview publishes its synchronized glow.
                continue
            f=self.data['fixtures'][i]
            view=dmx_visual_state(self,i,f,self.data['models'][f['model']])
            card=self.control_cards.get('dmx:'+f['id'])
            if q._valid(card) and view is not None:
                # With the preview explicitly hidden there is no strobe timer.
                # Retain the steady level rather than invent unrelated flashes.
                zones=view.get('rgb_zones',())
                if len(zones)>1:card.set_light_palette(tuple(rgb for _,rgb in zones))
                else:card.set_light_glow(dmx_glow(view))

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
        def parts(v): return divmod(max(0,min(65535,round(float(v)*257))),256)
        coarse,fine=parts(value)
        def commit(a,b): self.head_param(i,k,(a*256+b)/257)
        def coarse_change(v):
            _,b=parts(self.fixture_state(i)[k]); commit(int(v),b)
        def fine_change(v):
            a,_=parts(self.fixture_state(i)[k]); commit(a,int(v))
        refresh_coarse=self.slider(p,label,0,255,coarse,coarse_change)
        refresh_fine=self.slider(p,k.capitalize()+' – finjustering',0,255,fine,fine_change)
        def refresh(v):
            a,b=parts(v); refresh_coarse(a); refresh_fine(b)
        self.control_refresh.append(lambda:refresh(self.fixture_state(i)[k]))
        row=q.Frame(p,fg_color='transparent'); row.pack(fill='x',padx=8,pady=(0,4))
        def nudge(delta):
            a,b=parts(self.fixture_state(i)[k]); b=max(0,min(255,b+delta))
            refresh_fine(b); commit(a,b)
        for text,delta in [('−',-1),('+',1)]:
            q.Button(row,text=text,width=40,height=26,command=lambda d=delta:nudge(d)).pack(side='left',expand=True,fill='x',padx=2)


    def slider(self,p,label,lo,hi,value,fn):
        integer=float(lo).is_integer() and float(hi).is_integer()
        steps=int(hi-lo) if integer else max(1,round((hi-lo)/.01))
        def quantize(v): return int(round(v)) if integer else round(v,2)
        def fmt(v): return str(quantize(v)) if integer else f'{v:.2f}'
        last=[quantize(value)]
        l=q.Label(p,text=f'{label}: {fmt(value)}'); l.pack(anchor='w',padx=8)
        def change(v):
            v=quantize(v)
            if v!=last[0]:
                last[0]=v; l.configure(text=f'{label}: {fmt(v)}')
            fn(v)
        if lo==hi:return lambda v:None
        s=q.Slider(p,width=220,from_=lo,to=hi,number_of_steps=steps,command=change); s.set(max(lo,min(hi,last[0]))); s.pack(fill='x',padx=8,pady=3); self.protect_slider_wheel(s)
        def refresh(v):
            v=quantize(v)
            if v==last[0] and quantize(s.get())==max(lo,min(hi,v)): return
            s.set(max(lo,min(hi,v)))
            if v!=last[0]: l.configure(text=f'{label}: {fmt(v)}')
            last[0]=v
        return refresh


