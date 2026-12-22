"""Read-only visualizations of final DMX frames and requested WLED output."""
from collections import deque
from math import cos,sin,pi
from time import monotonic
from html import escape
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt
from core import EFFECT_KEYS, effect_compatible, effect_channel_allowed, channel_name, rgb_groups, rgb_global_dimmer, RGB_ROLES
from storage import wled_key
from ui.wheel_colors import resolve_wheel
from ui.simulator_visual import CardModel
from strobe_preview import (strobe_links, evaluate_strobes, effective_color_state,
                            MAX_PREVIEW_HZ, FAST_PREVIEW_HZ, PULSE_SECONDS, StrobeClock, card_light_state)
from ui.polish import dmx_glow
from wled_preview import WLED_PREVIEW_FPS
import theme


def dmx_visual_state(controller,index,fixture,model,now=None,strobe_clock=None):
    frame=controller.frames.get(fixture['universe'],bytes(512))
    start=fixture['address']-1
    values=tuple(frame[start+j] if 0<=start+j<len(frame) else 0 for j in range(len(model)))
    roles={}
    for j,c in enumerate(model): roles.setdefault(c['role'],j)
    def value(role): return values[roles[role]] if role in roles else None
    def axis(role):
        coarse=value(role);fine=value(role+' Fine')
        if coarse is None:return None
        return coarse if fine is None else (coarse*256+fine)/257
    wheel=value('Fargehjul')
    wheel_rgb,wheel_label=resolve_wheel(model[roles['Fargehjul']],wheel) if wheel is not None else (None,None)
    global_dim=rgb_global_dimmer(model)
    now=monotonic() if now is None else now
    gates,strobe_rows=evaluate_strobes(model,values,now,getattr(theme,'UI_ANIMATIONS',True),strobe_clock)
    light_state=effective_color_state(model,values,rgb_groups(model),global_dim,gates)
    active=controller.sequence_takeover
    states=active['states'] if active is not None else controller.states
    st=dict(states.get(index,{}))
    flash=False
    if active is None:
        for overlay in sorted(controller.preset_flash.values(),key=lambda f:(f['level'],f['serial'])):
            target=overlay.get('targets',{}).get(index)
            if target:
                flash=True
                params=target.get('param',{})
                if 'pattern' in params and 'movement_effect' not in params:st['movement_effect']=None
                st.update(params)
        flash=flash or any(i==index for i,j in controller.flashes)
    # Each physical axis is sampled independently, including fine channels.
    # Static axes deliberately keep a flat trace rather than disappearing.
    tracks=[]
    movement=st.get('movement_effect')
    movement_ok=effect_compatible(movement,model,'Bevegelse')
    motion_indices={int(j) for j in movement['tracks']} if movement_ok else set()
    pattern=st.get('pattern','Statisk') if st.get('active') else 'Statisk'
    for role in ('Pan','Tilt'):
        j=roles.get(role)
        if j is None:continue
        if j in motion_indices:
            name=str(movement.get('name') or 'Egendefinert')
        elif pattern in ({'Sirkel','Åttetall','Random','Horisontalt sveip'} if role=='Pan' else {'Sirkel','Åttetall','Random','Vertikalt sveip'}):
            name=pattern
        else:name='Statisk'
        tracks.append((role,name,j,channel_name(model[j]),axis(role)))

    # Keep the separate effect row for non-axis movement (e.g. UFO motors)
    # and the existing light-effect row.
    for kind,key in EFFECT_KEYS.items():
        effect=st.get(key)
        if effect_compatible(effect,model,kind):
            indices=[int(j) for j in effect['tracks'] if kind!='Bevegelse' or model[int(j)]['role'] not in ('Pan','Tilt')]
            if indices:
                j=indices[0]
                tracks.append((kind,str(effect.get('name') or 'Egendefinert'),j,channel_name(model[j]),values[j]))
    return dict(pan=axis('Pan'),tilt=axis('Tilt'),**light_state,strobe_gates=gates,strobe_rows=strobe_rows,
                wheel=wheel,wheel_rgb=wheel_rgb,wheel_label=wheel_label,has_dimmer='Dimmer' in roles,gate=any(k in roles for k in ('Shutter','Strobe')),
                source='TAKEOVER' if active is not None else 'FLASH' if flash else 'DMX',tracks=tuple(tracks))


