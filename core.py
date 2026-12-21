"""TurboTiler: preferences, ComfyUI client, generate / trace / setup operators and the panels (registered by auto_load)."""
import http.client
import json
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from types import SimpleNamespace

import bpy
import numpy as np
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, PointerProperty, StringProperty)
from bpy.types import AddonPreferences, Operator, Panel, PropertyGroup

from . import installer, tracing

SERVER_LOG = os.path.join(tempfile.gettempdir(), "tiling_ai_comfy.log")
DEFAULT_COMFY_DIR = os.path.join(os.path.expanduser("~"), "ComfyUI")
_SERVER_PROC = None
_SETUP = {"state": None, "thread": None, "kind": ""}                 # running install (installer.run_install state dict)
_STATUS_CACHE = {"t": 0.0, "key": None, "val": None}
_PBR_CACHE = {"t": 0.0, "key": None, "val": None}
_RUN = {"state": None, "status": ""}                     # the running generate (state dict of its worker) and the status line

# ---------------------------------------------------------------- preferences
class TTAI_Preferences(AddonPreferences):
    bl_idname = __package__

    comfy_dir: StringProperty(name="ComfyUI folder", subtype='DIR_PATH', default=DEFAULT_COMFY_DIR,
                              description="Your existing ComfyUI folder (the one with main.py), or an empty / new folder to install ComfyUI into")
    python: StringProperty(name="Python (optional)", subtype='FILE_PATH', default="",
                           description="Python executable that runs your ComfyUI, when it is not in a 'venv' / '.venv' folder inside the ComfyUI folder (conda, system Python...)")
    port: IntProperty(name="Port", default=8188, min=1024, max=65535)
    server_args: StringProperty(name="Server arguments", default="--cache-classic", description="Extra command line arguments for ComfyUI's main.py")
    unet: StringProperty(name="Diffusion model", default="krea2_turbo_int8_convrot.safetensors")
    clip: StringProperty(name="Text encoder", default="qwen3vl_4b_int8_convrot.safetensors")
    vae: StringProperty(name="VAE", default="qwen_image_vae.safetensors")

    def draw(self, context):
        col = self.layout.column()
        for p in ("comfy_dir", "python", "port", "server_args", "unet", "clip", "vae"):
            col.prop(self, p)
        draw_setup(col)


class _Defaults:
    comfy_dir = DEFAULT_COMFY_DIR
    python = ""
    server_args = "--cache-classic"
    port = 8188
    unet = "krea2_turbo_int8_convrot.safetensors"
    clip = "qwen3vl_4b_int8_convrot.safetensors"
    vae = "qwen_image_vae.safetensors"


def prefs():
    a = bpy.context.preferences.addons.get(__package__)
    return a.preferences if a is not None else _Defaults()


def _abs(path):
    """absolute path of a preference; '' for an empty one or a '//' path in an unsaved file (it would point at the file system root)"""
    if not path or (path.startswith("//") and not bpy.data.filepath):
        return ""
    return os.path.abspath(os.path.expanduser(bpy.path.abspath(path)))


def comfy_dir():
    return _abs(prefs().comfy_dir)


def python_override():
    return _abs(prefs().python)


def model_names():
    p = prefs()
    return {"unet": p.unet, "clip": p.clip, "vae": p.vae}


def setup_status(force=False):
    """dict from installer.check, cached for 2 s (the panel redraws a lot)"""
    key = (comfy_dir(), python_override(), tuple(model_names().values()))
    c = _STATUS_CACHE
    if force or c["key"] != key or time.time() - c["t"] > 2.0:
        c.update(t=time.time(), key=key, val=installer.check(key[0], model_names(), key[1]))
    return c["val"]


def pbr_status(force=False):
    """dict from installer.check_pbr, cached for 2 s"""
    key = (comfy_dir(), python_override())
    c = _PBR_CACHE
    if force or c["key"] != key or time.time() - c["t"] > 2.0:
        c.update(t=time.time(), key=key, val=installer.check_pbr(*key))
    return c["val"]


def install_running(kind=None):
    run = _SETUP["state"]
    return run is not None and not run["done"] and kind in (None, _SETUP["kind"])


def _draw_install_state(col, kind):
    """progress or the last message of an install of this kind. True while it runs."""
    run = _SETUP["state"] if _SETUP["kind"] == kind else None
    if install_running(kind):
        col.separator()
        col.progress(factor=min(max(run["frac"], 0.0), 1.0), type='BAR', text=run["msg"][:70])
        col.operator("tiling_ai.setup_cancel", icon='CANCEL')
        return True
    if run is not None and run["error"]:
        for line in run["error"].splitlines()[:6]:
            col.label(text=line[:90], icon='ERROR')
    elif run is not None and run["msg"]:
        col.label(text=run["msg"][:90], icon='INFO')
    return False


def draw_pbr_setup(layout):
    st = pbr_status()
    col = layout.box().column(align=True)
    if not (st["comfy"] and st["venv"]):
        col.label(text="Set up ComfyUI first (TurboTiler panel)", icon='ERROR')
        return
    if not st["nodes"]:
        col.label(text="Update ComfyUI: 0.46 or newer is needed", icon='ERROR')
    missing = [b for f, b in installer.PBR_FILES.items() if not st[f]]
    if missing:
        col.label(text=f"Models: {len(missing)} of {len(installer.PBR_FILES)} files missing ({sum(missing) / 1e9:.1f} GB)", icon='X')
    if not _draw_install_state(col, "PBR") and missing:
        row = col.row(align=True); row.enabled = not install_running()
        row.operator("tiling_ai.setup_install_pbr", icon='IMPORT')


def draw_setup(layout):
    """setup checklist + install button (used in the preferences and at the top of the panel when something is missing)"""
    st = setup_status()
    names = model_names()
    box = layout.box()
    col = box.column(align=True)
    labels = (("comfy", "ComfyUI"), ("venv", "Python environment"), ("node", "Seamless tile nodes"), ("unet", "Model: " + names["unet"]),
              ("clip", "Model: " + names["clip"]), ("vae", "Model: " + names["vae"]))
    for k, t in labels:
        col.label(text=t, icon='CHECKMARK' if st[k] else 'X')
    if not _draw_install_state(col, "MAIN"):
        row = col.row(align=True)
        if not installer.is_ready(st):
            row.operator("tiling_ai.setup_install", icon='IMPORT')
        row.operator("tiling_ai.setup_check", icon='FILE_REFRESH', text="Check")


