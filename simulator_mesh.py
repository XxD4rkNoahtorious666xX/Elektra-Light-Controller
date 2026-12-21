"""Compact renderer geometry derived from Elektra Simulator 0.3.2."""
import math
from dataclasses import dataclass
from PySide6 import QtCore as C, QtGui as G
import rig_model as rig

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
    optical: bool = False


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
    # Preserve the original layered pan bearing. Flush, tiled horizontal
    # surfaces avoid the large disk being drawn across the yoke by depth sorting.
    n=40
    for z0,z1,r,color in ((.70,.758,.73,BLACK),
                          (.758,.806,.62,"#84878c"),
                          (.806,.83,.63,DARK)):
        ring=ellipse(r,r,n)
        mesh+=loft("z",(0,0,0),[(z0,ring),(z1,ring)],color,caps=False)
    for i in range(n):
        a,b=math.tau*i/n,math.tau*(i+1)/n
        def p(r,z,t):
            return (r*math.cos(t),r*math.sin(t),z)
        # The lower ring's visible shoulder and the upper ring's top face.
        mesh.append(Face((p(.62,.758,a),p(.73,.758,a),
                          p(.73,.758,b),p(.62,.758,b)),BLACK))
        mesh.append(Face(((0.,0.,.83),p(.315,.83,a),p(.315,.83,b)),DARK))
        mesh.append(Face((p(.315,.83,a),p(.63,.83,a),
                          p(.63,.83,b),p(.315,.83,b)),DARK))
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

    # Retain the original broad, inward-sloping silhouette. Two corner-cutting
    # passes soften the angular transitions without replacing the yoke with
    # a uniform, thin U-shaped strip.
    def mix(a,b,t):
        return tuple(tuple(p+(q-p)*t for p,q in zip(u,v))
                     for u,v in zip(a,b))
    for _ in range(2):
        smooth=[stations[0]]
        for a,b in zip(stations,stations[1:]):
            smooth.extend((mix(a,b,.25),mix(a,b,.75)))
        smooth.append(stations[-1])
        stations=smooth
    mesh+=swept_yoke(stations,.68,.065)
    # Shallow moulded axis hubs tucked into the arm, rather than external
    # cylinders like an exposed robot joint.
    for side in (-1,1):
        mesh+=cylinder("x",(side*.949,0,PIVOT[2]),.24,.25,.25,DARK,n=32)
        mesh+=cylinder("x",(side*1.377,0,PIVOT[2]),.026,.192,.192,"#41434a",n=32)
        mesh+=cylinder("x",(side*1.395,0,PIVOT[2]),.014,.111,.111,DARK,n=24)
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
    optical_start=len(mesh)
    # Starting at the front bore and moving backwards, surface normals
    # point into the tapered opening. Bands give depth and violet reflections.
    def optical_surface(stops,inward=False,emissive=False,n=48):
        # Many shallow rings interpolate the tint of the curved reflector.
        # Their geometry still rotates with the actual lamp head.
        for (ya,ra,ca),(yb,rb,cb) in zip(stops,stops[1:]):
            ca,cb=(tuple(int(c[i:i+2],16) for i in (1,3,5)) for c in (ca,cb))
            steps=3
            for i in range(steps):
                u,v=i/steps,(i+1)/steps
                t=(u+v)/2
                color="#%02x%02x%02x"%tuple(round(a+(b-a)*t) for a,b in zip(ca,cb))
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
    mesh[optical_start:]=[Face(f.points,f.color,f.emissive,True) for f in mesh[optical_start:]]
    # Retain the tilt joint but omit the small rear grille.
    for side in (-1,1):
        mesh+=cylinder("x",(side*.899,0,0),.035,.215,.215,DARK,n=32)
    return mesh