def update_dmx_card_glow(card,view,renderer=None):
    """Draw the border using the same sampled gate as the optical preview."""
    if view is None:return
    groups=renderer.group_lenses if renderer is not None and renderer.groups else None
    if renderer is not None and getattr(renderer,'interval_preview',None) is not None:
        groups=renderer.interval_lenses()
    light=card_light_state(view,groups)
    zones=light['rgb_zones']
    if len(zones)>1:card.set_light_palette(tuple(rgb for _,rgb in zones))
    else:card.set_light_glow(dmx_glow(light))


def wled_visual_state(controller,device,info):
    key=wled_key(device)
    if controller.wled_blocked(device,info):return 'Blokkert',()
    run=controller.sequence_takeover
    active=run['states'] if run else controller.states
    state=active.get(key,controller.states.get(key))
    if not run and state is not None:state=controller.effective_wled_state(key,state)
    if not state or 'seg' not in state:return 'Venter',()
    segments=[]
    for seg in state['seg']:
        brightness=(state.get('bri',0)*seg.get('bri',255)/255**2) if state.get('on') and seg.get('on',True) else 0
        col=seg.get('col',[[0,0,0]])[0]
        white=col[3] if len(col)>3 else 0
        rgb=tuple(round(min(255,v+white)*brightness) for v in col[:3])
        segments.append((str(seg['id']),rgb,round(brightness*100),int(seg.get('fx',0))))
    status='TAKEOVER' if run else 'WLED'
    if not info.get('online'):status='Frakoblet'
    return status,tuple(segments)


def font(p,size,bold=False):
    f=G.QFont('Segoe UI');f.setPixelSize(size);f.setBold(bold);p.setFont(f)


def label(p,rect,text,color=theme.TEXT,size=11,bold=False,right=False):
    font(p,size,bold);p.setPen(G.QColor(color))
    text=p.fontMetrics().elidedText(str(text),Qt.TextElideMode.ElideRight,max(1,int(rect.width())))
    align=Qt.AlignmentFlag.AlignVCenter|(Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft)
    p.drawText(rect,int(align),text)


class PositionPlot(W.QWidget):
    """Classic pan/tilt point and crosshair for the settings panel only."""
    def __init__(self,parent,controller,index,fixture,model):
        super().__init__(parent)
        self.controller=controller;self.index=index;self.fixture=fixture;self.model=model
        self.setFixedHeight(112)
        self.setMinimumWidth(0)
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Fixed)
        self.sampled=None
        self.setAccessibleName('Posisjonsplott for pan og tilt')
        self.setToolTip('Utgående DMX-posisjon, ikke en fysisk måling. '
                        'Pan vises horisontalt, Tilt vertikalt fra 0 øverst til 255 nederst. '
                        'Fine-kanaler er inkludert. Manglende akse holdes i midten. '
                        'Takeover, Flash og effekter vises slik de faktisk sendes.')
        self.sample()

    def sample(self):
        # Match the modern preview using the final emitted frame, rather
        # than the underlying center values or an earlier motion calculation.
        view=dmx_visual_state(self.controller,self.index,self.fixture,self.model)
        value={k:view[k] for k in ('pan','tilt','source')}
        if value!=self.sampled:
            self.sampled=value;self.update()

    def plot_rect(self):
        return C.QRectF(13,27,max(1,self.width()-26),max(1,self.height()-51))

    def dot_position(self):
        r=self.plot_rect();v=self.sampled or {}
        pan=v.get('pan');tilt=v.get('tilt')
        x=.5 if pan is None else max(0.,min(255.,pan))/255
        y=.5 if tilt is None else max(0.,min(255.,tilt))/255
        return C.QPointF(r.left()+r.width()*x,r.top()+r.height()*y)

    def paintEvent(self,event):
        v=self.sampled
        if v is None:return
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        w=self.width();h=self.height()
        r=C.QRectF(self.rect()).adjusted(.5,.5,-.5,-.5)
        p.setPen(G.QPen(G.QColor(theme.BORDER),1))
        p.setBrush(G.QColor(theme.PLOT_BACKGROUND));p.drawRoundedRect(r,7,7)
        coords='  ·  '.join(f'{axis} {v[k]:.1f}'.removesuffix('.0')
                            for axis,k in (('Pan','pan'),('Tilt','tilt')) if v[k] is not None)
        source_color=theme.DANGER_SOFT if v['source']=='TAKEOVER' else theme.WARNING_TEXT if v['source']=='FLASH' else theme.MUTED
        label(p,C.QRectF(9,3,max(0,w-99),17),coords,theme.TEXT,12,True)
        label(p,C.QRectF(max(0,w-83),3,74,17),v['source'],source_color,10,True,True)
        # The same centered crosshair and moving dot as the previous plot.
        plot=self.plot_rect()
        p.setPen(G.QPen(G.QColor(theme.GRAPH_GRID),1))
        if v['pan'] is not None:
            p.drawLine(C.QPointF(plot.left(),plot.center().y()),C.QPointF(plot.right(),plot.center().y()))
        if v['tilt'] is not None:
            p.drawLine(C.QPointF(plot.center().x(),plot.top()),C.QPointF(plot.center().x(),plot.bottom()))
        if v['pan'] is not None and v['tilt'] is not None:
            p.setPen(G.QPen(G.QColor(theme.BORDER),1,Qt.PenStyle.DotLine))
            p.setBrush(Qt.BrushStyle.NoBrush);p.drawRect(plot)
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(G.QColor(theme.ACCENT))
        if v['pan'] is not None or v['tilt'] is not None:p.drawEllipse(self.dot_position(),5,5)
        axes_text='  ·  '.join(text for k,text in (('pan','Pan →'),('tilt','Tilt ↓')) if v[k] is not None)
        label(p,C.QRectF(9,h-18,w-18,14),axes_text,theme.MUTED,10)
        label(p,C.QRectF(9,h-18,w-18,14),'0–255',theme.MUTED,10,right=True)
        p.end()


