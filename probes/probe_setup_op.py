import bpy, os, sys, time, shutil, addon_utils
D = "/tmp/setup_test3"; shutil.rmtree(D, ignore_errors=True)
for f in ("main.py", "venv/bin/python", "custom_nodes/ComfyUI-Universal-Seamless-Tiles/seamless_dit.py", "models/diffusion_models/krea2_turbo_int8_convrot.safetensors", "models/text_encoders/qwen3vl_4b_int8_convrot.safetensors"):
    os.makedirs(os.path.dirname(f"{D}/{f}") or D, exist_ok=True); open(f"{D}/{f}", "w").write("x")
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import _ext
import _ext; t = _ext.core
pr = bpy.context.preferences.addons[_ext.PKG].preferences; pr.comfy_dir = D
print("RESULT before", t.setup_status(force=True))
print("RESULT check op", bpy.ops.tiling_ai.setup_check())
print("RESULT install op", bpy.ops.tiling_ai.setup_install('EXEC_DEFAULT'))
st = t._SETUP["state"]; t0 = time.time()
while not st["done"] and time.time() - t0 < 120: time.sleep(0.5)
print("RESULT state", {k: st[k] for k in ("msg", "frac", "error", "done")}, "%.0fs" % (time.time() - t0))
print("RESULT after", t.setup_status(force=True))
print("RESULT generate guard", end=" "); s = bpy.context.scene.tiling_ai; s.prompt = "x"
