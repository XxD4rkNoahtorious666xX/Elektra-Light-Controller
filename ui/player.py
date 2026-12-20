"""Native Qt artwork and timeline for the ELC+ player (presentation only)."""
from math import sin, cos, pi
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt
from ui.modern import draw_icon
import theme


def timeline_state(controller, view):
    """Read the active run. Return duration-weighted segments and step progress."""
    takeover=controller.sequence_takeover
    run=takeover if takeover is not None else controller.playback
    progress=view['progress']
    if progress is None or not run:
        return (), 0, 0, progress, ''
    steps=run.get('steps',[]) if takeover is not None else run['button'].get('steps',[])
    if not steps: return (),0,0,progress,''
    durations=tuple(float(s[1] if takeover is not None else s['seconds']) for s in steps)
    index=max(0,min(len(steps),int(run.get('index',0))))
    total=sum(durations)
    active=max(0,min(1,(progress*total-sum(durations[:index-1]))/durations[index-1])) if index and durations[index-1]>0 else 0
    loop=run.get('loop',False) if takeover is not None else run['button'].get('loop',False)
    if index==len(steps) and not loop:
        next_text='Avsluttes etter dette trinnet'
    else:
        following=steps[index%len(steps)]
        if takeover is not None:
            name=following[0]
        elif 'preset' in following:
            name=controller.data['presets'].get(following['preset'],{}).get('name','Ukjent makro')
        else:
            name=following.get('scene','Ukjent scene')
        next_text=('Neste runde: ' if index==len(steps) and loop else 'Neste: ')+str(name)
    return durations,index,len(steps),active,next_text


def mode_icon(mode,progress,flash):
    if mode.startswith('TAKEOVER'): return 'takeover'
    if progress is not None: return 'play'
    if mode=='BLACKOUT': return 'stop'
    if 'MAKRO' in mode: return 'macro'
    if 'SCENE' in mode: return 'scene'
    if 'OPPSETT' in mode: return 'layers'
    return 'sliders'


def stop_icon():
    pix=G.QPixmap(32,32);pix.setDevicePixelRatio(2);pix.fill(Qt.GlobalColor.transparent)
    p=G.QPainter(pix);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen);p.setBrush(G.QColor(theme.ON_COLOR))
    p.drawRoundedRect(C.QRectF(3,3,10,10),1.5,1.5);p.end()
    return G.QIcon(pix)


