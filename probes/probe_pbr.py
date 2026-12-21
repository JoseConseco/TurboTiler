"""PBR material + input preparation + model plan, without ComfyUI. Usage: blender -b --factory-startup -P probe_pbr.py -- <folder with knit_<map>_00001.png>"""
import importlib, os, sys, tempfile
import bpy, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _ext
c, i = _ext.core, _ext.installer; pbr = importlib.import_module(_ext.PKG + ".pbr")
src = sys.argv[sys.argv.index("--") + 1]; T = tempfile.mkdtemp()
files = {m: f"{src}/knit_{m}_00001.png" for m in pbr.MAPS}
im = bpy.data.images.load(files["basecolor"]); im.name = "knit"
for orig in (False, True):
    m = pbr.make_material("mat", im, files, orig); nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    print("RESULT material", m.name, "links", len(nt.links), "invalid", sum(not l.is_valid for l in nt.links), "linked", [x.name for x in b.inputs if x.is_linked], "disp", m.displacement_method)
    ao = nt.nodes["TT AO"]; print("RESULT ao inputs", [(s.name, s.type, s.links[0].from_node.label if s.is_linked else s.default_value) for s in ao.inputs if s.enabled])
    print("RESULT sliders", [(t, nt.nodes[n].inputs[k].default_value) for n, k, t in pbr.SLIDERS])
m = pbr.make_material("rh", im, {k: files[k] for k in ("roughness", "height")}); n = m.node_tree.nodes
print("RESULT rough+height", m.displacement_method, "scale %.2f" % n["TT Height"].inputs["Scale"].default_value, "color from", next(x for x in n if x.type == 'BSDF_PRINCIPLED').inputs["Base Color"].links[0].from_node.label, [t for k, _, t in pbr.SLIDERS if k in n])
h = next(x for x in bpy.data.images if "height" in x.name); a = np.array(h.pixels[:4 * h.size[0] * 200])[::4]
print("RESULT height", h.is_float, h.colorspace_settings.name, "levels", len(np.unique(a)))
print("RESULT sizes", [pbr.map_size(*x) for x in ((1024, 1024, 'IMAGE'), (4096, 2048, 'IMAGE'), (1000, 700, '1024'), (512, 512, '2048'))])
name, w, hh = pbr.prepare_input(im, T, 'IMAGE', pbr.MARGIN); p = bpy.data.images.load(f"{T}/{name}"); A = c.image_to_array(p); M = pbr.MARGIN
print("RESULT input", tuple(p.size), "wraps", bool(np.allclose(A[:, :M], A[:, w:w + M]) and np.allclose(A[:M], A[hh:hh + M])), "same pixels", float(abs(A[M:-M, M:-M] - c.image_to_array(im)).max()))
bpy.ops.mesh.primitive_plane_add(); o = bpy.context.object
print("RESULT assign", pbr.assign_material(o, bpy.data.materials[0]), pbr.assign_material(o, bpy.data.materials[1]), o.active_material.name, "old kept", bpy.data.materials[0].users)
print("RESULT empty plan", len(i.plan_pbr(T)), "%.1f GB" % (sum(x[2] for x in i.plan_pbr(T)) / 1e9), "ready", i.is_ready(i.check_pbr(T)))
stem, out = pbr.output_paths(T, "a", ["ao"]); open(out["ao"], "w").close(); print("RESULT names", stem, pbr.output_paths(T, "a", ["ao"])[0])
