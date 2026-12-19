"""Presentation-only free layout for interactive DMX and WLED control cards."""
import theme
import math
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt

GRID=20
GAP=12
LIMIT=40000
GRIP_HEIGHT=30


def integer(value, default, low, high):
    try:
        if isinstance(value,bool): return default
        return max(low,min(high,int(value)))
    except (TypeError,ValueError,OverflowError):
        return default


def control_layout(data, keys):
    """Old/malformed data falls back to automatic; stale fixture IDs are ignored."""
    raw=data.get('control_layout',{})
    if not isinstance(raw,dict): raw={}
    positions=raw.get('positions',{})
    if not isinstance(positions,dict): positions={}
    cleaned={}
    for key in keys:
        point=positions.get(key)
        if isinstance(point,(list,tuple)) and len(point)==2:
            cleaned[key]=[integer(point[0],GAP,0,LIMIT),integer(point[1],GAP,0,LIMIT)]
    return dict(mode='free' if raw.get('mode')=='free' else 'auto',
                snap=raw.get('snap',True) is not False,
                width=integer(raw.get('width'),1200,300,LIMIT),
                height=integer(raw.get('height'),1000,300,LIMIT),
                zoom=integer(raw.get('zoom'),100,25,200),
                positions=cleaned)


def _overlaps(rect,other):
    return rect.adjusted(-GAP,-GAP,GAP,GAP).intersects(other)


def resolve_positions(order,desired,sizes):
    """Respect saved coordinates and shift only obstructed cards downwards.

    Effective positions may differ temporarily while an earlier card is expanded.
    Desired coordinates themselves are never overwritten by this calculation.
    """
    placed={}
    index={key:i for i,key in enumerate(order)}
    for key in sorted(order,key=lambda k:(desired[k][1],desired[k][0],index[k])):
        x,y=desired[key]
        width,height=sizes[key]
        rect=C.QRectF(x,y,width,height)
        while True:
            blockers=[r for r in placed.values() if _overlaps(rect,r)]
            if not blockers: break
            rect.moveTop(max(r.bottom()+GAP for r in blockers))
        placed[key]=rect
    return placed


class _Grip(W.QGraphicsRectItem):
    def __init__(self,view,key,parent):
        super().__init__(parent)
        self.view=view; self.key=key
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip('Dra kortet til ønsket plass på arbeidsflaten.')

    def paint(self,painter,option,widget=None):
        r=self.rect()
        active=self.view.drag_key==self.key
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(G.QColor(theme.NAV_HOVER if active else theme.BUTTON))
        painter.drawRoundedRect(r.adjusted(0,0,0,-2),5,5)
        painter.setPen(G.QColor(theme.TEXT))
        font=G.QFont('Arial'); font.setPixelSize(12); font.setBold(True)
        painter.setFont(font)
        painter.drawText(r.adjusted(8,0,-8,-2),int(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft),'↔  Flytt kort')

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self.view.start_drag(self.key,event.scenePos(),event.screenPos()):
            self.setCursor(Qt.CursorShape.ClosedHandCursor); self.update(); event.accept()
        else: event.ignore()

    def mouseMoveEvent(self,event):
        self.view.move_drag(event.scenePos(),event.screenPos())
        event.accept()

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self.view.drag_key==self.key:
            inside=self.view.viewport().rect().contains(self.view.viewport().mapFromGlobal(event.screenPos()))
            if inside: self.view.move_drag(event.scenePos(),event.screenPos())
            self.view.finish_drag(inside)
            event.accept()
        else: event.ignore()

    def sceneEvent(self,event):
        if event.type()==C.QEvent.Type.UngrabMouse and self.view.drag_key==self.key:
            self.view.finish_drag(False)
        return super().sceneEvent(event)


