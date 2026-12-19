"""Editable visual timeline linked to the existing sequence rows (no playback)."""
import math
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt
from ui.modern import draw_icon
import theme


def valid_seconds(text):
    try:
        v=float(str(text).replace(',','.'))
        if math.isfinite(v) and .1<=v<=86400:return v
    except (TypeError,ValueError):pass
    return None


def duration_text(value):
    return (f'{value:.2f}'.rstrip('0').rstrip('.')+' s').replace('.',',') if value is not None else 'Ugyldig varighet'


def time_text(seconds):
    if seconds<60:return duration_text(seconds)
    minutes,sec=divmod(int(seconds),60);hours,minutes=divmod(minutes,60)
    return f'{hours}:{minutes:02}:{sec:02}' if hours else f'{minutes}:{sec:02}'


class TimelineCanvas(W.QWidget):
    """Native drawing and hit testing; movement/resize commits only on release."""
    def __init__(self,parent,on_move,on_resize,on_select):
        super().__init__(parent)
        self.items=();self.rects=[];self.scale=1.;self.drag=None;self.selected=-1
        self.on_move=on_move;self.on_resize=on_resize;self.on_select=on_select
        self.setFixedHeight(120);self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Fixed)
        self.setAccessibleName('Sekvenstidslinje. Dra et trinn for å flytte det, dra høyre kant for å endre varighet.')
        self.setToolTip('Dra i midten for rekkefølge. Dra kanten til høyre for varighet. Korte trinn har en minste visuell bredde. Bruk tallfeltene for nøyaktig varighet.')
    def set_items(self,items):
        items=tuple(items)
        if items==self.items:return
        self.items=items
        self.setMinimumWidth(max(1,min(160000,len(items)*112+16)))
        if self.selected>=len(items):self.selected=len(items)-1
        self.update()
    def calculate(self):
        durations=[s[2] if s[2] is not None else 5. for s in self.items]
        # The shortest blocks have a minimum hit target. Remaining width is
        # shared by duration. Extremely dense sequences can scroll horizontally.
        inside=max(1,self.width()-16);n=len(durations)
        usable=max(106*n,inside-6*max(0,n-1))
        remaining=set(range(n));allocated=[0.]*n
        available=usable
        # Water-fill small steps to a legible minimum width, then distribute
        # the rest in proportion to duration. Start-time labels remain exact.
        while remaining:
            total=sum(durations[i] for i in remaining)
            rate=available/total
            short=[i for i in remaining if durations[i]*rate<106]
            if not short:
                for i in remaining:allocated[i]=durations[i]*rate
                break
            for i in short:
                allocated[i]=106;available-=106;remaining.remove(i)
        self.scale=max(.001,usable/sum(durations)) if durations else 1.
        x=8;rects=[]
        for width in allocated:
            rects.append(C.QRectF(x,9,width,78));x+=width+6
        self.rects=rects
        return rects
    def hit(self,pos):
        for i,r in enumerate(self.rects):
            if r.contains(pos):return i
        return None
    def hit_handle(self,pos,i):
        return i is not None and pos.x()>=self.rects[i].right()-12
    def mousePressEvent(self,event):
        if event.button()!=Qt.MouseButton.LeftButton:return super().mousePressEvent(event)
        self.calculate();pos=event.position();i=self.hit(pos)
        if i is None:return
        self.selected=i;self.setFocus()
        self.drag=dict(src=i,start=pos,kind='resize' if self.hit_handle(pos,i) else 'move',
                       target=i,moved=False,base=self.items[i][2] or 5.,scale=self.scale,value=self.items[i][2] or 5.)
        self.update();event.accept()
    def mouseMoveEvent(self,event):
        pos=event.position();d=self.drag
        if d is None:
            i=self.hit(pos)
            self.setCursor(Qt.CursorShape.SizeHorCursor if self.hit_handle(pos,i) else Qt.CursorShape.OpenHandCursor if i is not None else Qt.CursorShape.ArrowCursor)
            return
        delta=pos.x()-d['start'].x()
        if abs(delta)>=W.QApplication.startDragDistance():d['moved']=True
        if d['moved']:
            if d['kind']=='resize':
                d['value']=max(.1,min(86400.,round(d['base']+delta/d['scale'],2)))
            else:
                d['target']=min(range(len(self.rects)),key=lambda i:abs(self.rects[i].center().x()-pos.x()))
            self.update()
        event.accept()
    def mouseReleaseEvent(self,event):
        d=self.drag
        if event.button()!=Qt.MouseButton.LeftButton or d is None:return super().mouseReleaseEvent(event)
        self.drag=None;self.update()
        i=d['src']
        if not self.rect().contains(event.position().toPoint()):event.accept();return
        if d['moved'] and d['kind']=='resize':self.on_resize(i,d['value'])
        elif d['moved'] and d['kind']=='move' and d['target']!=i:
            self.selected=d['target'];self.on_move(i,d['target'])
        elif not d['moved']:self.on_select(i)
        event.accept()
    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Escape and self.drag:
            self.drag=None;self.update();event.accept();return
        super().keyPressEvent(event)
    def event(self,event):
        if event.type() in (C.QEvent.Type.UngrabMouse,C.QEvent.Type.Hide) and self.drag:
            self.drag=None;self.update()
        return super().event(event)
    def paintEvent(self,event):
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        r=C.QRectF(self.rect()).adjusted(.5,.5,-.5,-.5);p.setPen(G.QPen(G.QColor(theme.BORDER),1));p.setBrush(G.QColor(theme.CANVAS));p.drawRoundedRect(r,7,7)
        elapsed=0.;rects=self.calculate()
        def text(rect,value,size=11,color=theme.TEXT,bold=False):
            f=G.QFont('Segoe UI');f.setPixelSize(size);f.setBold(bold);p.setFont(f);p.setPen(G.QColor(color))
            p.drawText(rect,int(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft),p.fontMetrics().elidedText(str(value),Qt.TextElideMode.ElideRight,max(1,int(rect.width()))))
        for i,((name,kind,duration),rect) in enumerate(zip(self.items,rects)):
            accent=theme.WARNING_TEXT if kind=='preset' else theme.ACCENT if kind=='scene' else theme.DANGER_SOFT
            active=i==self.selected
            fill=theme.mix(theme.PANEL,accent,.19 if active else .085)
            if self.drag and self.drag['moved'] and self.drag['kind']=='move' and self.drag['src']==i:fill=theme.mix(fill,accent,.25)
            p.setPen(G.QPen(G.QColor(accent if active or duration is None else theme.mix(theme.BORDER,accent,.5)),2 if active else 1))
            p.setBrush(G.QColor(fill));p.drawRoundedRect(rect,6,6)
            draw_icon(p,'macro' if kind=='preset' else 'scene',C.QRectF(rect.left()+7,rect.top()+6,16,16),accent)
            text(C.QRectF(rect.left()+28,rect.top()+5,rect.width()-42,18),f'{i+1} · '+('MAKRO' if kind=='preset' else 'SCENE'),9,accent,True)
            text(C.QRectF(rect.left()+8,rect.top()+27,rect.width()-23,22),name,13,theme.TEXT,True)
            display=self.drag['value'] if self.drag and self.drag['src']==i and self.drag['kind']=='resize' and self.drag['moved'] else duration
            text(C.QRectF(rect.left()+8,rect.top()+50,rect.width()-23,20),duration_text(display),11,theme.WARNING_TEXT if duration is None else theme.MUTED)
            p.setPen(G.QPen(G.QColor(accent),1.4))
            for dx in [6,9]:p.drawLine(C.QPointF(rect.right()-dx,rect.center().y()-9),C.QPointF(rect.right()-dx,rect.center().y()+9))
            text(C.QRectF(rect.left()+1,91,rect.width()-4,19),time_text(elapsed) if elapsed is not None else '–',10,theme.MUTED)
            if elapsed is not None and display is not None:elapsed+=display
            else:elapsed=None
        if self.drag and self.drag['moved'] and self.drag['kind']=='move':
            i=self.drag['target'];src=self.drag['src']
            if i!=src:
                x=rects[i].left()-3 if i<src else rects[i].right()+3
                p.setPen(G.QPen(G.QColor(theme.FOCUS),3));p.drawLine(C.QPointF(x,6),C.QPointF(x,89))
        if not rects:text(C.QRectF(12,12,self.width()-24,40),'Legg til et trinn for å bygge sekvensen.',13,theme.MUTED)
        p.end()


