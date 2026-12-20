"""Compact, theme-aware UI for the single persisted lighting snapshot."""
from html import escape
import json
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt
from ui import widgets as q
import theme


def read_snapshot(path):
    """Read only the snapshot file; never create or alter lighting state."""
    saved=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(saved,dict) or not isinstance(saved.get('scene'),dict) or not saved['scene']:
        raise ValueError('Ingen gyldige armaturinnstillinger i filen.')
    if any(not isinstance(entry,dict) or not isinstance(entry.get('state'),dict)
           for entry in saved['scene'].values()):
        raise ValueError('Ugyldig lagret armaturinnstilling.')
    return saved


def snapshot_summary(snapshot):
    entries=snapshot['scene'].values()
    wled=sum(e.get('type')=='wled' for e in entries)
    return len(snapshot['scene'])-wled,wled,str(snapshot.get('saved') or 'ukjent tidspunkt')


class CardText(W.QLabel):
    """Elide very long status strings without growing the fixed toolbar."""
    def __init__(self,parent,size=13,bold=False):
        super().__init__(parent)
        self.full=''
        font=G.QFont('Segoe UI');font.setPixelSize(size);font.setBold(bold)
        self.setFont(font)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.fontMetrics().height()+4)
        self.setMinimumWidth(0)

    def update_text(self,text,color,tooltip=None):
        self.full=str(text)
        self.setStyleSheet(f'color:{color};background:transparent;border:0;padding:0;')
        self.setToolTip('<p>'+escape(tooltip or self.full)+'</p>')
        self.setAccessibleName(self.full)
        self.render_text()

    def render_text(self):
        self.setText(self.fontMetrics().elidedText(self.full,Qt.TextElideMode.ElideRight,max(0,self.width()-2)))

    def resizeEvent(self,event):
        super().resizeEvent(event);self.render_text()


def action_icon(kind,color):
    """Native line icon, independent of platform fonts and image assets."""
    size=20
    pm=G.QPixmap(size*2,size*2);pm.setDevicePixelRatio(2);pm.fill(Qt.GlobalColor.transparent)
    p=G.QPainter(pm);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
    p.setPen(G.QPen(G.QColor(color),1.65,Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin))
    if kind=='save':
        path=G.QPainterPath(C.QPointF(3,12));path.lineTo(3,15);path.quadTo(3,17,5,17)
        path.lineTo(15,17);path.quadTo(17,17,17,15);path.lineTo(17,12);p.drawPath(path)
        p.drawLine(C.QPointF(10,2),C.QPointF(10,12))
        p.drawPolyline(G.QPolygonF([C.QPointF(6,8),C.QPointF(10,12),C.QPointF(14,8)]))
    else:
        p.drawArc(C.QRectF(3,3,14,14),140*16,-300*16)
        p.drawPolyline(G.QPolygonF([C.QPointF(3,2),C.QPointF(3,7),C.QPointF(8,7)]))
    p.end()
    return G.QIcon(pm)


class SnapshotCard(q.Frame):
    """One-click save/restore controls with accurate slot and result feedback."""
    def __init__(self,parent,path,save,restore):
        super().__init__(parent,fg_color=theme.PANEL,corner_radius=10,border_width=1,border_color=theme.BORDER)
        self.path=path
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Fixed)
        panel=W.QWidget(self);self.layout().addWidget(panel,0,0)
        layout=W.QVBoxLayout(panel);layout.setContentsMargins(12,8,12,8);layout.setSpacing(3)
        title=CardText(panel,16,True);title.update_text('Hurtiglagring av lysoppsett',theme.TEXT)
        layout.addWidget(title)
        self.help=CardText(panel,13)
        self.help.update_text('Én kopi av lysinnstillingene, ikke en ny scene. Ny lagring erstatter forrige.',theme.MUTED,
                              'Lagrer DMX- og WLED-innstillingene i én fast lagringsplass, ikke som en ny scene. '
                              'Oppsettet beholdes også etter omstart. Takeover og Flash lagres ikke som en del av oppsettet.')
        layout.addWidget(self.help)
        controls=W.QHBoxLayout();controls.setSpacing(8)
        self.save_button=self.button(panel,'Lagre lysoppsettet nå','save',save,theme.SUCCESS,theme.ON_COLOR)
        self.restore_button=self.button(panel,'Gjenopprett lagret lysoppsett','restore',restore,theme.BUTTON,theme.TEXT)
        self.save_button.setToolTip('Lagre lysinnstillingene for DMX- og WLED-armaturene. '
                                    'Dette erstatter forrige hurtiglagring; selve sekvensen er ikke med. '
                                    'Ved takeover lagres det underliggende oppsettet.')
        self.restore_button.setToolTip('Sett lysinnstillingene tilbake til den lagrede hurtiglagringen. '
                                       'En vanlig sekvens stoppes. Flash og takeover overstyrer fortsatt som før.')
        controls.addWidget(self.save_button,1);controls.addWidget(self.restore_button,1);layout.addLayout(controls)
        self.status=CardText(panel,12);layout.addWidget(self.status)
        self.refresh()

    @staticmethod
    def button(parent,text,kind,command,bg,fg):
        btn=W.QPushButton(text,parent)
        btn.setIcon(action_icon(kind,fg));btn.setIconSize(C.QSize(18,18))
        btn.setMinimumHeight(36);btn.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
        btn.setMinimumWidth(0);btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(f'''QPushButton {{
            background:{bg}; color:{fg}; border:1px solid {theme.mix(bg,theme.MUTED,.2)};
            border-radius:6px; font-weight:600; font-size:13px; padding:5px 7px;
        }}
        QPushButton:hover {{background:{theme.mix(bg,theme.ACCENT,.18)};}}
        QPushButton:pressed {{background:{theme.mix(bg,theme.BACKGROUND,.24)};}}
        QPushButton:focus {{border:1px solid {theme.ACCENT};}}
        QPushButton:disabled {{background:{theme.DISABLED_BG}; color:{theme.DISABLED_TEXT}; border:1px solid {theme.DISABLED_BORDER};}}''')
        btn.clicked.connect(command)
        return btn

    def refresh(self):
        try:snapshot=read_snapshot(self.path)
        except FileNotFoundError:
            self.status.update_text('Ingen lagret kopi. Lagre lysoppsettet for å kunne hente det tilbake.',theme.MUTED)
            self.restore_button.setEnabled(False)
        except (ValueError,TypeError,OSError) as e:
            self.status.update_text('Lagret oppsett kan ikke leses. Lagre på nytt for å erstatte det.',theme.WARNING_TEXT,str(e))
            self.restore_button.setEnabled(False)
        else:self.set_snapshot(snapshot)

    def set_snapshot(self,snapshot,action=None,notes=''):
        dmx,wled,date=snapshot_summary(snapshot)
        summary=f'{date}  ·  {dmx} DMX / {wled} WLED'
        self.restore_button.setEnabled(True)
        if action=='save':
            text=('⚠ Lagret med varsel: ' if notes else '✓ Lagret nå: ')+summary
            color=theme.WARNING_TEXT if notes else theme.SUCCESS_TEXT
        elif action=='restore':
            text=('⚠ Gjenopprettet med varsel: ' if notes else '✓ Gjenopprettet fra: ')+summary
            color=theme.WARNING_TEXT if notes else theme.SUCCESS_TEXT
        else:
            text='Sist lagret: '+summary;color=theme.MUTED
        self.status.update_text(text,color,text+(' · '+notes if notes else ''))