# ---------------------------------------------------------------- ComfyUI client (no bpy below this line until the image helpers:
# these run in the worker thread and get everything through `cfg`, made by run_config() on the main thread)
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # 127.0.0.1 must never go through a system proxy
_UP = {"t": 0.0, "port": None, "v": False}


def run_config():
    """main thread: everything a worker needs from the preferences"""
    p = prefs()
    d = comfy_dir()
    return SimpleNamespace(port=int(p.port), unet=p.unet, clip=p.clip, vae=p.vae, comfy_dir=d, server_args=p.server_args,
                           python=installer.find_python(d, python_override()) if d else None)


def base_url(port):
    return f"http://127.0.0.1:{port}"


def server_up(port, timeout=2.0):
    try:
        with _OPENER.open(base_url(port) + "/system_stats", timeout=timeout) as r:
            r.read()
        return True
    except Exception:  # noqa: BLE001
        return False


def server_up_cached():
    """for panel drawing: asks the server at most every 3 s"""
    port = int(prefs().port)
    if _UP["port"] != port or time.time() - _UP["t"] > 3.0:
        _UP.update(t=time.time(), port=port, v=server_up(port, timeout=0.5))
    return _UP["v"]


def _pid_file(port):
    return os.path.join(tempfile.gettempdir(), f"tiling_ai_comfy_{port}.pid")


def start_server(cfg):
    """Start ComfyUI if it is not running. A server of ours that is alive but has not answered for 5 minutes is replaced."""
    global _SERVER_PROC
    if server_up(cfg.port):
        return
    if _SERVER_PROC is not None and _SERVER_PROC.poll() is None:
        if time.time() - _UP.get("started", 0.0) < 300:
            return                                            # still starting
        stop_server(cfg.port)                                 # hung
    if not cfg.python or not os.path.isfile(os.path.join(cfg.comfy_dir, "main.py")):
        raise RuntimeError(f"ComfyUI is not set up in {cfg.comfy_dir}: use 'Install missing'")
    cmd = [cfg.python] + (["-s"] if "python_embeded" in cfg.python else []) + ["main.py", "--listen", "127.0.0.1", "--port", str(cfg.port)]
    cmd += shlex.split(cfg.server_args, posix=sys.platform != "win32")
    kw = {"creationflags": 0x08000000 | 0x00000200} if sys.platform == "win32" else {"start_new_session": True}
    with open(SERVER_LOG, "ab") as log:
        _SERVER_PROC = subprocess.Popen(cmd, cwd=cfg.comfy_dir, stdout=log, stderr=log, stdin=subprocess.DEVNULL, env=installer.clean_env(), **kw)
    try:
        with open(_pid_file(cfg.port), "w") as f:
            f.write(str(_SERVER_PROC.pid))
    except OSError:
        pass
    _UP.update(t=0.0, started=time.time())


def wait_for_server(state, cfg, limit=240):
    """worker thread: start the server and wait until it answers. False = cancelled."""
    start_server(cfg)
    t0 = time.time()
    while not server_up(cfg.port):
        if state["cancel"]:
            return False
        proc = _SERVER_PROC
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"ComfyUI stopped while starting (exit code {proc.returncode}), see {SERVER_LOG}")
        if time.time() - t0 > limit:
            raise RuntimeError("ComfyUI did not start (see " + SERVER_LOG + ")")
        time.sleep(1)
    return True


def stop_server(port):
    """stops the server this add-on started (this session, or an earlier one through its pid file)"""
    global _SERVER_PROC
    pids = set()
    if _SERVER_PROC is not None:
        if _SERVER_PROC.poll() is None:
            pids.add(_SERVER_PROC.pid)
        _SERVER_PROC = None
    try:
        with open(_pid_file(port)) as f:
            pids.add(int(f.read().strip()))
        os.remove(_pid_file(port))
    except (OSError, ValueError):
        pass
    for pid in pids:
        installer.kill_tree(pid)
    _UP["t"] = 0.0


def _api(port, path, data=None, timeout=30):
    req = urllib.request.Request(base_url(port) + path, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json"})
    with _OPENER.open(req, timeout=timeout) as r:
        return json.load(r)


def build_graph(cfg, prompt, ref_name, seed, denoise, steps=8, size=1024, tile=True):
    """ref_name=None -> text-to-image (empty latent, denoise 1.0), else img2img from the reference."""
    p = cfg
    g = {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": p.unet, "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": p.clip, "type": "krea2"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": p.vae}},
        "tm": {"class_type": "SeamlessTileModelDiT", "inputs": {"model": ["unet", 0], "tiling": "enable", "seed": 1}},
        "cv": {"class_type": "MakeCircularVAEDiT", "inputs": {"vae": ["vae", 0], "tiling": "enable", "copy_vae": "Modify in place"}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
        "neg": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["pos", 0]}},
        "ks": {"class_type": "KSampler", "inputs": {"model": ["tm", 0], "positive": ["pos", 0], "negative": ["neg", 0], "latent_image": ["lat", 0],
                                                    "seed": seed, "steps": steps, "cfg": 1.0, "sampler_name": "er_sde", "scheduler": "simple", "denoise": denoise}},
        "dec": {"class_type": "VAEDecode", "inputs": {"samples": ["ks", 0], "vae": ["cv", 0]}},
        "save": {"class_type": "SaveImage", "inputs": {"images": ["dec", 0], "filename_prefix": "tiling_ai"}},
    }
    if not tile:                                   # decal: single artwork, no seamless wrapping
        del g["tm"]
        g["ks"]["inputs"]["model"] = ["unet", 0]
        # the VAE still goes through the node, which switches the wrapping OFF again on the (shared) VAE. "Modify in place", not
        # "Make a copy": a deep copy of a VAE duplicates the handles of ComfyUI's dynamic VRAM buffers, and the server then crashes with
        # a double free as soon as one of the copies is dropped (every switch between a decal and a tiling run)
        g["cv"]["inputs"]["tiling"] = "disable"
    if ref_name:
        g["load"] = {"class_type": "LoadImage", "inputs": {"image": ref_name}}
        g["lat"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["load", 0], "vae": ["cv", 0]}}
    else:
        g["lat"] = {"class_type": "EmptySD3LatentImage", "inputs": {"width": size, "height": size, "batch_size": 1}}
        g["ks"]["inputs"]["denoise"] = 1.0
    return g


