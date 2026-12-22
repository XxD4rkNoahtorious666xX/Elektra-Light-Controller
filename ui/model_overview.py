"""Read-only, live draft summary for the fixture model editor."""
from collections import Counter
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt
from core import category, channel_name, dmx_address_range
from ui.fixture_overview import OverviewLabel
import theme


CATEGORIES=('Bevegelse','Lys','Ingen')

def category_colors():
    return {'Bevegelse':theme.ACCENT,'Lys':theme.SUCCESS_TEXT,'Ingen':theme.DMX_FREE}


def model_usage(data,old):
    """Count distinct saved items referring to fixtures using the saved model."""
    fixtures=tuple(f for f in data.get('fixtures',[]) if old is not None and f['model']==old)
    ids={f['id'] for f in fixtures}
    effects=tuple(e for e in data.get('effects',{}).values() if old is not None and e.get('model_name')==old)
    return dict(fixtures=fixtures,
                scenes=sum(bool(ids.intersection(s)) for s in data.get('scenes',{}).values()),
                macros=sum(bool(ids.intersection(m.get('targets',{}))) for m in data.get('presets',{}).values()),
                effects=len(effects))


def placement_preview(data, old, count):
    """Compare proposed model length against the saved fixture patch."""
    patches=[]
    for index,f in enumerate(data.get('fixtures',[])):
        affected=old is not None and f['model']==old
        n=count if affected else len(data['models'].get(f['model'],[]))
        patches.append((index,f,affected,f['address'],f['address']+n-1))
    results=[]
    for index,f,affected,start,end in patches:
        if not affected:continue
        overlaps=tuple(other['name'] for j,other,_,a,b in patches
                       if j!=index and other['universe']==f['universe'] and max(start,a)<=min(end,b))
        if not 1<=f['universe']<=8 or not 1<=start<=end<=512:
            status='Utenfor DMX-området' if count else 'Ingen kanaler'
        elif overlaps:status='Overlapp: '+', '.join(overlaps)
        else:status=''
        results.append((f['name'],f['universe'],dmx_address_range(start,end) if count else '–',status))
    return tuple(results)


def model_draft(data,old,name,channels,order,groups,usage,placements):
    """Summarize only; neither the saved model nor outputs are modified."""
    name=name.strip()
    cats=tuple(category(c) for c in channels)
    count=len(channels)
    previous=data['models'].get(old,[])
    structural=old is not None and (tuple(order)!=tuple(range(len(previous))) or any(
        previous[j]['role']!=c['role'] or category(previous[j])!=category(c)
        for j,c in zip(order,channels) if j is not None))
    problems=tuple(x for x in placements if x[3])
    repeated=[r for r in ('Pan','Pan Fine','Tilt','Tilt Fine') if sum(c['role']==r for c in channels)>1]
    if not name:level,message='warning','Oppgi navn på DMX-profil.'
    elif name!=old and name in data['models']:level,message='error','Navnet på DMX-profilen finnes allerede.'
    elif not 1<=count<=512:level,message='error','DMX-profilen må ha 1–512 kanaler.'
    elif repeated:level,message='error','Maks én kanal per motorfunksjon: '+', '.join(repeated)
    elif problems:
        level,message='error',f'DMX-adresser må kontrolleres: {len(problems)} berørte armaturer. '+problems[0][0]+': '+problems[0][3]
    elif structural:
        level,message='warning','Kanalstruktur endret · kontroller scener, makroer, effekter og DMX-tabell før lagring.'
    else:level,message='ok','Kanalstruktur uendret.' if old is not None else 'Ny DMX-profil · ikke lagret.'
    return dict(name=name or 'Ny DMX-profil', count=count, fixtures=len(usage['fixtures']),
                controls=sum(c['control_count'] for c in channels),groups=groups,
                categories=cats, usage=(usage['scenes'],usage['macros'],usage['effects']),
                rows=tuple((i+1,channel_name(c),c['role'],category(c),c['control_count'])
                           for i,c in enumerate(channels)),
                placements=placements,structural=structural,level=level,message=message)


