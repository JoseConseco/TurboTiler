import bpy, sys
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import _ext; t = _ext.core
import bpy.types as bt
s = bpy.context.scene.tiling_ai
s.trace_image = bpy.data.images.load("/tmp/trace_t/text.png"); s.trace_width = 2.0
r = bpy.ops.tiling_ai.trace(); o = bpy.context.active_object
dg = bpy.context.evaluated_depsgraph_get(); ev = o.evaluated_get(dg)
print("RESULT", r, o.type, type(o.data).__name__, "curves", len(o.data.curves), "points", len(o.data.points), "bbox", [tuple(round(c, 2) for c in o.bound_box[i]) for i in (0, 6)], flush=True)
bpy.ops.object.convert(target='CURVE'); bpy.ops.object.convert(target='MESH'); me = bpy.context.active_object
print("RESULT mesh verts", len(me.data.vertices), flush=True)
# --- svg export round trip: hair curves object + legacy curve
bpy.ops.wm.read_factory_settings(use_empty=True) if False else None
bpy.ops.tiling_ai.trace(); o = bpy.context.active_object
bpy.ops.tiling_ai.export_svg(filepath="/tmp/trace_t/out_hair.svg")
cu = bpy.data.curves.new("L", 'CURVE'); sp = cu.splines.new('BEZIER'); sp.bezier_points.add(2); sp.use_cyclic_u = True
for bp, (x, y) in zip(sp.bezier_points, ((0,0),(1,0),(1,1))): bp.co = (x, y, 0); bp.handle_left_type = bp.handle_right_type = 'FREE'; bp.handle_left = (x-.2, y, 0); bp.handle_right = (x+.2, y, 0)
lo = bpy.data.objects.new("L", cu); bpy.context.collection.objects.link(lo); bpy.context.view_layer.objects.active = lo
bpy.ops.tiling_ai.export_svg(filepath="/tmp/trace_t/out_legacy.svg"); print("RESULT svg done", flush=True)
