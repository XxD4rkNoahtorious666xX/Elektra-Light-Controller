"""Presentation-only lighting feedback and inexpensive native animations."""
from html import escape
from math import sqrt
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt
from ui import widgets as q
import theme


def animations():
    return getattr(theme, 'UI_ANIMATIONS', True)


def dmx_glow(view):
    """Use final RGB output, or a mapped color wheel and its dimmer.

    Unknown wheel colors are not guessed; dimmer-only fixtures use neutral light.
    Shutter/gobo/strobe optics are not estimated.
    """
    brightness=view.get('brightness')
    wheel=view.get('wheel_rgb')
    rgb=view.get('rgb')
    if view.get('wheel') is not None:
        if wheel is None:return (0,0,0)
        return tuple(round(v*(brightness if brightness is not None else 1.)) for v in wheel)
    if rgb is not None:return tuple(rgb)
    if brightness is not None:return (round(255*brightness),)*3
    return (0,0,0)


def wled_glow(sample):
    source, segments=sample
    if source in ('Blokkert','Frakoblet','Venter') or not segments:return (0,0,0)
    # Preserve the strongest contribution from each segment. This is an
    # indicative blend of configured colors, not a measurement of LED output.
    return tuple(max(seg[1][j] for seg in segments) for j in range(3))


def wled_live_palette(frame, zones=8):
    """Average RGB in horizontal zones of the displayed live buffer.

    For strips, zones follow LED order; for matrices, average each column
    group over all its rows. Unlike an RGB maximum or global mean, this
    keeps a rainbow or color wipe visibly multicolored.
    """
    width,height=frame.width,frame.height
    rgb=frame.rgb
    count=max(1,min(zones,width))
    colors=[]
    for zone in range(count):
        left=zone*width//count;right=(zone+1)*width//count
        size=(right-left)*height
        sums=[0,0,0]
        for row in range(height):
            start=(row*width+left)*3;stop=(row*width+right)*3
            for channel in range(3):sums[channel]+=sum(rgb[start+channel:stop:3])
        colors.append(tuple(round(value/size) for value in sums))
    return tuple(colors)


def _glow_rgb(rgb):
    return tuple(max(0,min(255,round(v/4)*4)) for v in rgb)


def _glow_color(rgb):
    peak=max(rgb)
    if not peak:return G.QColor(0,0,0,0)
    c=G.QColor(*[round(v/peak*255) for v in rgb]);c.setAlpha(round(72*peak/255))
    return c


def _horizontal_glow(palette,left,right):
    gradient=G.QLinearGradient(left,0,right,0)
    for i,rgb in enumerate(palette):
        gradient.setColorAt((i+.5)/len(palette),_glow_color(rgb))
    return gradient


