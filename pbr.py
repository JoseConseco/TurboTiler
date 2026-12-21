"""PBR maps: Comfy Tatami (5 LoRAs on Qwen-Image-Edit-2509) turns a flat texture image into basecolor, normal, height, roughness and AO, and a
Principled BSDF material is built from them. Optional: its models (30 GB) are only downloaded from the 'PBR Maps' panel.

The maps keep tiling through the native SeamlessTiling nodes of ComfyUI 0.49+. An older ComfyUI gets the texture with a wrapped border that is
cropped off again (MARGIN): the height map can show a slight seam. The latent-rolling node that Generate uses is no option here:
it needs several sampling steps, Tatami has one."""
import http.client
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import uuid

import bpy
import numpy as np
from bpy.types import Operator, Panel

from . import core, installer

MARGIN = 96                                              # px of wrapped border on every side (multiple of 16)
MAX_SIDE = 2048
UNET = "qwen_image_edit_2509_int8_convrot.safetensors"
# map -> (conditioning, vae, MarigoldV2PostProcess prediction or None)
MAPS = {
    "basecolor": ("albedo", "albedo", "albedo"),
    "roughness": ("albedo", "albedo", None),
    "normal": ("normals", "normals", "normals"),
    "height": ("depth", "depth_log_stage2", "depth"),
    "ao": ("depth", "depth_log_stage2", None),
}
_RUN = {"state": None, "status": ""}


# ---------------------------------------------------------------- ComfyUI graph (worker side: no bpy)
def build_graph(image_name, width, height, maps, margin=0):
    """width / height: size of the maps; margin: border of the uploaded image to crop off, 0 = none, tile with the native nodes"""
    g = {}

    def node(key, cls, **inputs):
        g[key] = {"class_type": cls, "inputs": inputs}
        return [key, 0]
    img = node("image", "LoadImage", image=image_name)
    model = node("unet", "UNETLoader", unet_name=UNET, weight_dtype="default")
    if not margin:
        model = node("tile", "SeamlessTiling", model=model, tile_x=True, tile_y=True)
    model = node("shift", "ModelSamplingAuraFlow", model=model, shift=1.73, sampling="img_to_img_velocity")
    noise = node("noise", "DisableNoise")
    sampler = node("sampler", "KSamplerSelect", sampler_name="euler")
    sigmas = node("sigmas", "ManualSigmas", sigmas="0.5, 0")
    for m in maps:
        cond, vae, post = MAPS[m]
        c = node("cond_" + cond, "ConditioningLoader", conditioning_name=f"marigold_v2_{cond}_conditioning.safetensors")
        v = node("vae_" + vae, "VAELoader", vae_name=f"marigold_v2_{vae}_vae.safetensors")
        if not margin:
            v = node("tile_" + vae, "SeamlessTilingVAE", vae=v, tile_x=True, tile_y=True)
        lat = node("latent_" + vae, "VAEEncode", pixels=img, vae=v)
        lora = node("lora_" + m, "LoraLoaderModelOnly", model=model, lora_name=f"comfy_tatami_{m}.safetensors", strength_model=1.0)
        guider = node("guider_" + m, "BasicGuider", model=lora, conditioning=c)
        out = node("sample_" + m, "SamplerCustomAdvanced", noise=noise, guider=guider, sampler=sampler, sigmas=sigmas, latent_image=lat)
        out = node("decode_" + m, "VAEDecode", samples=out, vae=v)
        if post:
            out = node("post_" + m, "MarigoldV2PostProcess", image=out, prediction=post)
        if margin:
            out = node("crop_" + m, "ImageCrop", image=out, width=width, height=height, x=margin, y=margin)
        node("save_" + m, "SaveImageAdvanced", images=out, filename_prefix="tiling_ai_" + m, format="png",
             **{"format.bit_depth": "16-bit" if m == "height" else "8-bit", "format.input_color_space": "sRGB",
                "format.channels": "RGB (3 channels)" if m in {"basecolor", "normal"} else "grayscale (1 channel)"})
    return g


