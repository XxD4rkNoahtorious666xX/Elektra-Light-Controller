"""Native PySide6 widgets and layout helpers used by the migrated ELC pages.

The helpers deliberately retain the old pages' compact declarative layout
syntax, but there is no Tk interpreter: all widgets, drawing, events, dialogs
and timers are implemented by Qt.  New pages can use Qt widgets directly.
"""
from __future__ import annotations

import theme

import itertools
from types import SimpleNamespace
import shiboken6
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtCore import Qt

BG = theme.BACKGROUND
PANEL = theme.PANEL
TEXT = theme.TEXT
MUTED = theme.MUTED
STYLE = theme.css("""
QWidget { color:${TEXT}; }
QWidget[elcWindow="true"] { background:${BACKGROUND}; }
QPushButton { background:${BUTTON}; border:1px solid ${BUTTON_BORDER}; border-radius:6px; padding:6px 10px; color:${TEXT}; }
QPushButton:hover { background:${BUTTON_HOVER}; }
QPushButton:pressed { background:${BUTTON_PRESSED}; }
QPushButton:disabled { background:${DISABLED_BG}; color:${DISABLED_TEXT}; border-color:${DISABLED_BORDER}; }
QPushButton:focus-visible, QLineEdit:focus, QComboBox:focus { border:1px solid ${FOCUS}; }
QComboBox,QLineEdit { background:${INPUT}; border:1px solid ${BORDER}; border-radius:5px; padding:5px 8px; selection-background-color:${HIGHLIGHT}; }
QComboBox::drop-down { width:24px; border:0; }
QComboBox QAbstractItemView { background:${PANEL}; selection-background-color:${NAV_BUTTON}; color:${TEXT}; }
QCheckBox { spacing:8px; }
QCheckBox::indicator { width:17px; height:17px; border:1px solid ${CHECK_BORDER}; border-radius:3px; background:${PLOT_BACKGROUND}; }
QCheckBox::indicator:checked { background:${CHECKED}; border:2px solid ${CHECKED_BORDER}; }
QSlider::groove:horizontal { height:5px; border-radius:2px; background:${BORDER}; }
QSlider::handle:horizontal { background:${ACCENT}; width:15px; margin:-5px 0; border-radius:7px; }
QSlider::sub-page:horizontal { background:${SLIDER_TRACK}; border-radius:2px; }
QScrollArea { border:0; background:transparent; }
QScrollBar:vertical { width:11px; background:${SCROLL_BACKGROUND}; margin:0; }
QScrollBar:horizontal { height:11px; background:${SCROLL_BACKGROUND}; margin:0; }
QScrollBar::handle { background:${SCROLL_HANDLE}; border-radius:5px; min-height:22px; min-width:22px; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QTreeWidget { background:${PANEL}; border:1px solid ${BORDER}; alternate-background-color:${TABLE_ALT}; }
QTreeWidget::item:selected { background:${HIGHLIGHT}; color:${HIGHLIGHT_TEXT}; }
QHeaderView::section { background:${TABLE_HEADER}; color:${TEXT}; padding:5px; border:0; }
QProgressBar { background:${PROGRESS_BG}; border:0; border-radius:3px; }
QProgressBar::chunk { background:${SUCCESS_TEXT}; border-radius:3px; }
QDialog, QMessageBox, QColorDialog, QInputDialog, QFileDialog { background:${DIALOG}; }
""")

class ColorError(ValueError):
    pass


def apply_theme(app: W.QApplication):
    app.setStyle("Fusion")
    base=G.QFont("Segoe UI"); base.setPixelSize(13); app.setFont(base)
    pal=G.QPalette()
    for role,color in [(G.QPalette.ColorRole.Window,BG),(G.QPalette.ColorRole.WindowText,TEXT),
                       (G.QPalette.ColorRole.Base,theme.INPUT),(G.QPalette.ColorRole.AlternateBase,PANEL),
                       (G.QPalette.ColorRole.Text,TEXT),(G.QPalette.ColorRole.Button,theme.BUTTON),
                       (G.QPalette.ColorRole.ButtonText,TEXT),(G.QPalette.ColorRole.Highlight,theme.HIGHLIGHT),
                       (G.QPalette.ColorRole.HighlightedText,theme.HIGHLIGHT_TEXT),(G.QPalette.ColorRole.ToolTipBase,PANEL),
                       (G.QPalette.ColorRole.ToolTipText,TEXT),(G.QPalette.ColorRole.PlaceholderText,theme.MUTED),(G.QPalette.ColorRole.Light,theme.BORDER),(G.QPalette.ColorRole.Mid,theme.BUTTON),(G.QPalette.ColorRole.Dark,theme.BACKGROUND)]:
        pal.setColor(role,G.QColor(color))
    app.setPalette(pal)
    app.setStyleSheet(STYLE)


def _valid(w):
    return w is not None and shiboken6.isValid(w) and not getattr(w,"_dead",False)


def _color(value,default=None):
    if isinstance(value,(tuple,list)): value=value[-1]
    if value is None: return default
    if value in ("transparent",""): return "transparent"
    if value=="gray90": return theme.TEXT
    if value=="gray10": return theme.BACKGROUND
    c=G.QColor(str(value))
    return c.name() if c.isValid() else default