class FixtureGlowCard(q.Frame):
    """Paint a soft color reflection behind labels without changing geometry/QSS."""
    def __init__(self,parent,**kwargs):
        self.light_rgb=(0,0,0)
        self.live_palette=()
        self._palette_image=None
        super().__init__(parent,**kwargs)

    def set_light_glow(self,rgb):
        rgb=_glow_rgb(rgb)
        if self.light_rgb!=rgb or self.live_palette:
            self.light_rgb=rgb;self.live_palette=();self._palette_image=None
            self.update()

    def set_light_palette(self,colors):
        """Follow the latest live pixels; uniform output uses the existing glow."""
        palette=tuple(_glow_rgb(rgb) for rgb in colors)
        if not palette or all(c==palette[0] for c in palette):
            self.set_light_glow(palette[0] if palette else (0,0,0))
            return
        if palette==self.live_palette:return
        self.live_palette=palette
        self.light_rgb=_glow_rgb(tuple(round(sum(c[j] for c in palette)/len(palette)) for j in range(3)))
        # Cache a tiny two-gradient texture, with a horizontal color blend and
        # an independent vertical alpha fade. Only rebuild on changed colors.
        img=G.QImage(256,64,G.QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        painter=G.QPainter(img)
        painter.fillRect(img.rect(),G.QBrush(_horizontal_glow(palette,0,img.width())))
        painter.setCompositionMode(G.QPainter.CompositionMode.CompositionMode_DestinationIn)
        fade=G.QLinearGradient(0,0,0,img.height())
        fade.setColorAt(0,G.QColor(255,255,255,255))
        fade.setColorAt(.45,G.QColor(255,255,255,117))
        fade.setColorAt(1,G.QColor(255,255,255,0))
        painter.fillRect(img.rect(),G.QBrush(fade))
        painter.end()
        self._palette_image=img
        self.update()

    def paintEvent(self,event):
        super().paintEvent(event)
        # Let the existing drag border remain legible above the glow.
        if not self.live_palette and not max(self.light_rgb):return
        r=C.QRectF(self.rect()).adjusted(2,2,-2,-2)
        if r.isEmpty():return
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        path=G.QPainterPath();path.addRoundedRect(r,9,9)
        p.setClipPath(path)
        if self.live_palette and self._palette_image is not None:
            p.setRenderHint(G.QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(C.QRectF(r.left(),r.top(),r.width(),min(135.,r.height())),self._palette_image)
            pen=G.QPen(G.QBrush(_horizontal_glow(self.live_palette,r.left(),r.right())),1.4)
        else:
            c=_glow_color(self.light_rgb)
            # Intensity is linear in the final DMX/RGB brightness, with a cap
            # that preserves label contrast even at full white.
            clear=G.QColor(c);clear.setAlpha(0)
            glow=G.QLinearGradient(r.topLeft(),C.QPointF(r.left(),r.top()+min(135.,r.height())))
            glow.setColorAt(0,c);glow.setColorAt(.45,G.QColor(c.red(),c.green(),c.blue(),round(c.alpha()*.46)))
            glow.setColorAt(1,clear);p.fillPath(path,G.QBrush(glow))
            pen=G.QPen(c,1.4)
        p.setClipping(False);p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen);p.drawRoundedRect(r,9,9)
        p.end()


class Ripple:
    """One bounded, event-driven ripple. It never consumes input."""
    def __init__(self,widget):
        self.widget=widget;self.phase=1.
        self.animation=C.QVariantAnimation(widget)
        self.animation.setDuration(300)
        self.animation.setStartValue(0.);self.animation.setEndValue(1.)
        self.animation.setEasingCurve(C.QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self.frame)

    def frame(self,value):
        self.phase=float(value);self.widget.update()

    def start(self):
        self.animation.stop()
        if animations() and self.widget.isVisible():
            self.phase=0.;self.animation.start()
        else:self.phase=1.

    def reset(self):
        self.animation.stop();self.phase=1.

    def paint(self,p,r,color):
        if self.phase>=1:return
        p.save()
        path=G.QPainterPath();path.addRoundedRect(r,8,8);p.setClipPath(path)
        c=G.QColor(color);c.setAlpha(round(95*(1-self.phase)))
        radius=max(2.,sqrt(r.width()**2+r.height()**2)*(.07+.62*self.phase))
        p.setPen(G.QPen(c,4));p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(r.center(),radius,radius)
        p.restore()


class FlashButton(q.Button):
    """Channel Flash keeps the existing pressed/released signals and colors."""
    def __init__(self,parent,controller,**kwargs):
        super().__init__(parent,**kwargs)
        self.controller=controller;self.ripple=Ripple(self)
        self.pressed.connect(self.ripple.start)
        self._held=False;self._blocked=False

    def configure(self,**opts):
        super().configure(**opts)
        if hasattr(self,'ripple') and 'fg_color' in opts:
            self.set_flash_status(opts['fg_color']==theme.SUCCESS,
                                  self.controller.sequence_takeover is not None)

    def set_flash_status(self,held,blocked=False):
        state=(bool(held),bool(held and blocked))
        if state!=(self._held,self._blocked):
            self._held,self._blocked=state
            self.setAccessibleDescription('Blokkert av Takeover' if self._blocked else 'Flash holdt' if self._held else '')
            self._style()
            if self._held:
                color=theme.MUTED if self._blocked else theme.WARNING_TEXT
                bg=theme.mix(theme.CANVAS,color,.24)
                sel='#'+self.objectName()
                self.setStyleSheet(self.styleSheet()+f'{sel},{sel}:pressed,{sel}:hover {{background:{bg}; color:{theme.TEXT}; border:1px solid {color};}}')
            self.update()

    def hideEvent(self,event):
        if hasattr(self,'ripple'):self.ripple.reset()
        super().hideEvent(event)

    def paintEvent(self,event):
        super().paintEvent(event)
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        r=C.QRectF(self.rect()).adjusted(1.5,1.5,-1.5,-1.5)
        color=theme.MUTED if self._blocked else theme.WARNING_TEXT
        if self._held:
            p.setPen(G.QPen(G.QColor(color),2));p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r,6,6)
        self.ripple.paint(p,r,color);p.end()


