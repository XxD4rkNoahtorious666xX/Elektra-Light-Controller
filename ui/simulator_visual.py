"""Read-only compact 3D preview. Never sends DMX or opens an Art-Net socket."""
from math import dist, hypot
from PySide6 import QtCore as C, QtGui as G
import rig_model as rig
from light_groups import default_lenses, mapped_group_lenses
import simulator_mesh as mesh
from model_exchange import validate_for_channels, fixture_values
from interval_preview import IntervalPreview

CAMERA=mesh.unit((5.,-9.,4.6))
RIGHT=mesh.unit(mesh.cross((0,0,1),CAMERA))
UP=mesh.unit(mesh.cross(CAMERA,RIGHT))
LIGHT=mesh.unit((-3,-4,7))
AXES=(CAMERA,RIGHT,UP,LIGHT,mesh.unit((6,-1,3.8)),mesh.unit(mesh.add(LIGHT,CAMERA)))

class CardModel:
    def __init__(self, profile, count):
        self.profile=validate_for_channels(profile,count)
        self.interval_preview=IntervalPreview(self.profile) if self.profile.get("channel_rules") else None
        self.pose_overrides={}
        self.axis_overrides={}
        self.custom=self.profile['shape']=='custom'
        self.parts=self.profile.get('parts',[]) if self.custom else []
        self.words=rig.defaults(self.parts)
        self.angles=rig.advance_spin(self.parts,self.words,{},0.)
        self.values=dict(pan=None,tilt=None)
        self.lens=(None,255)
        self.groups=self.profile.get("light_groups",[])
        self.group_lenses=default_lenses(self.groups)
        self.mesh_groups={}
        self.last=None
        self.cache_key=None;self.pixmap=None
        if self.custom:
            self.meshes={p['id']:mesh.RenderMesh(mesh.part_mesh(p)) for p in self.parts if p['kind']!='group'}
            self.mesh_groups={self.meshes[p["id"]]:p["light_group"] for p in self.parts
                              if p["id"] in self.meshes and p.get("light_group") and p["optical"]}
        else:
            self.meshes=[mesh.RenderMesh(faces) for faces in mesh.model_meshes(self.profile['shape'],self.profile['width'],self.profile['length'])]

    def sample(self,frame,start,view,now,preview_hz=2.,animate=True):
        values,words=fixture_values(self.profile,frame,start)
        dt=0. if self.last is None else min(.2,max(0.,now-self.last))
        self.last=now
        new_words={**rig.defaults(self.parts),**words}
        angles=rig.advance_spin(self.parts,self.words,self.angles,dt)
        # Simulator mapping wins. If color or dimmer is not mapped, use ELC's
        # already-resolved light state; RGB groups are representative averages.
        rgb=values['rgb']
        if rgb is None:
            rgb=view.get('wheel_rgb')
        channel=self.profile['channels']['dimmer']
        gates=view.get('strobe_gates',{})
        gate=gates.get(channel-1,1) if channel else 1
        dim=values['dimmer']*gate if channel else None
        if rgb is None and view.get('rgb') is not None:
            if channel:
                rgb=view['rgb'];dim=255*gate # ELC RGB already includes dimmer
            else:
                # The ELC color already includes dimmer and strobe.
                rgb=view.get('visual_rgb',view['rgb']);dim=255
        brightness=view.get('visual_brightness',view.get('brightness'))
        if dim is None:dim=round(255*brightness) if brightness is not None else 255
        lens=(rgb,dim)
        group_lenses=mapped_group_lenses(self.groups,values.get("light_groups",{}),gates)
        interval_changed=False
        if getattr(self,"interval_preview",None) is not None:
            previous_strobes=dict(self.interval_preview.strobes)
            lens,group_lenses=self.interval_preview.sample(new_words,angles,values,view,now,preview_hz,animate)
            overrides=self.interval_preview.overrides
            pose_overrides={k[7:]:v for k,v in overrides.items() if k.startswith("motion:")}
            axis_overrides={k[5:]:v[1] for k,v in overrides.items() if k.startswith("axis:")}
            interval_changed=(pose_overrides!=self.pose_overrides or axis_overrides!=self.axis_overrides
                              or previous_strobes!=self.interval_preview.strobes)
            self.pose_overrides,self.axis_overrides=pose_overrides,axis_overrides
        changed=(interval_changed or values!=self.values or new_words!=self.words or angles!=self.angles or lens!=self.lens
                 or group_lenses!=self.group_lenses)
        self.values,self.words,self.angles,self.lens=values,new_words,angles,lens
        self.group_lenses=group_lenses
        if changed:self.cache_key=None
        return changed

    def interval_lenses(self):
        if self.interval_preview is None:return None
        lenses=dict(self.group_lenses)
        if not self.custom or any(p['optical'] and not p.get('light_group') for p in self.parts):
            color,dim=self.lens
            lenses['light:global']=(color if color is not None else (255,255,255),dim)
        return lenses

    def pose(self):
        if self.custom:
            all_transforms=rig.world_transforms(self.parts,self.words,self.angles,self.pose_overrides)
            return [(self.meshes[p['id']],*all_transforms[p['id']]) for p in self.parts if p['id'] in self.meshes]
        def axis(name):
            if name in self.axis_overrides:return self.axis_overrides[name]
            config=self.profile[name]
            word=self.values.get(name)
            return mesh.dmx_angle(32768 if word is None else word,config['travel'],config['offset'],config['invert'])
        pan=rig.axis_rotation((0,0,1),axis('pan'))
        tilt=rig.mm(pan,rig.axis_rotation((1,0,0),axis('tilt')))
        return [(self.meshes[0],rig.IDENTITY,rig.ZERO),(self.meshes[1],pan,rig.ZERO),
                (self.meshes[2],tilt,rig.mv(pan,mesh.PIVOT))]

    def draw(self,painter,rect):
        width,height=max(1,int(rect.width())),max(1,int(rect.height()))
        key=(width,height)
        if self.cache_key!=key:
            self.pixmap=G.QPixmap(width,height)
            self.pixmap.fill(C.Qt.GlobalColor.transparent)
            p=G.QPainter(self.pixmap);p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
            pose=self.pose()
            if self.custom:
                transforms=rig.world_transforms(self.parts,self.words,self.angles,self.pose_overrides)
                bounds=[]
                for part in self.parts:
                    if part['kind']=='group':continue
                    r,t=transforms[part['id']]
                    bounds.append((mesh.add(t,rig.mv(r,part['offset'])),hypot(*part['size'])/2))
                if bounds:
                    lower=[min(c[i]-rad for c,rad in bounds) for i in range(3)]
                    upper=[max(c[i]+rad for c,rad in bounds) for i in range(3)]
                    center=tuple((a+b)/2 for a,b in zip(lower,upper))
                    radius=max(.25,max(dist(c,center)+rad for c,rad in bounds))
                else:center,radius=(0,0,1),2.
                zoom=.47*min(width,height)/radius
            else:
                center=(0,0,1.73);zoom=min(width/4.3,height/4.35)
            common=(center,width/2,height/2,zoom,CAMERA,RIGHT,UP)
            faces=[]
            for m,r,t in pose:
                inverse=rig.transpose(r)
                local=tuple(rig.mv(inverse,a) for a in AXES)
                faces.extend(m.project_faces(*local,t,*common,lens_state=self.group_lenses.get(self.mesh_groups.get(m),self.lens)))
            colors={}
            for _,polygon,rgb in sorted(faces,key=lambda f:f[0]):
                if rgb not in colors:
                    c=G.QColor(*rgb);colors[rgb]=(G.QBrush(c),G.QPen(c,.45))
                brush,pen=colors[rgb];p.setPen(pen);p.setBrush(brush);p.drawPolygon(polygon)
            p.end();self.cache_key=key
        painter.drawPixmap(rect.topLeft(),self.pixmap)
