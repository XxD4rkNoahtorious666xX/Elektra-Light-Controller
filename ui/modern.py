"""Theme-aware chrome and show tiles. Presentation only; no transport I/O."""
from html import escape
from time import monotonic
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt
import theme
from ui import widgets as q
from ui.connections import connection_status, COLORS
from storage import SIMULATE
from ui.polish import Ripple, animations


def draw_icon(p,kind,rect,color):
    """Small native-painted line icons; no external assets or icon fonts."""
    p.save();p.translate(rect.x(),rect.y());p.scale(rect.width()/24,rect.height()/24)
    p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
    p.setPen(G.QPen(G.QColor(color),1.75,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    def line(x,y,X,Y):p.drawLine(C.QPointF(x,y),C.QPointF(X,Y))
    def circle(x,y,r):p.drawEllipse(C.QPointF(x,y),r,r)
    def shape(points,closed=False):
        path=G.QPainterPath(C.QPointF(*points[0]))
        for pt in points[1:]:path.lineTo(C.QPointF(*pt))
        if closed:path.closeSubpath()
        p.drawPath(path)
    def box(x,y,w,h,r=2):p.drawRoundedRect(C.QRectF(x,y,w,h),r,r)
    if kind=='sliders':
        for x,y in [(5,8),(12,15),(19,10)]:
            line(x,3,x,y-2);line(x,y+2,x,21);circle(x,y,2)
    elif kind=='map':
        shape([(3,5),(9,3),(15,6),(21,4),(21,19),(15,21),(9,18),(3,20)],True);line(9,3,9,18);line(15,6,15,21)
    elif kind in ('scene','layers'):
        shape([(12,3),(21,8),(12,13),(3,8)],True);shape([(3,12),(12,17),(21,12)]);shape([(3,16),(12,21),(21,16)])
    elif kind in ('play','takeover','sequence'):
        if kind=='takeover':
            shape([(12,2),(21,6),(20,15),(12,22),(4,15),(3,6)],True)
            shape([(10,8),(16,12),(10,16)],True)
        else:shape([(8,4),(20,12),(8,20)],True)
    elif kind in ('flash','macro','bolt'):
        shape([(13,2),(4,13),(11,13),(10,22),(20,10),(13,10)],True)
    elif kind in ('motion','effect'):
        shape([(2,16),(6,9),(10,17),(14,5),(18,13),(22,8)])
    elif kind=='light':
        circle(12,9,6);line(9,15,9,19);line(15,15,15,19);line(9,19,15,19);line(10,22,14,22)
    elif kind=='models':
        shape([(12,3),(21,8),(21,16),(12,21),(3,16),(3,8)],True);shape([(3,8),(12,13),(21,8)]);line(12,13,12,21)
    elif kind=='network':
        circle(12,5,2.5);circle(5,19,2.5);circle(19,19,2.5);line(12,8,5,16);line(12,8,19,16);line(8,19,16,19)
    elif kind=='grid':
        for x in (3,13):
            for y in (3,13):box(x,y,8,8,1)
    elif kind=='monitor':
        box(3,4,18,13);line(12,17,12,21);line(7,21,17,21);shape([(6,11),(9,8),(12,13),(15,9),(18,11)])
    elif kind in ('settings','dev'):
        circle(12,12,7);circle(12,12,3)
        for a,b,X,Y in [(12,2,12,5),(12,19,12,22),(2,12,5,12),(19,12,22,12),(5,5,7,7),(17,17,19,19),(5,19,7,17),(17,7,19,5)]:line(a,b,X,Y)
    else:box(4,4,16,16);circle(12,12,3)
    p.restore()


def icon(kind,color,size=20):
    pix=G.QPixmap(size*2,size*2);pix.setDevicePixelRatio(2);pix.fill(Qt.GlobalColor.transparent)
    p=G.QPainter(pix);draw_icon(p,kind,C.QRectF(0,0,size,size),color);p.end()
    return G.QIcon(pix)


class PanelTile(q.Button):
    """Retains QPushButton signals, keyboard behavior and existing Flash API."""
    def __init__(self,parent,title,command,kind='scene',accent=None,subtitle=''):
        self.kind=kind;self.accent=accent if accent and G.QColor(accent).isValid() else theme.ACCENT
        self.subtitle=subtitle;self.activity='';self.activity_color=theme.SUCCESS_TEXT
        super().__init__(parent,text=title,command=command,fg_color=accent or theme.BUTTON)
        self.setFixedHeight(87)
        self.setMinimumWidth(130)
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
        self.setAccessibleName(title)
        self._edge=G.QColor(self.accent);self._strength=0.;self._hover=0.
        self.activity_animation=C.QVariantAnimation(self)
        self.activity_animation.setDuration(160);self.activity_animation.setEasingCurve(C.QEasingCurve.Type.OutCubic)
        self.activity_animation.valueChanged.connect(self._animation_frame)
        self.hover_animation=C.QVariantAnimation(self)
        self.hover_animation.setDuration(120);self.hover_animation.setEasingCurve(C.QEasingCurve.Type.OutCubic)
        self.hover_animation.valueChanged.connect(self._hover_frame)
        self.setToolTip('<p>'+escape(title)+'<br>'+escape(subtitle)+'</p>')
        self._chase_phase=0.
        self.chase_timer=C.QTimer(self);self.chase_timer.setInterval(50)
        self.chase_timer.timeout.connect(self._chase_frame)
        self.ripple=Ripple(self)
        if self.kind=='flash':self.pressed.connect(self.ripple.start)

    def set_activity(self,text,color=theme.SUCCESS_TEXT):
        # Distinguish a temporary Flash from persistent scene selection.
        if self.kind=='flash' and text:
            color=theme.MUTED if text=='BLOKKERT' else theme.WARNING_TEXT
        if (self.activity,self.activity_color)!=(text,color):
            was=self.activity
            self.activity=text;self.activity_color=color
            if self.kind=='flash' and text and not was and self.ripple.phase>=1:
                self.ripple.start()
            self.setAccessibleDescription((text+' · ' if text else '')+self.subtitle)
            self.activity_animation.stop()
            self._start_edge=G.QColor(self._edge);self._end_edge=G.QColor(color if text else self.accent)
            self._start_strength=self._strength;self._end_strength=1. if text else 0.
            if getattr(theme,'UI_ANIMATIONS',True) and self.isVisible():
                self.activity_animation.setStartValue(0.);self.activity_animation.setEndValue(1.);self.activity_animation.start()
            else:self._animation_frame(1.)
            self._sync_chase()
    def _sync_chase(self):
        if self.kind=='scene' and self.activity=='AKTIV' and self.isVisible() and animations():
            if not self.chase_timer.isActive():self.chase_timer.start()
        else:self.chase_timer.stop()
    def _chase_frame(self):
        if not animations() or not self.isVisible():
            self.chase_timer.stop();return
        self._chase_phase=(self._chase_phase+10)%360
        self.update()
    def showEvent(self,event):
        super().showEvent(event)
        if hasattr(self,'chase_timer'):self._sync_chase()
    def hideEvent(self,event):
        if hasattr(self,'chase_timer'):
            self.chase_timer.stop();self.ripple.reset()
        super().hideEvent(event)
    def _animation_frame(self,value):
        t=float(value)
        self._edge=G.QColor.fromRgbF(*[a+(b-a)*t for a,b in zip(self._start_edge.getRgbF()[:3],self._end_edge.getRgbF()[:3])])
        self._strength=self._start_strength+(self._end_strength-self._start_strength)*t
        self.update()
    def _hover_frame(self,value):
        self._hover=float(value);self.update()
    def _animate_hover(self,target):
        if not hasattr(self,'hover_animation'):return
        self.hover_animation.stop()
        if getattr(theme,'UI_ANIMATIONS',True):
            self.hover_animation.setStartValue(self._hover);self.hover_animation.setEndValue(target);self.hover_animation.start()
        else:self._hover_frame(target)
    def enterEvent(self,event):
        super().enterEvent(event);self._animate_hover(1.)
    def leaveEvent(self,event):
        super().leaveEvent(event);self._animate_hover(0.)

    def paintEvent(self,event):
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        r=C.QRectF(self.rect()).adjusted(1,1,-1,-1)
        edge=self._edge.name()
        fill=theme.mix(theme.CANVAS,theme.PANEL,.42)
        if self._strength:fill=theme.mix(fill,edge,.16*self._strength)
        if self._hover:fill=theme.mix(fill,edge,.13*self._hover)
        if self.isDown():fill=theme.mix(fill,edge,.28)
        p.setPen(G.QPen(G.QColor(edge),1.25+.75*self._strength))
        p.setBrush(G.QColor(fill));p.drawRoundedRect(r,8,8)
        if self.kind=='scene' and self.activity=='AKTIV' and animations():
            # A rotating highlight along the actual rounded edge.
            grad=G.QConicalGradient(r.center(),self._chase_phase)
            clear=G.QColor(edge);clear.setAlpha(0)
            peak=G.QColor(theme.mix(edge,theme.TEXT,.65))
            for at,value in ((0,clear),(.64,clear),(.85,G.QColor(edge)),(.91,peak),(1,clear)):
                grad.setColorAt(at,value)
            p.setPen(G.QPen(G.QBrush(grad),3));p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(.5,.5,-.5,-.5),8,8)
        if self.kind=='flash':
            if self.activity:
                c=G.QColor(self.activity_color)
                p.setPen(G.QPen(c,2));p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(r.adjusted(1,1,-1,-1),7,7)
            self.ripple.paint(p,r,theme.WARNING_TEXT)
        if self.hasFocus():
            p.setPen(G.QPen(G.QColor(theme.FOCUS),1,Qt.PenStyle.DotLine));p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(4,4,-4,-4),5,5)
        x=11;w=max(1,self.width()-22)
        draw_icon(p,self.kind,C.QRectF(x,10,21,21),edge)
        small=G.QFont('Segoe UI');small.setPixelSize(10);small.setBold(True)
        p.setFont(small);p.setPen(G.QColor(self.activity_color if self.activity else theme.MUTED))
        tag=self.activity or {'scene':'SCENE','sequence':'SEKVENS','takeover':'TAKEOVER','macro':'MAKRO','flash':'FLASH'}.get(self.kind,'')
        p.drawText(C.QRectF(x+26,9,max(1,w-26),22),int(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignRight),
                   p.fontMetrics().elidedText(tag,Qt.TextElideMode.ElideRight,max(1,int(w-26))))
        title=G.QFont('Segoe UI');title.setPixelSize(15);title.setBold(True);p.setFont(title);p.setPen(G.QColor(theme.TEXT))
        p.drawText(C.QRectF(x,36,w,24),int(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft),
                   p.fontMetrics().elidedText(self.text(),Qt.TextElideMode.ElideRight,int(w)))
        sub=G.QFont('Segoe UI');sub.setPixelSize(11);p.setFont(sub);p.setPen(G.QColor(theme.MUTED))
        p.drawText(C.QRectF(x,61,w,17),int(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft),
                   p.fontMetrics().elidedText(self.subtitle,Qt.TextElideMode.ElideRight,int(w)))
        p.end()


