"""ELC+ | Movinghead – selvstendig posisjonsdemo.

Start: python movinghead_artnet_demo.py
Krever PySide6-Essentials (allerede brukt i ELC+).
Mottar Art-Net via UDP; ingen fysisk DMX-utgang eller ELC-prosjektdata.
3D-geometrien er parametrisk og tegnes med QPainter, uten OpenGL.
"""
from __future__ import annotations

import math
import os
import sys
import time
from dataclasses import dataclass
from artnet import ArtNetReceiver, axis_word, PORT, TIMEOUT

from PySide6 import QtCore as C, QtGui as G, QtWidgets as W

BACKGROUND = "#141619"
PANEL = "#24282e"
INPUT = "#1c2025"
BUTTON = "#343b44"
ACCENT = "#65c9ff"
BORDER = "#46515e"
TEXT = "#edf3fa"
MUTED = "#a5b2c2"

STYLE = """
QWidget { background:#141619; color:#edf3fa; font-family:"Segoe UI",Arial; font-size:13px; }
QFrame[card="true"] { background:#24282e; border:1px solid #39414b; border-radius:10px; }
QFrame[card="true"] QLabel, QFrame[card="true"] QCheckBox { background:transparent; }
QPushButton { background:#343b44; border:1px solid #46515e; border-radius:6px; padding:8px 12px; font-weight:600; }
QPushButton:hover { background:#414e5e; }
QPushButton:checked { background:#235575; border:1px solid #65c9ff; }
QSpinBox,QDoubleSpinBox { background:#1c2025; border:1px solid #46515e; border-radius:5px; padding:5px; }
QSlider::groove:horizontal { height:5px; background:#46515e; border-radius:2px; }
QSlider::sub-page:horizontal { background:#65c9ff; border-radius:2px; }
QSlider::handle:horizontal { width:15px; margin:-5px 0; background:#65c9ff; border-radius:7px; }
QCheckBox { spacing:8px; }
QCheckBox::indicator { width:15px; height:15px; border:1px solid #65717f; border-radius:3px; background:#1c2025; }
QCheckBox::indicator:checked { background:#65c9ff; border:3px solid #286b8f; }
QCheckBox::indicator:hover { border-color:#65c9ff; }
QScrollArea { border:0; }
QScrollBar:vertical { width:10px; background:#1c2025; }
QScrollBar::handle:vertical { background:#46515e; border-radius:5px; min-height:24px; }
QScrollBar::add-line,QScrollBar::sub-line { height:0; }
"""


def add(a,b): return tuple(x+y for x,y in zip(a,b))
def sub(a,b): return tuple(x-y for x,y in zip(a,b))
def scale(a,k): return tuple(x*k for x in a)
def dot(a,b): return sum(x*y for x,y in zip(a,b))
def cross(a,b): return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def unit(a):
    length=math.sqrt(dot(a,a))
    return scale(a,1/length) if length>1e-10 else (0.,0.,0.)
def centroid(points): return tuple(sum(p[i] for p in points)/len(points) for i in range(3))


def rotate_z(p, angle):
    x,y,z=p; c,s=math.cos(angle),math.sin(angle)
    return (c*x-s*y,s*x+c*y,z)


def rotate_x(p, angle):
    x,y,z=p; c,s=math.cos(angle),math.sin(angle)
    return (x,c*y-s*z,s*y+c*z)


def dmx_word(coarse, fine):
    if not 0<=coarse<=255 or not 0<=fine<=255:
        raise ValueError("DMX-kanaler må være 0–255")
    return int(coarse)*256+int(fine)


def dmx_angle(word, travel, offset=0., invert=False):
    """DMX 0..65535 -> signed center-relative angle, optionally calibrated."""
    if not 0<=word<=65535:
        raise ValueError("16-bit DMX-verdi må være 0–65535")
    return (word/65535.-.5)*travel*(-1 if invert else 1)+offset


def approach(current,target,step):
    return current+max(-step,min(step,target-current))


