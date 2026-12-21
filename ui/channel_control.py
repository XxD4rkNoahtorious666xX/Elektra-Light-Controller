"""Native channel control workspace. Only explicit user actions write overrides."""
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt
from channel_control_state import catalog,channel_values,filter_channels,manual_counts,FixtureSection,grouped_rows
import theme


SECTION_ROLE=int(Qt.ItemDataRole.UserRole)+1


class ChannelTable(C.QAbstractTableModel):
    HEADERS=('DMX','Kanal','Live','Overstyring')
    def __init__(self,all_channels,parent=None):
        super().__init__(parent);self.rows=();self.visible_channels=();self.values={}
        self.all_channels=all_channels;self.counts={}

    def rowCount(self,parent=C.QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self,parent=C.QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self,section,orientation,role=Qt.ItemDataRole.DisplayRole):
        if orientation==Qt.Orientation.Horizontal and role==Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]

    def channel_at(self,index):
        if not index.isValid() or not 0<=index.row()<len(self.rows):return None
        row=self.rows[index.row()]
        return None if isinstance(row,FixtureSection) else row

    def flags(self,index):
        if not index.isValid():return Qt.ItemFlag.NoItemFlags
        if isinstance(self.rows[index.row()],FixtureSection):return Qt.ItemFlag.ItemIsEnabled
        return Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsSelectable

    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():return None
        r=self.rows[index.row()];col=index.column()
        if isinstance(r,FixtureSection):
            manual=self.counts.get(r.fixture_index,0)
            if role==SECTION_ROLE:return (r.fixture_name,r.detail,manual,r.fixture_index)
            if role==Qt.ItemDataRole.DisplayRole and col==0:return r.fixture_name
            if role==Qt.ItemDataRole.ToolTipRole:
                return f'{r.fixture_name} · {r.detail} · {manual} manuelle overstyringer'
            return None
        live,manual=self.values.get(r.key,(0,None))
        if role==Qt.ItemDataRole.DisplayRole:
            return (r.address_label,r.channel_label,f'{live:03}',
                    'Auto' if manual is None else f'{manual:03} · Manuell')[col]
        if role==Qt.ItemDataRole.UserRole:return (live,manual)
        if role==Qt.ItemDataRole.ToolTipRole:
            return (f'{r.fixture_name} · {r.model}\n{r.address_label} · Kanal {r.index+1}: '
                    f'{r.name} ({r.role})'+(f' · RGBW-gruppe: {r.group}' if r.group else '')+
                    f'\nUtgående DMX: {live}'+(f' · Manuell verdi: {manual}' if manual is not None else ''))
        if role==Qt.ItemDataRole.ForegroundRole:
            if col==3:return G.QBrush(G.QColor(theme.WARNING_TEXT if manual is not None else theme.MUTED))
            if col==0:return G.QBrush(G.QColor(theme.MUTED))
        if role==Qt.ItemDataRole.TextAlignmentRole and col in (0,3):
            return int(Qt.AlignmentFlag.AlignCenter)
        return None

    def set_rows(self,rows):
        if rows==self.visible_channels:return False
        grouped=grouped_rows(self.all_channels,rows)
        self.beginResetModel();self.rows=grouped;self.visible_channels=rows;self.endResetModel();return True

    def set_values(self,values):
        old=self.values;old_counts=self.counts
        self.values=values;self.counts=manual_counts(self.all_channels,values)
        changed=[]
        for i,r in enumerate(self.rows):
            if isinstance(r,FixtureSection):
                if self.counts.get(r.fixture_index,0)!=old_counts.get(r.fixture_index,0):
                    self.dataChanged.emit(self.index(i,0),self.index(i,0),[SECTION_ROLE,Qt.ItemDataRole.ToolTipRole])
            elif old.get(r.key)!=values.get(r.key):changed.append(i)
        if changed:
            self.dataChanged.emit(self.index(changed[0],2),self.index(changed[-1],3),
                                  [Qt.ItemDataRole.DisplayRole,Qt.ItemDataRole.UserRole,
                                   Qt.ItemDataRole.ForegroundRole,Qt.ItemDataRole.ToolTipRole])