class FreeLayoutView(W.QGraphicsView):
    """Real Qt widgets inside proxies: sliders, menus and Flash remain interactive."""
    def __init__(self,parent,order,config,editable,save,notify):
        super().__init__(parent)
        self._elc_control_canvas=True
        self.setScene(W.QGraphicsScene(self))
        self.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignTop)
        self.setTransformationAnchor(W.QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setFrameShape(W.QFrame.Shape.NoFrame)
        self.setMinimumSize(160,120)
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Expanding)
        self.setRenderHint(G.QPainter.RenderHint.Antialiasing,True)
        self.order=list(order)
        self.config=config
        self.editable=editable
        self.save=save
        self.notify=notify
        self.nodes={}; self.proxies={}; self.grips={}; self.cards={}
        self.desired={key:list(value) for key,value in config['positions'].items()}
        self.effective={}
        self.drag_key=None; self._drag_origin=None; self._drag_offset=None
        self._drag_screen=None; self._drag_valid=False
        self._pan=None; self._ready=False; self._initial_save_attempted=False
        self._layout_timer=C.QTimer(self); self._layout_timer.setSingleShot(True)
        self._layout_timer.setInterval(25); self._layout_timer.timeout.connect(self.relayout)
        self._scroll_timer=C.QTimer(self); self._scroll_timer.setInterval(35)
        self._scroll_timer.timeout.connect(self._auto_scroll)
        self.apply_zoom(config['zoom'])
        self.setSceneRect(0,0,config['width'],config['height'])

    def add_card(self,key,card):
        # Keep the original logical parent (for the compatibility layer) but
        # transfer the physical QWidget to a native graphics proxy.
        card.setParent(None)
        node=W.QGraphicsRectItem()
        node.setPen(G.QPen(Qt.PenStyle.NoPen))
        node.setBrush(G.QBrush(Qt.BrushStyle.NoBrush))
        node.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.scene().addItem(node)
        proxy=W.QGraphicsProxyWidget(node)
        proxy.setWidget(card)
        proxy.setPos(0,GRIP_HEIGHT if self.editable else 0)
        self.nodes[key]=node; self.proxies[key]=proxy; self.cards[key]=card
        if self.editable:
            grip=_Grip(self,key,node); self.grips[key]=grip
            grip.setZValue(2)
        card.installEventFilter(self)
        proxy.geometryChanged.connect(self.schedule_layout)
        card.show(); proxy.show()
        return card

    def activate(self):
        self._ready=True
        self.schedule_layout()

    def schedule_layout(self,*args):
        if self._ready and self.isVisible() and not self._layout_timer.isActive():
            self._layout_timer.start()

    def eventFilter(self,obj,event):
        if event.type() in (C.QEvent.Type.LayoutRequest,C.QEvent.Type.Resize,C.QEvent.Type.Show):
            self.schedule_layout()
        return super().eventFilter(obj,event)

    def _measure(self):
        sizes={}
        for key in self.order:
            card=self.cards[key]; proxy=self.proxies[key]; node=self.nodes[key]
            if card.layout() is not None: card.layout().activate()
            hint=card.sizeHint().expandedTo(card.minimumSizeHint()).expandedTo(card.minimumSize())
            width=max(275,hint.width()); height=max(20,hint.height())
            if abs(proxy.size().width()-width)>.1 or abs(proxy.size().height()-height)>.1:
                proxy.resize(width,height)
            width=proxy.size().width(); height=proxy.size().height()+(GRIP_HEIGHT if self.editable else 0)
            node.setRect(0,0,width,height)
            if key in self.grips:
                self.grips[key].setRect(0,0,width,GRIP_HEIGHT)
            sizes[key]=(width,height)
        return sizes

    def relayout(self):
        if not self._ready or not self.isVisible() or self.drag_key is not None: return
        sizes=self._measure()
        if not self.desired:
            # Start from a compact left-to-right arrangement, using measured card heights.
            margin=GRID if self.config['snap'] else GAP
            align=lambda value:math.ceil(value/GRID)*GRID if self.config['snap'] else round(value)
            x=y=margin; row_height=0
            for key in self.order:
                width,height=sizes[key]
                if x>margin and x+width+GAP>self.config['width']:
                    x=margin; y=align(y+row_height+GAP); row_height=0
                self.desired[key]=[round(x),round(y)]
                x=align(x+width+GAP); row_height=max(row_height,height)
        # New cards added to a saved layout get an available position below it.
        existing=[k for k in self.order if k in self.desired]
        placed=resolve_positions(existing,self.desired,sizes)
        y=max((r.bottom()+GAP for r in placed.values()),default=GAP)
        for key in self.order:
            if key not in self.desired:
                if self.config['snap']:
                    y=math.ceil(y/GRID)*GRID
                self.desired[key]=[GRID if self.config['snap'] else GAP,round(y)]
                y+=sizes[key][1]+GAP
        self.effective=resolve_positions(self.order,self.desired,sizes)
        for key,rect in self.effective.items():
            self.nodes[key].setPos(rect.topLeft())
        self._resize_scene()
        # Record generated initial positions once, so the first layout also
        # survives a restart without requiring the operator to drag a card.
        if self.editable and self.isVisible() and self.desired!=self.config['positions'] and not self._initial_save_attempted:
            self._initial_save_attempted=True
            positions={k:list(v) for k,v in self.desired.items()}
            if self.save(dict(self.config,positions=positions)):
                self.config['positions']=positions

    def _resize_scene(self):
        width=max([self.config['width']]+[r.right()+GAP for r in self.effective.values()])
        height=max([self.config['height']]+[r.bottom()+GAP for r in self.effective.values()])
        self.setSceneRect(0,0,width,height)

    def drawBackground(self,painter,rect):
        painter.fillRect(rect,G.QColor(theme.BACKGROUND))
        rect=rect.intersected(self.sceneRect())
        if rect.isEmpty(): return
        painter.fillRect(rect,G.QColor(theme.CANVAS))
        if not self.config['snap']: return
        step=GRID if self.transform().m11()>=.5 else GRID*2
        pen=G.QPen(G.QColor(theme.GRID)); pen.setCosmetic(True); painter.setPen(pen)
        start_x=int(rect.left()//step)*step
        start_y=int(rect.top()//step)*step
        lines=[C.QLineF(x,rect.top(),x,rect.bottom()) for x in range(start_x,int(rect.right())+1,step)]
        lines.extend(C.QLineF(rect.left(),y,rect.right(),y) for y in range(start_y,int(rect.bottom())+1,step))
        painter.drawLines(lines)

    def apply_zoom(self,percent):
        percent=integer(percent,100,25,200)
        self.setTransform(G.QTransform.fromScale(percent/100,percent/100))
        self.viewport().update()

    def start_drag(self,key,point,screen):
        if not self.editable or self.drag_key is not None or key not in self.effective: return False
        self.drag_key=key; self._drag_origin=self.nodes[key].pos()
        self._drag_offset=point-self._drag_origin
        self._drag_screen=screen; self._drag_valid=True
        self.nodes[key].setZValue(20)
        self._scroll_timer.start()
        return True

    def _candidate(self,point):
        node=self.nodes[self.drag_key]
        target=point-self._drag_offset
        x,y=target.x(),target.y()
        if self.config['snap']:
            x=round(x/GRID)*GRID; y=round(y/GRID)*GRID
        r=node.rect()
        right=max(0,min(LIMIT,self.sceneRect().right()-r.width()))
        bottom=max(0,min(LIMIT,self.sceneRect().bottom()-r.height()))
        if self.config['snap']:
            right=int(right//GRID)*GRID; bottom=int(bottom//GRID)*GRID
        return C.QPointF(max(0,min(right,x)),max(0,min(bottom,y)))

    def move_drag(self,point,screen):
        key=self.drag_key
        if key is None: return
        self._drag_screen=screen
        node=self.nodes[key]; pos=self._candidate(point)
        rect=node.rect().translated(pos)
        valid=not any(_overlaps(rect,r) for k,r in self.effective.items() if k!=key)
        self._drag_valid=valid
        node.setPos(pos)
        grip=self.grips[key]
        # Outline around the entire card in red when the target is blocked.
        pen=G.QPen(G.QColor(theme.FOCUS if valid else theme.DANGER_TEXT),2)
        pen.setCosmetic(True); node.setPen(pen); grip.update()

    def _auto_scroll(self):
        if self.drag_key is None or self._drag_screen is None: return
        pos=self.viewport().mapFromGlobal(self._drag_screen)
        width,height=self.viewport().width(),self.viewport().height()
        if not (-25<=pos.x()<=width+25 and -25<=pos.y()<=height+25): return
        changed=False
        for bar,coord,limit in [(self.horizontalScrollBar(),pos.x(),width),(self.verticalScrollBar(),pos.y(),height)]:
            old=bar.value()
            if coord<35: bar.setValue(old-max(5,min(23,(35-coord)//2)))
            elif coord>limit-35: bar.setValue(old+max(5,min(23,(coord-limit+35)//2)))
            changed|=bar.value()!=old
        if changed: self.move_drag(self.mapToScene(pos),self._drag_screen)

    def finish_drag(self,commit):
        key=self.drag_key
        if key is None: return
        self._scroll_timer.stop()
        node=self.nodes[key]
        pos=node.pos()
        valid=self._drag_valid
        origin=self._drag_origin
        self.drag_key=None; self._drag_screen=None
        node.setZValue(0); node.setPen(G.QPen(Qt.PenStyle.NoPen))
        grip=self.grips[key]; grip.setCursor(Qt.CursorShape.OpenHandCursor); grip.update()
        if commit and valid and pos!=origin:
            positions={k:list(v) for k,v in self.desired.items()}
            positions[key]=[round(pos.x()),round(pos.y())]
            if self.save(dict(self.config,positions=positions)):
                self.desired=positions; self.config['positions']=positions
                self.notify('Plassering lagret')
            else: node.setPos(origin)
        else:
            node.setPos(origin)
            if commit and not valid: self.notify('Plassen er opptatt – kortet ble ikke flyttet')
        self.relayout()

    def keyPressEvent(self,event):
        if self.drag_key is not None and event.key()==Qt.Key.Key_Escape:
            self.finish_drag(False); event.accept(); return
        super().keyPressEvent(event)

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.MiddleButton and self.drag_key is None:
            self._pan=event.position().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept(); return
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self._pan is not None:
            pos=event.position().toPoint(); d=pos-self._pan; self._pan=pos
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value()-d.y())
            event.accept(); return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if self._pan is not None and event.button()==Qt.MouseButton.MiddleButton:
            self._pan=None; self.viewport().unsetCursor(); event.accept(); return
        super().mouseReleaseEvent(event)

    def showEvent(self,event):
        super().showEvent(event)
        self.schedule_layout()

    def hideEvent(self,event):
        if hasattr(self,'_layout_timer'): self._layout_timer.stop()
        if getattr(self,'drag_key',None) is not None: self.finish_drag(False)
        self._pan=None
        self.viewport().unsetCursor()
        super().hideEvent(event)

    def yview_scroll(self,steps,units):
        bar=self.verticalScrollBar(); bar.setValue(bar.value()+int(steps)*bar.singleStep()*3)
