"""ELC+ | Movinghead – selvstendig posisjonsdemo.

Start: python movinghead_artnet_demo.py
Krever PySide6-Essentials (allerede brukt i ELC+).
Mottar Art-Net via UDP; ingen fysisk DMX-utgang eller ELC-prosjektdata.
3D-geometrien er parametrisk og tegnes med QPainter, uten OpenGL.
"""
from __future__ import annotations

import math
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


def add(a,b): return (a[0]+b[0],a[1]+b[1],a[2]+b[2])
def sub(a,b): return (a[0]-b[0],a[1]-b[1],a[2]-b[2])
def scale(a,k): return (a[0]*k,a[1]*k,a[2]*k)
def dot(a,b): return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]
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
    poly=profile(w,d,r,1)
    return loft("z",center,[(-h/2,poly),(h/2,poly)],color)


def ellipse(rx,ry,n=32):
    return [(rx*math.cos(2*math.pi*i/n),ry*math.sin(2*math.pi*i/n)) for i in range(n)]


def cylinder(axis,center,length,rx,ry,color,emissive=False,n=32):
    poly=ellipse(rx,ry,n)
    return loft(axis,center,[(-length/2,poly),(length/2,poly)],color,emissive=emissive)


# Matte, moulded housing inspired by the user's rounded moving-head reference.
# All dimensions are illustrative, not a model of a particular manufacturer.
SHELL = "#393b40"
EDGE = "#54575d"
DARK = "#292b30"
BLACK = "#191b20"
METAL = "#aaaeb4"
CYAN = "#a9d8ed"


def bevel_box(center,w,d,h,r,color,bevel=.045,n=2):
    b=min(bevel,h*.38,w*.12,d*.12)
    outer=profile(w,d,r,n)
    inner=profile(w-2*b,d-2*b,max(.008,r-b),n)
    return loft("z",center,[(-h/2,inner),(-h/2+b,outer),
                            (h/2-b,outer),(h/2,inner)],color)


def circular_shell(sections, color, inward=False, n=48, emissive=False):
    """Surface of revolution about the optical axis (-Y).

    Ordered (y, radius) sections can describe a rolled rim or the interior
    optical recess, including surfaces whose normals point inward.
    """
    faces=[]
    for (y0,r0),(y1,r1) in zip(sections,sections[1:]):
        if y0==y1 and r0==r1: continue
        for i in range(n):
            a,b=math.tau*i/n,math.tau*(i+1)/n
            points=((r0*math.cos(a),y0,r0*math.sin(a)),
                    (r0*math.cos(b),y0,r0*math.sin(b)),
                    (r1*math.cos(b),y1,r1*math.sin(b)),
                    (r1*math.cos(a),y1,r1*math.sin(a)))
            # Rings are ordered from the front toward the rear; reverse the
            # initial winding for an outward-facing shell.
            if not inward: points=points[::-1]
            faces.append(Face(points,color,emissive))
    return faces


def bolt(axis, center, length=.018, radius=.027):
    return cylinder(axis,center,length,radius,radius,METAL,n=8)