def make_wash_head():
    """A squat round wash fixture with seven optical cells."""
    mesh=circular_shell([(-.85,.84),(-.79,.90),(-.55,.92),(.20,.89),
                         (.52,.83),(.72,.72),(.82,.55),(.86,.15)],SHELL,n=48)
    mesh+=cylinder("y",(0,.861,0),.003,.15,.15,SHELL,n=40)

    # Use small front-facing tiles instead of a broad painter-sorted cap;
    # otherwise the face plate can conceal the cells at an oblique angle.
    def disk(x,z,y,stops,n=56,inner=0.):
        faces=[]
        for i in range(n):
            a,b=math.tau*i/n,math.tau*(i+1)/n
            def p(r,t):return (x+r*math.cos(t),y,z+r*math.sin(t))
            r0=inner
            for r1,color,optical in stops:
                pts=((x,y,z),p(r1,a),p(r1,b)) if not r0 else (
                     p(r0,a),p(r1,a),p(r1,b),p(r0,b))
                faces.append(Face(pts,color,optical,optical))
                r0=r1
        return faces
    ring=ellipse(.87,.87,56)
    mesh+=loft("y",(0,0,0),[(-.90,ring),(-.80,ring)],BLACK,caps=False)
    mesh+=disk(0,0,-.90,[(r,BLACK,False) for r in (.09,.18,.27,.36,.45,.54,.63,.72,.81,.87)])
    centers=[(0.,0.)]+[(.51*math.cos(i*math.tau/6),.51*math.sin(i*math.tau/6)) for i in range(6)]
    for x,z in centers:
        outer=ellipse(.22,.22,24)
        mesh+=loft("y",(x,0,z),[(-.965,outer),(-.901,outer)],DARK,caps=False)
        mesh+=disk(x,z,-.965,[(.22,DARK,False)],24,inner=.185)
        mesh+=disk(x,z,-.990,[(.07,"#eed2ff",True),
                                (.135,"#bf82ff",True),
                                (.185,"#a55aff",True)],28)
    for side in (-1,1):
        mesh+=cylinder("x",(side*.899,0,0),.035,.215,.215,DARK,n=32)
    return mesh


def make_beam_head():
    # Narrower lens shoulder and tapered back; preserve the tilt connection.
    mesh=make_head()
    def point(p):
        x,y,z=p
        if y<0:
            k=1.-.18*min(1.,max(0.,-y/.82))**1.4
        else:
            k=1.-.12*min(1.,y)**1.4
        return (x*k,y,z*k)
    return [Face(tuple(point(p) for p in f.points),f.color,
                 f.emissive,f.optical) for f in mesh]


def model_meshes(shape="spot",width=100,length=100):
    """Change model proportions while keeping the original common tilt pivot."""
    w,l=width/100,length/100
    head=make_wash_head() if shape=="wash" else make_beam_head() if shape=="beam" else make_head()
    def rescale(mesh, factors):
        if factors==(1.,1.,1.):
            return mesh
        return [Face(tuple(tuple(v*f for v,f in zip(p,factors)) for p in face.points),
                     face.color,face.emissive,face.optical) for face in mesh]
    return (rescale(make_base(),(w,1.,1.)),
            rescale(make_yoke(),(w,1.,1.)),
            rescale(head,(w,l,w)))


def optical_color(rgb, tint=None, dimmer=255):
    """Approximate tinted light while retaining the original purple gradient."""
    if tint is not None:
        peak=max(rgb)/255.
        rgb=tuple(round(peak*value) for value in tint)
    brightness=max(0,min(255,dimmer))/255.
    return tuple(round(5+(max(5,value)-5)*brightness) if brightness<1 else value
                 for value in rgb)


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
        return Face(tuple(points),face.color,face.emissive,face.optical)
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
        for face in faces:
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
                colors[face.color],face.emissive,19 if face.color in (METAL,EDGE) else 13,face.optical))

    def project_faces(self, camera, right, up, light, fill_light, halfway,
                      shift, origin, cx, cy, zoom, camera_world, right_world, up_world,
                      lens_state=(None,255)):
        # Rotate projection axes into the part's frame rather than copying and
        # rotating every face every frame. Shared vertices are projected once.
        offset=sub(shift,origin)
        x0=cx+zoom*dot(offset,right_world)
        y0=cy-zoom*dot(offset,up_world)
        depth0=dot(shift,camera_world)
        projected={}
        surfaces=[]
        vertices=self.vertices
        for ids,n,center,rgb,emissive,shine,optical in self.faces:
            if dot(n,camera)<=.00001:
                continue
            depth=depth0+dot(center,camera)
            factor=1.0 if emissive else .70+.65*max(0.,dot(n,light))+.19*max(0.,dot(n,fill_light))
            highlight=shine*max(0.,dot(n,halfway))**12
            r,g,b=rgb
            color=(min(255,round(r*factor+highlight)),min(255,round(g*factor+highlight)),
                   min(255,round(b*factor+highlight)))
            if optical:
                color=optical_color(color,*lens_state)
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


def split_part_cap(face):
    """Tessellate broad convex caps so small mounted parts remain visible."""
    if len(face.points)<=4:
        yield face
        return
    points=face.points;center=centroid(points)
    rings=max(1,min(4,math.ceil(max(math.dist(center,p) for p in points)/.4)))
    for a,b in zip(points,points[1:]+points[:1]):
        columns=max(1,min(4,math.ceil(math.dist(a,b)/.4)))
        for j in range(columns):
            p=add(a,scale(sub(b,a),j/columns));q=add(a,scale(sub(b,a),(j+1)/columns))
            for k in range(rings):
                outer=(k+1)/rings;inner=k/rings
                op=add(center,scale(sub(p,center),outer));oq=add(center,scale(sub(q,center),outer))
                if k==0:coords=(center,op,oq)
                else:coords=(add(center,scale(sub(p,center),inner)),op,oq,add(center,scale(sub(q,center),inner)))
                yield Face(coords,face.color,face.emissive,face.optical)