class PageTransition(W.QWidget):
    """Outgoing content snapshot fades/slides; native page stays interactive.

    A snapshot deliberately excludes the player and sidebar. Any new input
    cancels it before the action, so nobody operates a stale visible button.
    No opacity effects are attached to live Qt widgets or graphics proxies.
    """
    def __init__(self,parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pix=G.QPixmap();self.phase=1.;self._watching=False
        self.animation=C.QVariantAnimation(self)
        self.animation.setDuration(190);self.animation.setStartValue(0.);self.animation.setEndValue(1.)
        self.animation.setEasingCurve(C.QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self.frame);self.animation.finished.connect(self.cancel)
        self.hide()

    def start(self,pix,geometry):
        self.cancel()
        if not animations() or pix.isNull() or geometry.isEmpty():return
        self.pix=pix;self.setGeometry(geometry);self.phase=0.
        self.show();self.raise_()
        app=W.QApplication.instance()
        if app is not None:app.installEventFilter(self);self._watching=True
        self.animation.start()

    def frame(self,value):
        self.phase=float(value);self.update()

    def cancel(self):
        self.animation.stop();self.hide();self.pix=G.QPixmap();self.phase=1.
        if self._watching:
            app=W.QApplication.instance()
            if app is not None:app.removeEventFilter(self)
            self._watching=False

    def eventFilter(self,obj,event):
        if event.type() in (C.QEvent.Type.MouseButtonPress,C.QEvent.Type.KeyPress,C.QEvent.Type.Wheel,
                            C.QEvent.Type.TouchBegin,C.QEvent.Type.WindowDeactivate):
            self.cancel()
        return False

    def paintEvent(self,event):
        if self.pix.isNull():return
        p=G.QPainter(self);p.setClipRect(self.rect())
        p.setOpacity(.85*(1-self.phase))
        p.drawPixmap(C.QPointF(-24*self.phase,0),self.pix)
        p.end()


def activity_layers(controller):
    """Report sources that can be identified honestly by the current engine.
    Trigger macros write state once; they are NOT independently running layers.
    """
    layers=[]
    run=controller.sequence_takeover
    base=getattr(controller,'player_source',('manual','',''))
    if run is not None:
        layers.append(('takeover','Takeover · '+str(run.get('name','Sekvens')),theme.DANGER_SOFT))
    # In takeover, the underlying state can still be edited or run a macro.
    if base[0]=='preset':
        name='Makro (underlag)' if run is not None else 'Sist brukt makro'
        layers.append(('macro',name+' · '+str(base[1]),theme.ACCENT))
    # Takeover steps are applied to their own state, not player_source.
    if run is not None:
        steps=run.get('steps',[]);idx=run.get('index',0)
        if 0<idx<=len(steps) and 'preset' in steps[idx-1][2]:
            layers.append(('macro','Makrotrinn · '+str(steps[idx-1][0]),theme.ACCENT))
    for flash in sorted(controller.preset_flash.values(),key=lambda x:(x.get('level',0),x.get('serial',0)),reverse=True):
        name=flash.get('display_name') or flash.get('api_name') or flash.get('preset_name') or 'Makro'
        text=('Blokkert Flash' if run is not None else 'Flash holdt')+f' · {name} (F{flash.get("level",0)})'
        layers.append(('flash',text,theme.MUTED if run is not None else theme.WARNING_TEXT))
    if controller.flashes:
        n=len(controller.flashes)
        layers.append(('flash',('Blokkert kanal-Flash' if run is not None else 'Kanal-Flash')+f' · {n}',
                       theme.MUTED if run is not None else theme.WARNING_TEXT))
    return tuple(layers)


class ActivityLayers(W.QWidget):
    """A fixed-height row: chips can never push scene buttons down."""
    def __init__(self,parent):
        super().__init__(parent)
        self.layers=();self.phase=1.
        self.setMinimumWidth(0);self.setFixedHeight(26)
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
        self.animation=C.QVariantAnimation(self);self.animation.setDuration(180)
        self.animation.setStartValue(0.);self.animation.setEndValue(1.)
        self.animation.valueChanged.connect(self.frame)

    def frame(self,value):
        self.phase=float(value);self.update()

    def set_layers(self,layers):
        if layers==self.layers:return
        self.layers=layers;self.animation.stop();self.phase=1.
        self.setToolTip('<p>'+'<br>'.join(escape(x[1]) for x in layers)+'</p>' if layers else '')
        self.setAccessibleName('; '.join(x[1] for x in layers) or 'Ingen ekstra aktivitetslag')
        if layers and self.isVisible() and animations():self.phase=0.;self.animation.start()
        self.update()

    def paintEvent(self,event):
        if not self.layers:return
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        f=G.QFont('Segoe UI');f.setPixelSize(11);f.setBold(True);p.setFont(f)
        fm=p.fontMetrics();x=0;w=self.width()
        # Show as many separate chips as fit, reserving an overflow badge.
        shown=[]
        for i,(_,text,color) in enumerate(self.layers):
            extra=34 if i+1<len(self.layers) else 0
            avail=w-x-extra
            if avail<75:break
            width=min(avail,max(80,min(250,fm.horizontalAdvance(text)+26)))
            shown.append((C.QRectF(x,2,width,22),text,color));x+=width+5
        remaining=len(self.layers)-len(shown)
        if remaining and w-x>=24:shown.append((C.QRectF(x,2,min(45,w-x),22),f'+{remaining}',theme.MUTED))
        for r,text,color in shown:
            ink=G.QColor(color)
            p.setPen(G.QPen(ink,.8));p.setBrush(G.QColor(theme.mix(theme.CANVAS,color,.12+.07*(1-self.phase))))
            p.drawRoundedRect(r,6,6);p.setPen(ink)
            p.drawText(r.adjusted(9,0,-9,0),int(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft),
                       fm.elidedText(text,Qt.TextElideMode.ElideRight,max(0,int(r.width()-18))))
        p.end()