# ---------------------------------------------------------------- image helpers (main thread)
def image_rgba(img):
    """Blender image -> float RGBA (h,w,4), top row first, colours as on screen (sRGB), 0..1. Works for 1 - 4 channels, byte and float images."""
    w, h = img.size
    ch = img.channels
    if w == 0 or h == 0 or ch == 0:
        raise ValueError(f"Image '{img.name}' has no pixels (missing file?)")
    a = np.empty(w * h * ch, np.float32)
    img.pixels.foreach_get(a)
    a = a.reshape(h, w, ch)[::-1]
    out = np.ones((h, w, 4), np.float32)
    out[..., :3] = a[..., :3] if ch >= 3 else a[..., :1]
    if ch in (2, 4):
        out[..., 3] = a[..., ch - 1]
    np.clip(out, 0, 1, out=out)
    if img.is_float and img.colorspace_settings.name != 'Non-Color':   # float buffers are scene linear; byte buffers are stored as they look
        out[..., :3] = tracing.linear_to_srgb(out[..., :3])
    return out


def image_to_array(img):
    return image_rgba(img)[..., :3]


def array_to_png(a):
    """float RGB (h,w,3) 0..1 -> new byte image (the caller removes it)"""
    h, w = a.shape[:2]
    img = bpy.data.images.new("_ttai_tmp", w, h, alpha=False)
    rgba = np.ones((h, w, 4), np.float32); rgba[..., :3] = a[::-1]
    img.pixels.foreach_set(rgba.ravel())
    return img


def resize_square(a, size):
    """bilinear resize via Blender's own image scale."""
    img = array_to_png(a)
    try:
        img.scale(size, size)
        return image_to_array(img)
    finally:
        bpy.data.images.remove(img)


def wrap_blur(a, sigma):
    if sigma <= 0:
        return a
    r = int(sigma * 3) + 1
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2); k /= k.sum()
    out = a
    for axis in (0, 1):
        pad = [(0, 0)] * 3; pad[axis] = (r, r)
        b = np.pad(out, pad, mode="wrap")
        acc = np.zeros_like(out)
        for i, w in enumerate(k):
            sl = [slice(None)] * 3; sl[axis] = slice(i, i + out.shape[axis])
            acc += w * b[tuple(sl)]
        out = acc
    return out


def seam_ratio(a):
    g = a.mean(axis=2) * 255
    ex = np.abs(g[:, 0] - g[:, -1]).mean() / (np.abs(g[:, 1:] - g[:, :-1]).mean() + 1e-6)
    ey = np.abs(g[0] - g[-1]).mean() / (np.abs(g[1:] - g[:-1]).mean() + 1e-6)
    return max(ex, ey)


def save_jpg(img, path, quality=90):
    """Image.save, not save_render: save_render would push the pixels through the scene's view transform (AgX changes the colours)"""
    img.file_format = 'JPEG'
    img.save(filepath=path, quality=quality)


DECAL_WORDING = (" Vector sticker style graphic for a t-shirt print, on a perfectly flat, uniform, solid bright chroma-key green (#00FF00) background, no shadows, no gradient, "
                 "no texture, no ground, no wall, the artwork is isolated and fully contained with empty margin around it, no green in the artwork.")


def _erode(m):
    p = np.pad(m, 1, constant_values=False)
    return m & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]


def _dilate(m):
    p = np.pad(m, 1, constant_values=False)
    return m | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]


