"""Static, DMX-independent model thumbnail using ELC's real renderer."""
from PySide6 import QtCore as C, QtGui as G
from PySide6.QtCore import Qt
import theme
from ui import widgets as q
from ui.simulator_visual import CardModel
from simulation_library import source_channels


class SimulationThumbnail(q.Frame):
    def __init__(self, parent, profile, height=150):
        super().__init__(parent, fg_color=theme.CANVAS, corner_radius=7,
                         border_width=1, border_color=theme.BORDER)
        self.setFixedHeight(height)
        self.setMinimumWidth(0)
        self.profile = profile
        self.renderer = None
        self.failed = False
        self.setAccessibleName('3D-forhåndsvisning: '+profile['name'])
        self.setToolTip('Statisk forhåndsvisning av 3D-modellen. Ingen DMX-utgang.')

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.renderer is None and not self.failed:
            try:
                self.renderer = CardModel(self.profile, max(source_channels(self.profile), default=0))
            except (ValueError, TypeError, KeyError, OverflowError):
                self.failed = True
        painter = G.QPainter(self)
        try:
            area = C.QRectF(self.rect()).adjusted(5,5,-5,-5)
            if area.width() <= 1 or area.height() <= 1:
                return
            if self.renderer is not None and not self.failed:
                try:
                    # No live sampling, animation, Art-Net or frame output.
                    self.renderer.draw(painter, area)
                except (ValueError, TypeError, KeyError, OverflowError, RuntimeError):
                    self.failed = True
            if self.failed:
                painter.setPen(G.QColor(theme.MUTED))
                painter.drawText(area, Qt.AlignmentFlag.AlignCenter, 'Kunne ikke vise 3D-modellen')
        finally:
            painter.end()