@dataclass(frozen=True)
class Face:
    points: tuple
    color: str
    emissive: bool = False


def normal(points):
    return unit(cross(sub(points[1],points[0]),sub(points[2],points[0])))


def outward(points, center, color, emissive=False):
    points=tuple(points)
    if dot(normal(points),sub(centroid(points),center))<0:
        points=points[::-1]
    return Face(points,color,emissive)


def profile(w,d,r,n=4):
    """A rounded rectangular polygon in a local cross-section."""
    r=min(r,w/2-.0001,d/2-.0001)
    result=[]
    for cx,cy,ang in ((w/2-r,d/2-r,0),(-w/2+r,d/2-r,90),
                      (-w/2+r,-d/2+r,180),(w/2-r,-d/2+r,270)):
        for k in range(n+1):
            theta=math.radians(ang+k*90/n)
            result.append((cx+r*math.cos(theta),cy+r*math.sin(theta)))
    return result


def loft(axis, center, sections, color, caps=True, cap_color=None, emissive=False):
    """Build a convex solid from parallel rings (coordinate, 2D profile)."""
    def point(u,v,a):
        p={"x":(a,u,v),"y":(u,a,v),"z":(u,v,a)}[axis]
        return add(p,center)
    rings=[tuple(point(u,v,a) for u,v in polygon) for a,polygon in sections]
    mid=centroid([p for ring in rings for p in ring])
    faces=[]
    for lo,hi in zip(rings,rings[1:]):
        for i in range(len(lo)):
            j=(i+1)%len(lo)
            faces.append(outward((lo[i],lo[j],hi[j],hi[i]),mid,color,emissive))
    if caps:
        faces.append(outward(rings[0],mid,cap_color or color,emissive))
        faces.append(outward(rings[-1],mid,cap_color or color,emissive))
    return faces


def rounded_box(center,w,d,h,r,color):
    poly=profile(w,d,r,3)
    return loft("z",center,[(-h/2,poly),(h/2,poly)],color)


def ellipse(rx,ry,n=32):
    return [(rx*math.cos(2*math.pi*i/n),ry*math.sin(2*math.pi*i/n)) for i in range(n)]


def cylinder(axis,center,length,rx,ry,color,emissive=False,n=32):
    poly=ellipse(rx,ry,n)
    return loft(axis,center,[(-length/2,poly),(length/2,poly)],color,emissive=emissive)


def make_base():
    mesh=[]
    for x in (-.86,.86):
        for y in (-.58,.58):
            mesh+=rounded_box((x,y,.055),.33,.30,.11,.07,"#22272e")
    mesh+=rounded_box((0,0,.245),2.38,1.72,.36,.15,"#454d58")
    mesh+=rounded_box((0,0,.44),2.27,1.62,.06,.14,"#626d79")
    # Front control-panel recess and status indicator.
    mesh+=rounded_box((0,-.86,.24),.92,.026,.19,.012,"#20262f")
    mesh+=rounded_box((-.19,-.881,.25),.41,.012,.092,.005,"#3b728d")
    for x in (.16,.27):
        mesh+=rounded_box((x,-.884,.25),.058,.012,.058,.005,"#9daaba")
    for x in (-.99,-.86,-.73,-.60,.60,.73,.86,.99):
        mesh+=rounded_box((x,-.865,.23),.045,.014,.14,.005,"#232a33")
    return mesh


PIVOT = (0.,0.,1.55)


def make_yoke():
    # Local coordinate system: pan rotation is around world Z.
    mesh=cylinder("z",(0,0,.49),.10,.74,.74,"#4f5966")
    mesh+=cylinder("z",(0,0,.555),.09,.64,.64,"#353d47")
    mesh+=rounded_box((0,0,.66),1.96,.49,.22,.10,"#48515d")
    for side in (-1,1):
        x=side*.91
        mesh+=rounded_box((x,0,1.13),.24,.43,1.04,.12,"#596572")
        mesh+=cylinder("x",(x,0,PIVOT[2]),.29,.29,.29,"#596572")
        mesh+=cylinder("x",(side*1.08,0,PIVOT[2]),.055,.225,.225,"#353e48")
        mesh+=cylinder("x",(side*1.115,0,PIVOT[2]),.024,.11,.11,"#7a8795",n=24)
    return mesh