class FixtureSectionDelegate(W.QStyledItemDelegate):
    """A full-width, themed card header; channels sit directly below it."""
    def paint(self,painter,option,index):
        section=index.data(SECTION_ROLE)
        if not section:
            super().paint(painter,option,index);return
        name,detail,manual,fixture_index=section
        colors=getattr(theme,'DMX_ADDRESS_COLORS',(theme.ACCENT,))
        accent=G.QColor(colors[fixture_index%len(colors)])
        r=C.QRectF(option.rect).adjusted(3,6,-3,-1)
        painter.save();painter.setRenderHint(G.QPainter.RenderHint.Antialiasing,True)
        painter.fillRect(option.rect,G.QColor(theme.CANVAS))
        painter.setPen(G.QPen(G.QColor(theme.BORDER),1))
        painter.setBrush(G.QColor(theme.PANEL_ALT));painter.drawRoundedRect(r,6,6)
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(accent)
        painter.drawRoundedRect(C.QRectF(r.left()+4,r.top()+5,4,max(1,r.height()-10)),2,2)
        left=r.left()+16
        available=max(1,r.width()-30)
        count=f'{manual} manuell' if manual else ''
        f=G.QFont('Segoe UI');f.setPixelSize(13);f.setBold(True);painter.setFont(f)
        count_width=painter.fontMetrics().horizontalAdvance(count)+14 if count else 0
        title_rect=C.QRectF(left,r.top()+4,max(1,available-count_width),20)
        painter.setPen(G.QColor(theme.TEXT))
        painter.drawText(title_rect,int(Qt.AlignmentFlag.AlignVCenter),painter.fontMetrics().elidedText(name,Qt.TextElideMode.ElideRight,int(title_rect.width())))
        if count:
            painter.setPen(G.QColor(theme.WARNING_TEXT))
            painter.drawText(C.QRectF(r.right()-count_width-8,r.top()+4,count_width,20),int(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignRight),count)
        f.setBold(False);f.setPixelSize(11);painter.setFont(f);painter.setPen(G.QColor(theme.DETAIL_TEXT))
        meta=C.QRectF(left,r.top()+24,available,17)
        painter.drawText(meta,int(Qt.AlignmentFlag.AlignVCenter),painter.fontMetrics().elidedText(detail,Qt.TextElideMode.ElideRight,int(meta.width())))
        painter.restore()


class LiveLevelDelegate(W.QStyledItemDelegate):
    """A compact live meter, separate from the editable override value."""
    def paint(self,painter,option,index):
        opt=W.QStyleOptionViewItem(option);self.initStyleOption(opt,index)
        live,manual=index.data(Qt.ItemDataRole.UserRole) or (0,None)
        opt.text=''
        style=opt.widget.style() if opt.widget is not None else W.QApplication.style()
        style.drawControl(W.QStyle.ControlElement.CE_ItemViewItem,opt,painter,opt.widget)
        r=C.QRectF(option.rect).adjusted(9,7,-7,-7)
        meter=C.QRectF(r.left(),r.center().y()-3,max(0.,r.width()-34),6)
        painter.save();painter.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(G.QColor(theme.BORDER))
        painter.drawRoundedRect(meter,3,3)
        if live:
            painter.setBrush(G.QColor(theme.WARNING_TEXT if manual is not None else theme.ACCENT))
            painter.drawRoundedRect(C.QRectF(meter.left(),meter.top(),meter.width()*live/255,meter.height()),3,3)
        painter.setPen(G.QColor(theme.TEXT))
        f=G.QFont('Consolas');f.setPixelSize(12);f.setBold(True);painter.setFont(f)
        painter.drawText(r,int(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter),f'{live:03}')
        painter.restore()


class FocusSlider(W.QSlider):
    def wheelEvent(self,event):
        # Avoid accidentally writing DMX by scrolling past the editor.
        if self.hasFocus():super().wheelEvent(event)
        else:event.ignore()