class PlayerArtwork(W.QWidget):
    """Large mode glyph; the circular meter shows progress of the current step."""
    def __init__(self,parent):
        super().__init__(parent)
        self.state=None
        self.flash_state=''
        self.setFixedWidth(104)
        self.setMinimumHeight(108)
        self.setSizePolicy(W.QSizePolicy.Policy.Fixed,W.QSizePolicy.Policy.Expanding)

    def set_state(self,kind,accent,step_progress,index,count):
        state=(kind,accent,None if step_progress is None else round(step_progress,3),index,count)
        if self.state==state:return
        self.state=state
        tooltip='Fremdrift i det aktive trinnet. Den vannrette tidslinjen viser hele sekvensen.' if step_progress is not None else 'Status for lysoppsettet.'
        if self.toolTip()!=tooltip:self.setToolTip(tooltip)
        self.setAccessibleName(f'Trinn {index} av {count}' if count else 'Spillerstatus')
        self.update()

    def set_flash(self,text):
        state='blocked' if text.startswith('Flash holdt') else 'active' if text.startswith('Flash aktiv') else ''
        if state!=self.flash_state:
            self.flash_state=state
            self.setAccessibleDescription(text)
            self.update()
        elif self.accessibleDescription()!=text:self.setAccessibleDescription(text)

    def paintEvent(self,event):
        if self.state is None:return
        kind,accent,progress,index,count=self.state
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        rect=C.QRectF(self.rect()).adjusted(1,1,-1,-1)
        grad=G.QLinearGradient(rect.topLeft(),rect.bottomRight())
        grad.setColorAt(0,G.QColor(theme.mix(theme.CANVAS,accent,.16)))
        grad.setColorAt(1,G.QColor(theme.CANVAS))
        p.setBrush(G.QBrush(grad));p.setPen(G.QPen(G.QColor(theme.mix(theme.BORDER,accent,.36)),1))
        p.drawRoundedRect(rect,10,10)
        center=C.QPointF(rect.center().x(),rect.center().y())
        diameter=min(74,rect.width()-22,rect.height()-20)
        ring=C.QRectF(center.x()-diameter/2,center.y()-diameter/2,diameter,diameter)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(G.QPen(G.QColor(theme.mix(theme.BORDER,accent,.15)),4,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        p.drawEllipse(ring)
        p.setPen(G.QPen(G.QColor(accent),4,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        if progress is not None:
            if progress>0:p.drawArc(ring,90*16,-round(360*16*progress))
        else:
            p.drawArc(ring,35*16,110*16)
            p.drawArc(ring,215*16,110*16)
        if count:
            draw_icon(p,kind,C.QRectF(center.x()-12,center.y()-25,24,24),accent)
            font=G.QFont('Segoe UI');font.setPixelSize(15 if count<100 else 12);font.setBold(True)
            p.setFont(font);p.setPen(G.QColor(theme.TEXT))
            p.drawText(C.QRectF(center.x()-34,center.y()+3,68,19),int(Qt.AlignmentFlag.AlignCenter),f'{index}/{count}')
        elif kind=='stop':
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(G.QColor(accent))
            p.drawRoundedRect(C.QRectF(center.x()-13,center.y()-13,26,26),4,4)
        else:
            draw_icon(p,kind,C.QRectF(center.x()-19,center.y()-19,38,38),accent)
        # Flash is a separate temporary overlay. It never replaces the base
        # icon or progress ring, and never starts the flip animation.
        if self.flash_state:
            blocked=self.flash_state=='blocked'
            color=theme.MUTED if blocked else theme.WARNING_TEXT
            badge=C.QRectF(rect.right()-26,rect.top()+5,21,21)
            fill=theme.mix(theme.CANVAS,color,.22)
            p.setPen(G.QPen(G.QColor(color),1))
            p.setBrush(G.QColor(fill));p.drawRoundedRect(badge,6,6)
            draw_icon(p,'flash',badge.adjusted(3,3,-3,-3),color)
            if blocked:
                p.setPen(G.QPen(G.QColor(color),1.6))
                p.drawLine(badge.topLeft()+C.QPointF(3,3),badge.bottomRight()-C.QPointF(3,3))
            else:
                p.setBrush(Qt.BrushStyle.NoBrush);p.setPen(G.QPen(G.QColor(color),1.5))
                p.drawRoundedRect(rect.adjusted(1,1,-1,-1),9,9)
        p.end()


class PlayerTimeline(W.QProgressBar):
    """Read-only segmented bar; segment widths equal the duration of each step."""
    def __init__(self,parent):
        super().__init__(parent)
        self.segments=()
        self.accent=theme.ACCENT
        self.setRange(0,1000)
        self.setTextVisible(False)
        self.setMinimumWidth(0)
        self.setFixedHeight(10)
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Fixed)
        self.setAccessibleName('Fremdrift for hele sekvensen')
        self.setToolTip('Fremdrift i hele sekvensen. Hver del representerer varigheten til et trinn.')

    def set_segments(self,durations,accent):
        if (durations,accent)==(self.segments,self.accent):return
        self.segments=durations;self.accent=accent;self.update()

    def paintEvent(self,event):
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        rect=C.QRectF(self.rect()).adjusted(0,1,0,-1)
        total=sum(self.segments)
        fractions=tuple(x/total for x in self.segments) if total>0 else (1,)
        # Dense or very short steps cannot be legibly separated at this width.
        # Switch to a continuous progress track, never exaggerate short steps.
        if min(fractions)*rect.width()<4:fractions=(1,)
        cursor=rect.left();end=rect.left()+rect.width()*max(0,self.value())/1000
        p.setPen(Qt.PenStyle.NoPen)
        for fraction in fractions:
            width=rect.width()*fraction
            gap=2 if len(fractions)>1 else 0
            part=C.QRectF(cursor+gap/2,rect.top(),max(0,width-gap),rect.height())
            path=G.QPainterPath()
            radius=min(3,part.width()/2)
            path.addRoundedRect(part,radius,radius)
            track=theme.mix(theme.CANVAS,theme.BORDER,.75)
            if cursor<=end<cursor+width:track=theme.mix(track,self.accent,.22)
            p.fillPath(path,G.QColor(track))
            fill=max(0,min(part.width(),end-part.left()))
            if fill>0:
                p.save();p.setClipPath(path);p.fillRect(C.QRectF(part.left(),part.top(),fill,part.height()),G.QColor(self.accent));p.restore()
            cursor+=width
        p.end()

def player_identity(view):
    """A different main scene/sequence/macro/mode, not a step or Flash."""
    return (view.get('mode','').split(' · ',1)[0],view.get('title',''))


class PlayerFlip(W.QGraphicsEffect):
    """Draw the lifted icon tile without changing the native widget layout.

    The front is a snapshot just before the state changes. The reverse is the
    current, live artwork. The surrounding player, including the stop button,
    is never transformed.
    """
    def __init__(self, card):
        super().__init__(card)
        self.card=card
        self.front=G.QPixmap()
        self.phase=0.
        self.animation=C.QVariantAnimation(self)
        self.animation.setDuration(420)
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.valueChanged.connect(self._frame)
        self.animation.finished.connect(self.reset)
        self.setEnabled(False)
        card.installEventFilter(self)

    def reset(self):
        self.animation.stop()
        self.front=G.QPixmap()
        self.phase=0.
        self.setEnabled(False)

    def eventFilter(self,obj,event):
        if obj is self.card and event.type() in (C.QEvent.Type.Hide,C.QEvent.Type.Resize):
            if self.isEnabled():self.reset()
        return super().eventFilter(obj,event)

    def prepare(self):
        if not getattr(theme,'UI_ANIMATIONS',True) or not self.card.isVisible():
            self.reset();return None
        # If the back has not been revealed yet, replace that side with the
        # newest state. Very fast sequences never build a queue of stale faces.
        if self.isEnabled() and self.phase<.5:
            return None
        self.reset()
        return self.card.grab()

    def start(self,front):
        if front is None or front.isNull():return
        self.front=front
        self.phase=0.
        self.setEnabled(True)
        self.animation.start()
        self.update()

    def _frame(self,value):
        self.phase=float(value);self.update()

    def boundingRectFor(self,rect):
        return rect.adjusted(-9,-12,9,12)

    @staticmethod
    def projection(rect,phase):
        # Lift first, turn around the vertical axis (like a door), then land.
        t=max(0.,min(1.,phase))
        lift=7*sin(pi*t)
        a=max(0.,min(1.,(t-.10)/.80))
        angle=pi*(a*a*(3-2*a))
        scale=max(.012,abs(cos(angle)))
        skew=min(4.,rect.height()*.018)*sin(angle)
        # The near edge changes sides when the reverse face becomes visible.
        if t>=.5:skew=-skew
        half=rect.width()*scale/2
        x=rect.center().x()
        top=rect.top()-lift;bottom=rect.bottom()-lift
        return G.QPolygonF([C.QPointF(x-half,top-skew),
                            C.QPointF(x+half,top+skew),
                            C.QPointF(x+half,bottom-skew),
                            C.QPointF(x-half,bottom+skew)])

    def draw(self,painter):
        if self.front.isNull() or self.phase>=1:
            self.drawSource(painter);return
        back=self.phase>=.5
        rect=self.sourceBoundingRect(Qt.CoordinateSystem.LogicalCoordinates)
        if rect.isEmpty():self.drawSource(painter);return
        quad=self.projection(rect,self.phase)
        bounds=quad.boundingRect()
        painter.save()
        painter.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(G.QPainter.RenderHint.SmoothPixmapTransform)
        lift=sin(pi*self.phase)
        # Soft shadow underneath, inside the reserved layout margin.
        painter.setPen(Qt.PenStyle.NoPen)
        width=max(1.,bounds.width()-4)
        shadow=C.QRectF(bounds.center().x()-width/2,bounds.top()+7*lift+3,
                        width,bounds.height())
        for spread,alpha in ((5,12),(3,22),(1,36)):
            color=G.QColor('#000000');color.setAlpha(round(alpha*lift))
            painter.setBrush(color)
            painter.drawRoundedRect(shadow.adjusted(-spread,-spread,spread,spread),10,10)
        if back:
            pix=self.sourcePixmap(Qt.CoordinateSystem.LogicalCoordinates,C.QPoint(),W.QGraphicsEffect.PixmapPadMode.NoPad)
        else:pix=self.front
        if not pix.isNull():
            size=pix.deviceIndependentSize()
            source=G.QPolygonF([C.QPointF(0,0),C.QPointF(size.width(),0),
                                C.QPointF(size.width(),size.height()),C.QPointF(0,size.height())])
            transform=G.QTransform()
            if G.QTransform.quadToQuad(source,quad,transform):
                painter.setWorldTransform(transform,True)
                painter.drawPixmap(C.QPointF(0,0),pix)
        painter.restore()