def _conditioning_input(cfg):
    """name of the file input of ConditioningLoader, as the server reports it"""
    info = core._api(cfg.port, "/object_info/ConditioningLoader").get("ConditioningLoader")
    if not info:
        raise RuntimeError("This ComfyUI is too old for the PBR maps (0.46 or newer needed): update it")
    return next(iter(info["input"]["required"]))


def run_job(state, cfg, job):
    """one texture -> {map: path of the saved PNG}, or None when cancelled"""
    graph = build_graph(job["input"], job["width"], job["height"], job["maps"], job["margin"])
    key = _conditioning_input(cfg)
    for n in graph.values():
        if n["class_type"] == "ConditioningLoader":
            n["inputs"] = {key: next(iter(n["inputs"].values()))}
    pid = core._api(cfg.port, "/prompt", {"prompt": graph, "client_id": str(uuid.uuid4())})["prompt_id"]
    t0 = time.time()
    while True:
        if state["cancel"]:
            for path, data in (("/queue", {"delete": [pid]}), ("/interrupt", {"prompt_id": pid})):
                try:
                    core._api(cfg.port, path, data, timeout=5)
                except Exception:  # noqa: BLE001, S110
                    pass
            return None
        h = core._api(cfg.port, "/history/" + pid, timeout=60)
        if pid in h:
            break
        if time.time() - t0 > 3600:
            raise RuntimeError("ComfyUI did not finish the maps in 60 minutes")
        state["msg"] = f"{job['label']}: PBR maps... {time.time() - t0:.0f} s"
        time.sleep(0.7)
    st = h[pid]["status"]
    if st["status_str"] != "success":
        err = next((d.get("exception_message", "") for k, d in st.get("messages", []) if k == "execution_error"), "")
        raise RuntimeError("ComfyUI error: " + (err.strip() or json.dumps(st))[:400])
    files = {}
    for m in job["maps"]:
        info = h[pid]["outputs"]["save_" + m]["images"][0]
        q = urllib.parse.urlencode({"filename": info["filename"], "subfolder": info.get("subfolder", ""), "type": info.get("type", "output")})
        with core._OPENER.open(core.base_url(cfg.port) + "/view?" + q, timeout=120) as r:
            data = r.read()                                   # the file as saved: the height map stays 16-bit
        with open(job["out"][m], "wb") as f:
            f.write(data)
        files[m] = job["out"][m]
    return files


def _worker(state, cfg, jobs):
    """thread: HTTP + file IO only"""
    try:
        state["msg"] = "Starting ComfyUI..."
        if not core.wait_for_server(state, cfg):
            return
        for job in jobs:
            files = run_job(state, cfg, job)
            if files is None:
                return
            state["results"].append((job, files))
    except urllib.error.HTTPError as e:
        state["error"] = f"ComfyUI refused the request ({e.code}): " + e.read().decode("utf-8", "replace")[:300]
    except (OSError, http.client.HTTPException) as e:
        state["error"] = f"ComfyUI stopped answering ({e}); see {core.SERVER_LOG}"
    except Exception as e:  # noqa: BLE001
        state["error"] = str(e) or type(e).__name__
    finally:
        state["done"] = True


# ---------------------------------------------------------------- main thread helpers
def map_size(w, h, choice):
    """size of the maps: 'IMAGE' keeps the size of the image; both sides are multiples of 16 and at most MAX_SIDE"""
    target = max(w, h) if choice == 'IMAGE' else int(choice)
    k = min(target, MAX_SIDE) / max(w, h)
    return tuple(max(256, round(v * k / 16) * 16) for v in (w, h))


def prepare_input(img, folder, choice, margin):
    """-> (file name, width, height): the texture, resized and with a wrapped border of margin px, saved into the input folder of ComfyUI"""
    a = core.image_to_array(img)
    w, h = map_size(a.shape[1], a.shape[0], choice)
    if a.shape[:2] != (h, w):
        t = core.array_to_png(a)
        try:
            t.scale(w, h)
            a = core.image_to_array(t)
        finally:
            bpy.data.images.remove(t)
    t = core.array_to_png(np.pad(a, ((margin, margin), (margin, margin), (0, 0)), mode="wrap"))
    name = f"_tiling_ai_pbr_{uuid.uuid4().hex[:8]}.png"
    try:
        os.makedirs(folder, exist_ok=True)
        t.filepath_raw = os.path.join(folder, name); t.file_format = 'PNG'; t.save()
    finally:
        bpy.data.images.remove(t)
    return name, w, h