def _font(value):
    f=G.QFont(str(value[0])); f.setPixelSize(max(1,int(value[1])))
    if len(value)>2:
        f.setBold("bold" in str(value[2]))
        f.setItalic("italic" in str(value[2]))
    return f


def _padding(value):
    if isinstance(value,(tuple,list)): return tuple(int(x) for x in value[:2])
    return int(value or 0),int(value or 0)


def _align(anchor="", *, full_x=False, full_y=False):
    anchor=str(anchor).lower()
    a=Qt.AlignmentFlag(0)
    if not full_x:
        a|=Qt.AlignmentFlag.AlignLeft if "w" in anchor else Qt.AlignmentFlag.AlignRight if "e" in anchor else Qt.AlignmentFlag.AlignHCenter
    if not full_y:
        a|=Qt.AlignmentFlag.AlignTop if "n" in anchor else Qt.AlignmentFlag.AlignBottom if "s" in anchor else Qt.AlignmentFlag.AlignVCenter
    return a


class _Layout:
    """Pack/grid-style layout descriptions -> a native QGridLayout.

    Child positions are coalesced within an event-loop turn.  Layout spacers
    never become logical children of page widgets, and hidden cached panels
    keep their controls and signal connections.
    """
    def __init__(self, owner, content):
        self.owner=owner
        self.content=content
        self.grid=W.QGridLayout(content)
        self.grid.setContentsMargins(0,0,0,0)
        self.grid.setHorizontalSpacing(0); self.grid.setVerticalSpacing(0)
        self.items=[]
        self.weights={}
        self.pending=False
        self.previous_rows=self.previous_cols=0

    def schedule(self):
        if not self.pending and _valid(self.owner):
            self.pending=True
            C.QTimer.singleShot(0,self.refresh)

    def place(self,w,mode,options):
        if not _valid(w): return
        old=getattr(w,"_layout_options",None)
        if w._manager==mode and old==options and w in self.items: return
        if w in self.items: self.items.remove(w)
        before=options.get("before")
        if before in self.items: self.items.insert(self.items.index(before),w)
        else: self.items.append(w)
        w._manager=mode; w._layout_options=options
        self.schedule()

    def forget(self,w):
        if w in self.items: self.items.remove(w)
        w._manager=""
        wrapper=getattr(w,"_layout_wrapper",None)
        if _valid(wrapper):
            self.grid.removeWidget(wrapper)
            wrapper.hide()
        if _valid(w): w.hide()
        self.schedule()

    def _wrapper(self,w,full_x,full_y,anchor):
        wrapper=getattr(w,"_layout_wrapper",None)
        if not _valid(wrapper):
            wrapper=W.QWidget(self.content)
            wrapper.setObjectName("elc_layout_slot")
            inner=W.QVBoxLayout(wrapper)
            inner.setSpacing(0)
            inner.addWidget(w)
            w._layout_wrapper=wrapper
        inner=wrapper.layout()
        opts=w._layout_options
        px=_padding(opts.get("padx",0)); py=_padding(opts.get("pady",0))
        inner.setContentsMargins(px[0],py[0],px[1],py[1])
        inner.setAlignment(w,_align(anchor,full_x=full_x,full_y=full_y))
        # Give width/height to the Qt layout, not manually to a canvas.
        wrapper.setSizePolicy(W.QSizePolicy.Policy.Expanding if full_x else W.QSizePolicy.Policy.Preferred,
                              W.QSizePolicy.Policy.Expanding if full_y else W.QSizePolicy.Policy.Preferred)
        if not w.isVisible(): w.show()
        if not wrapper.isVisible(): wrapper.show()
        return wrapper

    def refresh(self):
        self.pending=False
        if not _valid(self.owner) or not shiboken6.isValid(self.content): return
        g=self.grid
        while g.count(): g.takeAt(0)
        for i in range(self.previous_rows): g.setRowStretch(i,0)
        for i in range(self.previous_cols): g.setColumnStretch(i,0)
        items=[w for w in self.items if _valid(w) and w._manager]
        self.items=items[:]
        if not items:
            self.content.updateGeometry()
            return
        if all(w._manager=="grid" for w in items):
            nr=nc=0
            for w in items:
                o=w._layout_options
                sticky=o.get("sticky","")
                r,c=int(o.get("row",0)),int(o.get("column",0))
                rs,cs=int(o.get("rowspan",1)),int(o.get("columnspan",1))
                fx="e" in sticky and "w" in sticky; fy="n" in sticky and "s" in sticky
                wrapper=self._wrapper(w,fx,fy,sticky)
                g.addWidget(wrapper,r,c,rs,cs)
                nr=max(nr,r+rs); nc=max(nc,c+cs)
            for col,weight in self.weights.items(): g.setColumnStretch(col,weight)
            # Keep non-stretching cards at top left.
            if not any(self.weights.values()): g.setColumnStretch(nc,1); nc+=1
            g.setRowStretch(nr,1); nr+=1
        else:
            top=sum(w._layout_options.get("side","top") in ("top","bottom") for w in items)
            sides=len(items)-top
            r0,c0=0,0; r1,c1=top,sides
            exp_rows=[]; exp_cols=[]
            for w in items:
                o=w._layout_options; side=o.get("side","top"); fill=o.get("fill","none")
                fx=fill in ("x","both"); fy=fill in ("y","both")
                anchor=o.get("anchor","")
                wrapper=self._wrapper(w,fx,fy,anchor)
                if side=="top":
                    g.addWidget(wrapper,r0,c0,1,c1-c0+1)
                    if o.get("expand"): exp_rows.append(r0)
                    r0+=1
                elif side=="bottom":
                    g.addWidget(wrapper,r1,c0,1,c1-c0+1)
                    if o.get("expand"): exp_rows.append(r1)
                    r1-=1
                elif side=="left":
                    g.addWidget(wrapper,r0,c0,r1-r0+1,1)
                    if o.get("expand"): exp_cols.append(c0)
                    c0+=1
                else:
                    g.addWidget(wrapper,r0,c1,r1-r0+1,1)
                    if o.get("expand"): exp_cols.append(c1)
                    c1-=1
            for row in exp_rows: g.setRowStretch(row,1)
            for col in exp_cols: g.setColumnStretch(col,1)
            if not exp_rows or sides: g.setRowStretch(r0,1)
            if not exp_cols: g.setColumnStretch(c0,1)
            nr,nc=top+1,sides+1
        self.previous_rows,self.previous_cols=nr,nc
        g.invalidate()
        self.content.updateGeometry()


