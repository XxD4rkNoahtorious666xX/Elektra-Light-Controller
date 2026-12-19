"""Read-only draft summaries for the fixture editors."""
from html import escape
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt
from core import channel_name, dmx_address_range, format_mac, normalize_host, normalize_mac
from ui import widgets as q
import theme


def references(data,ident):
    """Saved references, not a claim about currently running scenes."""
    if not ident:return (0,0)
    return (sum(ident in scene for scene in data.get('scenes',{}).values()),
            sum(ident in macro.get('targets',{}) for macro in data.get('presets',{}).values()))


def draft_dmx(data,name,model,universe,address,exclude=None):
    """Predict the proposed footprint; never change project or output state."""
    channels=data['models'].get(model,[])
    n=len(channels)
    def parse(text):
        try:return int(text)
        except (ValueError,TypeError):return None
    u,a=parse(universe),parse(address)
    end=a+n-1 if a is not None and 1<=a<=512 and n else None
    valid_u=u is not None and 1<=u<=8
    valid_range=end is not None and end<=512
    owners=[[] for _ in range(512)]
    if valid_u:
        for i,f in enumerate(data.get('fixtures',[])):
            if i==exclude or f.get('universe')!=u:continue
            start=f['address'];count=len(data['models'].get(f['model'],[]))
            for j in range(max(1,start),min(512,start+count-1)+1):
                owners[j-1].append(f['name'])
    selected=list(range(a,min(512,end)+1)) if end is not None and valid_u else []
    conflict=tuple(x for x in selected if owners[x-1])
    other=tuple(dict.fromkeys(name for x in conflict for name in owners[x-1]))
    chosen=set(selected);conflicts=set(conflict)
    slots=tuple('conflict' if j in conflicts else 'selected' if j in chosen else 'occupied' if owners[j-1] else 'free' for j in range(1,513))
    if not valid_u:message='Univers må være mellom 1 og 8.'
    elif not n:message='Velg en gyldig armaturmodell.'
    elif not valid_range:message=f'Adresseområdet må være innenfor 1–512 ({n} kanaler).'
    elif conflict:message='Adresseoverlapp med '+', '.join(other)+f' ({len(conflict)} kanaler).'
    else:message='Ingen adressekonflikter.'
    return dict(name=name.strip() or 'Ny armatur',model=model or 'Ingen modell valgt',
                universe=u if valid_u else None,start=a if end is not None else None,end=end,
                count=n,valid=bool(valid_u and valid_range and not conflict),
                message=message,conflicts=conflict,slots=slots,
                rows=tuple((j+1,a+j if end is not None else None,channel_name(c),c['role']) for j,c in enumerate(channels)))


class OverviewLabel(W.QLabel):
    """Width-bounded single-line label with the entire value on hover."""
    def __init__(self,parent,size=13,color=None,bold=False):
        super().__init__(parent);self.full='';self._color=None
        f=G.QFont('Segoe UI');f.setPixelSize(size);f.setBold(bold);self.setFont(f)
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0);self.setFixedHeight(self.fontMetrics().height()+4)
        self.setTextFormat(Qt.TextFormat.PlainText);self.setAlignment(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft)
        self.set_color(color or theme.TEXT)

    def set_color(self,color):
        if color==self._color:return
        self._color=color
        self.setStyleSheet(f'background:transparent; color:{color};border:0;padding:0;')

    def value(self,text):
        text=str(text)
        if text==self.full:return
        self.full=text
        self.setToolTip('<p>'+escape(self.full)+'</p>')
        self._render()

    def _render(self):
        self.setText(self.fontMetrics().elidedText(self.full,Qt.TextElideMode.ElideRight,max(0,self.width()-2)))

    def resizeEvent(self,event):
        super().resizeEvent(event);self._render()


