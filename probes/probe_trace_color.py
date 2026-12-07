import bpy, sys, re
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import _ext; t = _ext.core
S = __import__("os").environ["TTAI_DECALS"].rstrip("/") + "/"      # a folder with badge_surf_C.png (a flat-colour RGBA decal)
s = bpy.context.scene.tiling_ai
s.trace_image = bpy.data.images.load(S + "badge_surf_C.png"); s.trace_width = 2.0
s.trace_despeckle = 40
for mode, kw in (("PALETTE", dict(trace_ncolors=5)), ("PALETTE", dict(trace_ncolors=1)), ("COLOR", dict(trace_color=(0.30, 0.63, 0.62), trace_tolerance=0.12)), ("ALPHA", {})):
    s.trace_mode = mode
    for k, v in kw.items(): setattr(s, k, v)
    s.trace_name = f"{mode}_{len(bpy.data.objects)}"
    r = bpy.ops.tiling_ai.trace(); o = bpy.context.active_object
    ca = o.data.attributes.get("color")
    cols = sorted({tuple(round(v ** (1/2.2), 2) for v in d.color[:3]) for d in ca.data}) if ca else None
    bpy.ops.object.mode_set(mode='OBJECT') if False else None
    out = f"/tmp/trace_t/surf_{mode}_{kw.get('trace_ncolors', 0)}.svg"
    bpy.ops.tiling_ai.export_svg(filepath=out)
    print("RESULT", mode, kw, r, "curves", len(o.data.curves), "colours", cols, flush=True)
    for ob in list(bpy.data.objects): pass
txt = open("/tmp/trace_t/surf_PALETTE_5.svg").read(); print("RESULT svg fills", re.findall(r'fill="(#[0-9a-f]{6})"', txt))