def _wheel_destination(widget):
    """Return (block value editing, destination) for a wheel receiver.

    Walk actual Qt widget parents, including a spinbox's internal line edit.
    A popup/list/table or scrollbar keeps its own native scrolling. On model
    editor pages raw Qt value controls are protected as well as q.OptionMenu.
    Existing explicit wheel protection also works outside the editor.
    """
    if not isinstance(widget,W.QWidget):
        return False,None
    explicit=False
    value_control=False
    guarded_page=False
    destination=None
    cursor=widget
    while cursor is not None:
        # An open selection list is an actual scroll area, not a value field.
        if isinstance(cursor,(W.QAbstractItemView,W.QScrollBar)):
            return False,None
        guarded_page=guarded_page or getattr(cursor,'_elc_value_wheel_guard',False)
        explicit=explicit or getattr(cursor,'_no_wheel',False)
        value_control=value_control or isinstance(cursor,(W.QComboBox,W.QAbstractSpinBox,W.QSlider,W.QDial,W.QLineEdit))
        if isinstance(cursor,W.QScrollArea) and destination is None:
            destination=cursor
        if destination is None:
            proxy=cursor.graphicsProxyWidget()
            if proxy is not None and proxy.scene() is not None:
                destination=next((view for view in proxy.scene().views()
                                  if getattr(view,'_elc_control_canvas',False)),None)
        # Never route input from a separate dialog/popup back to the editor.
        if cursor.isWindow():break
        cursor=cursor.parentWidget()
    return explicit or (guarded_page and value_control),destination


def _route_value_wheel(widget,event):
    protected,target=_wheel_destination(widget)
    if not protected:return False
    if target is not None:
        # Set scroll bars directly, so neither a native spinbox nor a graphics
        # proxy can receive the wheel a second time. Pixel deltas support
        # trackpads; accumulate sub-step angle deltas instead of dropping them.
        pixels=event.pixelDelta()
        angles=event.angleDelta()
        if not pixels.isNull():
            deltas=(pixels.x(),pixels.y())
            target._elc_wheel_remainder=(0.,0.)
        else:
            deltas=(angles.x(),angles.y())
        remainder=list(getattr(target,'_elc_wheel_remainder',(0.,0.)))
        bars=(target.horizontalScrollBar(),target.verticalScrollBar())
        for axis,bar in enumerate(bars):
            if not deltas[axis]:continue
            if not pixels.isNull():
                delta=float(deltas[axis])
            else:
                delta=deltas[axis]/120*bar.singleStep()*3+remainder[axis]
            step=int(delta)
            remainder[axis]=delta-step
            bar.setValue(bar.value()-step)
        target._elc_wheel_remainder=tuple(remainder)
    event.accept()
    return True