def make_base():
    mesh=[]
    # Short isolation feet, sloping sides and one continuous rounded shell.
    for x in (-.99,.99):
        for y in (-.67,.67):
            mesh+=bevel_box((x,y,.084),.30,.32,.168,.09,BLACK,.025)
    sections=[
        (.12,profile(2.61,1.88,.25,4)),
        (.19,profile(2.65,1.91,.26,4)),
        (.32,profile(2.61,1.86,.27,4)),
        (.53,profile(2.43,1.69,.29,4)),
        (.67,profile(2.13,1.45,.30,4)),
        (.70,profile(2.00,1.35,.30,4)),
    ]
    mesh+=loft("z",(0,0,0),sections,SHELL,cap_color=DARK)
    # A thin underbody seam and sloping front control plate. The screen is
    # built in the slanted face's local basis so it follows the casing.
    mesh+=loft("z",(0,0,0),[(.10,profile(2.49,1.77,.23,3)),
        (.145,profile(2.59,1.86,.25,3))],BLACK)
    def front_plate(x,z,w,h,color,depth=.010):
        def p(a,b):
            zz=z+b
            return (x+a,-(.93-.43*(zz-.32))-depth,zz)
        return [outward(tuple(p(a,b) for a,b in
                 ((-w/2,-h/2),(w/2,-h/2),(w/2,h/2),(-w/2,h/2))),
                 (0,0,.40),color)]
    # Separate trim and controls, avoiding a protruding rectangular console.
    mesh+=front_plate(-.36,.38,.65,.30,BLACK,.035)
    mesh+=front_plate(-.36,.39,.49,.22,"#34526d",.050)
    for z,w in ((.450,.29),(.403,.35),(.356,.20)):
        mesh+=front_plate(-.36,z,w,.017,CYAN,.062)
    for x,z in ((.18,.39),(.34,.39),(.50,.39),(.34,.48),(.34,.30)):
        mesh+=cylinder("y",(x,-(.93-.43*(z-.32))-.039,z),
                       .028,.043,.043,"#c1c4cb",n=12)
    # Side air intakes and dark side grip insets.
    for side in (-1,1):
        for y in (-.44,-.32,-.20,-.08,.04,.16,.28,.40):
            mesh+=rounded_box((side*1.282,y,.30),.021,.065,.125,.007,BLACK)
        for x in (side*.87,side*1.00):
            mesh+=bolt("z",(x,.57,.621),.014,.024)
    # Back connection panel and sockets.
    for x in (-.60,-.30,0,.30,.60):
        mesh+=cylinder("y",(x,.91,.35),.05,.064,.064,BLACK,n=12)
    return mesh


PIVOT=(0.,0.,2.37)


def swept_yoke(stations,depth=.57,bevel=.065):
    """Extrude a continuous U-shaped strip with rounded/chamfered edges.

    Each station contains the outer and inner edge in the XZ plane. The
    sweep joins all sections as one housing, without stacked arm blocks.
    """
    rings=[]
    for (ox,oz),(ix,iz) in stations:
        dx,dz=ix-ox,iz-oz
        width=math.hypot(dx,dz)
        b=min(bevel,width*.22)
        # Position along the cross-section, front-to-back Y coordinate.
        profile2=((b,-depth/2),(width-b,-depth/2),
                  (width,-depth/2+b),(width,depth/2-b),
                  (width-b,depth/2),(b,depth/2),
                  (0,depth/2-b),(0,-depth/2+b))
        rings.append(tuple((ox+dx*t/width,y,oz+dz*t/width) for t,y in profile2))
    faces=[]
    for a,b in zip(rings,rings[1:]):
        mid=centroid(a+b)
        for i in range(8):
            j=(i+1)%8
            faces.append(outward((a[i],a[j],b[j],b[i]),mid,SHELL))
    for ring,other in ((rings[0],rings[1]),(rings[-1],rings[-2])):
        faces.append(outward(ring,centroid(ring+other),SHELL))
    return faces


