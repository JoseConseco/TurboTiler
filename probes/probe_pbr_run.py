"""End to end: the worker of the PBR maps against a real ComfyUI. Needs a GPU. Environment: PBR_COMFY, PBR_PORT, PBR_IMAGE, PBR_OUT, PBR_SIZE (IMAGE / 2048)"""
import importlib, os, sys, time
import bpy, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _ext
c, i, E = _ext.core, _ext.installer, os.environ; pbr = importlib.import_module(_ext.PKG + ".pbr")
p = bpy.context.preferences.addons[_ext.PKG].preferences; p.comfy_dir = E["PBR_COMFY"]; p.port = int(E["PBR_PORT"])
print("RESULT ready", i.is_ready(c.pbr_status(force=True)), "native", i.has_native_tiling(p.comfy_dir))
cfg = c.run_config(); im = bpy.data.images.load(E["PBR_IMAGE"]); margin = 0 if i.has_native_tiling(p.comfy_dir) else pbr.MARGIN
name, w, h = pbr.prepare_input(im, cfg.comfy_dir + "/input", E.get("PBR_SIZE", "IMAGE"), margin)
os.makedirs(E["PBR_OUT"], exist_ok=True); stem, out = pbr.output_paths(E["PBR_OUT"], "tex", list(pbr.MAPS))
st = {"msg": "", "cancel": False, "done": False, "error": None, "results": []}; t = time.time()
try:
    pbr._worker(st, cfg, [{"input": name, "width": w, "height": h, "margin": margin, "maps": list(pbr.MAPS), "out": out, "label": stem, "source": im.name}])
finally:
    c._remove_file(cfg.comfy_dir + "/input/" + name); c.stop_server(cfg.port)
print("RESULT", "%.0f s (with server start)" % (time.time() - t), "error", st["error"], "maps", len(st["results"] and st["results"][0][1]))
for m, f in (st["results"][0][1] if st["results"] else {}).items():
    x = bpy.data.images.load(f); x.colorspace_settings.name = 'Non-Color'; print("RESULT", m, tuple(x.size), "seam %.2f" % c.seam_ratio(c.image_to_array(x)))
if st["results"]:
    mat = pbr.make_material(stem, im, st["results"][0][1]); print("RESULT material", mat.name)