def output_paths(out_dir, base, maps):
    """<base>_<map>.png; <base>_v02_<map>.png ... when a file is already there (nothing is overwritten)"""
    i = 1
    while True:
        stem = base if i == 1 else f"{base}_v{i:02d}"
        p = {m: os.path.join(out_dir, f"{stem}_{m}.png") for m in maps}
        if not any(os.path.exists(x) for x in p.values()):
            return stem, p
        i += 1


# node names are ours (not localized), so the panel finds the sliders again
SLIDERS = (("TT Normal", "Strength", "Normal"), ("TT AO", "Factor", "AO"), ("TT Roughness", 1, "Roughness"), ("TT Height", "Scale", "Height"))


def make_material(name, source, files, use_source_color=False):
    """Principled BSDF material from {map: path}. source: the original texture (kept in the material, unused when the basecolor map is)"""
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    def node(cls, x, y, name=None):
        n = nt.nodes.new(cls); n.location = (x, y)
        if name:
            n.name = n.label = name
        return n
    out = node("ShaderNodeOutputMaterial", 600, 0)
    bsdf = node("ShaderNodeBsdfPrincipled", 260, 0)
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    mapping = node("ShaderNodeMapping", -1000, 0, "TT Mapping")
    nt.links.new(node("ShaderNodeTexCoord", -1200, 0).outputs["UV"], mapping.inputs["Vector"])

    def tex(image, x, y, label):
        n = node("ShaderNodeTexImage", x, y); n.image = image; n.label = label
        nt.links.new(mapping.outputs["Vector"], n.inputs["Vector"])
        return n.outputs["Color"]
    col = {}
    for i, m in enumerate(x for x in MAPS if x in files):
        img = bpy.data.images.load(files[m], check_existing=True)
        if m != "basecolor":
            img.colorspace_settings.name = 'Non-Color'
        col[m] = tex(img, -760, 500 - i * 300, m)
    original = tex(source, -760, 800, "original")
    color = original if use_source_color or "basecolor" not in col else col["basecolor"]
    if "ao" in col:
        mix = node("ShaderNodeMix", -60, 400, "TT AO")
        mix.data_type = 'RGBA'; mix.blend_type = 'MULTIPLY'
        socks = [s for s in mix.inputs if s.enabled]          # Factor, A, B of the colour mode
        socks[0].default_value = 0.5
        nt.links.new(color, socks[1]); nt.links.new(col["ao"], socks[2])
        color = next(s for s in mix.outputs if s.enabled)
    nt.links.new(color, bsdf.inputs["Base Color"])
    if "roughness" in col:
        mul = node("ShaderNodeMath", -60, 100, "TT Roughness")
        mul.operation = 'MULTIPLY'; mul.use_clamp = True; mul.inputs[1].default_value = 1.0
        nt.links.new(col["roughness"], mul.inputs[0]); nt.links.new(mul.outputs[0], bsdf.inputs["Roughness"])
    if "normal" in col:                                       # Tatami writes OpenGL (+Y) normals, as Blender expects
        nm = node("ShaderNodeNormalMap", -60, -150, "TT Normal")
        nt.links.new(col["normal"], nm.inputs["Color"]); nt.links.new(nm.outputs[0], bsdf.inputs["Normal"])
    if "height" in col:                                       # with a normal map: real displacement, off until the slider is raised (the normal map
        bump = "normal" not in col                            # has the detail, and it needs a dense mesh). Without one: bump, visible on any mesh
        d = node("ShaderNodeDisplacement", 260, -400, "TT Height")
        d.inputs["Midlevel"].default_value = 0.5; d.inputs["Scale"].default_value = 0.05 if bump else 0.0
        nt.links.new(col["height"], d.inputs["Height"]); nt.links.new(d.outputs[0], out.inputs["Displacement"])
        mat.displacement_method = 'BUMP' if bump else 'DISPLACEMENT'
    return mat