class FixtureVisual(W.QWidget):
    clicked=C.Signal()
    output_changed=C.Signal()
    def __init__(self,parent,controller,index,fixture,model):
        super().__init__(parent);self.controller=controller;self.index=index;self.fixture=fixture;self.model=model
        self.model_renderer=None
        visuals=getattr(controller,'data',{}).get('model_visuals',{})
        profile=visuals.get(fixture.get('model')) if isinstance(visuals,dict) else None
        if profile is not None:
            try:self.model_renderer=CardModel(profile,len(model))
            except (ValueError,TypeError,KeyError,OverflowError):pass
        self.moving=self.model_renderer is not None or any(c['role'] in ('Pan','Tilt') for c in model)
        self.base_top=120 if self.model_renderer else 79 if self.moving else 37
        self.lanes=tuple(role for role in ('Pan','Tilt') if any(c['role']==role for c in model))
        if any(c['role'] not in ('Pan','Tilt') and effect_channel_allowed(c,'Bevegelse') for c in model):
            self.lanes+=('Bevegelse',)
        self.lanes+=('Lys',)
        self.rgb_band=20 if len(rgb_groups(model))>1 else 0
        self.interval_strobe=bool(self.model_renderer and any(
            r['action']=='strobe' for r in self.model_renderer.profile.get('channel_rules',[])))
        self.strobe_count=sum(len(targets) for _,targets,_ in strobe_links(model))
        self.strobe_band=24*min(8,self.strobe_count)+(20 if self.strobe_count>8 else 0)
        self.setFixedHeight(self.base_top+self.rgb_band+self.strobe_band+5+24*len(self.lanes))
        self.setMinimumWidth(0);self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor);self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.sampled=None;self.history={};self.last_sample=0.;self.strobe_clock=StrobeClock()
        self.fast_preview=False
        self._fast_preview_dialog=None
        self.strobe_timer=C.QTimer(self)
        self.strobe_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.strobe_timer.setInterval(16)
        self.strobe_timer.timeout.connect(self.sample)
        self.setAccessibleName('DMX-forhåndsvisning. Åpne armaturinnstillinger med knappen nedenfor.')
        self.sample()
    def sample(self):
        if self.fast_preview and not getattr(theme,'UI_ANIMATIONS',True):
            self.set_fast_preview(False);return
        now=monotonic()
        view=dmx_visual_state(self.controller,self.index,self.fixture,self.model,now,self.strobe_clock)
        # Short pulses need a fast sampling clock even when the period is long.
        # Only visible cards with active temporal effects need this timer.
        animate=getattr(theme,'UI_ANIMATIONS',True)
        pulsing=animate and self.isVisible() and any(
            row['hz'] is not None and row['level']>0 for row in view['strobe_rows'])
        active=set();changed=False
        gate_changed=self.sampled is None or view['strobe_gates']!=self.sampled['strobe_gates']
        model_effects=self.model_renderer.interval_preview if self.model_renderer else None
        interval=.015 if self.fast_preview or (model_effects and model_effects.dynamic) else .09
        if self.model_renderer is not None and (self.model_renderer.last is None or gate_changed or now-self.model_renderer.last>=interval):
            frame=bytes(self.controller.frames.get(self.fixture['universe'],bytes(512))).ljust(512,b'\x00')
            changed=self.model_renderer.sample(frame,self.fixture['address'],view,now,self.strobe_clock.max_hz,animate)
        pulsing=pulsing or (animate and self.isVisible() and model_effects is not None and model_effects.dynamic)
        if pulsing:
            if not self.strobe_timer.isActive():self.strobe_timer.start()
        elif self.strobe_timer.isActive():self.strobe_timer.stop()
        if now-self.last_sample>.4 and self.history:self.history.clear();changed=True
        for kind,name,j,channel,value in view['tracks']:
            ident=(kind,name,j,view['source'])
            active.add(ident)
            if ident not in self.history:self.history[ident]=deque(maxlen=36);changed=True
            if now-self.last_sample>=.095 or not self.history[ident]:
                self.history[ident].append(value);changed=True
        if now-self.last_sample>=.095:self.last_sample=now
        for ident in set(self.history)-active:del self.history[ident];changed=True
        if model_effects is not None:
            view['interval_strobes']=tuple(model_effects.strobes.items())
        if view!=self.sampled:
            self.sampled=view;changed=True
            descriptions=['Utgående DMX (ikke fysisk sensor eller optisk måling).',
                          'Pan/tilt er DMX-verdier, ikke kalibrerte grader.',
                          'Importert 3D følger modellens relative DMX-mapping.' if self.model_renderer else 'Standard DMX-skisse.',
                          'Importerte intervaller styrer farger, dimmer og shutter i 3D.' if model_effects is not None else 'Fargehjul bruker modellens fargekart eller gjenkjente fargenavn. Shutter simuleres ikke.',
                          f'Knyttet Strobe: ca. {PULSE_SECONDS*1000:g} ms lys per puls, opptil {self.strobe_clock.max_hz:g} Hz; DMX endres ikke.',
                          'Høyreklikk på forhåndsvisningen for å endre strobefart.' if self.strobe_count or self.interval_strobe else 'Ingen strobe-kobling.']
            descriptions.extend(f'Dimmer {r["dimmer"]+1}: '+(f'Strobe {r["hz"]:.1f} Hz (visning opptil {min(r["hz"],self.strobe_clock.max_hz):g} Hz)' if r['hz'] is not None else 'Ingen strobe') for r in view['strobe_rows'])
            if model_effects is not None:
                names={'light:global':'Felles lys',**{'light:'+g['id']:g['name'] for g in self.model_renderer.groups}}
                descriptions.extend(f'{names.get(target,target)}: modellstrobe {hz:.1f} Hz' for target,hz in view['interval_strobes'])
            descriptions.extend(f'{name}: #{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}' for name,rgb in view['rgb_zones'])
            descriptions.extend(f'{kind}: {name} · {channel} (utgående DMX)' for kind,name,_,channel,_ in view['tracks'])
            self.setToolTip('<p>'+'<br>'.join(escape(x) for x in descriptions)+'</p>')
        if changed:
            self.update()
            self.output_changed.emit()
    def set_fast_preview(self,enabled):
        self.fast_preview=bool(enabled and (self.strobe_count or self.interval_strobe) and getattr(theme,'UI_ANIMATIONS',True))
        self.strobe_clock=StrobeClock(FAST_PREVIEW_HZ if self.fast_preview else MAX_PREVIEW_HZ)
        self.sampled=None
        self.sample()
    def _popup_owner(self):
        # Armaturkortene kan være innebygd i QGraphicsProxyWidget. Ikke
        # opprett et dialogvindu som barn av et slikt kort. Bruk hovedvinduet.
        if isinstance(self.controller,W.QWidget):
            root=self.controller.window()
            if root.graphicsProxyWidget() is None:return root
        root=self.window()
        if root.graphicsProxyWidget() is None:return root
        return None
    def _finish_fast_preview_dialog(self,result):
        self._fast_preview_dialog=None
        if result==W.QDialog.DialogCode.Accepted and self.isVisible():
            self.set_fast_preview(True)
    def _ask_fast_preview(self):
        if not self.isVisible() or not getattr(theme,'UI_ANIMATIONS',True):return
        if self._fast_preview_dialog is not None:
            self._fast_preview_dialog.raise_()
            self._fast_preview_dialog.activateWindow()
            return
        dialog=W.QDialog(self._popup_owner())
        dialog.setObjectName('elcFastStrobeDialog')
        dialog.setWindowTitle('Rask strobevisning')
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setMinimumWidth(400)
        # Lokale farger sikrer kontrast selv når kortet har et eget tema.
        dialog.setStyleSheet(
            f'QDialog#elcFastStrobeDialog {{ background:{theme.DIALOG}; color:{theme.TEXT}; }}'
            f'QLabel {{ color:{theme.TEXT}; background:transparent; }}'
            f'QPushButton {{ color:{theme.TEXT}; background:{theme.BUTTON}; border:1px solid {theme.BUTTON_BORDER};'
            'border-radius:6px; padding:7px 13px; }'
            f'QPushButton:hover {{ background:{theme.BUTTON_HOVER}; }}'
            f'QPushButton:focus {{ border:1px solid {theme.ACCENT}; }}'
        )
        layout=W.QVBoxLayout(dialog)
        layout.setContentsMargins(20,18,20,18);layout.setSpacing(12)
        title=W.QLabel(f'Rask strobevisning · opptil {FAST_PREVIEW_HZ:g} Hz',dialog)
        title.setStyleSheet(f'font-weight:600;color:{theme.TEXT};')
        layout.addWidget(title)
        message=W.QLabel('Hurtige blink kan utløse anfall hos lysfølsomme personer. '
                         'Aktiver rask visning midlertidig på dette armaturkortet?',dialog)
        message.setWordWrap(True);message.setMinimumWidth(350)
        layout.addWidget(message)
        buttons=W.QDialogButtonBox(dialog)
        cancel=buttons.addButton('Avbryt',W.QDialogButtonBox.ButtonRole.RejectRole)
        activate=buttons.addButton('Aktiver',W.QDialogButtonBox.ButtonRole.AcceptRole)
        cancel.setAutoDefault(True);cancel.setDefault(True);activate.setAutoDefault(False)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        self._fast_preview_dialog=dialog
        dialog.finished.connect(self._finish_fast_preview_dialog)
        self.destroyed.connect(dialog.reject)
        # open() er asynkron: ingen ekstra blokkert exec()-løkke i grafikkortet.
        dialog.open()
        cancel.setFocus(Qt.FocusReason.OtherFocusReason)
    def contextMenuEvent(self,event):
        if not (self.strobe_count or self.interval_strobe):
            super().contextMenuEvent(event);return
        menu=W.QMenu(self._popup_owner())
        fast=menu.addAction(f'Rask strobevisning (opptil {FAST_PREVIEW_HZ:g} Hz)')
        fast.setCheckable(True);fast.setChecked(self.fast_preview)
        fast.setEnabled(self.fast_preview or getattr(theme,'UI_ANIMATIONS',True))
        selected=menu.exec(event.globalPos())
        if selected is fast:
            if self.fast_preview:self.set_fast_preview(False)
            else:self._ask_fast_preview()
        menu.deleteLater()
        event.accept()
    def showEvent(self,event):
        super().showEvent(event)
        if hasattr(self,'strobe_timer'):self.sample()
    def hideEvent(self,event):
        dialog=getattr(self,'_fast_preview_dialog',None)
        if dialog is not None:dialog.reject()
        if getattr(self,'fast_preview',False):self.set_fast_preview(False)
        if hasattr(self,'strobe_timer'):
            self.strobe_timer.stop()
            self.strobe_clock=StrobeClock()
        super().hideEvent(event)
    def mousePressEvent(self,event):
        # Accept the press so QGraphicsProxyWidget also delivers the release
        # when free placement is enabled.
        if event.button()==Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason);event.accept()
        else:super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            if self.rect().contains(event.position().toPoint()):self.clicked.emit()
            event.accept()
        else:super().mouseReleaseEvent(event)
    def keyReleaseEvent(self,event):
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):self.clicked.emit();event.accept()
        else:super().keyReleaseEvent(event)
    def paintEvent(self,event):
        v=self.sampled
        if v is None:return
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        r=C.QRectF(self.rect()).adjusted(.5,.5,-.5,-.5);p.setPen(G.QPen(G.QColor(theme.BORDER),1));p.setBrush(G.QColor(theme.CANVAS));p.drawRoundedRect(r,8,8)
        width=self.width();height=self.height()
        base_top=self.base_top
        top=base_top+self.rgb_band+self.strobe_band
        sourcecolor=theme.DANGER_SOFT if v['source']=='TAKEOVER' else theme.WARNING_TEXT if v['source']=='FLASH' else theme.MUTED
        wheel=v.get('wheel_rgb')
        visual_rgb=v.get('visual_rgb',v['rgb'])
        accent=G.QColor(*wheel) if wheel is not None else G.QColor(*visual_rgb) if visual_rgb is not None else G.QColor(theme.MUTED if v['wheel'] is not None else theme.ACCENT)
        # A mapped wheel color without a dimmer is shown at illustrative
        # intensity. Keep the actual DMX level text steady while only the
        # optical region and card glow use the same sampled pulse.
        level=v['brightness'] if v['brightness'] is not None else 1. if wheel is not None else 0.
        visual_brightness=v.get('visual_brightness',v['brightness'])
        light=level if visual_brightness is None else visual_brightness
        label(p,C.QRectF(8,4,width-16,13),v['source'],sourcecolor,10,True,True)
        if self.moving:
            if self.model_renderer is not None:
                self.model_renderer.draw(p,C.QRectF(4,14,min(95.,width*.43),base_top-17))
            else:
                # Schematic projection of the two physical DMX axes. No fabricated angles.
                center=C.QPointF(55,29);pan=(v['pan'] if v['pan'] is not None else 127.5)/255
                tilt=(v['tilt'] if v['tilt'] is not None else 127.5)/255
                angle=(pan-.5)*110
                length=24+24*tilt
                p.save();p.setClipRect(C.QRectF(1,1,width-2,base_top-1));p.translate(center);p.rotate(angle)
                if light>0:
                    beam=G.QColor(accent);beam.setAlphaF(min(.85,.12+.7*light))
                    end=G.QColor(accent);end.setAlpha(0)
                    gradient=G.QLinearGradient(0,7,0,7+length);gradient.setColorAt(0,beam);gradient.setColorAt(1,end)
                    p.setPen(Qt.PenStyle.NoPen);p.setBrush(G.QBrush(gradient));p.drawPolygon(G.QPolygonF([C.QPointF(-6,6),C.QPointF(6,6),C.QPointF(19,7+length),C.QPointF(-19,7+length)]))
                p.setPen(G.QPen(G.QColor(theme.MUTED),1));p.setBrush(G.QColor(theme.PANEL_ALT));p.drawRoundedRect(C.QRectF(-12,-12,24,22),5,5)
                p.setPen(Qt.PenStyle.NoPen);p.setBrush(accent if light else G.QColor(theme.BORDER));p.drawRoundedRect(C.QRectF(-8,5,16,5),2,2);p.restore()
                p.setPen(G.QPen(G.QColor(theme.BORDER),3));p.drawLine(C.QPointF(39,8),C.QPointF(71,8));p.drawLine(C.QPointF(55,8),C.QPointF(55,14))
            axes='  '.join(f'{name} {val:.1f}'.replace('.0','') for name,val in [('P',v['pan']),('T',v['tilt'])] if val is not None)
            label(p,C.QRectF(102,20,width-110,17),axes,theme.MUTED)
            label(p,C.QRectF(102,38,width-110,17),f'{"Dimmer" if v["has_dimmer"] else "RGB-nivå"} {round(level*100)} %' if v['brightness'] is not None else 'Dimmer ukjent',theme.TEXT,12,True)
            if v['wheel'] is not None:color_text=f'{v.get("wheel_label") or "Fargehjul ukjent"} · DMX {v["wheel"]}'
            elif len(v['rgb_zones'])>1:color_text=f"{len(v['rgb_zones'])} RGB-grupper"
            elif v['rgb'] is not None:color_text='#%02X%02X%02X'%v['rgb']
            else:color_text='Farge ukjent'
            if self.model_renderer is not None and self.model_renderer.interval_preview is not None:
                lenses=self.model_renderer.interval_lenses()
                if len(lenses)>1:color_text=f'{len(lenses)} lysgrupper'
                elif lenses:
                    color,_=next(iter(lenses.values()))
                    color_text='#%02X%02X%02X'%color
            label(p,C.QRectF(102,55,width-110,15),color_text,theme.MUTED)
            if self.model_renderer is not None and self.model_renderer.interval_preview is not None:
                freqs=sorted(set(hz for _,hz in v.get('interval_strobes',())))
                status='Strobe '+', '.join(f'{hz:.1f}' for hz in freqs)+' Hz' if freqs else 'DMX-intervaller'
                label(p,C.QRectF(102,73,width-110,15),status,theme.MUTED,10)
        else:
            p.setPen(G.QPen(G.QColor(theme.BORDER),1));p.setBrush(G.QColor.fromRgbF(accent.redF()*light,accent.greenF()*light,accent.blueF()*light) if light and visual_rgb is None and self.strobe_band else accent if light else G.QColor(theme.PANEL));p.drawRoundedRect(C.QRectF(9,10,24,19),4,4)
            level_text=f'{"Dimmer" if v["has_dimmer"] else "RGB-nivå"} {round(level*100)} %' if v['brightness'] is not None else 'Dimmer ukjent'
            if v['wheel'] is not None:
                label(p,C.QRectF(42,4,width-115,12),level_text,theme.MUTED,10)
                label(p,C.QRectF(42,17,width-52,19),f'{v.get("wheel_label") or "Fargehjul ukjent"} · DMX {v["wheel"]}',theme.TEXT,12,True)
            else:
                label(p,C.QRectF(42,15,width-52,19),level_text if v['brightness'] is not None else 'DMX-utgang',theme.TEXT,13,True)
        if self.rgb_band:
            zones=v.get('visual_rgb_zones',v['rgb_zones'])
            if zones:
                # Distinct cells even if the average of the colors is gray.
                area=max(1.,width-20.);step=area/len(zones)
                gap=min(3.,step*.16)
                p.setPen(Qt.PenStyle.NoPen)
                for i,(_,rgb) in enumerate(zones):
                    p.setBrush(G.QColor(*rgb))
                    p.drawRoundedRect(C.QRectF(10+i*step,base_top+1,max(.2,step-gap),14),2,2)
        if self.strobe_band:
            row_y=base_top+self.rgb_band
            for i,row in enumerate(v['strobe_rows'][:8]):
                y=row_y+i*24
                value=row['visual_level']
                p.setPen(G.QPen(G.QColor(theme.BORDER),1))
                p.setBrush(G.QColor(value,value,value) if value else G.QColor(theme.PANEL))
                p.drawRoundedRect(C.QRectF(9,y+6,17,12),3,3)
                d=row['dimmer'];name=channel_name(self.model[d])
                label(p,C.QRectF(32,y+3,max(1,width*.51-32),18),f'{name} · K{d+1}',theme.TEXT,10,True)
                status=f'Strobe {row["hz"]:.1f} Hz' if row['hz'] is not None else 'Fast lys'
                if row['hz'] is not None and row['hz']>self.strobe_clock.max_hz:status+='*'
                label(p,C.QRectF(width*.51,y+3,max(1,width*.49-9),18),status,theme.MUTED,10,right=True)
            if self.strobe_count>8:
                label(p,C.QRectF(9,row_y+8*24,width-18,18),f'+ {self.strobe_count-8} dimmere',theme.MUTED,10)
        p.setPen(G.QPen(G.QColor(theme.BORDER),1));p.drawLine(C.QPointF(7,top),C.QPointF(width-7,top))
        for n,kind in enumerate(self.lanes):
            y=top+4+n*24
            active=next((t for t in v['tracks'] if t[0]==kind),None)
            if not active:
                label(p,C.QRectF(9,y,width-18,18),kind+' · '+('Statisk' if kind=='Bevegelse' else 'Ingen effekt'),theme.MUTED,10)
                continue
            _,name,j,channel,val=active
            c=theme.ACCENT if kind in ('Pan','Bevegelse') else theme.WARNING_TEXT if kind=='Tilt' else theme.SUCCESS_TEXT
            title=f'{kind} · {name}' if kind in ('Pan','Tilt') else name
            label(p,C.QRectF(9,y,width*.54-8,18),title,c,11,True)
            plot=C.QRectF(width*.54,y+2,width*.46-9,16)
            history=self.history.get((kind,name,j,v['source']),())
            p.setPen(G.QPen(G.QColor(theme.BORDER),1));p.drawLine(plot.bottomLeft(),plot.bottomRight())
            if history:
                path=G.QPainterPath();nmax=max(1,len(history)-1)
                for j,value in enumerate(history):
                    x=plot.left()+plot.width()*j/nmax;yy=plot.bottom()-plot.height()*value/255
                    if j==0:path.moveTo(x,yy)
                    else:path.lineTo(x,yy)
                # QPainter retains the brush used by the last endpoint marker.
                # Open history paths must be strokes only, never filled polygons.
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(G.QPen(G.QColor(c),1.5));p.drawPath(path)
                p.setPen(Qt.PenStyle.NoPen);p.setBrush(G.QColor(c));p.drawEllipse(C.QPointF(plot.right() if len(history)>1 else plot.left(),plot.bottom()-plot.height()*val/255),2,2)
        p.end()