def make_yoke():
    mesh=[]
    mesh+=cylinder("z",(0,0,.724),.075,.73,.73,BLACK,n=40)
    mesh+=cylinder("z",(0,0,.785),.066,.62,.62,"#84878c",n=40)
    mesh+=cylinder("z",(0,0,.834),.076,.63,.63,DARK,n=40)
    # Broad side arms slope inward toward a heavy, integral cross-member.
    left=[
        ((-1.18,2.65),(-.99,2.65)),
        ((-1.31,2.58),(-.965,2.58)),
        ((-1.375,2.45),(-.955,2.45)),
        ((-1.39,1.51),(-.955,1.57)),
        ((-1.345,1.26),(-.78,1.40)),
        ((-1.19,1.00),(-.60,1.20)),
        ((-.94,.855),(-.49,1.07)),
        ((-.59,.83),(-.37,1.06)),
    ]
    stations=left+[((-a[0],a[1]),(-b[0],b[1])) for a,b in reversed(left)]
    mesh+=swept_yoke(stations,.68,.065)
    # Shallow moulded axis hubs tucked into the arm, rather than external
    # cylinders like an exposed robot joint.
    for side in (-1,1):
        mesh+=cylinder("x",(side*.949,0,PIVOT[2]),.24,.25,.25,DARK,n=32)
        mesh+=cylinder("x",(side*1.377,0,PIVOT[2]),.026,.192,.192,"#41434a",n=32)
        mesh+=cylinder("x",(side*1.395,0,PIVOT[2]),.014,.111,.111,DARK,n=24)
        # Small fasteners and lower cooling slots.
        for x,z in ((1.10,2.37),(1.10,1.64),(.93,1.17),(.53,.99)):
            mesh+=bolt("y",(side*x,-.350,z))
        for z in (1.44,1.52,1.60):
            mesh+=rounded_box((side*1.393,0,z),.012,.28,.039,.006,BLACK)
    return mesh


def make_head():
    mesh=[]
    # Bulb-shaped, smooth round moulded housing: broad front shoulder,
    # tapering rounded back, circular lens face without a square casting.
    body=[
        (-.925,.833),(-.84,.87),(-.76,.895),
        (-.69,.91),(-.47,.925),(-.24,.92),(0,.895),
        (.25,.86),(.47,.80),(.66,.71),(.82,.59),
        (.94,.43),(1.01,.27),(1.035,.10),
    ]
    # Smooth axial interpolation to eliminate the coarse bands on the
    # rounded plastic without changing the shape or its pivot.
    rounded=[]
    for i,((y0,r0),(y1,r1)) in enumerate(zip(body,body[1:])):
        yp,rp=body[max(0,i-1)]
        yn,rn=body[min(len(body)-1,i+2)]
        m0=(r1-rp)/(y1-yp)
        m1=(rn-r0)/(yn-y0)
        for k in range(2):
            t=k/2
            radius=((2*t**3-3*t*t+1)*r0+(t**3-2*t*t+t)*(y1-y0)*m0
                    +(-2*t**3+3*t*t)*r1+(t**3-t*t)*(y1-y0)*m1)
            rounded.append((y0+t*(y1-y0),radius))
    rounded.append(body[-1])
    mesh+=circular_shell(rounded,SHELL,n=48)
    mesh+=cylinder("y",(0,1.036,0),.004,.101,.101,SHELL,n=48)
    # Rounded black front rim with a deep, concave optical chamber.
    mesh+=circular_shell([(-1.023,.70),(-1.030,.745),(-1.010,.782),
                          (-.97,.813),(-.925,.833)],BLACK,n=56)
    # Starting at the front bore and moving backwards, surface normals
    # point into the tapered opening. Bands give depth and violet reflections.
    def optical_surface(stops,inward=False,emissive=False,n=48):
        # Many shallow rings interpolate the tint of the curved reflector.
        # Their geometry still rotates with the actual lamp head.
        for (ya,ra,ca),(yb,rb,cb) in zip(stops,stops[1:]):
            ca,cb=G.QColor(ca),G.QColor(cb)
            steps=3
            for i in range(steps):
                u,v=i/steps,(i+1)/steps
                t=(u+v)/2
                color=G.QColor(*(round(a+(b-a)*t) for a,b in zip(
                    (ca.red(),ca.green(),ca.blue()),(cb.red(),cb.green(),cb.blue())))).name()
                mesh.extend(circular_shell([(ya+(yb-ya)*u,ra+(rb-ra)*u),
                    (ya+(yb-ya)*v,ra+(rb-ra)*v)],color,
                    inward=inward,n=n,emissive=emissive))
    optical_surface([
        (-1.033,.705,"#202027"),(-1.033,.61,"#201c31"),
        (-.999,.545,"#271d63"),(-.955,.475,"#4025a7"),
        (-.907,.395,"#651de0"),(-.867,.338,"#8129e5"),
        (-.859,.315,"#7b2baf")],inward=True,n=40)
    # Glass is convex and situated inside the recessed optical barrel.
    optical_surface([
        (-.930,.055,"#ffd5fc"),(-.925,.143,"#f9b6fd"),
        (-.910,.223,"#e982ff"),(-.887,.283,"#c45af5"),
        (-.860,.314,"#a449ed")],emissive=True,n=40)
    mesh+=cylinder("y",(0,-.932,0),.004,.056,.056,"#ffd5fc",True,n=40)
    # Discrete screws and moulded rear cooling grille, no decorative chrome.
    for side in (-1,1):
        mesh+=cylinder("x",(side*.899,0,0),.035,.215,.215,DARK,n=32)
        for z in (-.22,-.10,.02,.14,.26):
            x=side*math.sqrt(max(.02,.80**2-z*z))
            mesh+=rounded_box((x,.47,z),.027,.122,.038,.006,BLACK)
    return mesh


