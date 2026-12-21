"""Inline settings for linking a Strobe DMX channel to a specific dimmer."""
from PySide6 import QtCore as C, QtWidgets as W
from strobe_preview import DEFAULT_MAPPING
import theme

class StrobeMappingEditor(W.QWidget):
    def __init__(self,parent,raw=None):
        super().__init__(parent)
        self.original_target=raw.get('target') if isinstance(raw,dict) else None
        self.initialized=False;self._options=None
        config={**DEFAULT_MAPPING,**(raw if isinstance(raw,dict) else {})}
        layout=W.QVBoxLayout(self);layout.setContentsMargins(10,8,10,8);layout.setSpacing(5)
        title=W.QLabel('Strobe-visualisering');title.setStyleSheet(f'font-weight:600;color:{theme.TEXT};');layout.addWidget(title)
        form=W.QFormLayout();form.setFieldGrowthPolicy(W.QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.target=W.QComboBox(self);self.target.setMinimumHeight(29);self.target.setProperty('strobe_target',True)
        form.addRow('Knytt til dimmer',self.target)
        def integer(key):
            spin=W.QSpinBox(self);spin.setRange(0,255);spin.setValue(int(config[key]));return spin
        def frequency(key):
            spin=W.QDoubleSpinBox(self);spin.setRange(.1,100);spin.setDecimals(1);spin.setSingleStep(.5);spin.setValue(float(config[key]));spin.setSuffix(' Hz');return spin
        self.lo=integer('lo');self.hi=integer('hi')
        self.hz_lo=frequency('hz_lo');self.hz_hi=frequency('hz_hi')
        def pair(a,b):
            box=W.QWidget(self);row=W.QHBoxLayout(box);row.setContentsMargins(0,0,0,0)
            row.addWidget(a,1);row.addWidget(W.QLabel('–'));row.addWidget(b,1);return box
        form.addRow('Aktivt DMX-område',pair(self.lo,self.hi))
        form.addRow('Fart ved fra / til',pair(self.hz_lo,self.hz_hi))
        layout.addLayout(form)
        info=W.QLabel('Utenfor området vises kontinuerlig lys. Følger dimmerverdien. Høyreklikk på armaturens forhåndsvisning for rask strobevisning.');info.setWordWrap(True);info.setStyleSheet(f'color:{theme.MUTED};')
        layout.addWidget(info)
        self.target.currentIndexChanged.connect(self.refresh_enabled)
        self.refresh_enabled()
    def refresh_enabled(self,*_):
        enabled=self.target.currentData() is not None
        for spin in (self.lo,self.hi,self.hz_lo,self.hz_hi):spin.setEnabled(enabled)
    def sync(self,options):
        # Stable row tokens maintain the selected dimmer across insertion,
        # renaming and reordering. Saved channel numbers resolve on first load.
        options=tuple(options)
        if self.initialized and options==self._options:return
        selected=self.target.currentData() if self.initialized else None
        if not self.initialized:
            if self.original_target=='all':selected='all'
            elif type(self.original_target) is int:
                selected=next((token for token,original,_ in options if original==self.original_target),None)
        with C.QSignalBlocker(self.target):
            self.target.clear();self.target.addItem('Ingen kobling',None)
            if options:self.target.addItem('Alle dimmere','all')
            for token,_,label in options:self.target.addItem(label,token)
            found=self.target.findData(selected)
            self.target.setCurrentIndex(max(0,found))
        self._options=options;self.initialized=True;self.refresh_enabled()
    def mapping(self,index_by_token):
        target=self.target.currentData()
        if target is None:return None
        if target!='all':
            if target not in index_by_token:raise ValueError('Velg en eksisterende Dimmer-kanal.')
            target=index_by_token[target]
        return dict(target=target,lo=self.lo.value(),hi=self.hi.value(),hz_lo=self.hz_lo.value(),hz_hi=self.hz_hi.value())