def key_green(a):
    """a: float RGB (h,w,3) 0..1 as stored in the PNG (not linearised). Returns float RGBA with the flat background removed.
    numpy only (no scipy / PIL). Edge colours are taken from just inside the artwork, so no green fringe is left."""
    a = a * 255.0
    h, w = a.shape[:2]
    border = np.concatenate([a[:8].reshape(-1, 3), a[-8:].reshape(-1, 3), a[:, :8].reshape(-1, 3), a[:, -8:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    d = np.sqrt(((a - bg) ** 2).sum(-1))
    greenish = (a[..., 1] - np.maximum(a[..., 0], a[..., 2])) > 25
    solid = (d > 110) & ~greenish
    solid = _dilate(_erode(solid))                       # opening: removes isolated specks
    core = _erode(_erode(solid))                         # safely inside the artwork
    rgb = np.where(core[..., None], a, 0.0)
    known = core.copy()
    for _ in range(6):                                   # spread colour outwards 1 px per step
        cnt = np.zeros((h, w), np.float32); acc = np.zeros((h, w, 3), np.float32)
        kp = np.pad(known, 1); rp = np.pad(rgb, ((1, 1), (1, 1), (0, 0)))
        for dy, dx in ((0, 1), (2, 1), (1, 0), (1, 2)):
            k = kp[dy:dy + h, dx:dx + w]; cnt += k; acc += rp[dy:dy + h, dx:dx + w] * k[..., None]
        new = ~known & (cnt > 0)
        rgb = np.where(new[..., None], acc / np.maximum(cnt, 1)[..., None], rgb)
        known |= new
    al = _erode(solid).astype(np.float32)                # pulled in 1 px, then ~1 px soft edge
    p = np.pad(al, 1, mode="edge"); al = (p[:-2, 1:-1] + 2 * p[1:-1, 1:-1] + p[2:, 1:-1]) / 4
    p = np.pad(al, 1, mode="edge"); al = (p[1:-1, :-2] + 2 * p[1:-1, 1:-1] + p[1:-1, 2:]) / 4
    return np.dstack([np.clip(rgb / 255.0, 0, 1), al]).astype(np.float32)


def _resize_bilinear(a, nh, nw):
    h, w = a.shape[:2]
    ys = (np.arange(nh) + 0.5) * h / nh - 0.5; xs = (np.arange(nw) + 0.5) * w / nw - 0.5
    y0 = np.clip(np.floor(ys).astype(int), 0, h - 1); y1 = np.clip(y0 + 1, 0, h - 1); fy = np.clip(ys - y0, 0, 1)[:, None, None]
    x0 = np.clip(np.floor(xs).astype(int), 0, w - 1); x1 = np.clip(x0 + 1, 0, w - 1); fx = np.clip(xs - x0, 0, 1)[None, :, None]
    top = a[y0][:, x0] * (1 - fx) + a[y0][:, x1] * fx
    bot = a[y1][:, x0] * (1 - fx) + a[y1][:, x1] * fx
    return top * (1 - fy) + bot * fy


def fit_decal(rgba, fill=0.94, min_gain=1.15):
    """Crop to the artwork and enlarge it to fill the square canvas (centred, fill = share of the canvas). Small artwork is enlarged
    (bilinear), artwork that already fills the canvas is left alone."""
    h, w = rgba.shape[:2]
    ys, xs = np.where(rgba[..., 3] > 0.08)
    if not len(ys):
        return rgba
    c = rgba[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    sc = fill * max(h, w) / max(c.shape[:2])
    if sc <= min_gain:
        return rgba
    nh, nw = max(1, round(c.shape[0] * sc)), max(1, round(c.shape[1] * sc))
    if max(nh, nw) > max(h, w):
        return rgba
    c = np.clip(_resize_bilinear(c, nh, nw), 0, 1)
    out = np.zeros_like(rgba); oy, ox = (h - nh) // 2, (w - nw) // 2
    out[oy:oy + nh, ox:ox + nw] = c
    return out


def save_rgba_png(rgba, path):
    """float RGBA (h,w,4) 0..1 (values as they should be in the file) -> straight-alpha PNG, written by Blender."""
    h, w = rgba.shape[:2]
    img = bpy.data.images.new("_ttai_decal", w, h, alpha=True)
    img.colorspace_settings.name = 'Non-Color'           # write the values unchanged
    img.alpha_mode = 'STRAIGHT'
    img.pixels.foreach_set(rgba[::-1].ravel())
    img.filepath_raw = path; img.file_format = 'PNG'
    img.save()
    bpy.data.images.remove(img)


STYLE_WORDING = {
    'NONE': "",
    'PRINT': "Flat printed cotton fabric design, soft matte natural colors, flat even lighting. Medium-sized motifs, clean well-drawn shapes. ",
    'FUR': "Flat even lighting, no shading, no shadows, no depth. Very short fine dense hair like close-cropped plush velvet fabric, individual strands barely visible, matte. Pattern seen from about one meter away. ",
    'WOOL': "Soft woven textile fabric swatch, matte fine yarn, subtle visible weave, no hard lines, no skin-like or leathery texture, flat even lighting. Seen from about one meter away. ",
    'KNIT': "Soft knitted wool fabric, visible knit stitches, fuzzy matte wool yarn, flat even lighting. Seen from about 30 cm away. ",
    'DENIM': "Real indigo denim fabric, clearly visible fine diagonal twill ribs, tightly woven warp threads with lighter weft flecks, flat even lighting. ",
    'DECAL': "",
    'DEPTH': "Grayscale only, no color. Height map of a fabric surface, soft fibres, flat even lighting, fine detail seen from about one meter away. ",
}


# ---------------------------------------------------------------- properties
class TTAI_Settings(PropertyGroup):
    reference: PointerProperty(name="Reference", type=bpy.types.Image, description="Image to improve / redraw (kept as layout and colours)")
    prompt: StringProperty(name="Prompt", description="Describe what the texture shows", default="")
    style: EnumProperty(name="Material wording", items=[
        ('NONE', "None", "Prompt only"), ('PRINT', "Printed cotton", ""), ('FUR', "Short plush fur", ""), ('WOOL', "Woven wool / twill", ""),
        ('KNIT', "Knit", ""), ('DENIM', "Denim", ""), ('DECAL', "Decal (transparent)", "Single artwork on a green background, keyed to a PNG with alpha. Not tiling"),
        ('DEPTH', "Grayscale height map", "")], default='PRINT')
    denoise: FloatProperty(name="Denoise", min=0.2, max=1.0, default=0.55, step=5,
                           description="How much the result may differ from the reference: 0.55 faithful, 0.75 variation, 0.9 mostly new")
    blur: FloatProperty(name="Reference blur", min=0.0, max=15.0, default=0.0,
                        description="Blur the reference first (px): shapes get redrawn, layout and colours stay. 3 for fur, 10 for patterns")
    size: EnumProperty(name="Size", items=[('512', "512", ""), ('1024', "1024", ""), ('1536', "1536", "")], default='1024')
    seed: IntProperty(name="Seed", default=1, min=0)
    variants: IntProperty(name="Variants", default=1, min=1, max=4, description="Each variant uses seed+1; names get _01, _02...")
    out_dir: StringProperty(name="Output folder", subtype='DIR_PATH', default="//", description="Where the JPGs are saved")
    out_name: StringProperty(name="Name", default="texture", description="Base file name, suffix _01, _02 is added")
    assign: BoolProperty(name="Assign to active material", default=False, description="Put the first result into the image node of the active material that uses the reference (needs a reference)")
    # --- PBR maps
    pbr_image: PointerProperty(name="Texture", type=bpy.types.Image, description="Flat texture to make the maps from (the last generated texture is put here)")
    pbr_size: EnumProperty(name="Map size", items=[('IMAGE', "Same as image", "Up to 2048"), ('1024', "1024", ""), ('1536', "1536", ""), ('2048', "2048", "Slow, needs the most memory")],
                           default='IMAGE', description="Longer side of the maps")
    pbr_color: EnumProperty(name="Color", items=[('BASECOLOR', "Basecolor map", "Shading and shadows removed. For textures with real relief"),
                                                 ('ORIGINAL', "Original image", "The texture as it is. For flat prints")], default='BASECOLOR')
    pbr_maps: EnumProperty(name="Maps", options={'ENUM_FLAG'}, description="Maps to make (Shift+click for several)", items=[
        ('basecolor', "Color", "Basecolor without shading"), ('roughness', "Rough", "Roughness"), ('normal', "Normal", "Normal map (OpenGL)"),
        ('height', "Height", "16-bit height map"), ('ao', "AO", "Ambient occlusion")], default={'basecolor', 'roughness', 'normal', 'height', 'ao'})
    pbr_assign: BoolProperty(name="Assign to active object", default=True, description="Put the material into the active material slot of the active object")
    pbr_auto: BoolProperty(name="After every Generate", default=False, description="Make a PBR material from each generated tiling texture")
    # --- trace to curves
    trace_image: PointerProperty(name="Image", type=bpy.types.Image, description="Black and white image (or a decal with alpha) to trace into curves")
    trace_mode: EnumProperty(name="Ink", items=[('DARK', "Dark pixels", "Black shapes on a light background"), ('LIGHT', "Light pixels", "White shapes on a dark background"),
                                                ('ALPHA', "Opaque pixels", "Use the alpha channel (decals)"),
                                                ('COLOR', "One colour", "Only the pixels close to a picked colour"),
                                                ('PALETTE', "Colour layers", "N flat colours, one stacked layer per colour; every curve gets a 'color' attribute")], default='DARK')
    trace_color: FloatVectorProperty(name="Colour", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(0.0, 0.0, 0.0), description="Colour to pick (use the eyedropper on the image)")
    trace_tolerance: FloatProperty(name="Tolerance", min=0.0, max=1.0, default=0.15, description="How far from the picked colour a pixel may be (0.1 = close, 1 = everything)")
    trace_ncolors: IntProperty(name="Colours", min=1, max=16, default=4, description="Number of flat colours (1 = the whole opaque shape)")
    trace_close: IntProperty(name="Close gaps", min=0, max=8, default=3, description="Fill transparent gaps and pin holes up to about 2x this many pixels inside the artwork (colour modes)")
    trace_skip_bg: BoolProperty(name="Skip background layer", default=False, description="Do not trace the biggest colour (usually the background of an image without alpha)")
    trace_threshold: FloatProperty(name="Threshold", min=0.01, max=0.99, default=0.5, description="Brightness (or alpha) that separates ink from background")
    trace_corners: FloatProperty(name="Corner smoothing", min=0.0, max=1.334, default=1.0,
                                 description="0 = every corner stays sharp (polygons), 1 = potrace default (sharp corners where the outline really turns, smooth elsewhere), 1.33 = all smooth")
    trace_despeckle: IntProperty(name="Ignore specks", min=0, max=500, default=4, description="Ignore shapes smaller than this many pixels")
    trace_width: FloatProperty(name="Width", min=0.001, default=1.0, unit='LENGTH', description="Size of the longer side of the image in the scene")
    trace_name: StringProperty(name="Name", default="Traced")
    svg_scale: FloatProperty(name="Pixels per unit", min=0.001, default=1000.0, description="SVG size: pixels per Blender unit (1000 = 1 m is 1000 px)")
    svg_fill: BoolProperty(name="Filled shapes", default=True, description="Fill the closed shapes (even-odd, holes stay open) instead of drawing only an outline")


# ---------------------------------------------------------------- generate operator
def _one_image(state, cfg, job, attempt):
    """queue one image and fetch it. Returns the path of a temporary PNG, or None when cancelled."""
    graph = build_graph(cfg, job["prompt"], job["ref"], job["seed"] + attempt * 100, job["denoise"], size=job["size"], tile=not job["decal"])
    pid = _api(cfg.port, "/prompt", {"prompt": graph, "client_id": str(uuid.uuid4())})["prompt_id"]
    t0 = time.time()
    while True:
        if state["cancel"]:
            try: _api(cfg.port, "/interrupt", {}, timeout=5)
            except Exception: pass  # noqa: BLE001
            return None
        h = _api(cfg.port, "/history/" + pid, timeout=60)
        if pid in h:
            st = h[pid]["status"]
            if st["status_str"] != "success": raise RuntimeError("ComfyUI error: " + json.dumps(st)[:400])
            info = h[pid]["outputs"]["save"]["images"][0]; break
        if time.time() - t0 > 1800: raise RuntimeError("ComfyUI did not finish the image in 30 minutes")
        time.sleep(0.7)
    q = urllib.parse.urlencode({"filename": info["filename"], "subfolder": info.get("subfolder", ""), "type": info.get("type", "output")})
    with _OPENER.open(base_url(cfg.port) + "/view?" + q, timeout=120) as r:
        data = r.read()
    tmp = os.path.join(tempfile.gettempdir(), f"tiling_ai_{uuid.uuid4().hex}.png")
    with open(tmp, "wb") as f:
        f.write(data)
    return tmp


def _generate_worker(state, cfg, jobs):
    """thread: only HTTP + file IO. No bpy and no operator instance (Blender may free it while this runs).
    A server that crashes or hangs during an image is restarted and the image is tried again (twice per run at most)."""
    try:
        state["msg"] = "Starting ComfyUI..."
        if not wait_for_server(state, cfg): return
        restarts = 0
        for n, job in enumerate(jobs):
            attempt = 0
            while attempt < 3:
                state["msg"] = f"Variant {n + 1}/{len(jobs)}" + (f" (attempt {attempt + 1})" if attempt else "") + "..."
                try:
                    tmp = _one_image(state, cfg, job, attempt)
                except urllib.error.HTTPError as e:                          # the server answered: a real error (bad graph, missing model)
                    body = e.read().decode("utf-8", "replace")[:300]
                    raise RuntimeError(f"ComfyUI refused the request ({e.code}): {body}") from None
                except (OSError, http.client.HTTPException) as e:            # connection refused / reset / timed out: the server is gone
                    if state["cancel"]: return
                    restarts += 1
                    if restarts > 2:
                        raise RuntimeError(f"ComfyUI keeps crashing ({e}); see {SERVER_LOG}") from None
                    state["msg"] = "ComfyUI stopped answering, restarting it..."
                    stop_server(cfg.port)
                    time.sleep(2)
                    if not wait_for_server(state, cfg): return
                    continue
                if tmp is None: return
                state["result"] = {"png": tmp, "index": n, "attempt": attempt}; state["pending"] = True
                while state["pending"]:                       # wait for the main thread's seam verdict
                    if state["cancel"]: return
                    time.sleep(0.2)
                if state["accepted"]: break
                attempt += 1
    except Exception as e:  # noqa: BLE001
        state["error"] = str(e) or type(e).__name__
    finally:
        state["done"] = True


def _remove_file(path):
    try:
        if path: os.remove(path)
    except OSError:
        pass


class TTAI_OT_generate(Operator):
    bl_idname = "tiling_ai.generate"
    bl_label = "Generate"
    bl_description = "Generate tiling variants (or a transparent decal) with the local ComfyUI server"

    _timer = None

    @classmethod
    def poll(cls, context):
        return _RUN["state"] is None

    def execute(self, context):
        s = context.scene.tiling_ai
        if _RUN["state"] is not None:
            return {'CANCELLED'}
        if not s.prompt.strip() and (s.reference is None or s.style in {'NONE', 'DECAL'}):
            self.report({'ERROR'}, "Write a prompt" if s.reference is None or s.style == 'DECAL' else "Write a prompt or pick a material wording"); return {'CANCELLED'}
        if not installer.is_ready(setup_status(force=True)):
            self.report({'ERROR'}, "Setup incomplete: use 'Install missing' in the TurboTiler panel"); return {'CANCELLED'}
        if s.out_dir.startswith("//") and not bpy.data.filepath:
            self.report({'ERROR'}, "Save the .blend file first, or choose an output folder"); return {'CANCELLED'}
        out_dir = os.path.abspath(os.path.expanduser(bpy.path.abspath(s.out_dir)))
        name = bpy.path.clean_name(s.out_name.strip()) or "texture"
        cfg = run_config()
        size = int(s.size)
        self.ref_path = None
        try:
            os.makedirs(out_dir, exist_ok=True)
            ref_name = None
            if s.reference is not None:
                a = image_to_array(s.reference)
                if a.shape[0] != size or a.shape[1] != size:
                    a = resize_square(a, size)
                a = wrap_blur(a, s.blur)
                ref_name = f"_tiling_ai_ref_{uuid.uuid4().hex[:8]}.png"
                self.ref_path = os.path.join(cfg.comfy_dir, "input", ref_name)
                os.makedirs(os.path.dirname(self.ref_path), exist_ok=True)
                img = array_to_png(a)
                try:
                    img.filepath_raw = self.ref_path; img.file_format = 'PNG'; img.save()
                finally:
                    bpy.data.images.remove(img)
        except Exception as e:  # noqa: BLE001
            _remove_file(self.ref_path)
            self.report({'ERROR'}, str(e)); return {'CANCELLED'}
        self.decal = s.style == 'DECAL'
        if self.decal:
            text = s.prompt.strip() + DECAL_WORDING
        else:
            text = STYLE_WORDING[s.style] + s.prompt.strip() + (" Seamless tileable pattern." if "eamless" not in s.prompt else "")
        jobs = [{"decal": self.decal, "prompt": text, "ref": ref_name, "seed": s.seed + i, "denoise": s.denoise, "size": size} for i in range(s.variants)]
        self.state = {"msg": "Starting...", "cancel": False, "done": False, "error": None, "result": None, "pending": False, "accepted": True}
        self.saved = []; self.new_images = []
        self.out_dir, self.out_name, self.assign = out_dir, name, s.assign
        self.ref_image_name = s.reference.name if s.reference is not None else None
        _RUN["state"] = self.state; _RUN["status"] = "Starting..."
        threading.Thread(target=_generate_worker, args=(self.state, cfg, jobs), daemon=True).start()
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.4, window=context.window); wm.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _next_path(self):
        ext = "png" if self.decal else "jpg"
        i = 1
        while os.path.exists(os.path.join(self.out_dir, f"{self.out_name}_{i:02d}.{ext}")): i += 1
        return os.path.join(self.out_dir, f"{self.out_name}_{i:02d}.{ext}")

    def _take_result(self, context):
        """judge / save the newest image on the main thread"""
        r = self.state["result"]
        img = None
        try:
            img = bpy.data.images.load(r["png"])
            if self.decal:
                path = self._next_path()
                save_rgba_png(fit_decal(key_green(image_to_array(img))), path)
                note = "decal, alpha"
            else:
                ratio = seam_ratio(image_to_array(img))
                if ratio > 2.0 and r["attempt"] < 2:
                    self.state["accepted"] = False
                    return
                path = self._next_path()
                save_jpg(img, path)
                note = f"seam {ratio:.2f}"
            new = bpy.data.images.load(path, check_existing=True); new.reload()
            self.saved.append(path); self.state["accepted"] = True
            self.report({'INFO'}, f"{os.path.basename(path)} ({note})")
            self.new_images.append(new.name)
            if not self.decal:
                context.scene.tiling_ai.pbr_image = new
            if self.assign and len(self.saved) == 1:
                self._assign(context, new)
        finally:
            if img is not None:
                bpy.data.images.remove(img)
            _remove_file(r["png"])
            self.state["result"] = None
            self.state["pending"] = False

    def _finish(self, context):
        if self._timer is not None:
            context.window_manager.event_timer_remove(self._timer); self._timer = None
        r = self.state.get("result")
        if r:
            _remove_file(r["png"])
        _remove_file(self.ref_path)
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
            if st["pending"] and not st["cancel"]:
                self._take_result(context)
            if st["done"]:
                self._finish(context)
                if st["error"]:
                    _RUN["status"] = "Error: " + st["error"]; self.report({'ERROR'}, st["error"])
                    return {'CANCELLED'}
                _RUN["status"] = "Cancelled" if st["cancel"] else f"Done: {len(self.saved)} file(s) in {self.out_dir}"
                if context.scene.tiling_ai.pbr_auto and self.new_images and not self.decal and not st["cancel"]:
                    bpy.ops.tiling_ai.pbr('EXEC_DEFAULT', images=json.dumps(self.new_images))
                return {'FINISHED'}
        except Exception as e:  # noqa: BLE001  (never leave the run half alive: the worker would wait for ever)
            st["cancel"] = True
            self._finish(context)
            _RUN["status"] = "Error: " + str(e); self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        for area in context.screen.areas:
            area.tag_redraw()
        return {'PASS_THROUGH'}

    def cancel(self, context):                                # Blender drops the modal (window closed, ...)
        self.state["cancel"] = True
        self._finish(context)

    def _assign(self, context, new):
        ref = bpy.data.images.get(self.ref_image_name) if self.ref_image_name else None
        obj = context.active_object
        if ref is None or not obj or not obj.material_slots: return
        mat = obj.material_slots[obj.active_material_index].material
        if not mat or not mat.node_tree: return
        def walk(nt, seen):
            if nt in seen: return
            seen.add(nt)
            for n in nt.nodes:
                if n.type == 'TEX_IMAGE' and n.image == ref: n.image = new
                elif n.type == 'GROUP' and n.node_tree: walk(n.node_tree, seen)
        walk(mat.node_tree, set())


class TTAI_OT_trace(Operator):
    bl_idname = "tiling_ai.trace"
    bl_label = "Trace to Hair Curves"
    bl_description = "Convert the black and white image into closed Bezier hair curves (new Curves object). Corners stay sharp, curves keep Bezier handles"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = context.scene.tiling_ai
        img = s.trace_image
        if img is None:
            self.report({'ERROR'}, "Pick an image"); return {'CANCELLED'}
        try:
            layers = tracing.build_layers(image_rgba(img), s.trace_mode, s.trace_threshold, tuple(s.trace_color), s.trace_tolerance,
                                          s.trace_ncolors, s.trace_skip_bg, s.trace_close)
            paths, colors, size = tracing.trace_layers(layers, turdsize=s.trace_despeckle, alphamax=s.trace_corners)
        except Exception as e:
            self.report({'ERROR'}, str(e)); return {'CANCELLED'}
        if not paths:
            self.report({'WARNING'}, "Nothing found: try another threshold or 'Ink' setting"); return {'CANCELLED'}
        for o in context.selected_objects:
            o.select_set(False)
        obj = tracing.make_hair_curves(s.trace_name or "Traced", paths, size, width=s.trace_width, colors=colors)
        obj.select_set(True); context.view_layer.objects.active = obj
        self.report({'INFO'}, f"{len(paths)} curve(s), {sum(len(p) for p in paths)} points")
        return {'FINISHED'}


class TTAI_OT_export_svg(Operator):
    bl_idname = "tiling_ai.export_svg"
    bl_label = "Export SVG"
    bl_description = "Export the active curve object (hair curves or a legacy curve) as SVG with real cubic Bezier segments, viewed from the top (XY plane)"

    filepath: StringProperty(subtype='FILE_PATH')
    filter_glob: StringProperty(default="*.svg", options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type in {'CURVES', 'CURVE'}

    def invoke(self, context, event):
        if not self.filepath:
            base = bpy.path.abspath("//") if bpy.data.filepath else ""
            self.filepath = os.path.join(base, context.active_object.name + ".svg")
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        s = context.scene.tiling_ai
        path = bpy.path.abspath(self.filepath)
        if not path.lower().endswith(".svg"):
            path += ".svg"
        try:
            n, (w, h) = tracing.write_svg(path, tracing.object_to_knot_paths(context.active_object), s.svg_scale, s.svg_fill)
        except Exception as e:
            self.report({'ERROR'}, str(e)); return {'CANCELLED'}
        self.report({'INFO'}, f"{os.path.basename(path)}: {n} path(s), {w:.0f} x {h:.0f} px")
        return {'FINISHED'}


class TTAI_OT_setup_check(Operator):
    bl_idname = "tiling_ai.setup_check"
    bl_label = "Check setup"
    bl_description = "Look again for ComfyUI, the seamless tile nodes and the model files"

    def execute(self, context):
        st = setup_status(force=True)
        self.report({'INFO'}, "Setup complete" if installer.is_ready(st) else "Missing: " + ", ".join(installer.missing_labels(st, model_names())))
        return {'FINISHED'}


class _InstallBase:
    """confirm dialog + background thread of an install. Subclasses: kind, _steps(d) -> plan, _target(d, state) -> (function, args)"""
    bl_options = {'INTERNAL'}

    def _problem(self):
        if install_running():
            return "An install is already running"
        if not bpy.app.online_access:
            return "Online access is off: allow it in Preferences > System > Network"
        d = comfy_dir()
        if not d:
            return "Set the ComfyUI folder in the add-on preferences first (an absolute path)"
        steps = self._steps(d)
        if not steps:
            return "Nothing to install"
        if any(k == "venv" for k, _, _ in steps) and installer.platform_problem():
            return installer.platform_problem()
        total = sum(b for _, _, b in steps)
        free = installer.free_gb(d)
        if free * 1e9 < total * 1.1:
            return f"Not enough free space in {d}: about {total * 1.1 / 1e9:.0f} GB needed, {free:.0f} GB free"
        self.steps, self.total, self.free = steps, total, free
        return None

    def invoke(self, context, event):
        prob = self._problem()
        if prob:
            self.report({'ERROR'} if prob != "Nothing to install" else {'INFO'}, prob); return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self, width=560)

    def draw(self, context):
        col = self.layout.column(align=True)
        col.label(text="Install into: " + comfy_dir())
        for _, desc, b in self.steps:
            col.label(text=desc + (f"  ({b / 1e9:.1f} GB)" if b >= 5e7 else ""), icon='DOT')
        col.separator()
        col.label(text=f"Total download about {self.total / 1e9:.1f} GB, free space {self.free:.0f} GB", icon='INFO')
        col.label(text="Runs in the background; you can keep working. OK starts it.")

    def execute(self, context):
        prob = self._problem()                                # again: also reached without invoke, and things change while the dialog is open
        if prob:
            self.report({'ERROR'} if prob != "Nothing to install" else {'INFO'}, prob); return {'CANCELLED'}
        state = {"msg": "Starting...", "frac": 0.0, "cancel": False, "error": None, "done": False}
        func, args = self._target(comfy_dir(), state)
        _SETUP.update(state=state, kind=self.kind, thread=threading.Thread(target=func, args=args, daemon=True))
        _SETUP["thread"].start()

        def tick():
            wm = bpy.context.window_manager
            for w in wm.windows:
                for a in w.screen.areas:
                    a.tag_redraw()
            if state["done"]:
                setup_status(force=True); pbr_status(force=True)
                return None
            return 0.5
        bpy.app.timers.register(tick, first_interval=0.5, persistent=True)
        return {'FINISHED'}


class TTAI_OT_setup_install(_InstallBase, Operator):
    bl_idname = "tiling_ai.setup_install"
    bl_label = "Install missing"
    bl_description = ("Download and install what is missing in the ComfyUI folder (ComfyUI, Python, PyTorch, seamless tile nodes, Krea 2 Turbo "
                      "models). Nothing is installed system-wide. Resumes after an interruption")
    kind = "MAIN"

    def _steps(self, d):
        return installer.plan(d, model_names(), python_override(), network=False)

    def _target(self, d, state):
        return installer.run_install, (d, model_names(), state, python_override())


class TTAI_OT_setup_install_pbr(_InstallBase, Operator):
    bl_idname = "tiling_ai.setup_install_pbr"
    bl_label = "Download PBR models"
    bl_description = "Download the Comfy Tatami models for the PBR maps into the ComfyUI folder (30 GB). Resumes after an interruption"
    kind = "PBR"

    def _steps(self, d):
        return installer.plan_pbr(d)

    def _target(self, d, state):
        return installer.run_install_pbr, (d, state)


class TTAI_OT_setup_cancel(Operator):
    bl_idname = "tiling_ai.setup_cancel"
    bl_label = "Cancel install"
    bl_description = "Stop the install; starting it again resumes the downloads"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        if _SETUP["state"] is not None:
            _SETUP["state"]["cancel"] = True
        return {'FINISHED'}


class TTAI_OT_server(Operator):
    bl_idname = "tiling_ai.server"
    bl_label = "ComfyUI server"
    bl_description = "Start or stop the ComfyUI server of this add-on"
    action: EnumProperty(items=[('START', "Start", ""), ('STOP', "Stop", "")])

    def execute(self, context):
        try:
            if self.action == 'START':
                start_server(run_config())
            else:
                stop_server(int(prefs().port))
        except Exception as e:  # noqa: BLE001
            self.report({'ERROR'}, str(e)); return {'CANCELLED'}
        return {'FINISHED'}


# ---------------------------------------------------------------- UI
def _image_picker(layout, data, prop):
    """thumbnail + dropdown of the file's images + Open; compact while nothing is picked"""
    if getattr(data, prop) is None:
        layout.template_ID(data, prop, open="image.open")
    else:
        layout.template_ID_preview(data, prop, open="image.open", rows=3, cols=6)


class TTAI_PT_main(Panel):
    bl_label = "TurboTiler"
    bl_idname = "TTAI_PT_main"
    bl_order = 0
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "TurboTiler"

    def draw(self, context):
        s = context.scene.tiling_ai
        if not installer.is_ready(setup_status()) or install_running("MAIN"):
            draw_setup(self.layout)
        col = self.layout.column(align=True)
        _image_picker(col, s, "reference")
        col.prop(s, "style")
        col.prop(s, "prompt", text="", placeholder="Prompt: what the texture shows")
        col.separator()
        has_ref = s.reference is not None
        sub = col.column(align=True); sub.enabled = has_ref          # greyed out without a reference (text-only = denoise 1.0)
        sub.prop(s, "denoise", slider=True)
        sub.prop(s, "blur")
        if not has_ref:
            col.label(text="No reference: text-only generation", icon='INFO')
        row = col.row(align=True); row.prop(s, "size", text=""); row.prop(s, "seed"); row.prop(s, "variants", text="x")
        col.separator()
        col.prop(s, "out_dir"); col.prop(s, "out_name"); col.prop(s, "assign")
        col.separator()
        running = _RUN["state"] is not None
        row = col.row(); row.scale_y = 1.4
        row.operator("tiling_ai.generate", icon='SHADERFX', text="Generating..." if running else "Generate")
        if _RUN["status"]: col.label(text=_RUN["status"])
        if running: col.label(text="Esc cancels", icon='INFO')
        row = col.row(align=True)
        row.label(text="Server " + ("on" if server_up_cached() else "off"))
        op = row.operator("tiling_ai.server", text="Start"); op.action = 'START'
        op = row.operator("tiling_ai.server", text="Stop"); op.action = 'STOP'


class TTAI_PT_trace(Panel):
    bl_label = "Trace to Curves"
    bl_idname = "TTAI_PT_trace"
    bl_order = 2
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "TurboTiler"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        s = context.scene.tiling_ai
        col = self.layout.column(align=True)
        _image_picker(col, s, "trace_image")
        col.prop(s, "trace_mode")
        if s.trace_mode in {'DARK', 'LIGHT', 'ALPHA'}:
            col.prop(s, "trace_threshold", slider=True)
        elif s.trace_mode == 'COLOR':
            col.prop(s, "trace_color"); col.prop(s, "trace_tolerance", slider=True); col.prop(s, "trace_close")
        else:
            col.prop(s, "trace_ncolors"); col.prop(s, "trace_skip_bg"); col.prop(s, "trace_close")
        col.prop(s, "trace_corners", slider=True)
        col.prop(s, "trace_despeckle")
        col.prop(s, "trace_width")
        col.prop(s, "trace_name")
        col.separator()
        row = col.row(); row.scale_y = 1.3
        row.operator("tiling_ai.trace", icon='CURVE_BEZCURVE')
        if not tracing.find_potrace():
            col.label(text="potrace not found (see add-on docs)", icon='ERROR')
        col.separator()
        col.prop(s, "svg_scale"); col.prop(s, "svg_fill")
        col.operator("tiling_ai.export_svg", icon='EXPORT')


@bpy.app.handlers.persistent
def _on_load_pre(*_):
    """a file is being loaded: the modal operator of a running generate dies with it, so stop its worker"""
    if _RUN["state"] is not None:
        _RUN["state"]["cancel"] = True
        _RUN["state"] = None
        _RUN["status"] = "Cancelled (file loaded)"


def register():                                               # the classes are registered by auto_load
    bpy.types.Scene.tiling_ai = PointerProperty(type=TTAI_Settings)
    bpy.app.handlers.load_pre.append(_on_load_pre)


def unregister():
    if _RUN["state"] is not None:
        _RUN["state"]["cancel"] = True
        _RUN["state"] = None
    if _SETUP["state"] is not None:
        _SETUP["state"]["cancel"] = True
    if _on_load_pre in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load_pre)
    del bpy.types.Scene.tiling_ai