class _Router(C.QObject):
    """Native event filter for page hotkeys, Flash and curve dragging."""
    def __init__(self,app):
        super().__init__(app)
        self.root=None
        app.installEventFilter(self)
    def eventFilter(self,obj,event):
        ty=event.type(); E=C.QEvent.Type
        root=self.root
        if ty==E.ApplicationDeactivate and _valid(root):
            root.release_flashes(include_api=False)
            return False
        key=""; local=[]
        if ty==E.Resize:
            if getattr(obj,"_bindings",{}).get("<Configure>"):
                if not getattr(obj,"_resize_pending",False):
                    obj._resize_pending=True
                    def resized(target=obj):
                        if not _valid(target): return
                        target._resize_pending=False
                        e=SimpleNamespace(widget=target,width=target.width(),height=target.height())
                        for cb in list(target._bindings.get("<Configure>",[])): cb(e)
                    C.QTimer.singleShot(0,resized)
            return False
        elif ty==E.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton: local=["<ButtonPress-1>","<Button-1>"]
        elif ty==E.MouseButtonRelease and event.button()==Qt.MouseButton.LeftButton: local=["<ButtonRelease-1>"]
        elif ty==E.MouseMove and event.buttons()&Qt.MouseButton.LeftButton: local=["<B1-Motion>"]
        elif ty==E.KeyPress:
            key=chr(event.key()) if int(Qt.Key.Key_0)<=event.key()<=int(Qt.Key.Key_9) else event.text() or str(event.key())
            if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter): local=["<Return>"]
            if _valid(root) and not event.isAutoRepeat() and not isinstance(W.QApplication.focusWidget(),(W.QLineEdit,W.QTextEdit,W.QSpinBox,W.QDoubleSpinBox)):
                if root._global_event("<KeyPress>",SimpleNamespace(keysym=key))=="break": return True
        elif ty==E.KeyRelease:
            key=chr(event.key()) if int(Qt.Key.Key_0)<=event.key()<=int(Qt.Key.Key_9) else event.text() or str(event.key()); local=["<KeyRelease>"]
            if _valid(root) and not event.isAutoRepeat(): root._global_event("<KeyRelease>",SimpleNamespace(keysym=key))
        elif ty==E.Wheel:
            return _route_value_wheel(obj,event)
        else: return False
        xy=event.position() if ty in (E.MouseButtonPress,E.MouseButtonRelease,E.MouseMove) else None
        e=SimpleNamespace(widget=obj,keysym=key,x=int(xy.x()) if xy else 0,y=int(xy.y()) if xy else 0,
                          width=obj.width() if isinstance(obj,W.QWidget) else 0,
                          height=obj.height() if isinstance(obj,W.QWidget) else 0)
        stop=False
        if _valid(obj):
            for name in local:
                for cb in list(getattr(obj,"_bindings",{}).get(name,[])):
                    if cb(e)=="break": stop=True
        if ty==E.MouseButtonRelease and _valid(root):
            root._global_event("<ButtonRelease-1>",e)
        return stop


def _router():
    app=W.QApplication.instance()
    if not hasattr(app,"_elc_router"): app._elc_router=_Router(app)
    return app._elc_router


