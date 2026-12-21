import ast,math,sys,unittest
from pathlib import Path
from dataclasses import dataclass
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import rig_model as rig
source=Path(__file__).resolve().parents[1]/'simulator_mesh.py'
tree=ast.parse(source.read_text())
nodes=[n for n in tree.body if not isinstance(n,(ast.Import,ast.ImportFrom)) and not (isinstance(n,ast.ClassDef) and n.name=='RenderMesh')]
ns=dict(math=math,dataclass=dataclass,rig=rig)
exec(compile(ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[])),str(source),'exec'),ns)
class GeometryTests(unittest.TestCase):
    def test_builtin_meshes(self):
        for name in ('spot','wash','beam'):
            result=ns['model_meshes'](name,82,79)
            self.assertEqual(len(result),3)
            self.assertTrue(all(result))
    def test_custom_geometry(self):
        for kind in rig.KINDS:
            faces=ns['part_mesh'](rig.new_part(kind=kind))
            self.assertEqual(bool(faces),kind!='group')
            self.assertTrue(all(math.isfinite(v) for face in faces for point in face.points for v in point))
if __name__=='__main__':unittest.main()
