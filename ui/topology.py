"""Logical connection view. Reads the same snapshots as the diagnostics cards."""
from html import escape
from math import ceil
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt
import theme


def topology_nodes(rows,fixtures,artnet_config):
    """Create endpoints without inferring client identities or DMX receivers."""
    nodes=[]
    for r in rows:
        key=r['key'];node=dict(r)
        if key=='dmx':
            n=sum(f['universe']==1 for f in fixtures)
            node.update(group='DMX ut',subtitle=f'USB · U1 · {n} armaturer konfigurert')
        elif key=='artnet':
            universes=max(0,int(artnet_config.get('universes',1)))
            n=sum(1<=f['universe']<=universes for f in fixtures)
            node.update(group='DMX ut',subtitle=f'UDP · {n} armaturer konfigurert')
        elif key=='api':
            node.update(group='Fjernstyring inn',subtitle='TCP · EKS / andre klienter')
            if r['level']=='ok':node['status']+=' · '+r['detail'].split(' TCP-')[0]+' klienter'
        elif key=='web':
            node.update(group='Fjernstyring inn',subtitle='HTTP · nettlesere')
            if r['level']=='ok':node['status']+=' · '+r['detail'].split(' gyldige')[0]+' sesjoner'
        else:
            node.update(group='WLED ut',subtitle=r['endpoint'])
        nodes.append(node)
    return nodes