class AddressStrip(W.QWidget):
    """One 512-slot address bar, drawn with the existing palette."""
    def __init__(self,parent):
        super().__init__(parent);self.slots=('free',)*512
        self.setMinimumWidth(0);self.setFixedHeight(34)
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
        self.setToolTip('Universets adresser: lys blå = foreslått plassering, grå = andre armaturer, rød = adresseoverlapp. Dette er adresser, ikke DMX-verdier.')

    def set_slots(self,slots):
        if self.slots!=slots:self.slots=slots;self.update()

    def paintEvent(self,event):
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        w=max(1,self.width()-2);bar=C.QRectF(1,2,w,16)
        colors={'free':theme.CANVAS,'occupied':theme.DMX_FREE,'selected':theme.ACCENT,'conflict':theme.DANGER_TEXT}
        path=G.QPainterPath();path.addRoundedRect(bar,4,4);p.setClipPath(path)
        p.fillPath(path,G.QColor(colors['free']))
        first=0
        for j in range(1,513):
            if j==512 or self.slots[j]!=self.slots[first]:
                left=bar.left()+bar.width()*first/512
                right=bar.left()+bar.width()*j/512
                p.fillRect(C.QRectF(left,bar.top(),right-left,bar.height()),G.QColor(colors[self.slots[first]]))
                first=j
        p.setClipping(False);p.setBrush(Qt.BrushStyle.NoBrush);p.setPen(G.QPen(G.QColor(theme.BORDER),1));p.drawRoundedRect(bar,4,4)
        f=G.QFont('Segoe UI');f.setPixelSize(10);p.setFont(f);p.setPen(G.QColor(theme.MUTED))
        for i,n in enumerate((1,128,256,384,512)):
            x=1+w*(n-1)/511
            rect=C.QRectF(max(0,min(self.width()-35,x-17)),19,35,14)
            align=Qt.AlignmentFlag.AlignLeft if i==0 else Qt.AlignmentFlag.AlignRight if i==4 else Qt.AlignmentFlag.AlignHCenter
            p.drawText(rect,int(align|Qt.AlignmentFlag.AlignVCenter),str(n))
        p.end()


class DMXOverview(W.QWidget):
    def __init__(self,parent,refs):
        super().__init__(parent)
        self.draft=None
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Preferred)
        layout=W.QVBoxLayout(self);layout.setContentsMargins(12,9,12,9);layout.setSpacing(4)
        self.title=OverviewLabel(self,19,bold=True);layout.addWidget(self.title)
        self.model=OverviewLabel(self,12,theme.MUTED);layout.addWidget(self.model)
        metrics=W.QHBoxLayout();metrics.setContentsMargins(0,3,0,0);metrics.setSpacing(8)
        self.metrics=[]
        for label in ('UNIVERS','DMX-ADRESSER','KANALER'):
            box=W.QFrame(self)
            box.setStyleSheet(f'QFrame {{background:{theme.CANVAS};border-radius:5px;}}')
            box.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
            column=W.QVBoxLayout(box);column.setContentsMargins(9,4,9,4);column.setSpacing(0)
            caption=OverviewLabel(box,10,theme.MUTED,True);caption.value(label);column.addWidget(caption)
            val=OverviewLabel(box,18,bold=True);column.addWidget(val);self.metrics.append(val)
            metrics.addWidget(box,1 if label!='DMX-ADRESSER' else 2)
        layout.addLayout(metrics)
        self.bar=AddressStrip(self);layout.addWidget(self.bar)
        legend=W.QHBoxLayout();legend.setSpacing(9)
        for label,color in (('Valgt armatur',theme.ACCENT),('Andre armaturer',theme.DMX_FREE),('Overlapp',theme.DANGER_TEXT)):
            key=W.QHBoxLayout();key.setSpacing(4)
            swatch=W.QLabel(self);swatch.setFixedSize(9,9)
            swatch.setStyleSheet(f'background:{color};border-radius:2px;')
            key.addWidget(swatch)
            caption=OverviewLabel(self,11,theme.MUTED);caption.value(label)
            key.addWidget(caption,1);legend.addLayout(key,1)
        layout.addLayout(legend)
        self.status=OverviewLabel(self,12,bold=True);layout.addWidget(self.status)
        footer=W.QHBoxLayout();footer.setSpacing(8)
        self.usage=OverviewLabel(self,12,theme.MUTED);self.usage.value(f'Scener: {refs[0]} · Makroer: {refs[1]}');footer.addWidget(self.usage,1)
        self.toggle=W.QPushButton('Vis kanaloversikt ▾',self);self.toggle.setCheckable(True)
        self.toggle.setMinimumHeight(28);footer.addWidget(self.toggle)
        layout.addLayout(footer)
        self.table=W.QTreeWidget(self);self.table.setColumnCount(4)
        self.table.setHeaderLabels(['Kanal','DMX','Kanalnavn','Type'])
        self.table.setRootIsDecorated(False);self.table.setUniformRowHeights(True)
        self.table.setAlternatingRowColors(True);self.table.setSelectionMode(W.QAbstractItemView.SelectionMode.NoSelection)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header=self.table.header()
        for i in (0,1):header.setSectionResizeMode(i,W.QHeaderView.ResizeMode.Fixed);header.resizeSection(i,58)
        for i in (2,3):header.setSectionResizeMode(i,W.QHeaderView.ResizeMode.Stretch)
        self.table.setFixedHeight(156);layout.addWidget(self.table);self.table.hide()
        self.toggle.toggled.connect(self.show_channels)

    def show_channels(self,show):
        self.toggle.setText('Skjul kanaloversikt ▴' if show else 'Vis kanaloversikt ▾')
        if show:self.fill_table()
        self.table.setVisible(show)

    def fill_table(self):
        self.table.clear()
        if self.draft is None:return
        conflicts=set(self.draft['conflicts'])
        for j,addr,name,role in self.draft['rows']:
            item=W.QTreeWidgetItem([str(j),f'{addr:03}' if addr is not None and 1<=addr<=512 else '–',name,role])
            for k in range(4):item.setToolTip(k,item.text(k))
            if addr in conflicts or (addr is not None and not 1<=addr<=512):
                item.setForeground(1,G.QBrush(G.QColor(theme.DANGER_TEXT)))
            self.table.addTopLevelItem(item)

    def update_draft(self,draft):
        if draft==self.draft:return
        old=self.draft;self.draft=draft
        self.title.value(draft['name']);self.model.value(draft['model']+' · DMX')
        u,a,end=draft['universe'],draft['start'],draft['end']
        for widget,text in zip(self.metrics,(str(u) if u else '–',dmx_address_range(a,end) if end is not None else '–',str(draft['count']))):
            widget.value(text)
        self.bar.set_slots(draft['slots'])
        self.status.set_color(theme.SUCCESS_TEXT if draft['valid'] else theme.DANGER_TEXT)
        self.status.value(('● ' if draft['valid'] else '⚠ ')+draft['message'])
        if self.toggle.isChecked() and (old is None or (draft['rows'],draft['conflicts'])!=(old['rows'],old['conflicts'])):
            self.fill_table()