class ChannelStrip(W.QWidget):
    """Colored channel slots in actual DMX order, not live DMX output."""
    def __init__(self,parent):
        super().__init__(parent)
        self.categories=()
        self.setFixedHeight(20); self.setMinimumWidth(0)
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
        self.setToolTip('Hver del viser en kanal i DMX-rekkefølgen, farget etter valgt effektkategori.')

    def set_categories(self,values):
        if self.categories!=values:
            self.categories=values;self.update()

    def paintEvent(self,event):
        p=G.QPainter(self)
        p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        rect=C.QRectF(1,2,max(1,self.width()-2),16)
        path=G.QPainterPath();path.addRoundedRect(rect,4,4)
        p.fillPath(path,G.QColor(theme.CANVAS));p.setClipPath(path)
        colors=category_colors();n=len(self.categories)
        if n:
            step=rect.width()/n
            for i,cat in enumerate(self.categories):
                p.fillRect(C.QRectF(rect.left()+i*step,rect.top(),max(0.1,step-(1 if step>=6 else 0)),rect.height()),
                           G.QColor(colors.get(cat,theme.DMX_FREE)))
        p.setClipping(False);p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(G.QPen(G.QColor(theme.BORDER),1));p.drawRoundedRect(rect,4,4)
        p.end()


