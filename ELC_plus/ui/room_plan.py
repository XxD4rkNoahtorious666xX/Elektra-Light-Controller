"""Clickable, metre-scaled room plan; calibration is project data."""
import math
import copy
import theme
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt
from room_aim import (aimable, room_plan, calibration_defaults, validate_calibration,
                      fixture_calibration, fixture_signature, current_physical, beam_endpoint, ROOM_MAX)
from ui import widgets as q


def label(text, muted=False):
    w=W.QLabel(text)
    w.setWordWrap(True)
    if muted: w.setStyleSheet(f'color:{theme.MUTED};')
    return w


def spin(low,high,value,suffix='',decimals=2):
    w=W.QDoubleSpinBox()
    w.setRange(low,high);w.setDecimals(decimals);w.setValue(value)
    w.setSuffix(suffix);w.setKeyboardTracking(False)
    w.setButtonSymbols(W.QAbstractSpinBox.ButtonSymbols.NoButtons)
    w.setStyleSheet(f'QDoubleSpinBox {{ background:{theme.INPUT}; border:1px solid {theme.BORDER}; border-radius:5px; padding:5px; }}')
    return w


class RoomMap(W.QWidget):
    clicked=C.Signal(float,float)
    def __init__(self, parent, controller, room, entries):
        super().__init__(parent)
        self.controller=controller; self.room=room; self.entries=entries
        self.selected=set(); self.target=None; self.height_target=0.
        self.setMinimumSize(160,120)
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip('Klikk i rommet for å velge målposisjon. Aktiver klikksikting for å flytte valgte armaturer.')

    def bounds(self):
        w,d=self.room['width'],self.room['depth']
        avail_w=max(1,self.width()-52); avail_h=max(1,self.height()-55)
        scale=min(avail_w/w,avail_h/d)
        return C.QRectF((self.width()-w*scale)/2,(self.height()-d*scale)/2,w*scale,d*scale)

    def point(self,x,y):
        r=self.bounds()
        return C.QPointF(r.left()+x/self.room['width']*r.width(),r.top()+y/self.room['depth']*r.height())

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            r=self.bounds(); p=event.position()
            if r.contains(p):
                self.clicked.emit((p.x()-r.left())/r.width()*self.room['width'],
                                  (p.y()-r.top())/r.height()*self.room['depth'])
                event.accept(); return
        super().mousePressEvent(event)

    def paintEvent(self,event):
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(),G.QColor(theme.CANVAS))
        r=self.bounds();w,d=self.room['width'],self.room['depth']
        p.setPen(G.QPen(G.QColor(theme.BORDER),1.5))
        p.setBrush(G.QColor(theme.PANEL));p.drawRoundedRect(r,3,3)
        p.save();p.setClipRect(r)
        step=max(.25,10**math.floor(math.log10(max(w,d)/8)))
        while max(w,d)/step>20: step*=2
        p.setPen(G.QPen(G.QColor(theme.GRID),1))
        for i in range(1,math.ceil(w/step)):
            p.drawLine(self.point(i*step,0),self.point(i*step,d))
        for i in range(1,math.ceil(d/step)):
            p.drawLine(self.point(0,i*step),self.point(w,i*step))
        # Live directions represent final DMX values, not physical feedback.
        for f,model,cal in self.entries:
            a=self.point(cal['x'],cal['y'])
            try:
                end=beam_endpoint(cal,current_physical(f,model,self.controller.frames),
                                  self.height_target,max(w,d)*3)
                b=self.point(end[0],end[1])
                col=G.QColor(theme.ACCENT);col.setAlpha(150 if f['id'] in self.selected else 60)
                pen=G.QPen(col,2.3 if f['id'] in self.selected else 1.3)
                if not end[2]: pen.setStyle(Qt.PenStyle.DotLine)
                p.setPen(pen);p.drawLine(a,b)
            except (KeyError,IndexError,ValueError,OverflowError): pass
            if self.target is not None and f['id'] in self.selected:
                pen=G.QPen(G.QColor(theme.WARNING_TEXT),1.2,Qt.PenStyle.DashLine)
                p.setPen(pen);p.drawLine(a,self.point(*self.target))
        p.restore()
        font=G.QFont('Segoe UI');font.setPixelSize(11);p.setFont(font)
        p.setPen(G.QColor(theme.MUTED))
        p.drawText(C.QRectF(r.left(),r.top()-21,r.width(),18),int(Qt.AlignmentFlag.AlignCenter),f'{w:g} m · X →')
        p.drawText(C.QRectF(r.left(),r.bottom()+4,r.width(),18),int(Qt.AlignmentFlag.AlignCenter),f'Y ↓  {d:g} m')
        for f,model,cal in self.entries:
            a=self.point(cal['x'],cal['y'])
            selected=f['id'] in self.selected
            p.setPen(G.QPen(G.QColor(theme.ACCENT if selected else theme.MUTED),2 if selected else 1))
            p.setBrush(G.QColor(theme.NAV_BUTTON if selected else theme.BUTTON))
            p.drawRoundedRect(C.QRectF(a.x()-9,a.y()-9,18,18),4,4)
            p.setBrush(G.QColor(theme.TEXT));p.setPen(Qt.PenStyle.NoPen);p.drawEllipse(a,3,3)
            name=f['name']; fm=p.fontMetrics()
            name=fm.elidedText(name,Qt.TextElideMode.ElideRight,112)
            width=fm.horizontalAdvance(name)+8
            x=max(3,min(self.width()-width-3,a.x()-width/2))
            y=a.y()+12 if a.y()+33<self.height() else a.y()-28
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(G.QColor(theme.BACKGROUND))
            p.drawRoundedRect(C.QRectF(x,y,width,17),3,3)
            p.setPen(G.QColor(theme.TEXT));p.drawText(C.QRectF(x,y,width,17),int(Qt.AlignmentFlag.AlignCenter),name)
        if self.target is not None:
            a=self.point(*self.target)
            p.setPen(G.QPen(G.QColor(theme.WARNING_TEXT),1.7))
            p.setBrush(Qt.BrushStyle.NoBrush);p.drawEllipse(a,11,11)
            p.drawLine(a+C.QPointF(-16,0),a+C.QPointF(16,0));p.drawLine(a+C.QPointF(0,-16),a+C.QPointF(0,16))
        p.end()