def render_tiles(face, max_span=.36):
    """Split broad faces for more accurate painter-depth ordering.

    Fine detail in front of a wide face should be compared with the nearest
    section, not with the centroid of a whole casting.
    """
    ps=face.points
    def distance(a,b):
        diff=sub(a,b)
        return math.sqrt(dot(diff,diff))
    def interpolate(a,b,t):
        return add(a,scale(sub(b,a),t))
    def tile(points):
        return Face(tuple(points),face.color,face.emissive)
    if len(ps)==4:
        a,b,c,d=ps
        u=max(1,math.ceil(max(distance(a,b),distance(d,c))/max_span))
        v=max(1,math.ceil(max(distance(a,d),distance(b,c))/max_span))
        if u==v==1:
            yield face
            return
        for i in range(u):
            t0,t1=i/u,(i+1)/u
            lo0,lo1=interpolate(a,b,t0),interpolate(a,b,t1)
            hi0,hi1=interpolate(d,c,t0),interpolate(d,c,t1)
            for j in range(v):
                q0,q1=j/v,(j+1)/v
                yield tile((interpolate(lo0,hi0,q0),interpolate(lo1,hi1,q0),
                            interpolate(lo1,hi1,q1),interpolate(lo0,hi0,q1)))
    else:
        yield face


