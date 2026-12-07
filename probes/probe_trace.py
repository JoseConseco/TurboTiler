import sys, numpy as np, bpy
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import _ext; T = _ext.tracing
yy, xx = np.mgrid[0:300, 0:400]
m = ((xx - 100) ** 2 + (yy - 100) ** 2 < 80 ** 2) & ~((xx - 100) ** 2 + (yy - 100) ** 2 < 40 ** 2)      # ring
m |= (yy > 40) & (yy < 180) & (xx > 220) & (xx < 380) & ((yy - 40) * 160 < (xx - 220) * 140 + 0) | False  # blocky shape with corners
m[200:280, 40:360] = True                                                                                  # rectangle
paths, size = T.trace_mask(m)
print("RESULT paths", len(paths), "knots", [len(p) for p in paths])
def corner_count(p):
    c = 0
    for pt, a, b in p:
        va, vb = np.subtract(a, pt), np.subtract(b, pt)
        if np.linalg.norm(va) < 1e-6 or np.linalg.norm(vb) < 1e-6: c += 1
    return c
print("RESULT corners (zero-length handle)", [corner_count(p) for p in paths])
obj = T.make_hair_curves("traced", paths, size, width=2.0)
cd = obj.data
print("RESULT attrs", [(a.name, a.domain, a.data_type) for a in cd.attributes], flush=True)
print("RESULT", type(cd).__name__, "curves", len(cd.curves), "points", len(cd.points), "types", set(c.curve_type for c in cd.curves) if hasattr(cd.curves[0], 'curve_type') else '?', "cyclic", [c.cyclic for c in cd.curves][:3] if hasattr(cd.curves[0],'cyclic') else '?')
sys.stdout.flush()
dg = bpy.context.evaluated_depsgraph_get(); ev = obj.evaluated_get(dg)
print("RESULT evaluated points", len(ev.data.points), "bbox", [round(min(c[i] for c in obj.bound_box), 2) for i in range(3)], [round(max(c[i] for c in obj.bound_box), 2) for i in range(3)])
bpy.context.view_layer.objects.active = obj; obj.select_set(True)
bpy.ops.object.convert(target='CURVE'); c2 = bpy.context.active_object
bpy.ops.object.convert(target='MESH'); me = bpy.context.active_object
print("RESULT mesh", me.type, len(me.data.vertices), len(me.data.edges), flush=True)
import json
json.dump({"edges": [[list(me.data.vertices[v].co)[:2] for v in e.vertices] for e in me.data.edges],
           "knots": [[[list(pt), list(a), list(b)] for pt, a, b in kn] for kn in paths], "size": size}, open("/tmp/trace_t/dump.json", "w"))