class WLEDOverview(W.QWidget):
    def __init__(self,parent,refs):
        super().__init__(parent)
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Preferred)
        layout=W.QVBoxLayout(self);layout.setContentsMargins(12,10,12,10);layout.setSpacing(2)
        self.title=OverviewLabel(self,19,bold=True);layout.addWidget(self.title)
        self.address=OverviewLabel(self,13,theme.TEXT);layout.addWidget(self.address)
        self.mac=OverviewLabel(self,12,theme.MUTED);layout.addWidget(self.mac)
        self.status=OverviewLabel(self,13,bold=True);layout.addWidget(self.status)
        self.segments=OverviewLabel(self,12,theme.MUTED);layout.addWidget(self.segments)
        self.refs=OverviewLabel(self,12,theme.MUTED);self.refs.value(f'Scener: {refs[0]} · Makroer: {refs[1]}');layout.addWidget(self.refs)

    def set_details(self,name,host,mac,saved,info):
        self.title.value(name.strip() or 'Ny WLED-armatur')
        try:address=normalize_host(host)
        except (ValueError,TypeError):address=None
        try:expected=normalize_mac(mac) if mac.strip() else None
        except (ValueError,TypeError):expected='invalid'
        self.address.value('WLED · '+(address or 'Oppgi IP-adresse / vertsnavn'))
        self.mac.value('MAC: '+('Ugyldig' if expected=='invalid' else format_mac(expected)))
        same=bool(saved and address==saved.get('host') and expected==saved.get('mac'))
        if not same:
            state='Ny konfigurasjon · ikke verifisert' if saved else 'Ikke lagret · ingen tilkobling ennå'
            color=theme.WARNING_TEXT
            segments='Segmenter: –'
        else:
            verified=bool(expected and info.get('identity')=='verified' and info.get('online'))
            state='Lagret enhet · '+info.get('message','Venter på status')
            color=theme.SUCCESS_TEXT if verified else theme.DANGER_TEXT if info.get('identity') in ('mismatch','no_mac') else theme.WARNING_TEXT
            segs=(info.get('state') or {}).get('seg',[]) if verified else []
            names=info.get('segment_names') or {}
            segments=f'Segmenter: {len(segs)}' if verified else 'Segmenter: –'
            if segs:segments+=' · '+', '.join(names.get(str(s['id'])) or f"Segment {s['id']}" for s in segs)
        self.status.set_color(color);self.status.value(state);self.segments.value(segments)


def host_overview(parent,widget_type,refs):
    host=q.Frame(parent,fg_color=theme.PANEL,corner_radius=12,border_width=1,border_color=theme.BORDER)
    host.pack(fill='x',padx=8,pady=(2,10))
    widget=widget_type(host,refs);host.layout().addWidget(widget,0,0)
    return widget
