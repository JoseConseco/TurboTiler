import bpy
bpy.ops.import_curve.svg(filepath="/tmp/trace_t/out_hair.svg")
objs = [o for o in bpy.context.scene.objects if o.type == 'CURVE']
print("RESULT imported", len(objs), "splines", sum(len(o.data.splines) for o in objs), "bezier pts", sum(len(sp.bezier_points) for o in objs for sp in o.data.splines),
      "dims", [tuple(round(v, 2) for v in o.dimensions) for o in objs][:2])