class RoomMapScroll(W.QScrollArea):
    """Fit the map by default; zoomed maps can scroll without changing metres."""
    def __init__(self, parent):
        super().__init__(parent)
        self.zoom_factor=1.
        self.setWidgetResizable(True)
        self.setFrameShape(W.QFrame.Shape.NoFrame)
        self.setMinimumSize(160,120)
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Expanding)

    def set_zoom(self,factor):
        self.zoom_factor=factor
        self._resize_map()

    def _resize_map(self):
        canvas=self.widget()
        if canvas is None: return
        if self.zoom_factor<=1:
            canvas.setMinimumSize(160,120)
        else:
            # Size against the scroll area itself, not the viewport affected by
            # scrollbars, so zoom does not repeatedly shrink/grow its bounds.
            canvas.setMinimumSize(max(160,round(self.width()*self.zoom_factor)),
                                  max(120,round(self.height()*self.zoom_factor)))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._resize_map()


class RoomPlanPages:
    def _save_room_plan(self,room):
        if not self.require_dev(): return False
        d=copy.deepcopy(self.data)
        d['room_plan']=room
        try: self.save(d,reset=False)
        except Exception as e: self.error(e);return False
        return True

    def _room_dimensions_dialog(self):
        if not self.require_dev(): return
        room=copy.deepcopy(room_plan(self.data))
        dialog=W.QDialog(self);dialog.setWindowTitle('Romstørrelse')
        layout=W.QVBoxLayout(dialog)
        layout.addWidget(label('Mål fra øvre venstre hjørne på kartet. X mot høyre og Y nedover.',True))
        form=W.QFormLayout();layout.addLayout(form)
        width=spin(.5,ROOM_MAX,room['width'],' m');depth=spin(.5,ROOM_MAX,room['depth'],' m')
        width.setObjectName('room_width');depth.setObjectName('room_depth')
        form.addRow('Bredde (X)',width);form.addRow('Dybde (Y)',depth)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Save|W.QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons);buttons.rejected.connect(dialog.reject)
        def save():
            room.update(width=width.value(),depth=depth.value())
            if self._save_room_plan(room): dialog.accept()
        buttons.accepted.connect(save)
        if dialog.exec()==W.QDialog.DialogCode.Accepted: self.room_plan_page()

    def _room_calibration_dialog(self, ident, xy=None):
        if not self.require_dev(): return
        f=next((f for f in self.data['fixtures'] if f['id']==ident),None)
        if f is None: return
        model=self.data['models'][f['model']]
        if not aimable(model): return
        room=copy.deepcopy(room_plan(self.data))
        defaults=calibration_defaults(room)
        existing=room['fixtures'].get(ident)
        if isinstance(existing,dict):
            try: defaults.update(validate_calibration(existing,room))
            except ValueError: pass
        if xy is not None: defaults.update(x=xy[0],y=xy[1])
        dialog=W.QDialog(self);dialog.setWindowTitle('Kalibrer · '+f['name'])
        root=W.QVBoxLayout(dialog)
        scroll=W.QScrollArea(dialog);scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root.addWidget(scroll)
        body=W.QWidget();scroll.setWidget(body);layout=W.QVBoxLayout(body)
        layout.addWidget(label('Oppgi armaturets plassering og fysiske DMX-kalibrering. Lagring flytter ikke armaturet. Test først med lyset av.',True))
        form=W.QFormLayout();form.setFieldGrowthPolicy(W.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow);layout.addLayout(form)
        fields={}
        def numeric(key,title,lo,hi,suffix='',decimals=2):
            field=spin(lo,hi,defaults[key],suffix,decimals)
            fields[key]=field;form.addRow(title,field)
        numeric('x','X-posisjon',0,room['width'],' m')
        numeric('y','Y-posisjon',0,room['depth'],' m')
        numeric('z','Monteringshøyde / Z',0,30,' m')
        mount=W.QComboBox();mount.addItem('Henger – loddrett ned','down');mount.addItem('Står – loddrett opp','up')
        mount.setCurrentIndex(0 if defaults['mount']=='down' else 1);form.addRow('Montering',mount)
        numeric('pan_travel','Pan – fullt vinkelområde',1,1080,'°')
        numeric('tilt_travel','Tilt – fullt vinkelområde',1,1080,'°')
        numeric('pan_center','Pan-referanse (DMX)',0,255,'',3)
        read_pan=W.QPushButton('Bruk gjeldende pan-DMX')
        read_pan.setToolTip('Kopierer verdien fra DMX-utgangen. Ingen bevegelse utføres.')
        read_pan.clicked.connect(lambda: fields['pan_center'].setValue(current_physical(f,model,self.frames)[0]))
        form.addRow(read_pan)
        numeric('heading','Retning ved pan-referanse',0,360,'°')
        numeric('tilt_center','Tilt loddrett (DMX)',0,255,'',3)
        read_tilt=W.QPushButton('Bruk gjeldende tilt-DMX')
        read_tilt.setToolTip('Bruk bare når armaturet faktisk peker loddrett ned eller opp.')
        read_tilt.clicked.connect(lambda: fields['tilt_center'].setValue(current_physical(f,model,self.frames)[1]))
        form.addRow(read_tilt)
        pan_reverse=W.QCheckBox('Reverser fysisk pan');pan_reverse.setChecked(defaults['pan_reverse']);form.addRow(pan_reverse)
        tilt_reverse=W.QCheckBox('Reverser fysisk tilt');tilt_reverse.setChecked(defaults['tilt_reverse']);form.addRow(tilt_reverse)
        layout.addWidget(label('Retning måles fra toppen av kartet: 0° = opp, 90° = høyre. Retningen gjelder når tilt øker fra loddrett (eller synker ved reversert tilt). DMX-referanser er 0–255, med desimaler for fine-kanaler.',True))
        layout.addStretch()
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Save|W.QDialogButtonBox.StandardButton.Cancel)
        root.addWidget(buttons);buttons.rejected.connect(dialog.reject)
        def save():
            try:
                raw={key:field.value() for key,field in fields.items()}
                raw.update(mount=mount.currentData(),pan_reverse=pan_reverse.isChecked(),tilt_reverse=tilt_reverse.isChecked())
                cal=validate_calibration(raw,room)
                cal['signature']=fixture_signature(f,model)
                room['fixtures'][ident]=cal
                if self._save_room_plan(room): dialog.accept()
            except ValueError as e: self.error(e)
        buttons.accepted.connect(save)
        if isinstance(existing,dict):
            delete=buttons.addButton('Fjern plassering',W.QDialogButtonBox.ButtonRole.DestructiveRole)
            def remove():
                room['fixtures'].pop(ident,None)
                if self._save_room_plan(room): dialog.accept()
            delete.clicked.connect(remove)
        area=self.screen().availableGeometry()
        dialog.resize(min(510,max(320,area.width()-40)),min(680,max(300,area.height()-70)))
        if dialog.exec()==W.QDialog.DialogCode.Accepted: self.room_plan_page()

    def room_plan_page(self):
        self.page('Armaturplan',scroll=False)
        room=room_plan(self.data)
        candidates=[];entries=[]
        for f in self.data['fixtures']:
            model=self.data['models'][f['model']]
            if not aimable(model): continue
            cal=fixture_calibration(room,f,model)
            candidates.append((f,model,cal))
            if cal is not None: entries.append((f,model,cal))
        shell=q.Frame(self.body,fg_color=theme.PANEL,corner_radius=8)
        shell.pack(fill='both',expand=True,padx=10,pady=(0,8))
        panel=W.QWidget(shell);shell.layout().addWidget(panel,0,0)
        outer=W.QVBoxLayout(panel);outer.setContentsMargins(10,9,10,9);outer.setSpacing(7)
        top=W.QHBoxLayout()
        top.addWidget(label(f"Rom · {room['width']:g} × {room['depth']:g} m",True),1)
        zoom=W.QComboBox();zoom.setObjectName('room_zoom')
        for title,factor in (('Tilpass kart',1.),('150 %',1.5),('200 %',2.),('300 %',3.)):
            zoom.addItem(title,factor)
        zoom.setToolTip('Forstørr kartet uten å endre rommets fysiske mål.')
        top.addWidget(zoom)
        toggle_list=W.QPushButton('Skjul liste');toggle_list.setCheckable(True);top.addWidget(toggle_list)
        if self.dev_mode:
            dimensions=W.QPushButton('Romstørrelse');dimensions.clicked.connect(self._room_dimensions_dialog);top.addWidget(dimensions)
        outer.addLayout(top)
        split=W.QSplitter(Qt.Orientation.Horizontal);split.setChildrenCollapsible(False)
        outer.addWidget(split,1)
        map_area=RoomMapScroll(split);split.addWidget(map_area)
        canvas=RoomMap(map_area,self,room,entries);map_area.setWidget(canvas)
        zoom.currentIndexChanged.connect(lambda _:map_area.set_zoom(zoom.currentData()))
        side=W.QWidget();split.addWidget(side);side.setMinimumWidth(165)
        def toggle_sidebar(hidden):
            side.setVisible(not hidden)
            toggle_list.setText('Vis liste' if hidden else 'Skjul liste')
        toggle_list.toggled.connect(toggle_sidebar)
        sidebar=W.QVBoxLayout(side);sidebar.setSpacing(5);sidebar.setContentsMargins(4,0,0,0)
        sidebar.addWidget(label('Movingheads'))
        listing=W.QListWidget();listing.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
        listing.setStyleSheet(f'QListWidget {{ background:{theme.INPUT}; border:1px solid {theme.BORDER}; border-radius:5px; }} QListWidget::item {{ padding:5px; }} QListWidget::item:selected {{ background:{theme.NAV_BUTTON}; }} QListWidget::indicator {{ width:15px; height:15px; border:1px solid {theme.CHECK_BORDER}; border-radius:3px; background:{theme.INPUT}; }} QListWidget::indicator:checked {{ background:{theme.CHECKED}; border:2px solid {theme.CHECKED_BORDER}; }}')
        listing.setMinimumHeight(70);sidebar.addWidget(listing,1)
        ids=set(f['id'] for f,_,_ in entries)
        for f,model,cal in candidates:
            item=W.QListWidgetItem(f['name']+('' if cal is not None else ' · må kalibreres'))
            item.setData(Qt.ItemDataRole.UserRole,f['id'])
            if cal is not None:
                item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
            else:
                item.setForeground(G.QColor(theme.WARNING_TEXT))
                item.setToolTip('Mangler gyldig plassering/kalibrering. Kan ikke siktes.')
            listing.addItem(item)
        if listing.count(): listing.setCurrentRow(0)
        if not candidates: sidebar.addWidget(label('Ingen modeller med både Pan og Tilt.',True))
        actions=W.QHBoxLayout();sidebar.addLayout(actions)
        select_all=W.QPushButton('Alle');select_none=W.QPushButton('Ingen')
        actions.addWidget(select_all);actions.addWidget(select_none)
        def select(on):
            for i in range(listing.count()):
                item=listing.item(i)
                if item.data(Qt.ItemDataRole.UserRole) in ids:
                    item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        select_all.clicked.connect(lambda:select(True));select_none.clicked.connect(lambda:select(False))
        placement=[None]
        live=W.QCheckBox('Klikksikting aktiv');live.setChecked(False)
        target_x=spin(0,room['width'],room['width']/2,' m',3)
        target_y=spin(0,room['depth'],room['depth']/2,' m',3)
        target_z=spin(0,30,0,' m',3)
        footer=W.QHBoxLayout();footer.setSpacing(5)
        for axis,field in (('X',target_x),('Y',target_y),('Z',target_z)):
            field.setObjectName('room_target_'+axis.lower())
            field.setMinimumWidth(65);field.setMaximumWidth(114)
            field.setToolTip({'X':'Målposisjon mot høyre','Y':'Målposisjon nedover på kartet','Z':'Målhøyde over gulvet'}[axis])
            footer.addWidget(label(axis,True));footer.addWidget(field,1)
        apply=W.QPushButton('Sikt mot mål');apply.setEnabled(False)
        footer.addWidget(apply);outer.addLayout(footer)
        state_row=W.QHBoxLayout()
        state_row.addWidget(live)
        status=label('Velg armaturer og et mål.');status.setMinimumHeight(30)
        state_row.addWidget(status,1);outer.addLayout(state_row)
        legend=label('Blå: beregnet DMX-retning. Gul: valgt mål. Ikke fysisk posisjonsmåling.',True)
        outer.addWidget(legend)
        if not entries:
            status.setText('Ingen kalibrerte armaturer. '+('Marker et armatur og velg «Kalibrer».' if self.dev_mode else 'Aktiver Dev-mode for oppsett.'))
        def get_selected():
            return {listing.item(i).data(Qt.ItemDataRole.UserRole) for i in range(listing.count())
                    if listing.item(i).data(Qt.ItemDataRole.UserRole) in ids and listing.item(i).checkState()==Qt.CheckState.Checked}
        def sync():
            selected=get_selected()
            canvas.selected=selected
            apply.setEnabled(bool(selected) and canvas.target is not None)
            live.setEnabled(bool(selected))
            if not selected: live.setChecked(False)
            canvas.update()
        listing.itemChanged.connect(lambda _:sync())
        if self.dev_mode:
            edit=W.QPushButton('Kalibrer markert')
            place=W.QPushButton('Plasser markert på kart')
            sidebar.addWidget(edit);sidebar.addWidget(place)
            edit.setEnabled(bool(candidates));place.setEnabled(bool(candidates))
            def current():
                item=listing.currentItem()
                return item.data(Qt.ItemDataRole.UserRole) if item is not None else None
            def edit_current():
                live.setChecked(False);placement[0]=None
                self._room_calibration_dialog(current())
            def place_current():
                live.setChecked(False)
                placement[0]=current()
                status.setText('Plassering: klikk der armaturet er montert. Ingen DMX-endring.')
            edit.clicked.connect(edit_current);place.clicked.connect(place_current)
        else:
            sidebar.addWidget(label('Plassering og kalibrering gjøres i Dev-mode.',True))
        def show_target():
            # Writing coordinates previews a target; even with click aiming on
            # no physical movement occurs until the user explicitly presses Aim.
            canvas.target=(target_x.value(),target_y.value())
            canvas.height_target=target_z.value()
            sync()
            status.setText(f'Mål: X {target_x.value():g} · Y {target_y.value():g} · Z {target_z.value():g} m')
            status.setToolTip('')
        for field in (target_x,target_y,target_z):
            field.valueChanged.connect(lambda _:show_target())
        def aim():
            if not get_selected(): return
            # Commit any pending typed value even if keyboard tracking is off.
            for field in (target_x,target_y,target_z): field.interpretText()
            show_target()
            try:
                result=self.aim_room_target(get_selected(),(*canvas.target,canvas.height_target))
            except Exception as e:
                status.setText(str(e));return
            applied=len(result['applied']); skipped=result['skipped']
            msg=f'{applied} armatur(er) fikk nytt bevegelsesmål.'
            if skipped:
                msg+=f' {len(skipped)} ikke flyttet (se verktøytips).'
            if self.sequence_takeover is not None: msg+=' Takeover aktiv – endringen ligger i grunnoppsettet.'
            status.setText(msg);status.setToolTip('\n'.join(f'{name}: {reason}' for name,reason in skipped))
            canvas.update()
        def clicked(x,y):
            if placement[0] is not None:
                ident=placement[0];placement[0]=None
                status.setText('Plassering valgt. Klikk for nytt mål når dialogen er lukket.')
                self._room_calibration_dialog(ident,(x,y))
                return
            with C.QSignalBlocker(target_x),C.QSignalBlocker(target_y):
                target_x.setValue(x);target_y.setValue(y)
            show_target()
            if live.isChecked(): aim()
        canvas.clicked.connect(clicked);apply.clicked.connect(aim)
        live.toggled.connect(lambda on: status.setText('Klikk på kartet flytter armaturene.' if on else 'Klikk eller skriv inn mål, og trykk Sikt.'))
        split.setStretchFactor(0,4);split.setStretchFactor(1,1);split.setSizes([640,180])
        show_target()
        if not entries:
            status.setText('Ingen kalibrerte armaturer. '+('Marker et armatur og velg «Kalibrer».' if self.dev_mode else 'Aktiver Dev-mode for oppsett.'))
        timer=C.QTimer(panel);timer.setInterval(150);timer.timeout.connect(canvas.update);timer.start()