class StatusChip(W.QWidget):
    def __init__(self,parent):
        super().__init__(parent);self.value='';self.color=theme.MUTED;self.detail=''
        self.setFixedHeight(25);self.setMinimumWidth(0)
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Fixed)
    def set_status(self,text,color,detail=''):
        if detail!=self.detail:
            self.detail=detail;self.setToolTip('<p>'+escape(detail).replace('\n','<br>')+'</p>')
        if (text,color)!=(self.value,self.color):
            self.value=text;self.color=color;self.setAccessibleName(text);self.update()
    def paintEvent(self,event):
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        r=C.QRectF(self.rect()).adjusted(1,1,-1,-1)
        p.setPen(G.QPen(G.QColor(theme.BORDER),.8));p.setBrush(G.QColor(theme.CANVAS));p.drawRoundedRect(r,5,5)
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(G.QColor(self.color));p.drawEllipse(C.QPointF(10,r.center().y()),3.4,3.4)
        font=G.QFont('Segoe UI');font.setPixelSize(11);p.setFont(font);p.setPen(G.QColor(theme.TEXT))
        width=max(0,self.width()-20)
        p.drawText(C.QRectF(18,0,width,self.height()),int(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft),
                   p.fontMetrics().elidedText(self.value,Qt.TextElideMode.ElideRight,width))
        p.end()