class WLEDVisual(W.QWidget):
    clicked=C.Signal()
    output_changed=C.Signal()
    def __init__(self,parent,controller,device):
        super().__init__(parent);self.controller=controller;self.device=device;self.sampled=None
        self.live_frame=None
        self._live_timer=C.QTimer(self)
        self._live_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._live_timer.setInterval(max(40,round(1000/max(1,WLED_PREVIEW_FPS))))
        self._live_timer.timeout.connect(self.refresh_live)
        self.setFixedHeight(70);self.setMinimumWidth(0);self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor);self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    def sample(self,info):
        value=wled_visual_state(self.controller,self.device,info)
        if value!=self.sampled:
            self.sampled=value
            detail='Ønsket WLED-utgang hvis live-data ikke er tilgjengelig. '
            detail+='; '.join(f'Segment {s}: {b} %, effekt {fx}' for s,c,b,fx in value[1])
            self.setToolTip(detail);self.update();self.output_changed.emit()
    def showEvent(self,event):
        super().showEvent(event)
        worker=getattr(self.controller,'wled_workers',{}).get(wled_key(self.device))
        if WLED_PREVIEW_FPS>0 and callable(getattr(worker,'preview_frame',None)):
            self._live_timer.start()

    def hideEvent(self,event):
        self._live_timer.stop()
        if self.live_frame is not None:
            self.live_frame=None
            self.output_changed.emit()
        super().hideEvent(event)

    def refresh_live(self):
        frame=None
        # Cached cards remain allocated across page changes. Demand Peek only
        # while this card belongs to the visible control page.
        if (self.isVisible() and getattr(self.controller,'current_page','Lysstyring')=='Lysstyring'
                and not getattr(self.controller,'closing',False)):
            worker=getattr(self.controller,'wled_workers',{}).get(wled_key(self.device))
            getter=getattr(worker,'preview_frame',None)
            if getter is not None:frame=getter()
        if frame!=self.live_frame:
            self.live_frame=frame
            self.update();self.output_changed.emit()

    def active_live_frame(self):
        source,_=self.sampled or ('Venter',())
        return self.live_frame if source not in ('Blokkert','Frakoblet','Venter') else None

    def mousePressEvent(self,event):
        # Accept the press so QGraphicsProxyWidget also delivers the release
        # when free placement is enabled.
        if event.button()==Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason);event.accept()
        else:super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            if self.rect().contains(event.position().toPoint()):self.clicked.emit()
            event.accept()
        else:super().mouseReleaseEvent(event)
    def keyReleaseEvent(self,event):
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):self.clicked.emit();event.accept()
        else:super().keyReleaseEvent(event)
    def paintEvent(self,event):
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        r=C.QRectF(self.rect()).adjusted(.5,.5,-.5,-.5);p.setPen(G.QPen(G.QColor(theme.BORDER),1));p.setBrush(G.QColor(theme.CANVAS));p.drawRoundedRect(r,8,8)
        source,segments=self.sampled or ('Venter',())
        w=self.width()
        frame=self.active_live_frame()
        label(p,C.QRectF(9,4,w-18,16),'WLED · LIVE' if frame is not None else 'WLED · ønsket utgang',
              theme.SUCCESS_TEXT if frame is not None else theme.MUTED,10,True)
        if frame is not None:
            # Draw the newest actual RGB buffer, with nearest-pixel scaling.
            # Constructing the image/copy also keeps paint independent of the network thread.
            image=G.QImage(frame.rgb,frame.width,frame.height,frame.width*3,G.QImage.Format.Format_RGB888)
            target=C.QRectF(10,23,max(1,w-20),23)
            if frame.height>1:
                size=min(target.width()/frame.width,target.height()/frame.height)
                width=frame.width*size
                target=C.QRectF(target.center().x()-width/2,target.top(),width,frame.height*size)
            p.setRenderHint(G.QPainter.RenderHint.SmoothPixmapTransform,False)
            p.drawImage(target,image)
            label(p,C.QRectF(9,47,w-18,17),f'{len(segments)} segmenter · '+('TAKEOVER' if source=='TAKEOVER' else 'Live fra ESP32'),theme.MUTED,11)
            p.end();return
        if source in ('Blokkert','Venter') or not segments:
            label(p,C.QRectF(9,22,w-18,24),source,theme.WARNING_TEXT,12,True);p.end();return
        visible=segments[:16];n=max(1,len(visible));gap=3;length=(w-20-gap*(n-1))/n
        p.setPen(G.QPen(G.QColor(theme.BORDER),1))
        for i,(_,rgb,_,_) in enumerate(visible):
            p.setBrush(G.QColor(*rgb));p.drawRoundedRect(C.QRectF(10+i*(length+gap),25,max(1,length),18),3,3)
        effects=sum(fx!=0 for _,_,_,fx in segments)
        label(p,C.QRectF(9,47,w-18,17),f'{len(segments)} '+('segment' if len(segments)==1 else 'segmenter')+(' · Frakoblet' if source=='Frakoblet' else f' · {effects} med effekt')+(' · TAKEOVER' if source=='TAKEOVER' else ''),theme.MUTED,11)
        p.end()