class ModelOverview(W.QWidget):
    channel_requested=C.Signal(int)

    def __init__(self,parent):
        super().__init__(parent)
        self.draft=None
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Preferred)
        layout=W.QVBoxLayout(self);layout.setContentsMargins(12,9,12,9);layout.setSpacing(4)
        self.title=OverviewLabel(self,19,bold=True);layout.addWidget(self.title)
        self.subtitle=OverviewLabel(self,12,theme.MUTED);self.subtitle.value('DMX-profil · kanaloppsett');layout.addWidget(self.subtitle)
        metrics=W.QHBoxLayout();metrics.setContentsMargins(0,3,0,0);metrics.setSpacing(8)
        self.metrics=[]
        for text in ('DMX-KANALER','ARMATURER','KONTROLLER','MENYER'):
            box=W.QFrame(self);box.setStyleSheet(f'QFrame {{background:{theme.CANVAS};border-radius:5px;}}')
            box.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
            column=W.QVBoxLayout(box);column.setContentsMargins(9,4,9,4);column.setSpacing(0)
            caption=OverviewLabel(box,10,theme.MUTED,True);caption.value(text);column.addWidget(caption)
            val=OverviewLabel(box,18,bold=True);column.addWidget(val);self.metrics.append(val);metrics.addWidget(box,1)
        layout.addLayout(metrics)
        self.bar=ChannelStrip(self);layout.addWidget(self.bar)
        legend=W.QHBoxLayout();legend.setSpacing(8);self.legend=[]
        for cat,color in category_colors().items():
            key=W.QHBoxLayout();key.setSpacing(4)
            swatch=W.QLabel(self);swatch.setFixedSize(10,10);swatch.setStyleSheet(f'background:{color};border-radius:2px;')
            key.addWidget(swatch)
            caption=OverviewLabel(self,11,theme.MUTED);key.addWidget(caption,1);self.legend.append(caption)
            legend.addLayout(key,1)
        layout.addLayout(legend)
        self.status=OverviewLabel(self,12,bold=True);layout.addWidget(self.status)
        self.usage=OverviewLabel(self,12,theme.MUTED);layout.addWidget(self.usage)
        actions=W.QHBoxLayout();actions.setSpacing(8)
        self.channel_toggle=W.QPushButton('Vis kanaloversikt ▾',self)
        self.fixture_toggle=W.QPushButton('Vis armaturer ▾',self)
        for button in (self.channel_toggle,self.fixture_toggle):
            button.setCheckable(True);button.setMinimumHeight(28);actions.addWidget(button)
        actions.addStretch(1);layout.addLayout(actions)
        self.channels=self.make_table(['Kanal','Kanalnavn','Type','Effektkategori','Kontroller'],{0:54,4:80})
        layout.addWidget(self.channels)
        self.jump=W.QPushButton('Gå til valgt kanal',self);self.jump.setEnabled(False);layout.addWidget(self.jump);self.jump.hide()
        self.fixtures=self.make_table(['Armatur','Univers','DMX-adresser','Adressekontroll'],{1:64,2:112})
        layout.addWidget(self.fixtures)
        self.channel_toggle.toggled.connect(self.show_channels)
        self.fixture_toggle.toggled.connect(self.show_fixtures)
        self.channels.itemSelectionChanged.connect(lambda:self.jump.setEnabled(bool(self.channels.selectedItems())))
        self.channels.itemDoubleClicked.connect(lambda item,_:self.channel_requested.emit(int(item.text(0))-1))
        self.jump.clicked.connect(self.jump_channel)

    def fit_viewport(self,host,scroll):
        # The existing channel editor can be wider than the viewport. Keep
        # the new summary entirely visible at its left edge even in that case.
        self._host=host;self._viewport=scroll.viewport()
        self._viewport.installEventFilter(self)
        host.setFixedWidth(max(1,self._viewport.width()-16))

    def eventFilter(self,obj,event):
        if obj is getattr(self,'_viewport',None) and event.type()==C.QEvent.Type.Resize:
            self._host.setFixedWidth(max(1,event.size().width()-16))
        return super().eventFilter(obj,event)

    def make_table(self,labels,fixed):
        table=W.QTreeWidget(self)
        table.setColumnCount(len(labels));table.setHeaderLabels(labels)
        table.setRootIsDecorated(False);table.setUniformRowHeights(True)
        table.setAlternatingRowColors(True)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header=table.header()
        for i in range(len(labels)):
            mode=W.QHeaderView.ResizeMode.Fixed if i in fixed else W.QHeaderView.ResizeMode.Stretch
            header.setSectionResizeMode(i,mode)
            if i in fixed:header.resizeSection(i,fixed[i])
        table.setFixedHeight(176)
        table.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed);table.hide()
        return table

    def jump_channel(self):
        item=self.channels.currentItem()
        if item is not None:self.channel_requested.emit(int(item.text(0))-1)

    def show_channels(self,show):
        self.channel_toggle.setText('Skjul kanaloversikt ▴' if show else 'Vis kanaloversikt ▾')
        if show:self.fill_channels()
        self.channels.setVisible(show);self.jump.setVisible(show)

    def show_fixtures(self,show):
        self.fixture_toggle.setText('Skjul armaturer ▴' if show else 'Vis armaturer ▾')
        if show:self.fill_fixtures()
        self.fixtures.setVisible(show)

    def fill_channels(self):
        self.channels.clear()
        if self.draft is None:return
        for i,name,role,cat,count in self.draft['rows']:
            item=W.QTreeWidgetItem([str(i),name,role,cat,str(count)])
            item.setForeground(3,G.QBrush(G.QColor(theme.MUTED if cat=='Ingen' else category_colors().get(cat,theme.MUTED))))
            for j in range(5):item.setToolTip(j,item.text(j))
            self.channels.addTopLevelItem(item)
        self.fit_table(self.channels)

    def fill_fixtures(self):
        self.fixtures.clear()
        if self.draft is None:return
        for name,u,addresses,status in self.draft['placements']:
            item=W.QTreeWidgetItem([name,str(u),addresses,status or 'Ingen overlapp'])
            item.setForeground(3,G.QBrush(G.QColor(theme.DANGER_TEXT if status else theme.SUCCESS_TEXT)))
            for j in range(4):item.setToolTip(j,item.text(j))
            self.fixtures.addTopLevelItem(item)
        if not self.draft['placements']:
            item=W.QTreeWidgetItem(['Ingen armaturer bruker DMX-profilen','','',''])
            self.fixtures.addTopLevelItem(item)
        self.fit_table(self.fixtures)

    @staticmethod
    def fit_table(table):
        row_height=max(22,table.sizeHintForRow(0))
        table.setFixedHeight(min(176,table.header().sizeHint().height()+row_height*max(1,table.topLevelItemCount())+6))

    def update_draft(self,draft):
        if draft==self.draft:return
        prev=self.draft;self.draft=draft
        self.title.value(draft['name'])
        for widget,key in zip(self.metrics,('count','fixtures','controls','groups')):widget.value(draft[key])
        self.bar.set_categories(draft['categories'])
        counts=Counter(draft['categories'])
        for cat,label in zip(CATEGORIES,self.legend):label.value(f'{cat}: {counts[cat]}')
        scenes,macros,effects=draft['usage']
        self.usage.value(f'Scener: {scenes} · Makroer: {macros} · Custom-effekter: {effects}')
        colors={'ok':theme.MUTED,'warning':theme.WARNING_TEXT,'error':theme.DANGER_TEXT}
        self.status.set_color(colors[draft['level']]);self.status.value(draft['message'])
        if self.channel_toggle.isChecked() and (prev is None or prev['rows']!=draft['rows']):
            self.fill_channels()
        if self.fixture_toggle.isChecked() and (prev is None or prev['placements']!=draft['placements']):
            self.fill_fixtures()