class WidgetOps:
    """Common native-widget operations used by the migrated UI pages."""
    _counter=itertools.count()
    def _init_ops(self,parent,opts=None):
        self._logical_parent=parent
        self._logical_children=[]
        self._dead=False
        self._manager=""
        self._layout_options={}
        self._layout_wrapper=None
        self._bindings={}
        self._tags=()
        self._options={}
        self._command=None
        self.setObjectName("elc_"+str(next(self._counter)))
        if parent is not None:
            parent._logical_children.append(self)
            self.hide()  # Unpacked native widgets must remain hidden.
        self.configure(**(opts or {}))

    def configure(self,**options):
        options=dict(options)
        if "bg" in options: options["fg_color"]=options.pop("bg")
        if "fg" in options: options["text_color"]=options.pop("fg")
        changed={k:v for k,v in options.items() if k not in self._options or self._options[k]!=v}
        self._options.update(options)
        if not changed: return
        if "command" in changed: self._command=changed["command"]
        if "state" in changed: self.setEnabled(changed["state"]!="disabled")
        if "width" in changed:
            n=max(1,int(changed["width"]))
            if getattr(self,"_text_units",False): n*=8
            self.setMinimumWidth(n)
        if "height" in changed:
            n=max(1,int(changed["height"]))
            if isinstance(self,Canvas): self.setFixedHeight(n)
            elif isinstance(self,W.QProgressBar): self.setFixedHeight(n)
            else: self.setMinimumHeight(n)
        if "text" in changed and isinstance(self,(W.QLabel,W.QPushButton,W.QCheckBox)):
            self.setText(str(changed["text"]))
        if "font" in changed: self.setFont(_font(changed["font"]))
        if "placeholder_text" in changed and isinstance(self,W.QLineEdit): self.setPlaceholderText(str(changed["placeholder_text"]))
        if "wraplength" in changed and isinstance(self,W.QLabel):
            self.setWordWrap(int(changed["wraplength"])>0)
            # Use the available Qt layout width. A maximum width keeps labels on compact cards.
            self.setMaximumWidth(max(1,int(changed["wraplength"])) if int(changed["wraplength"])>0 else 16777215)
        if "anchor" in changed or "justify" in changed:
            if isinstance(self,W.QLabel):
                raw=self._options.get("anchor","w" if self._options.get("justify")=="left" else "")
                self.setAlignment(_align(raw))
        if "image" in changed and isinstance(self,W.QLabel):
            v=changed["image"]
            if isinstance(v,G.QPixmap): self.setPixmap(v)
            else: self.clear()
        if set(changed)&{"fg_color","text_color","hover_color","border_width","border_color","corner_radius","progress_color","anchor"}:
            self._style()
        if isinstance(self,W.QLabel) and self._options.get("wraplength",0):
            width=int(self._options["wraplength"])
            if width>0:
                fm=self.fontMetrics()
                # Reserve the measured wrapped height without forcing short labels
                # to be the full wrap length.
                rect=fm.boundingRect(C.QRect(0,0,width,10000),int(Qt.TextFlag.TextWordWrap),self.text())
                self.setMinimumWidth(max(1,min(width,max((fm.horizontalAdvance(line) for line in self.text().splitlines()),default=0)+2)))
                self.setMinimumHeight(max(int(self._options.get("height",0)),rect.height()+4))
        self.updateGeometry()

    def _style(self):
        opts=self._options
        sel="#"+self.objectName()
        rules=[]; props=[]
        bg=_color(opts.get("fg_color"))
        fg=_color(opts.get("text_color"))
        if bg is not None: props.append("background-color:"+bg)
        if fg is None and isinstance(self,W.QPushButton) and bg not in (None,"transparent"):
            if bg in (theme.SUCCESS.lower(),theme.DANGER.lower(),theme.WARNING.lower()):
                fg=theme.ON_COLOR
            elif bg not in (theme.BUTTON.lower(),theme.NAV_BUTTON.lower(),theme.PANEL.lower(),theme.PANEL_ALT.lower()):
                # Stored custom colors belong to the project, not the theme.
                # Select a contrasting text color without altering the background.
                c=G.QColor(bg)
                fg=theme.ON_LIGHT if .299*c.red()+.587*c.green()+.114*c.blue()>160 else theme.ON_COLOR
        if fg is not None: props.append("color:"+fg)
        if "border_color" in opts or "border_width" in opts:
            props.append(f"border:{int(opts.get('border_width',1))}px solid {_color(opts.get('border_color'),theme.BORDER)}")
        if "corner_radius" in opts: props.append(f"border-radius:{int(opts['corner_radius'])}px")
        if isinstance(self,W.QPushButton) and opts.get("anchor")=="w": props.append("text-align:left")
        if props: rules.append(sel+"{"+';'.join(props)+";}")
        if isinstance(self,W.QPushButton):
            hover=_color(opts.get("hover_color"))
            if hover: rules.append(sel+":hover{background-color:"+hover+";}")
            rules.append(sel+theme.css(":disabled{background:${DISABLED_BG};color:${DISABLED_TEXT};border-color:${DISABLED_BORDER};}"))
        if isinstance(self,W.QProgressBar):
            progress=_color(opts.get("progress_color"))
            if progress: rules.append(sel+"::chunk{background:"+progress+";border-radius:3px;}")
        self.setStyleSheet("".join(rules))

    def cget(self,key): return self._options.get(key)
    def pack(self,**opts): self._logical_parent._elc_layout.place(self,"pack",opts)
    def grid(self,**opts): self._logical_parent._elc_layout.place(self,"grid",opts)
    def pack_forget(self):
        if _valid(self) and self._logical_parent is not None: self._logical_parent._elc_layout.forget(self)
    grid_remove=pack_forget
    def grid_columnconfigure(self,column,weight=0,**kw):
        self._elc_layout.weights[int(column)]=int(weight)
        self._elc_layout.schedule()
    def winfo_children(self): return [w for w in self._logical_children if _valid(w)]
    def winfo_exists(self): return _valid(self)
    def winfo_manager(self): return self._manager if _valid(self) else ""
    def winfo_width(self): return self.width() if _valid(self) else 1
    def winfo_height(self): return self.height() if _valid(self) else 1
    def bind(self,name,callback,add=None):
        if add=="+": self._bindings.setdefault(name,[]).append(callback)
        else: self._bindings[name]=[callback]
        _router()
    def bindtags(self,value=None):
        if value is None: return self._tags
        self._tags=tuple(value)
        self._no_wheel="ElektraSliderWheel" in self._tags
    def focus_set(self): self.setFocus()
    def destroy(self):
        if not _valid(self): return
        for child in self.winfo_children(): child.destroy()
        parent=self._logical_parent
        wrapper=self._layout_wrapper
        if parent is not None and _valid(parent):
            parent._elc_layout.forget(self)
            if self in parent._logical_children: parent._logical_children.remove(self)
        self._dead=True
        self.hide()
        if _valid(wrapper): wrapper.deleteLater()
        else: self.deleteLater()


def _parent(parent): return None if parent is None else parent._content


class Frame(WidgetOps,W.QFrame):
    def __init__(self,parent=None,**opts):
        W.QFrame.__init__(self,_parent(parent))
        self._content=self
        self._elc_layout=_Layout(self,self)
        self.setSizePolicy(W.QSizePolicy.Policy.Preferred,W.QSizePolicy.Policy.Preferred)
        self._init_ops(parent,opts)


class ScrollFrame(WidgetOps,W.QScrollArea):
    def __init__(self,parent,**opts):
        W.QScrollArea.__init__(self,_parent(parent))
        self._content=W.QWidget()
        self.setWidget(self._content); self.setWidgetResizable(True)
        self.setFrameShape(W.QFrame.Shape.NoFrame)
        self._content.setObjectName("elc_scroll_content"); self._content.setStyleSheet("#elc_scroll_content {background:transparent;}")
        self._elc_layout=_Layout(self,self._content)
        self._parent_frame=self; self._parent_canvas=self
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Expanding)
        self._init_ops(parent,opts)
    def yview_scroll(self,steps,units):
        bar=self.verticalScrollBar()
        bar.setValue(bar.value()+int(steps)*bar.singleStep()*3)


