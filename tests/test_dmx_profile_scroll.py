"""Headless regression of actual router functions; optional native Qt test below."""
import ast
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
SOURCE=ROOT/'ui'/'widgets.py'

class Widget:
    def __init__(self,parent=None,*,window=False,proxy=None,**opts):
        self.parent=parent;self.window=window;self.proxy=proxy
        self.__dict__.update(opts)
    def parentWidget(self):return self.parent
    def graphicsProxyWidget(self):return self.proxy
    def isWindow(self):return self.window
class ItemView(Widget):pass
class Combo(Widget):pass
class Spin(Widget):pass
class Slider(Widget):pass
class Dial(Widget):pass
class LineEdit(Widget):pass
class Bar(Widget):
    def __init__(self,parent=None,**kw):
        super().__init__(parent,**kw);self.position=500
    def value(self):return self.position
    def singleStep(self):return 20
    def setValue(self,value):self.position=max(0,min(1000,value))
class View(Widget):
    def __init__(self,parent=None,**kw):
        super().__init__(parent,**kw);self.x=Bar(self);self.y=Bar(self)
    def horizontalScrollBar(self):return self.x
    def verticalScrollBar(self):return self.y
class Scroll(View):pass
class Point:
    def __init__(self,x=0,y=0):self.a=x;self.b=y
    def x(self):return self.a
    def y(self):return self.b
    def isNull(self):return self.a==0 and self.b==0
class Wheel:
    def __init__(self,pixel=(0,0),angle=(0,-120)):
        self.pixel=Point(*pixel);self.angle=Point(*angle);self.accepted=False
    def pixelDelta(self):return self.pixel
    def angleDelta(self):return self.angle
    def accept(self):self.accepted=True

def functions():
    tree=ast.parse(SOURCE.read_text())
    fn=[n for n in tree.body if isinstance(n,ast.FunctionDef)
        and n.name in ('_wheel_destination','_route_value_wheel')]
    ns={'W':SimpleNamespace(QWidget=Widget,QAbstractItemView=ItemView,QScrollBar=Bar,
                            QComboBox=Combo,QAbstractSpinBox=Spin,QSlider=Slider,QDial=Dial,
                            QLineEdit=LineEdit,QScrollArea=Scroll)}
    exec(compile(ast.fix_missing_locations(ast.Module(body=fn,type_ignores=[])),str(SOURCE),'exec'),ns)
    return ns

class ScrollPolicyTests(unittest.TestCase):
    def setUp(self):
        self.f=functions();self.dest=self.f['_wheel_destination'];self.route=self.f['_route_value_wheel']
        self.page=Scroll(_elc_value_wheel_guard=True)
        self.content=Widget(Widget(self.page))
    def test_raw_fields_and_nested_line_edits(self):
        for widget in (Combo(self.content),Spin(self.content),Slider(self.content),Dial(self.content),
                       LineEdit(self.content),LineEdit(Spin(self.content)),LineEdit(Combo(self.content))):
            with self.subTest(widget=type(widget).__name__):
                self.assertEqual(self.dest(widget),(True,self.page))
                old=self.page.y.value()
                event=Wheel()
                self.assertTrue(self.route(widget,event))
                self.assertTrue(event.accepted)
                self.assertEqual(self.page.y.value(),old+60)
    def test_trackpad_pixel_and_horizontal_scroll(self):
        field=Spin(self.content)
        self.route(field,Wheel(pixel=(-13,-21),angle=(0,-120)))
        self.assertEqual(self.page.y.value(),521)
        self.assertEqual(self.page.x.value(),513)
    def test_fractional_wheel_moves_after_accumulation(self):
        for _ in range(4):
            self.route(Spin(self.content),Wheel(angle=(0,-1)))
        self.assertEqual(self.page.y.value(),502)
    def test_nested_scroll_area_inherits_page_guard(self):
        inner=Scroll(self.content)
        child=Spin(Widget(inner))
        self.assertEqual(self.dest(child),(True,inner))
        self.route(child,Wheel())
        self.assertEqual(inner.y.value(),560)
        self.assertEqual(self.page.y.value(),500)
    def test_value_never_changes_when_page_at_end(self):
        self.page.y.setValue(1000)
        event=Wheel();self.assertTrue(self.route(Spin(self.content),event))
        self.assertTrue(event.accepted);self.assertEqual(self.page.y.value(),1000)
    def test_open_list_and_overview_table_keep_native_scrolling(self):
        combo=Combo(self.content)
        for target in [Widget(ItemView(Widget(combo,window=True))),Bar(ItemView(combo)),
                       Widget(ItemView(self.content)),Bar(self.page)]:
            self.assertEqual(self.dest(target),(False,None))
            self.assertFalse(self.route(target,Wheel()))
    def test_nonvalue_controls_and_other_pages_are_not_grabbed(self):
        self.assertFalse(self.route(Widget(self.content),Wheel()))
        page=Scroll()
        self.assertFalse(self.route(Spin(Widget(page)),Wheel()))
        self.assertFalse(self.route(LineEdit(Widget(page)),Wheel()))
        explicit=Combo(Widget(page),_no_wheel=True)
        self.assertTrue(self.route(explicit,Wheel()))
        self.assertEqual(page.y.value(),560)
    def test_separate_dialog_not_routed_to_background_editor(self):
        dialog=Widget(self.content,window=True)
        self.assertEqual(self.dest(Spin(dialog)),(False,None))
    def test_graphics_proxy_preserves_existing_wheel_block(self):
        graphics=View(_elc_control_canvas=True)
        proxy=SimpleNamespace(scene=lambda:SimpleNamespace(views=lambda:[graphics]))
        container=Widget(window=True,proxy=proxy)
        target=Slider(container,_no_wheel=True)
        self.assertEqual(self.dest(target),(True,graphics))
        self.route(target,Wheel())
        self.assertEqual(graphics.y.value(),560)
    def test_scope_is_on_actual_editor_and_router_dispatches(self):
        editor=(ROOT/'ui'/'fixtures.py').read_text()
        self.assertIn('p._elc_value_wheel_guard=True',editor)
        self.assertIn('StrobeMappingEditor(strobe_box',editor)
        self.assertIn('return _route_value_wheel(obj,event)',SOURCE.read_text())
    def test_profile_and_simulation_labels_separated(self):
        editor=(ROOT/'ui'/'fixtures.py').read_text()
        main=(ROOT/'ui'/'main_window.py').read_text()
        transfer=(ROOT/'ui'/'import_export.py').read_text()
        self.assertIn("DMX_PROFILE_NAV = 'DMX-profiler'",main)
        self.assertIn("'Rediger armaturmodell': 'Rediger DMX-profil'",main)
        self.assertIn('PAGE_DISPLAY_NAMES.get(title,title)',main)
        self.assertIn('Tilknyttet 3D-simulering',editor)
        self.assertIn('Rediger DMX-profil',editor)
        self.assertIn('3D-simuleringsbibliotek',transfer)
        self.assertIn('Knytt til DMX-profil',transfer)