class StatusStrip(W.QWidget):
    """Samples existing diagnostics, never polls hardware or sets network state."""
    def __init__(self,parent,controller):
        super().__init__(parent);self.controller=controller;self.setFixedHeight(33)
        self.setStyleSheet(f'StatusStrip {{ background:{theme.PANEL}; }}')
        layout=W.QHBoxLayout(self);layout.setContentsMargins(5,3,5,3);layout.setSpacing(5)
        self.chips={}
        for name,weight in [('dmx',2),('artnet',2),('wled',2),('api',1),('web',1),('rate',1),('mode',1)]:
            chip=StatusChip(self);chip.setObjectName('status_'+name);self.chips[name]=chip;layout.addWidget(chip,weight)
        self.sample_time=monotonic();self.sample_ticks=0
        self.timer=C.QTimer(self);self.timer.setInterval(800);self.timer.timeout.connect(self.refresh)
    def start(self):
        self.sample_ticks=self.controller._motor_ticks;self.sample_time=monotonic()
        self.refresh();self.timer.start()
    def refresh(self):
        w=self.controller
        if getattr(w,'closing',False):
            self.timer.stop();self.chips['mode'].set_status('Stopper',theme.WARNING_TEXT,'Programmet avsluttes.');return
        now=monotonic()
        rows=connection_status(w,now)
        indexed={r['key']:r for r in rows}
        for key,prefix in [('dmx','uDMX'),('artnet','Art-Net'),('api','API'),('web','Web')]:
            r=indexed[key]
            short={'Tilkoblet':'OK','Sist bekreftet':'Sist OK','Simulering':'SIM','Av':'Av','Kjører':'På','Sender':'Sender','Kobler / prøver igjen':'Venter','Frakoblet / feil':'Feil','Ikke startet':'Venter','Venter / ikke startet':'Venter'}.get(r['status'],r['status'])
            # A green service chip shows live client counts; retain explicit
            # Off/Waiting/Error labels when the corresponding server isn't live.
            if r['status']=='Kjører' and 'active_count' in r:
                short=(f"{r['active_count']}/{r['capacity']}" if key=='api' else str(r['active_count']))
            self.chips[key].set_status(prefix+' · '+short,COLORS[r['level']],r['title']+' · '+r['status']+'\n'+r['endpoint']+'\n'+r['detail'])
        devices=[r for r in rows if r['key'].startswith('wled:')]
        good=sum(r['level']=='ok' for r in devices)
        if not devices: level='inactive';label='WLED · 0'
        elif SIMULATE: level='simulated';label=f'WLED · {len(devices)} sim'
        else: level='ok' if good==len(devices) else 'error' if any(r['level']=='error' for r in devices) else 'warning';label=f'WLED · {good}/{len(devices)}'
        self.chips['wled'].set_status(label,COLORS[level],'\n'.join(r['title']+' · '+r['status']+'\n'+r['detail'] for r in devices) or 'Ingen WLED-armaturer.')
        delta=now-self.sample_time
        if delta>=.5:
            hz=round((w._motor_ticks-self.sample_ticks)/delta)
            self.sample_time=now;self.sample_ticks=w._motor_ticks
            self.chips['rate'].set_status(f'{hz} Hz',theme.ACCENT,'Målt frekvens for lysmotorens beregning av DMX-rammer, ikke bekreftet DMX-overføring.')
        elif not self.chips['rate'].value:self.chips['rate'].set_status('– Hz',theme.MUTED,'Måler lysmotorens oppdateringsfrekvens.')
        self.update_mode()
    def update_mode(self):
        w=self.controller
        text=('SIM · ' if SIMULATE else '')+('DEV' if w.dev_mode else 'BRUKER')
        self.chips['mode'].set_status(text,theme.WARNING_TEXT if w.dev_mode else theme.SIMULATION_TEXT if SIMULATE else theme.SUCCESS_TEXT,
                                     ('Simulering – ingen fysisk USB-/WLED-utgang. ' if SIMULATE else '')+('Dev-mode aktiv.' if w.dev_mode else 'Brukermodus.'))