class Window(Frame):
    def __init__(self,parent=None):
        # Top-level owned Qt windows are not packed into their owner's layout.
        super().__init__(None)
        self.setProperty("elcWindow",True)
        self._close_handler=None
        self._global_bindings={}
        if parent is not None:
            self.setParent(parent,Qt.WindowType.Window)
        else: _router().root=self
    def title(self,text): self.setWindowTitle(text)
    def geometry(self,text):
        size=text.split("+")[0].split("x")
        self.resize(int(size[0]),int(size[1]))
    def minsize(self,w,h): self.setMinimumSize(w,h)
    def iconbitmap(self,path):
        from pathlib import Path
        if Path(path).is_file(): self.setWindowIcon(G.QIcon(path))
    def protocol(self,name,callback): self._close_handler=callback
    def closeEvent(self,event):
        if self._dead: event.accept()
        elif self._close_handler:
            event.ignore(); self._close_handler()
        else: event.accept()
    def destroy(self):
        is_main=_router().root is self
        super().destroy()
        if is_main:
            _router().root=None
            W.QApplication.instance().quit()
    def bind_all(self,name,callback,add=None):
        if add=="+": self._global_bindings.setdefault(name,[]).append(callback)
        else: self._global_bindings[name]=[callback]
    def _global_event(self,name,event):
        for cb in list(self._global_bindings.get(name,[])):
            if cb(event)=="break": return "break"
    def bind_class(self,*args): pass  # Wheel handling is now native in _Router.
    def after(self,ms,callback):
        C.QTimer.singleShot(int(ms),lambda:callback() if _valid(self) else None)
    def after_idle(self,callback): self.after(0,callback)
    def focus_get(self): return W.QApplication.focusWidget()
    def focus_displayof(self): return W.QApplication.activeWindow()
    def clipboard_clear(self): W.QApplication.clipboard().clear()
    def clipboard_append(self,text): W.QApplication.clipboard().setText(str(text))
    def winfo_rgb(self,text):
        c=G.QColor(text)
        if not c.isValid(): raise ColorError("Ugyldig farge: "+str(text))
        return tuple(x*257 for x in (c.red(),c.green(),c.blue()))
    def deiconify(self): self.showNormal()
    def lift(self): self.raise_(); self.activateWindow()
    def attributes(self,name,value):
        if name=="-topmost":
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,bool(value)); self.show()


class Label(WidgetOps,W.QLabel):
    def __init__(self,parent,**opts):
        W.QLabel.__init__(self,_parent(parent))
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(W.QSizePolicy.Policy.Preferred,W.QSizePolicy.Policy.Preferred)
        self._init_ops(parent,opts)


class Button(WidgetOps,W.QPushButton):
    def __init__(self,parent,**opts):
        W.QPushButton.__init__(self,_parent(parent))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(30)
        self._init_ops(parent,opts)
        self.clicked.connect(lambda _checked=False:self._command() if self._command else None)


class Entry(WidgetOps,W.QLineEdit):
    def __init__(self,parent,**opts):
        W.QLineEdit.__init__(self,_parent(parent))
        self.setMinimumHeight(28)
        self._init_ops(parent,opts)
    def get(self): return self.text()
    def insert(self,index,value):
        self.setCursorPosition(len(self.text()) if index=="end" else int(index))
        W.QLineEdit.insert(self,str(value))
    def delete(self,start,end=None):
        x=self.text(); a=len(x) if start=="end" else int(start)
        b=len(x) if end=="end" else a+1 if end is None else int(end)
        self.setText(x[:a]+x[b:])