class ConnectionMap(W.QWidget):
    """Responsive logical star network, with colors matching detailed status."""
    selected=C.Signal(str)
    def __init__(self,parent,colors):
        super().__init__(parent);self.colors=colors;self.nodes=[];self.hits=[]
        self.setMinimumWidth(0)
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True);self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setAccessibleName('Logisk tilkoblingskart for ELC+')
        self._height()

    def columns(self):
        return max(1,min(4,(max(1,self.width())-14)//160))

    def groups(self):
        return [(group,[n for n in self.nodes if n['group']==group])
                for group in ('Fjernstyring inn','DMX ut','WLED ut')]

    def _height(self):
        groups=[(g,items) for g,items in self.groups() if items]
        cols=self.columns()
        height=(121+max((len(items) for _,items in groups),default=0)*69 if self.width()>=540 else
                100+sum(31+ceil(len(items)/cols)*69 for _,items in groups))
        if self.height()!=height or self.minimumHeight()!=height:self.setFixedHeight(height)

    def set_nodes(self,nodes):
        if nodes==self.nodes:return
        self.nodes=nodes
        self._height();self.update()

    def resizeEvent(self,event):
        super().resizeEvent(event);self._height()

    def _text(self,p,r,text,color=theme.TEXT,size=11,bold=False,center=False):
        f=G.QFont('Segoe UI');f.setPixelSize(size);f.setBold(bold);p.setFont(f);p.setPen(G.QColor(color))
        flags=Qt.AlignmentFlag.AlignVCenter|(Qt.AlignmentFlag.AlignHCenter if center else Qt.AlignmentFlag.AlignLeft)
        p.drawText(r,int(flags),p.fontMetrics().elidedText(text,Qt.TextElideMode.ElideRight,max(0,int(r.width()))))

    def paintEvent(self,event):
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        rect=C.QRectF(self.rect()).adjusted(.5,.5,-.5,-.5)
        p.setPen(G.QPen(G.QColor(theme.BORDER),1));p.setBrush(G.QColor(theme.CANVAS));p.drawRoundedRect(rect,9,9)
        cx=rect.center().x()
        hub=C.QRectF(cx-min(91.,rect.width()/2-10),12,min(182.,rect.width()-20),52)
        p.setPen(G.QPen(G.QColor(theme.ACCENT),1.5));p.setBrush(G.QColor(theme.PANEL_ALT));p.drawRoundedRect(hub,7,7)
        self._text(p,hub.adjusted(5,2,-5,-22),'ELC+',theme.TEXT,18,True,True)
        self._text(p,hub.adjusted(5,27,-5,-3),'Lysmotor / kontroll',theme.MUTED,11,False,True)
        self.hits=[]
        groups=[(g,items) for g,items in self.groups() if items]
        if rect.width()>=539:
            # On desktop, fan three signal groups out from the central hub.
            # At small widths the same groups stack rather than overflow.
            gap=12.;left=12.;n=max(1,len(groups))
            w=(rect.width()-2*left-gap*(n-1))/n
            bus_y=81.
            centers=[left+i*(w+gap)+w/2 for i in range(n)]
            p.setPen(G.QPen(G.QColor(theme.BORDER),1.5))
            p.drawLine(C.QPointF(cx,hub.bottom()),C.QPointF(cx,bus_y))
            if centers:p.drawLine(C.QPointF(min(cx,centers[0]),bus_y),C.QPointF(max(cx,centers[-1]),bus_y))
            for i,(group,items) in enumerate(groups):
                x=left+i*(w+gap);center=centers[i]
                p.setPen(G.QPen(G.QColor(theme.BORDER),1.5))
                p.drawLine(C.QPointF(center,bus_y),C.QPointF(center,89))
                self._text(p,C.QRectF(x,88,w,20),group,theme.MUTED,12,True,True)
                y=113.
                for j,node in enumerate(items):
                    r=C.QRectF(x+13,y,w-13,59)
                    p.setPen(G.QPen(G.QColor(self.colors.get(node['level'],theme.MUTED)),1.4,
                                    Qt.PenStyle.SolidLine if node['level'] in ('ok','simulated') else Qt.PenStyle.DashLine))
                    # Separate stems from the group spine, not device-to-device links.
                    spine=x+4
                    if j==0:
                        p.drawLine(C.QPointF(center,109),C.QPointF(spine,109))
                    p.drawLine(C.QPointF(spine,109 if j==0 else y-69+29),C.QPointF(spine,y+29))
                    p.drawLine(C.QPointF(spine,y+29),C.QPointF(r.left(),y+29))
                    self._draw_node(p,r,node)
                    y+=69
        else:
            # Logical bus, not a diagram of actual physical Ethernet paths.
            y=82;cols=self.columns();gap=9;left=30.;w=max(1.,(rect.width()-left-10-gap*(cols-1))/cols)
            last_bus=hub.bottom()
            for group,items in groups:
                self._text(p,C.QRectF(left,y,rect.width()-left-8,19),group,theme.MUTED,12,True)
                y+=26
                for start in range(0,len(items),cols):
                    row=items[start:start+cols];cy=y-5
                    bus=14.
                    p.setPen(G.QPen(G.QColor(theme.BORDER),1.5));p.drawLine(C.QPointF(bus,last_bus),C.QPointF(bus,cy))
                    if last_bus==hub.bottom():p.drawLine(C.QPointF(cx,last_bus),C.QPointF(bus,last_bus))
                    p.drawLine(C.QPointF(bus,cy),C.QPointF(left+(len(row)-1)*(w+gap)+w/2,cy))
                    last_bus=cy
                    for i,node in enumerate(row):
                        r=C.QRectF(left+i*(w+gap),y,w,59)
                        color=self.colors.get(node['level'],theme.MUTED)
                        pen=G.QPen(G.QColor(color),1.4)
                        if node['level'] in ('inactive','warning','error'):pen.setStyle(Qt.PenStyle.DashLine)
                        p.setPen(pen);p.drawLine(C.QPointF(r.center().x(),cy),C.QPointF(r.center().x(),r.top()))
                        self._draw_node(p,r,node)
                    y+=69
                y+=5
        p.end()

    def _draw_node(self,p,r,node):
        color=self.colors.get(node['level'],theme.MUTED)
        p.setPen(G.QPen(G.QColor(theme.mix(theme.BORDER,color,.5)),1))
        p.setBrush(G.QColor(theme.mix(theme.PANEL,color,.08)));p.drawRoundedRect(r,6,6)
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(G.QColor(color))
        p.drawEllipse(C.QPointF(r.left()+10,r.top()+13),3.5,3.5)
        self._text(p,r.adjusted(18,3,-6,-38),node['title'],theme.TEXT,12,True)
        self._text(p,r.adjusted(8,22,-6,-21),node['subtitle'],theme.MUTED,10)
        self._text(p,r.adjusted(8,39,-6,-4),node['status'],color,11,True)
        self.hits.append((r,node))

    def node_at(self,pos):
        return next((n for r,n in self.hits if r.contains(pos)),None)

    def mouseMoveEvent(self,event):
        node=self.node_at(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if node else Qt.CursorShape.ArrowCursor)
        self.setToolTip('<b>'+escape(node['title'])+'</b><br>'+escape(node['endpoint'])+'<br>'+escape(node['detail']).replace('\n','<br>') if node else 'Logiske signalveier · ikke fysisk nettverkstopologi.')
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        node=self.node_at(event.position())
        if node and event.button()==Qt.MouseButton.LeftButton:
            self.selected.emit(node['key']);event.accept()
        else:super().mouseReleaseEvent(event)