class ChannelControlPanel(W.QWidget):
    def __init__(self,parent,controller):
        super().__init__(parent);self.controller=controller
        self.channels=catalog(controller.data)
        self.by_key={row.key:row for row in self.channels}
        self.values={};self.counts={};self.selected=None
        self._dirty=False;self._filtering=False
        self.setObjectName('channelControlPanel')
        self.setStyleSheet(theme.css("""
            QFrame#channelToolbar, QFrame#channelEditor {
                background:${PANEL}; border:1px solid ${BORDER}; border-radius:10px;
            }
            QLabel[muted="true"] { color:${MUTED}; }
            QTableView { background:${CANVAS}; alternate-background-color:${PANEL};
                border:1px solid ${BORDER}; border-radius:6px; gridline-color:${BORDER};
                selection-background-color:${HIGHLIGHT}; selection-color:${TEXT}; }
            QHeaderView::section { background:${TABLE_HEADER}; color:${TEXT};
                border:0; padding:8px 5px; font-weight:600; }
            QSpinBox { background:${INPUT}; color:${TEXT}; border:1px solid ${BORDER};
                border-radius:5px; padding:5px; }
            QPushButton#channelApply { background:${SUCCESS}; color:${ON_COLOR}; font-weight:600; }
            QPushButton#channelApply:disabled { background:${DISABLED_BG}; color:${DISABLED_TEXT}; }
            """))
        root=W.QVBoxLayout(self);root.setContentsMargins(4,0,4,4);root.setSpacing(9)
        toolbar=W.QFrame(self);toolbar.setObjectName('channelToolbar')
        top=W.QVBoxLayout(toolbar);top.setContentsMargins(12,10,12,10);top.setSpacing(8)
        header=W.QHBoxLayout()
        self.summary=W.QLabel();self.summary.setStyleSheet('font-weight:600;')
        header.addWidget(self.summary,1)
        self.global_release=W.QPushButton('Frigi alle');self.global_release.setToolTip('Frigi manuelle kanaler på alle DMX-armaturer, også utenfor filteret.')
        self.global_release.clicked.connect(self.release_all);header.addWidget(self.global_release)
        top.addLayout(header)
        filters=W.QHBoxLayout();filters.setSpacing(7)
        self.universe=W.QComboBox();self.universe.setAccessibleName('Filter: univers')
        self.universe.addItem('Alle univers',None)
        for u in sorted({row.universe for row in self.channels}):self.universe.addItem(f'Univers {u}',u)
        self.fixture=W.QComboBox();self.fixture.setAccessibleName('Filter: armatur')
        self.fixture.setSizeAdjustPolicy(W.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.fixture.setMinimumContentsLength(12)
        self.search=W.QLineEdit();self.search.setClearButtonEnabled(True);self.search.setPlaceholderText('Søk etter armatur, kanal, DMX …')
        self.search.setAccessibleName('Søk i kanaler');self.search.setMinimumWidth(85)
        filters.addWidget(self.universe);filters.addWidget(self.fixture,1);filters.addWidget(self.search,2)
        top.addLayout(filters)
        second=W.QHBoxLayout()
        self.manual_only=W.QCheckBox('Kun manuelt overstyrte');second.addWidget(self.manual_only)
        second.addStretch()
        self.source=W.QLabel('');second.addWidget(self.source)
        top.addLayout(second)
        root.addWidget(toolbar)
        self.table=W.QTableView(self);self.table.setAccessibleName('Live DMX-kanaler')
        self.model=ChannelTable(self.channels,self.table);self.table.setModel(self.model)
        self.table.setItemDelegate(FixtureSectionDelegate(self.table))
        self.table.setItemDelegateForColumn(2,LiveLevelDelegate(self.table))
        self.table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True);self.table.setShowGrid(False)
        self.table.setWordWrap(False);self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setMinimumHeight(120)
        hh=self.table.horizontalHeader();hh.setMinimumSectionSize(62)
        for col in (0,2,3):hh.setSectionResizeMode(col,W.QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1,W.QHeaderView.ResizeMode.Stretch)
        for col,width in ((0,76),(2,142),(3,108)):hh.resizeSection(col,width)
        root.addWidget(self.table,1)
        self.empty=W.QLabel('Ingen kanaler passer filteret.');self.empty.setProperty('muted',True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter);self.empty.hide();root.addWidget(self.empty)

        editor=W.QFrame(self);editor.setObjectName('channelEditor')
        box=W.QVBoxLayout(editor);box.setContentsMargins(13,12,13,12);box.setSpacing(9)
        title_row=W.QHBoxLayout()
        titles=W.QVBoxLayout();titles.setSpacing(2)
        self.selected_title=W.QLabel('Velg en kanal');self.selected_title.setStyleSheet('font-size:16px;font-weight:600;')
        self.selected_title.setWordWrap(True);titles.addWidget(self.selected_title)
        self.selected_meta=W.QLabel('');self.selected_meta.setWordWrap(True);self.selected_meta.setProperty('muted',True);titles.addWidget(self.selected_meta)
        title_row.addLayout(titles,1)
        actual=W.QVBoxLayout();actual.setSpacing(0)
        tag=W.QLabel('Utgående DMX');tag.setProperty('muted',True);tag.setAlignment(Qt.AlignmentFlag.AlignRight);actual.addWidget(tag)
        self.live_value=W.QLabel('—');self.live_value.setStyleSheet('font-size:28px;font-weight:700;font-family:Consolas;');self.live_value.setAlignment(Qt.AlignmentFlag.AlignRight)
        actual.addWidget(self.live_value);title_row.addLayout(actual)
        box.addLayout(title_row)
        self.slider=FocusSlider(Qt.Orientation.Horizontal);self.slider.setRange(0,255);self.slider.setSingleStep(1);self.slider.setPageStep(16)
        self.slider.setAccessibleName('Manuell DMX-fader')
        self.slider.setToolTip('Dra for å overstyre valgt kanal direkte. Velg en kanal uten å endre verdien.')
        self.spin=W.QSpinBox();self.spin.setRange(0,255);self.spin.setKeyboardTracking(False)
        self.spin.setButtonSymbols(W.QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.spin.setFixedWidth(65);self.spin.setAccessibleName('Skriv nøyaktig DMX-verdi')
        self.apply=W.QPushButton('Sett');self.apply.setObjectName('channelApply');self.apply.setToolTip('Overstyr valgt kanal med verdien i feltet.')
        controls=W.QHBoxLayout();controls.addWidget(W.QLabel('0'));controls.addWidget(self.slider,1);controls.addWidget(W.QLabel('255'));controls.addWidget(self.spin);controls.addWidget(self.apply)
        box.addLayout(controls)
        bottom=W.QHBoxLayout()
        self.override_status=W.QLabel('');self.override_status.setProperty('muted',True)
        self.override_status.setWordWrap(True);bottom.addWidget(self.override_status,1)
        self.release=W.QPushButton('Frigi kanal');self.fixture_release=W.QPushButton('Frigi armatur')
        bottom.addWidget(self.release);bottom.addWidget(self.fixture_release);box.addLayout(bottom)
        root.addWidget(editor)
        self.table.selectionModel().currentRowChanged.connect(self._select)
        self.universe.currentIndexChanged.connect(self._universe_changed)
        self.fixture.currentIndexChanged.connect(self._apply_filters)
        self.search.textChanged.connect(self._apply_filters)
        self.manual_only.toggled.connect(self._apply_filters)
        self.slider.valueChanged.connect(self._slide)
        self.spin.valueChanged.connect(self._edit)
        self.spin.lineEdit().textEdited.connect(self._mark_dirty)
        self.spin.lineEdit().returnPressed.connect(self._commit)
        self.apply.clicked.connect(self._commit)
        self.release.clicked.connect(self.release_channel)
        self.fixture_release.clicked.connect(self.release_fixture)
        self._fill_fixtures()
        self.refresh()

    def _can_write(self):
        return bool(self.controller.dev_mode and self.controller.sequence_takeover is None
                    and getattr(self.controller,'current_page','Kanalstyring')=='Kanalstyring')

    def _fill_fixtures(self):
        prev=self.fixture.currentData();u=self.universe.currentData()
        with C.QSignalBlocker(self.fixture):
            self.fixture.clear();self.fixture.addItem('Alle armaturer',None);seen=set()
            for r in self.channels:
                if r.fixture_index in seen or (u is not None and r.universe!=u):continue
                seen.add(r.fixture_index)
                self.fixture.addItem(f'{r.fixture_name} · U{r.universe}:{r.address:03}',r.fixture_index)
            self.fixture.setCurrentIndex(max(0,self.fixture.findData(prev)))

    def _universe_changed(self,*_):
        self._fill_fixtures();self._apply_filters()

    def _apply_filters(self,*_):
        if self._filtering:return
        self._filtering=True
        try:
            self.values=channel_values(self.channels,self.controller.frames,self.controller.states)
            self.model.set_values(self.values)
            rows=filter_channels(self.channels,self.values,self.universe.currentData(),self.fixture.currentData(),
                                 self.search.text(),self.manual_only.isChecked())
            old=self.selected
            if self.model.set_rows(rows):
                self.table.clearSpans()
                first=-1;want=-1
                for n,r in enumerate(self.model.rows):
                    section=isinstance(r,FixtureSection)
                    self.table.setRowHeight(n,52 if section else 34)
                    if section:
                        self.table.setSpan(n,0,1,self.model.columnCount())
                    else:
                        if first<0:first=n
                        if r.key==old:want=n
                if want<0:want=first
                if want>=0:self.table.setCurrentIndex(self.model.index(want,0))
                else:self.table.clearSelection();self.table.setCurrentIndex(C.QModelIndex())
            current=self.model.channel_at(self.table.currentIndex())
            self.selected=current.key if current is not None else None
            if self.selected!=old:self._dirty=False
            self.empty.setVisible(not rows)
            self._sync_editor(force=self.selected!=old)
        finally:self._filtering=False

    def _select(self,current,previous):
        if self._filtering:return
        row=self.model.channel_at(current)
        self.selected=row.key if row is not None else None
        self._dirty=False;self._sync_editor(force=True)

    def _mark_dirty(self,*_):self._dirty=True

    def _edit(self,value):
        self._dirty=True
        with C.QSignalBlocker(self.slider):self.slider.setValue(value)

    def _slide(self,value):
        if self.selected is None or not self._can_write():return
        with C.QSignalBlocker(self.spin):self.spin.setValue(value)
        self._dirty=False;self._write(value)

    def _commit(self,*_):
        if self.selected is None or not self._can_write():return
        self.spin.interpretText()
        self._dirty=False;self._write(self.spin.value())

    def _write(self,value):
        if self.selected is None or not self._can_write():return
        i,j=self.selected
        self.controller.raw_channel(i,j,int(value));self.refresh()

    def release_channel(self,*_):
        if self.selected is None or not self._can_write():return
        self.controller.release_raw(*self.selected);self._dirty=False;self.refresh()

    def release_fixture(self,*_):
        if self.selected is None or not self._can_write():return
        self.controller.release_raw(self.selected[0]);self._dirty=False;self.refresh()

    def release_all(self,*_):
        if not self._can_write():return
        for i in range(len(self.controller.data['fixtures'])):
            self.controller.release_raw(i)
        self._dirty=False;self.refresh()

    def _sync_editor(self,force=False):
        permitted=self._can_write()
        row=self.by_key.get(self.selected)
        if row is None:
            self.selected_title.setText('Velg en kanal');self.selected_meta.clear()
            self.live_value.setText('—');self.override_status.setText('Velg en rad i tabellen.')
            for widget in (self.slider,self.spin,self.apply,self.release,self.fixture_release):widget.setEnabled(False)
            return
        live,manual=self.values.get(row.key,(0,None))
        self.selected_title.setText(row.fixture_name+' · '+row.name)
        self.selected_meta.setText(f'{row.address_label}  /  Kanal {row.index+1}  /  {row.role}'+(f' · {row.group}' if row.group else ''))
        self.live_value.setText(f'{live:03}')
        self.override_status.setText('Automatisk styring' if manual is None else f'Manuell verdi: {manual:03}')
        self.override_status.setStyleSheet(f'color:{theme.MUTED if manual is None else theme.WARNING_TEXT};')
        self.release.setEnabled(permitted and manual is not None)
        self.fixture_release.setEnabled(permitted and self.counts.get(row.fixture_index,0)>0)
        for widget in (self.slider,self.spin,self.apply):widget.setEnabled(permitted)
        if force or (not self._dirty and not self.slider.isSliderDown() and not self.spin.hasFocus() and not self.spin.lineEdit().hasFocus()):
            val=live if manual is None else manual
            with C.QSignalBlocker(self.slider),C.QSignalBlocker(self.spin):
                self.slider.setValue(val);self.spin.setValue(val)

    def refresh(self):
        self.values=channel_values(self.channels,self.controller.frames,self.controller.states)
        self.counts=manual_counts(self.channels,self.values)
        self.model.set_values(self.values)
        if self.manual_only.isChecked() or not self.model.rows:
            self._apply_filters()
        else:self._sync_editor()
        manual=sum(self.counts.values())
        self.summary.setText(f'{len(self.model.visible_channels)} / {len(self.channels)} kanaler  ·  {manual} manuelle')
        self.global_release.setEnabled(self._can_write() and manual>0)
        takeover=self.controller.sequence_takeover is not None
        self.source.setText('Takeover · skrivebeskyttet' if takeover else 'Live DMX')
        self.source.setStyleSheet(f'color:{theme.WARNING_TEXT if takeover else theme.SUCCESS_TEXT};font-weight:600;')