class OptionMenu(WidgetOps,W.QComboBox):
    def __init__(self,parent,**opts):
        W.QComboBox.__init__(self,_parent(parent))
        self.setEditable(True)
        self.lineEdit().setReadOnly(True)
        self.lineEdit().setCursor(Qt.CursorShape.PointingHandCursor)
        self.lineEdit().installEventFilter(self)
        self.lineEdit()._no_wheel=True
        self.setInsertPolicy(W.QComboBox.InsertPolicy.NoInsert)
        self.setMinimumHeight(29)
        self.setSizeAdjustPolicy(W.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(4)
        self._no_wheel=True
        self._init_ops(parent,opts)
        self.activated.connect(lambda _index:self._command(self.get()) if self._command else None)
    def configure(self,**opts):
        values=opts.get("values")
        prior=self.currentText()
        super().configure(**opts)
        if values is not None:
            with C.QSignalBlocker(self):
                self.clear(); self.addItems([str(v) for v in values])
                if prior: self.set(prior)
    def eventFilter(self,obj,event):
        if obj is self.lineEdit() and event.type()==C.QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
            if self.isEnabled(): self.showPopup()
            return True
        return super().eventFilter(obj,event)
    def paintEvent(self,event):
        super().paintEvent(event)
        painter=G.QPainter(self)
        painter.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        painter.setPen(G.QPen(G.QColor(theme.MUTED),1.7,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        x,y=self.width()-13,self.height()/2
        painter.drawPolyline(G.QPolygonF([C.QPointF(x-4,y-2),C.QPointF(x,y+2),C.QPointF(x+4,y-2)]))
        painter.end()
    def get(self): return self.currentText()
    def set(self,value):
        value=str(value)
        with C.QSignalBlocker(self):
            i=self.findText(value)
            if i>=0: self.setCurrentIndex(i)
            else:
                self.setCurrentIndex(-1); self.setEditText(value)


class Segmented(OptionMenu):
    """Native compact selection; keeps the available table modes accessible."""
    pass


class Var:
    def __init__(self,master=None,value=None):
        self._value=value; self._widgets=[]
    def get(self): return self._value
    def set(self,value):
        self._value=value
        for w in self._widgets[:]:
            if not _valid(w): self._widgets.remove(w); continue
            with C.QSignalBlocker(w): w.setChecked(bool(value))

class BoolVar(Var):
    def __init__(self,master=None,value=False): super().__init__(master,bool(value))

class StringVar(Var):
    def __init__(self,master=None,value=""): super().__init__(master,str(value))


class CheckBox(WidgetOps,W.QCheckBox):
    def __init__(self,parent,variable=None,**opts):
        W.QCheckBox.__init__(self,_parent(parent))
        self.variable=variable if variable is not None else BoolVar()
        self._init_ops(parent,opts)
        self.setChecked(bool(self.variable.get()))
        self.variable._widgets.append(self)
        self.clicked.connect(self._clicked)
    def _clicked(self,checked):
        self.variable.set(bool(checked))
        if self._command: self._command()
    def get(self): return int(self.isChecked())


class Slider(WidgetOps,W.QSlider):
    def __init__(self,parent,from_=0,to=100,number_of_steps=None,**opts):
        W.QSlider.__init__(self,Qt.Orientation.Horizontal,_parent(parent))
        self._start=float(from_); self._end=float(to)
        self._steps=max(1,int(number_of_steps or 100))
        self.setRange(0,self._steps)
        self.setSingleStep(1); self.setPageStep(max(1,self._steps//10))
        self._no_wheel=True
        self._init_ops(parent,opts)
        self.valueChanged.connect(lambda _:self._command(self.get()) if self._command else None)
    def get(self): return self._start+(self._end-self._start)*self.value()/self._steps
    def set(self,value):
        with C.QSignalBlocker(self):
            self.setValue(round((float(value)-self._start)/(self._end-self._start)*self._steps) if self._end!=self._start else 0)


class ProgressBar(WidgetOps,W.QProgressBar):
    def __init__(self,parent,**opts):
        W.QProgressBar.__init__(self,_parent(parent))
        self.setRange(0,1000); self.setTextVisible(False)
        self.setValue(0)
        self._init_ops(parent,opts)
    def set(self,value): self.setValue(max(0,min(1000,round(value*1000))))


class Canvas(WidgetOps,W.QWidget):
    """Small retained drawing surface implemented with QPainter.

    Used by the DMX map, motor preview and editable effect curve.
    """
    def __init__(self,parent,**opts):
        W.QWidget.__init__(self,_parent(parent))
        self._shapes={}; self._ids=itertools.count(1)
        self.setMouseTracking(True)
        self._init_ops(parent,opts)
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Fixed)
    def _add(self,kind,args,options):
        ident=next(self._ids); self._shapes[ident]=[kind,tuple(args),options]
        self.update(); return ident
    def create_rectangle(self,*args,**opts): return self._add("rect",args,opts)
    def create_oval(self,*args,**opts): return self._add("oval",args,opts)
    def create_line(self,*args,**opts): return self._add("line",args,opts)
    def create_text(self,*args,**opts): return self._add("text",args,opts)
    def delete(self,which):
        if which=="all": self._shapes.clear()
        elif isinstance(which,int): self._shapes.pop(which,None)
        else:
            for i in list(self._shapes):
                tags=self._shapes[i][2].get("tags",())
                if tags==which or (isinstance(tags,(list,tuple)) and which in tags): self._shapes.pop(i)
        self.update()
    def coords(self,ident,*args):
        if ident in self._shapes: self._shapes[ident][1]=tuple(args); self.update()
    def paintEvent(self,event):
        p=G.QPainter(self)
        p.fillRect(self.rect(),G.QColor(_color(self._options.get("fg_color"),BG)))
        p.setRenderHint(G.QPainter.RenderHint.Antialiasing,True)
        for kind,a,o in self._shapes.values():
            fill=o.get("fill","")
            outline=o.get("outline","")
            width=float(o.get("width",1))
            if kind=="line":
                p.setPen(G.QPen(G.QColor(fill or TEXT),width))
                if len(a)>=4: p.drawPolyline(G.QPolygonF([C.QPointF(float(x),float(y)) for x,y in zip(a[::2],a[1::2])]))
            elif kind in ("rect","oval"):
                p.setPen(G.QPen(G.QColor(outline),width) if outline else Qt.PenStyle.NoPen)
                p.setBrush(G.QBrush(G.QColor(fill)) if fill else Qt.BrushStyle.NoBrush)
                rect=C.QRectF(float(a[0]),float(a[1]),float(a[2]-a[0]),float(a[3]-a[1]))
                if kind=="rect": p.drawRect(rect)
                else: p.drawEllipse(rect)
            else:
                p.setFont(_font(o.get("font",("Segoe UI",10))))
                p.setPen(G.QColor(fill or TEXT))
                text=str(o.get("text","")); fm=p.fontMetrics(); tw=fm.horizontalAdvance(text); th=fm.height()
                anchor=o.get("anchor","")
                x=float(a[0])-(0 if "w" in anchor else tw if "e" in anchor else tw/2)
                y=float(a[1])+(fm.ascent() if "n" in anchor else -fm.descent() if "s" in anchor else (fm.ascent()-fm.descent())/2)
                p.drawText(C.QPointF(x,y),text)
        p.end()


class Tree(WidgetOps,W.QTreeWidget):
    """Native address table with stable row IDs for map selection."""
    def __init__(self,parent,columns,**opts):
        W.QTreeWidget.__init__(self,_parent(parent))
        self._cols=list(columns); self._rows={}; self._tag_styles={}
        self.setColumnCount(len(columns)); self.setHeaderLabels(list(columns))
        self.setRootIsDecorated(False); self.setAlternatingRowColors(True)
        self.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
        self.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
        self.setUniformRowHeights(True)
        self.setMinimumHeight(max(220,int(opts.pop("height",9))*25+24))
        self._init_ops(parent,opts)
        self.itemSelectionChanged.connect(self._selection_changed)
    def _selection_changed(self):
        for fn in self._bindings.get("<<TreeviewSelect>>",[]): fn(None)
    def heading(self,col,text): self.headerItem().setText(self._cols.index(col),text)
    def column(self,col,width=120,minwidth=50,anchor="",stretch=False):
        i=self._cols.index(col)
        self.header().setSectionResizeMode(i,W.QHeaderView.ResizeMode.Stretch if stretch else W.QHeaderView.ResizeMode.Interactive)
        self.setColumnWidth(i,max(width,minwidth))
    def tag_configure(self,tag,**kw): self._tag_styles[tag]=kw
    def insert(self,parent,index,iid,values,tags=()):
        item=W.QTreeWidgetItem([str(v) for v in values]); item.setData(0,Qt.ItemDataRole.UserRole,iid)
        for tag in tags:
            style=self._tag_styles.get(tag,{})
            for i in range(len(values)):
                if "foreground" in style: item.setForeground(i,G.QBrush(G.QColor(style["foreground"])))
                if "background" in style: item.setBackground(i,G.QBrush(G.QColor(style["background"])))
        self._rows[iid]=item; self.addTopLevelItem(item)
    def get_children(self): return tuple(self._rows)
    def delete(self,*ids):
        with C.QSignalBlocker(self):
            if set(ids)==set(self._rows): self.clear(); self._rows.clear(); return
            for iid in ids:
                item=self._rows.pop(iid,None)
                if item is not None: self.takeTopLevelItem(self.indexOfTopLevelItem(item))
    def exists(self,iid): return iid in self._rows
    def selection(self): return tuple(x.data(0,Qt.ItemDataRole.UserRole) for x in self.selectedItems())
    def selection_set(self,iid):
        if iid in self._rows: self.setCurrentItem(self._rows[iid])
    def selection_remove(self,*ids): self.clearSelection()
    def see(self,iid):
        if iid in self._rows: self.scrollToItem(self._rows[iid])


class InputDialog:
    def __init__(self,text,title): self.text=text; self.title=title
    def get_input(self):
        text,ok=W.QInputDialog.getText(W.QApplication.activeWindow(),self.title,self.text)
        return text if ok else None

class _Messages:
    @staticmethod
    def showerror(title,message,parent=None): W.QMessageBox.critical(parent,title,str(message))
    @staticmethod
    def showinfo(title,message,parent=None): W.QMessageBox.information(parent,title,str(message))
    @staticmethod
    def askyesno(title,message,parent=None):
        ans=W.QMessageBox.question(parent,title,str(message),W.QMessageBox.StandardButton.Yes|W.QMessageBox.StandardButton.No,W.QMessageBox.StandardButton.No)
        return ans==W.QMessageBox.StandardButton.Yes
messagebox=_Messages()

class _FileDialog:
    @staticmethod
    def _filters(types):
        return ";;".join(f"{label} ({ext})" for label,ext in types)
    @classmethod
    def asksaveasfilename(cls,parent=None,title="",defaultextension="",initialfile="",filetypes=()):
        filename,_=W.QFileDialog.getSaveFileName(parent,title,initialfile,cls._filters(filetypes))
        from pathlib import Path
        if filename and defaultextension and not Path(filename).suffix: filename+=defaultextension
        return filename
    @classmethod
    def askopenfilename(cls,parent=None,title="",filetypes=()):
        return W.QFileDialog.getOpenFileName(parent,title,"",cls._filters(filetypes))[0]
filedialog=_FileDialog()

class _ColorChooser:
    @staticmethod
    def askcolor(color="#ffffff",parent=None,title="Velg farge"):
        initial=G.QColor(color)
        c=W.QColorDialog.getColor(initial if initial.isValid() else G.QColor("#ffffff"),parent,title)
        if not c.isValid(): return None,None
        return (c.red(),c.green(),c.blue()),c.name()
colorchooser=_ColorChooser()

def pil_to_pixmap(raw):
    image=raw.convert("RGB")
    pixels=image.tobytes()
    qim=G.QImage(pixels,image.width,image.height,image.width*3,G.QImage.Format.Format_RGB888).copy()
    return G.QPixmap.fromImage(qim)