# Run real native controls where PySide6 is installed. This test never creates
# a MainWindow, starts a DMX worker or sends packets.
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
try:
    from PySide6 import QtCore as C, QtWidgets as W, QtGui as G
    from PySide6.QtCore import Qt
    from ui import widgets as q
    from ui.strobe_editor import StrobeMappingEditor
    QT_AVAILABLE=True
except ImportError:
    QT_AVAILABLE=False

@unittest.skipUnless(QT_AVAILABLE,'PySide6 ikke installert')
class QtScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])
        cls.router=q._Router(cls.app)
    @classmethod
    def tearDownClass(cls):
        cls.app.removeEventFilter(cls.router)
    def test_real_strobe_fields_and_pointer_over_line_edit(self):
        page=W.QScrollArea()
        page._elc_value_wheel_guard=True
        page.setWidgetResizable(True)
        content=W.QWidget()
        layout=W.QVBoxLayout(content)
        editor=StrobeMappingEditor(content,dict(target='all',lo=10,hi=240,hz_lo=2.,hz_hi=15.))
        editor.sync([('one',0,'1: Dimmer')])
        layout.addWidget(editor)
        layout.addSpacing(1600)
        page.setWidget(content)
        page.resize(650,500);page.show();self.app.processEvents()
        before=(editor.target.currentIndex(),editor.lo.value(),editor.hi.value(),editor.hz_lo.value(),editor.hz_hi.value())
        targets=[editor.target,editor.lo,editor.hi,editor.hz_lo,editor.hz_hi,
                 editor.lo.lineEdit(),editor.hz_hi.lineEdit()]
        try:
            for widget in targets:
                widget.setFocus()
                self.app.processEvents()
                page.verticalScrollBar().setValue(0)
                pos=widget.rect().center()
                event=G.QWheelEvent(C.QPointF(pos),C.QPointF(widget.mapToGlobal(pos)),C.QPoint(),C.QPoint(0,-120),
                                    Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.ScrollUpdate,False)
                W.QApplication.sendEvent(widget,event);self.app.processEvents()
                self.assertGreater(page.verticalScrollBar().value(),0)
                self.assertEqual((editor.target.currentIndex(),editor.lo.value(),editor.hi.value(),
                                  editor.hz_lo.value(),editor.hz_hi.value()),before)
            # Typing and keyboard arrows still modify values intentionally.
            editor.lo.setFocus();editor.lo.stepUp()
            self.assertEqual(editor.lo.value(),before[1]+1)
        finally:
            page.close();page.deleteLater();self.app.processEvents()

if __name__=='__main__':unittest.main()