def make_head():
    # Head geometry is in its own frame. Optical axis points along -Y.
    mesh=[]
    sections=[
        (-.74,profile(1.20,1.14,.22)),
        (-.59,profile(1.36,1.25,.27)),
        (.26,profile(1.43,1.27,.29)),
        (.65,profile(1.23,1.04,.22)),
        (.73,profile(1.05,.90,.19)),
    ]
    mesh+=loft("y",(0,0,0),sections,"#56616d",cap_color="#434d57")
    # Front lens bezel; layered rings reveal orientation at a glance.
    mesh+=cylinder("y",(0,-.758,0),.13,.515,.515,"#232b35")
    mesh+=cylinder("y",(0,-.832,0),.042,.452,.452,"#89929e")
    mesh+=cylinder("y",(0,-.86,0),.025,.415,.415,"#37667f")
    mesh+=cylinder("y",(0,-.88,0),.020,.35,.35,"#69b3d5",True)
    mesh+=cylinder("y",(0,-.895,0),.009,.21,.21,"#9fdbf3",True)
    # Subtle rear cooling fins (part of rotating head).
    for z in (-.23,-.115,0,.115,.23):
        mesh+=rounded_box((0,.742,z),.74,.022,.042,.01,"#232a31")
    return mesh


class MovingHeadPreview(W.QWidget):
    """Fixed isometric camera, two independent nested 3D rotational axes."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setMinimumSize(300,320)
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Expanding)
        self.pan=0.;self.tilt=0.
        self.base_mesh=make_base()
        self.yoke_mesh=make_yoke()
        self.head_mesh=make_head()
        self.camera=unit((6.,-9.,5.2))
        self.right=unit(cross((0,0,1),self.camera))
        self.up=unit(cross(self.camera,self.right))
        self.origin=(0,0,1.16)
        self.light=unit((-2,-4,7))

    def set_pose(self,pan,tilt):
        if (self.pan,self.tilt)!=(pan,tilt):
            self.pan,self.tilt=pan,tilt
            self.update()

    def world_faces(self):
        pan,tilt=math.radians(self.pan),math.radians(self.tilt)
        yield from self.base_mesh
        for face in self.yoke_mesh:
            yield Face(tuple(rotate_z(p,pan) for p in face.points),face.color,face.emissive)
        for face in self.head_mesh:
            # First rotate about the head's LOCAL X axis, then translate to
            # the tilt joint, then rotate the entire assembly around pan.
            yield Face(tuple(rotate_z(add(rotate_x(p,tilt),PIVOT),pan)
                             for p in face.points),face.color,face.emissive)

    def paintEvent(self,event):
        painter=G.QPainter(self)
        painter.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        background=G.QRadialGradient(C.QPointF(self.width()*.5,self.height()*.48),max(self.width(),self.height())*.62)
        background.setColorAt(0,G.QColor("#303944"))
        background.setColorAt(1,G.QColor("#181c21"))
        painter.fillRect(self.rect(),background)
        s=max(1.,min(self.width()/4.15,(self.height()-38)/3.45))
        cx,cy=self.width()/2,self.height()*.49
        def project(p):
            v=sub(p,self.origin)
            return C.QPointF(cx+s*dot(v,self.right),cy-s*dot(v,self.up))
        def poly(points):
            return G.QPolygonF([project(p) for p in points])

        # A neutral ground reference, not a room or beam simulation.
        painter.setPen(G.QPen(G.QColor("#343b44"),1))
        for tick in range(-3,4):
            painter.drawLine(project((tick*.55,-1.65,0)),project((tick*.55,1.65,0)))
            painter.drawLine(project((-1.65,tick*.55,0)),project((1.65,tick*.55,0)))
        painter.setPen(C.Qt.PenStyle.NoPen)
        painter.setBrush(G.QColor(8,10,12,120))
        painter.drawPolygon(poly([(1.24*math.cos(i*math.tau/48),.98*math.sin(i*math.tau/48),.005) for i in range(48)]))

        # Cull back faces, then paint from far to near using the fixed camera.
        surfaces=[]
        for face in self.world_faces():
            n=normal(face.points)
            if dot(n,self.camera)<=.00001:
                continue
            depth=dot(centroid(face.points),self.camera)
            diffuse=max(0.,dot(n,self.light))
            factor=1.0 if face.emissive else .55+.63*diffuse
            color=G.QColor(face.color)
            rgb=[max(0,min(255,round(x*factor))) for x in (color.red(),color.green(),color.blue())]
            surfaces.append((depth,face,G.QColor(*rgb)))
        for _,face,color in sorted(surfaces,key=lambda item:item[0]):
            painter.setBrush(color)
            painter.setPen(G.QPen(color,.7))
            painter.drawPolygon(poly(face.points))
        painter.end()


def text(text,size=13,bold=False,color=TEXT):
    label=W.QLabel(text)
    label.setStyleSheet(f"background:transparent; color:{color}; font-size:{size}px; font-weight:{'700' if bold else '400'};")
    return label


def card():
    box=W.QFrame()
    box.setProperty("card",True)
    layout=W.QVBoxLayout(box)
    layout.setContentsMargins(14,12,14,12)
    layout.setSpacing(8)
    return box,layout


def spinbox(lo,hi,value,suffix=""):
    b=W.QSpinBox()
    b.setRange(lo,hi)
    b.setButtonSymbols(W.QAbstractSpinBox.ButtonSymbols.NoButtons)
    b.setValue(value)
    b.setSuffix(suffix)
    return b


class AxisInput(W.QWidget):
    """DMX coarse/fine channels, plus independent mechanical calibration."""
    changed=C.Signal()
    def __init__(self,name,travel):
        super().__init__()
        layout=W.QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        box,inner=card();layout.addWidget(box)
        header=W.QHBoxLayout()
        header.addWidget(text(name,17,True))
        header.addStretch()
        self.angle_label=text("0,00°",18,True,ACCENT)
        header.addWidget(self.angle_label);inner.addLayout(header)
        self.controls=[]
        for caption in (name,name+" Fine"):
            row=W.QHBoxLayout()
            lbl=text(caption,12,False,MUTED);lbl.setFixedWidth(57)
            slider=W.QSlider(C.Qt.Orientation.Horizontal)
            slider.setRange(0,255)
            slider.setSingleStep(1)
            number=spinbox(0,255,0);number.setFixedWidth(60)
            slider.valueChanged.connect(number.setValue)
            number.valueChanged.connect(slider.setValue)
            number.valueChanged.connect(self.changed)
            row.addWidget(lbl);row.addWidget(slider,1);row.addWidget(number)
            inner.addLayout(row);self.controls.append((slider,number))
        calibration=W.QGridLayout();calibration.setHorizontalSpacing(8);calibration.setVerticalSpacing(4)
        self.travel=spinbox(1,1080,travel,"°")
        self.offset=spinbox(-1080,1080,0,"°")
        self.invert=W.QCheckBox("Reverser akse")
        calibration.addWidget(text("Vinkelområde",11,False,MUTED),0,0)
        calibration.addWidget(text("Nullpunktsjustering",11,False,MUTED),0,1)
        calibration.addWidget(self.travel,1,0);calibration.addWidget(self.offset,1,1)
        calibration.addWidget(self.invert,2,0,1,2)
        inner.addLayout(calibration)
        self.travel.valueChanged.connect(self.changed)
        self.offset.valueChanged.connect(self.changed)
        self.invert.toggled.connect(self.changed)
        self.word_label=text("",11,False,MUTED);inner.addWidget(self.word_label)
        self.set_word(32768)

    def word(self):return dmx_word(*(spin.value() for _,spin in self.controls))

    def target(self):
        return dmx_angle(self.word(),self.travel.value(),self.offset.value(),self.invert.isChecked())

    def set_word(self,value):
        value=max(0,min(65535,int(value)))
        for (slider,number),v in zip(self.controls,(value>>8,value&255)):
            with C.QSignalBlocker(slider),C.QSignalBlocker(number):
                slider.setValue(v);number.setValue(v)

    def refresh(self,actual):
        word=self.word()
        self.word_label.setText(f"16-bit: {word:05d} / 65535   ·   Mål: {self.target():+.2f}°")
        self.angle_label.setText(f"{actual:+.2f}°".replace(".",","))


class Demo(W.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ELC+ – Movinghead posisjonsdemo")
        root=W.QWidget();self.setCentralWidget(root)
        outer=W.QVBoxLayout(root);outer.setContentsMargins(20,16,20,14);outer.setSpacing(12)
        header=W.QHBoxLayout()
        headings=W.QVBoxLayout();headings.setSpacing(3)
        headings.addWidget(text("Movinghead",24,True))
        headings.addWidget(text("Posisjonsdemo · Art-Net / manuell DMX",13,False,MUTED))
        header.addLayout(headings,1)
        sim=text("●  SIMULERING",12,True,"#80d6a3");header.addWidget(sim)
        outer.addLayout(header)
        columns=W.QHBoxLayout();columns.setSpacing(12)
        left,left_layout=card()
        title_row=W.QHBoxLayout();title_row.addWidget(text("3D-visning",16,True));title_row.addStretch();title_row.addWidget(text("Fast kamera",11,False,MUTED))
        left_layout.addLayout(title_row)
        self.preview=MovingHeadPreview();left_layout.addWidget(self.preview,1)
        status=W.QHBoxLayout()
        self.pan_live=text("Pan 0,00°",15,True)
        self.tilt_live=text("Tilt 0,00°",15,True)
        status.addWidget(self.pan_live);status.addStretch();status.addWidget(self.tilt_live)
        left_layout.addLayout(status)
        left_layout.addWidget(text("Bøyle: pan   ·   Lampehode: tilt   ·   Base: fast",12,False,MUTED))
        columns.addWidget(left,1)
        scroll=W.QScrollArea();scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(C.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(310);scroll.setMaximumWidth(390)
        controls=W.QWidget();scroll.setWidget(controls)
        config=W.QVBoxLayout(controls);config.setContentsMargins(0,0,3,0);config.setSpacing(10)
        config.addWidget(text("DMX-inndata",17,True))
        self.receiver=None
        self.last_mapping=None
        self.last_frame=None
        config.addWidget(self.artnet_controls())
        self.pan=AxisInput("Pan",540);self.tilt=AxisInput("Tilt",270)
        config.addWidget(self.pan);config.addWidget(self.tilt)
        options,opt=card()
        self.motor=W.QCheckBox("Simuler motorhastighet");self.motor.setChecked(False)
        self.speed=spinbox(10,720,180,"°/s")
        speedrow=W.QHBoxLayout();speedrow.addWidget(text("Hastighet",12,False,MUTED));speedrow.addStretch();speedrow.addWidget(self.speed)
        opt.addWidget(self.motor);opt.addLayout(speedrow)
        self.motor.toggled.connect(self.speed.setEnabled)
        self.speed.setEnabled(False)
        buttons=W.QHBoxLayout()
        self.center=W.QPushButton("Sentrer")
        self.sweep=W.QPushButton("Bevegelsestest");self.sweep.setCheckable(True)
        buttons.addWidget(self.center);buttons.addWidget(self.sweep,1);opt.addLayout(buttons)
        config.addWidget(options);config.addStretch()
        columns.addWidget(scroll);outer.addLayout(columns,1)
        outer.addWidget(text("Beregnet posisjon – ikke målt motorposisjon. Ingen fysisk DMX-utgang.",11,False,MUTED))
        self.setMinimumSize(770,520)
        area=W.QApplication.primaryScreen().availableGeometry()
        self.resize(min(1070,max(770,area.width()-24)),min(750,max(520,area.height()-64)))
        self.tilt.set_word(28000)
        self.actual_pan=self.pan.target();self.actual_tilt=self.tilt.target()
        self.preview.set_pose(self.actual_pan,self.actual_tilt)
        self.last=time.monotonic();self.test_started=self.last
        self.pan.changed.connect(self.manual_change)
        self.tilt.changed.connect(self.manual_change)
        self.center.clicked.connect(self.center_axes)
        self.sweep.toggled.connect(self.sweep_changed)
        self.motor.toggled.connect(self.refresh)
        self.timer=C.QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(33)
        self.refresh()

    def artnet_controls(self):
        box,inner=card()
        inner.addWidget(text("Art-Net-mottaker",17,True))
        form=W.QFormLayout()
        form.setFieldGrowthPolicy(W.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.bind_host=W.QLineEdit("127.0.0.1")
        form.addRow("Lokal IPv4-adresse", self.bind_host)
        self.universe=spinbox(0,32767,0)
        form.addRow("Port-Address", self.universe)
        note=text("0 = ELC univers 1 ved standardoppsett · UDP 6454",11,False,MUTED)
        note.setWordWrap(True)
        inner.addLayout(form);inner.addWidget(note)
        mapping=W.QGridLayout()
        self.channel_mapping=[]
        for i,(label,value) in enumerate((("Pan",1),("Pan fine",2),("Tilt",3),("Tilt fine",4))):
            field=spinbox(0 if i%2 else 1,512,value)
            self.channel_mapping.append(field)
            r,c=divmod(i,2)
            mapping.addWidget(text(label,12,False,MUTED),r*2,c)
            mapping.addWidget(field,r*2+1,c)
        inner.addLayout(mapping)
        inner.addWidget(text("Fine = 0 for 8-bit · absolutte DMX-adresser",11,False,MUTED))
        self.receive_button=W.QPushButton("Start Art-Net-mottak")
        self.receive_button.clicked.connect(self.toggle_receiver)
        inner.addWidget(self.receive_button)
        self.receive_status=text("Manuell styring",12,True,MUTED)
        self.receive_status.setWordWrap(True);inner.addWidget(self.receive_status)
        return box

    def set_receive_status(self,label,color=MUTED):
        if getattr(self,"_receive_status_value",None)!=(label,color):
            self._receive_status_value=(label,color)
            self.receive_status.setText(label)
            self.receive_status.setStyleSheet(f"color:{color}; background:transparent;")

    def toggle_receiver(self):
        if self.receiver is not None:
            self.stop_receiver()
            return
        try: self.receiver=ArtNetReceiver(self.bind_host.text().strip())
        except (OSError,ValueError) as e:
            self.set_receive_status("Kan ikke lytte: "+str(e),"#ff8585")
            return
        self.last_mapping=None;self.last_frame=None
        self.sweep.setChecked(False)
        self.set_manual_enabled(False)
        self.receive_button.setText("Stopp Art-Net-mottak")
        self.set_receive_status("Venter på DMX-pakker …",ACCENT)

    def set_manual_enabled(self,enabled):
        self.bind_host.setEnabled(enabled)
        for axis in (self.pan,self.tilt):
            for slider,number in axis.controls:
                slider.setEnabled(enabled);number.setEnabled(enabled)
        self.center.setEnabled(enabled);self.sweep.setEnabled(enabled)

    def stop_receiver(self):
        if self.receiver is not None: self.receiver.close()
        self.receiver=None
        self.set_manual_enabled(True)
        self.receive_button.setText("Start Art-Net-mottak")
        self.set_receive_status("Manuell styring")

    def poll_artnet(self,now):
        if self.receiver is None: return
        try: frame=self.receiver.poll(self.universe.value())
        except OSError as e:
            self.stop_receiver()
            self.set_receive_status("Mottaksfeil: "+str(e),"#ff8585")
            return
        if frame is None:
            self.set_receive_status("Venter på DMX-pakker …",ACCENT)
            return
        if now-self.receiver.last_seen>=TIMEOUT:
            self.set_receive_status("Ingen nye pakker – beholder posisjon","#e5bd73")
            return
        mapping=tuple(field.value() for field in self.channel_mapping)
        if frame!=self.last_frame or mapping!=self.last_mapping:
            try:
                pan=axis_word(frame,*mapping[:2])
                tilt=axis_word(frame,*mapping[2:])
            except ValueError as e:
                self.set_receive_status(str(e),"#ff8585")
                return
            self.pan.set_word(pan);self.tilt.set_word(tilt)
            self.last_frame=frame;self.last_mapping=mapping
        self.set_receive_status(f"Mottar DMX fra {self.receiver.source}","#80d6a3")

    def closeEvent(self,event):
        self.timer.stop()
        if self.receiver is not None: self.receiver.close()
        super().closeEvent(event)

    def set_dmx_values(self,pan,pan_fine,tilt,tilt_fine):
        """For possible later ELC+ integration. Four incoming values; no I/O."""
        pan_word=dmx_word(pan,pan_fine)
        tilt_word=dmx_word(tilt,tilt_fine)
        self.sweep.setChecked(False)
        self.pan.set_word(pan_word)
        self.tilt.set_word(tilt_word)
        self.refresh()

    def manual_change(self):
        self.sweep.setChecked(False)
        self.refresh()

    def center_axes(self): self.set_dmx_values(128,0,128,0)

    def sweep_changed(self,active):
        self.sweep.setText("Stopp test" if active else "Bevegelsestest")
        if active:self.test_started=time.monotonic()

    def tick(self):
        now=time.monotonic()
        dt=min(.2,max(0.,now-self.last));self.last=now
        self.poll_artnet(now)
        if self.sweep.isChecked():
            t=now-self.test_started
            self.pan.set_word(round(32767.5+23000*math.sin(t*.7)))
            self.tilt.set_word(round(32767.5+15000*math.sin(t*.95)))
        if self.motor.isChecked():
            step=self.speed.value()*dt
            self.actual_pan=approach(self.actual_pan,self.pan.target(),step)
            self.actual_tilt=approach(self.actual_tilt,self.tilt.target(),step)
        else:
            self.actual_pan,self.actual_tilt=self.pan.target(),self.tilt.target()
        self.refresh()

    def refresh(self,*_):
        if not self.motor.isChecked():
            self.actual_pan,self.actual_tilt=self.pan.target(),self.tilt.target()
        self.preview.set_pose(self.actual_pan,self.actual_tilt)
        self.pan.refresh(self.actual_pan);self.tilt.refresh(self.actual_tilt)
        self.pan_live.setText(f"Pan {self.actual_pan:+.2f}°".replace(".",","))
        self.tilt_live.setText(f"Tilt {self.actual_tilt:+.2f}°".replace(".",","))


def main():
    app=W.QApplication(sys.argv)
    app.setStyle("Fusion")
    palette=G.QPalette()
    for role,color in (
        (G.QPalette.ColorRole.Window,BACKGROUND),(G.QPalette.ColorRole.WindowText,TEXT),
        (G.QPalette.ColorRole.Base,INPUT),(G.QPalette.ColorRole.Text,TEXT),
        (G.QPalette.ColorRole.Button,BUTTON),(G.QPalette.ColorRole.ButtonText,TEXT),
        (G.QPalette.ColorRole.Highlight,ACCENT),(G.QPalette.ColorRole.HighlightedText,BACKGROUND),
        (G.QPalette.ColorRole.PlaceholderText,MUTED),
    ):
        palette.setColor(role,G.QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
    window=Demo();window.show()
    return app.exec()


if __name__=="__main__":
    raise SystemExit(main())