def assign_material(obj, mat):
    """into the active slot; a material that loses its last user is kept (fake user)"""
    if obj is None or obj.type not in {'MESH', 'CURVE', 'CURVES', 'SURFACE', 'FONT', 'META', 'VOLUME'} or not obj.is_editable:
        return False
    if not obj.material_slots:
        obj.data.materials.append(mat)
        return True
    slot = obj.material_slots[obj.active_material_index]
    old = slot.material
    slot.material = mat
    if old is not None and old.users == 0:
        old.use_fake_user = True
    return True


# ---------------------------------------------------------------- operator
def start_problem(s):
    if _RUN["state"] is not None or core._RUN["state"] is not None:
        return "A generation is already running"
    if not installer.is_ready(core.pbr_status(force=True)):
        return "PBR maps are not set up: use 'Download PBR models' in the PBR Maps panel"
    if s.out_dir.startswith("//") and not bpy.data.filepath:
        return "Save the .blend file first, or choose an output folder"
    return None


class TTAI_OT_pbr(Operator):
    bl_idname = "tiling_ai.pbr"
    bl_label = "Make PBR Material"
    bl_description = "Estimate basecolor, normal, height, roughness and AO from the texture and build a material from them (Comfy Tatami)"
    bl_options = {'INTERNAL'}

    images: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})          # JSON list of image names; empty = the image of the panel
    _timer = None

    @classmethod
    def poll(cls, context):
        return _RUN["state"] is None and core._RUN["state"] is None

    def execute(self, context):
        s = context.scene.tiling_ai
        prob = start_problem(s)
        names = json.loads(self.images) if self.images else ([s.pbr_image.name] if s.pbr_image else [])
        sources = [bpy.data.images[n] for n in names if n in bpy.data.images]
        if not prob and not sources:
            prob = "Pick a texture image"
        if prob:
            _RUN["status"] = "Error: " + prob if self.images else ""
            self.report({'ERROR'}, prob); return {'CANCELLED'}
        cfg = core.run_config()
        out_dir = os.path.abspath(os.path.expanduser(bpy.path.abspath(s.out_dir)))
        maps = [m for m in MAPS if m in s.pbr_maps]
        if not maps:
            self.report({'ERROR'}, "Pick at least one map"); return {'CANCELLED'}
        margin = 0 if installer.has_native_tiling(cfg.comfy_dir) else MARGIN
        self.inputs = []
        jobs = []
        try:
            os.makedirs(out_dir, exist_ok=True)
            for img in sources:
                name, w, h = prepare_input(img, os.path.join(cfg.comfy_dir, "input"), s.pbr_size, margin)
                self.inputs.append(os.path.join(cfg.comfy_dir, "input", name))
                stem, out = output_paths(out_dir, bpy.path.clean_name(os.path.splitext(img.name)[0]) or "texture", maps)
                jobs.append({"input": name, "width": w, "height": h, "margin": margin, "maps": maps, "out": out, "label": stem, "source": img.name})
        except Exception as e:  # noqa: BLE001
            for p in self.inputs:
                core._remove_file(p)
            self.report({'ERROR'}, str(e)); return {'CANCELLED'}
        self.use_source = s.pbr_color == 'ORIGINAL'
        self.assign_to = context.active_object.name if s.pbr_assign and context.active_object else None
        self.made = 0
        self.state = {"msg": "Starting...", "cancel": False, "done": False, "error": None, "results": []}
        _RUN.update(state=self.state, status="Starting...")
        threading.Thread(target=_worker, args=(self.state, cfg, jobs), daemon=True).start()
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.4, window=context.window); wm.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _take_results(self):
        while self.state["results"]:
            job, files = self.state["results"].pop(0)
            src = bpy.data.images.get(job["source"])
            if src is None:
                raise RuntimeError(f"The image '{job['source']}' was removed; its maps are saved next to {job['label']}")
            mat = make_material(job["label"], src, files, self.use_source)
            obj = bpy.data.objects.get(self.assign_to) if self.assign_to and not self.made else None
            if not assign_material(obj, mat):
                mat.use_fake_user = True                      # not on an object yet: must survive saving
            self.made += 1
            bpy.ops.ed.undo_push(message="PBR material")
            self.report({'INFO'}, f"Material '{mat.name}' made")

    def _finish(self, context):
        if self._timer is not None:
            context.window_manager.event_timer_remove(self._timer); self._timer = None
        for p in self.inputs:
            core._remove_file(p)
        if _RUN["state"] is self.state:
            _RUN["state"] = None
        for area in context.screen.areas:
            area.tag_redraw()

    def modal(self, context, event):
        if event.type == 'ESC' and event.value == 'PRESS':
            self.state["cancel"] = True
            return {'RUNNING_MODAL'}
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        st = self.state
        try:
            _RUN["status"] = st["msg"]
            done = st["done"]                                 # read first: the last result is appended before it is set
            if not st["cancel"]:
                self._take_results()
            if done:
                self._finish(context)
                if st["error"]:
                    _RUN["status"] = "Error: " + st["error"]; self.report({'ERROR'}, st["error"])
                    return {'CANCELLED'}
                _RUN["status"] = "Cancelled" if st["cancel"] else f"Done: {self.made} material(s)"
                return {'FINISHED'}
        except Exception as e:  # noqa: BLE001
            st["cancel"] = True
            self._finish(context)
            _RUN["status"] = "Error: " + str(e); self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        for area in context.screen.areas:
            area.tag_redraw()
        return {'PASS_THROUGH'}

    def cancel(self, context):
        self.state["cancel"] = True
        self._finish(context)