class SequenceTimeline(W.QWidget):
    def __init__(self,parent,on_move,on_resize,on_select):
        super().__init__(parent)
        layout=W.QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(4)
        heading=W.QHBoxLayout()
        title=W.QLabel('Tidslinje');title.setStyleSheet(f'color:{theme.TEXT};font-weight:bold;font-size:16px;')
        self.total=W.QLabel('');self.total.setStyleSheet(f'color:{theme.MUTED};')
        heading.addWidget(title);heading.addStretch(1);heading.addWidget(self.total)
        layout.addLayout(heading)
        self.scroll=W.QScrollArea(self);self.scroll.setWidgetResizable(True);self.scroll.setFrameShape(W.QFrame.Shape.NoFrame)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded);self.scroll.setFixedHeight(134)
        self.canvas=TimelineCanvas(None,on_move,on_resize,on_select);self.scroll.setWidget(self.canvas)
        layout.addWidget(self.scroll)
        hint=W.QLabel('Dra trinn for å sortere · Dra høyre kant for varighet');hint.setStyleSheet(f'color:{theme.MUTED};font-size:11px;')
        hint.setWordWrap(True);layout.addWidget(hint)
    def set_items(self,items):
        self.canvas.set_items(items)
        durations=[i[2] for i in items]
        self.total.setText(f'{len(items)} trinn · '+(time_text(sum(durations)) if all(v is not None for v in durations) else 'Kontroller varighet'))