def part_mesh(part):
    """Local primitive mesh around the part's pivot."""
    kind=part["kind"];w,d,h=part["size"];color=part["color"]
    if kind=="group":return []
    if kind=="box":
        ring=profile(w,d,min(w,d)*.008,1)
        faces=loft("z",(0,0,0),[(-h/2,ring),(h/2,ring)],color)
    elif kind=="rounded":
        faces=bevel_box((0,0,0),w,d,h,min(w,d,h)*.19,color,min(w,d,h)*.07,3)
    elif kind=="cylinder":
        faces=cylinder("z",(0,0,0),h,w/2,d/2,color,n=20)
    elif kind=="polygon" and part.get("soft_edges") is True:
        # Round each hex corner with a short quadratic arc. Inset the two rims.
        n=part.get("sides",rig.DEFAULT_SIDES)
        ring=ellipse(w/2,d/2,n)
        if n<=8:
            def blend(a,b,t):return tuple(x+(y-x)*t for x,y in zip(a,b))
            rounded=[]
            for i,b in enumerate(ring):
                a=blend(b,ring[i-1],.105)
                c=blend(b,ring[(i+1)%n],.105)
                rounded.extend((a,blend(blend(a,b,.5),blend(b,c,.5),.5),c))
            ring=rounded
        bevel=min(.16*h,.032*min(w,d))
        inset=[(x*(1-2*bevel/w),y*(1-2*bevel/d)) for x,y in ring]
        faces=loft("z",(0,0,0),[(-h/2,inset),(-h/2+bevel,ring),
                               (h/2-bevel,ring),(h/2,inset)],color)
    elif kind=="polygon":
        faces=cylinder("z",(0,0,0),h,w/2,d/2,color,n=part.get("sides",rig.DEFAULT_SIDES))
    elif kind=="semicircle":
        # Half-ellipse cross-section, closed along its straight diameter.
        # With d=w/2 the curved outline is a true semicircle.
        ring=[(w/2*math.cos(math.pi*i/20),d*math.sin(math.pi*i/20)-d/2)
              for i in range(21)]
        faces=loft("z",(0,0,0),[(-h/2,ring),(h/2,ring)],color)
    elif kind=="hemisphere":
        # Flat base and rounded dome, extending from -h/2 to +h/2.
        rings=[]
        for i in range(10):
            a=math.pi/2*i/10
            rings.append((-h/2+h*math.sin(a),ellipse(w/2*math.cos(a),d/2*math.cos(a),32)))
        faces=loft("z",(0,0,0),rings,color,caps=False)
        base=tuple((x,y,-h/2) for x,y in reversed(rings[0][1]))
        faces.append(Face(base,color))
        top=tuple((x,y,rings[-1][0]) for x,y in rings[-1][1])
        apex=(0.,0.,h/2)
        for i in range(len(top)):
            faces.append(Face((top[i],top[(i+1)%len(top)],apex),color))
    elif kind=="cone":
        faces=loft("z",(0,0,0),[(-h/2,ellipse(w/2,d/2,32)),
                  (h/2,ellipse(w*.002,d*.002,32))],color)
    elif kind=="sphere":
        rings=[]
        for i in range(11):
            a=-math.pi/2+.0005+(math.pi-.001)*i/10
            rings.append((h/2*math.sin(a),ellipse(w/2*math.cos(a),d/2*math.cos(a),18)))
        faces=loft("z",(0,0,0),rings,color)
    else:
        # Torus with independently editable outer diameter and tube height.
        faces=[]
        def point(a,b):
            return ((.34+.16*math.cos(b))*w*math.cos(a),
                    (.34+.16*math.cos(b))*d*math.sin(a),h/2*math.sin(b))
        for i in range(24):
            a,b=math.tau*i/24,math.tau*(i+1)/24
            for j in range(8):
                u,v=math.tau*j/8,math.tau*(j+1)/8
                mid=(.34*w*math.cos((a+b)/2),.34*d*math.sin((a+b)/2),0.)
                faces.append(outward((point(a,u),point(b,u),point(b,v),point(a,v)),mid,color))
    optical=part["optical"]
    return [Face(tuple(add(p,part["offset"]) for p in f.points),
                 f.color,optical,optical) for cap in faces for f in split_part_cap(cap)]