class RenderMesh:
    """Indexed mesh; precompute face normals and centers in local space."""
    def __init__(self, faces):
        self.vertices=[]
        self.faces=[]
        index={}
        colors={}
        for face in (tile for original in faces for tile in render_tiles(original)):
            ids=[]
            for point in face.points:
                # Rings use shared vertices; rounding removes float roundoff.
                key=tuple(round(x,9) for x in point)
                if key not in index:
                    index[key]=len(self.vertices)
                    self.vertices.append(point)
                ids.append(index[key])
            if face.color not in colors:
                c=G.QColor(face.color)
                colors[face.color]=(c.red(),c.green(),c.blue())
            self.faces.append((ids,normal(face.points),centroid(face.points),
                colors[face.color],face.emissive,19 if face.color in (METAL,EDGE) else 13))

    def project_faces(self, camera, right, up, light, fill_light, halfway,
                      shift, origin, cx, cy, zoom, camera_world, right_world, up_world):
        # Rotate projection axes into the part's frame rather than copying and
        # rotating every face every frame. Shared vertices are projected once.
        offset=sub(shift,origin)
        x0=cx+zoom*dot(offset,right_world)
        y0=cy-zoom*dot(offset,up_world)
        depth0=dot(shift,camera_world)
        projected={}
        surfaces=[]
        vertices=self.vertices
        for ids,n,center,rgb,emissive,shine in self.faces:
            if dot(n,camera)<=.00001:
                continue
            depth=depth0+dot(center,camera)
            factor=1.0 if emissive else .70+.65*max(0.,dot(n,light))+.19*max(0.,dot(n,fill_light))
            highlight=shine*max(0.,dot(n,halfway))**12
            r,g,b=rgb
            color=(min(255,round(r*factor+highlight)),min(255,round(g*factor+highlight)),
                   min(255,round(b*factor+highlight)))
            points=[]
            for j in ids:
                q=projected.get(j)
                if q is None:
                    v=vertices[j]
                    q=C.QPointF(x0+zoom*dot(v,right),y0-zoom*dot(v,up))
                    projected[j]=q
                points.append(q)
            surfaces.append((depth,G.QPolygonF(points),color))
        return surfaces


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
        self.render_meshes=[RenderMesh(m) for m in (self.base_mesh,self.yoke_mesh,self.head_mesh)]
        self._base_cache=None
        self._base_cache_size=None
        self._paint_colors={}
        self.camera=unit((5.,-9.,4.6))
        self.right=unit(cross((0,0,1),self.camera))
        self.up=unit(cross(self.camera,self.right))
        self.origin=(0,0,1.73)
        self.light=unit((-3,-4,7))
        self.fill_light=unit((6,-1,3.8))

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
        background.setColorAt(0,G.QColor("#555960"))
        background.setColorAt(1,G.QColor("#24272c"))
        painter.fillRect(self.rect(),background)
        s=max(1.,min(self.width()/4.20,(self.height()-38)/4.28))
        cx,cy=self.width()/2,self.height()*.49
        def project(p):
            v=sub(p,self.origin)
            return C.QPointF(cx+s*dot(v,self.right),cy-s*dot(v,self.up))
        def poly(points):
            return G.QPolygonF([project(p) for p in points])

        # A neutral ground reference, not a room or beam simulation.
        painter.setPen(G.QPen(G.QColor("#3d434a"),1))
        for tick in range(-3,4):
            painter.drawLine(project((tick*.55,-1.65,0)),project((tick*.55,1.65,0)))
            painter.drawLine(project((-1.65,tick*.55,0)),project((1.65,tick*.55,0)))
        painter.setPen(C.Qt.PenStyle.NoPen)
        for radius,alpha in ((1.30,18),(1.18,24),(1.06,32),(.95,43),(.87,56)):
            painter.setBrush(G.QColor(7,10,13,alpha))
            painter.drawPolygon(poly([(1.52*radius*math.cos(i*math.tau/48),
                                      1.02*radius*math.sin(i*math.tau/48),.005)
                                      for i in range(48)]))

        # Cached base plus independently oriented pan/tilt parts.
        axes=(self.camera,self.right,self.up,self.light,self.fill_light,
              unit(add(self.light,self.camera)))
        pan,tilt=math.radians(self.pan),math.radians(self.tilt)
        common=(self.origin,cx,cy,s,self.camera,self.right,self.up)
        if self._base_cache_size!=(self.width(),self.height()):
            self._base_cache_size=(self.width(),self.height())
            self._base_cache=self.render_meshes[0].project_faces(
                *axes,(0.,0.,0.),*common)
        yoke_axes=tuple(rotate_z(axis,-pan) for axis in axes)
        head_axes=tuple(rotate_x(axis,-tilt) for axis in yoke_axes)
        surfaces=self._base_cache+self.render_meshes[1].project_faces(
            *yoke_axes,(0.,0.,0.),*common)+self.render_meshes[2].project_faces(
            *head_axes,PIVOT,*common)
        if len(self._paint_colors)>4096:
            self._paint_colors.clear()
        for _,polygon,rgb in sorted(surfaces,key=lambda item:item[0]):
            style=self._paint_colors.get(rgb)
            if style is None:
                color=G.QColor(*rgb)
                style=(G.QBrush(color),G.QPen(color,.6))
                self._paint_colors[rgb]=style
            painter.setBrush(style[0])
            painter.setPen(style[1])
            painter.drawPolygon(polygon)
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