# ---------------------------------------------------------------- UI
class TTAI_PT_pbr(Panel):
    bl_label = "PBR Maps"
    bl_idname = "TTAI_PT_pbr"
    bl_order = 1
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "TurboTiler"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        s = context.scene.tiling_ai
        if not installer.is_ready(core.pbr_status()) or core.install_running():
            core.draw_pbr_setup(self.layout)
        elif not installer.has_native_tiling(core.comfy_dir()):
            self.layout.label(text="ComfyUI 0.49+ makes cleaner seams", icon='INFO')
        col = self.layout.column(align=True)
        core._image_picker(col, s, "pbr_image")
        col.separator()
        col.prop(s, "pbr_size")
        col.prop(s, "pbr_color")
        col.row(align=True).prop(s, "pbr_maps")
        col.prop(s, "pbr_assign")
        col.prop(s, "pbr_auto")
        col.separator()
        running = _RUN["state"] is not None
        row = col.row(); row.scale_y = 1.4
        row.operator("tiling_ai.pbr", icon='MATERIAL', text="Making maps..." if running else "Make PBR Material")
        if _RUN["status"]:
            col.label(text=_RUN["status"])
        if running:
            col.label(text="Esc cancels", icon='INFO')
        mat = context.active_object.active_material if context.active_object else None
        nodes = mat.node_tree.nodes if mat is not None and mat.node_tree else None
        found = [(nodes[n].inputs[sock], text) for n, sock, text in SLIDERS if n in nodes] if nodes else []
        if found:
            box = self.layout.box().column(align=True)
            box.label(text=mat.name, icon='MATERIAL')
            for sock, text in found:
                box.prop(sock, "default_value", text=text)
            if "TT Height" in nodes:
                box.prop(mat, "displacement_method", text="")


@bpy.app.handlers.persistent
def _on_load_pre(*_):
    if _RUN["state"] is not None:
        _RUN["state"]["cancel"] = True
        _RUN.update(state=None, status="Cancelled (file loaded)")


def register():
    bpy.app.handlers.load_pre.append(_on_load_pre)


def unregister():
    if _RUN["state"] is not None:
        _RUN["state"]["cancel"] = True
        _RUN["state"] = None
    if _on_load_pre in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load_pre)
