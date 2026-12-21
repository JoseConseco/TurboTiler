"""Setup of the ComfyUI side (no bpy): detect what is there, install what is missing. Every step skips itself when its result already exists,
so an interrupted install can simply be started again (downloads resume). Functions run in the operator's worker thread.

Needs: ComfyUI folder (main.py) -> a Python that runs it -> custom node ComfyUI-Universal-Seamless-Tiles -> 3 Krea 2 Turbo model files.

What an install puts where (nothing system-wide):
  <ComfyUI>/                         ComfyUI (git clone, or the zip of the default branch when git is missing)
  <ComfyUI>/.tiling_ai/bin/uv        standalone uv, from its PyPI wheel (sha256 checked); skipped when uv is on PATH
  <ComfyUI>/.tiling_ai/python/       Python 3.12 managed by uv (no system Python or pip needed)
  <ComfyUI>/.tiling_ai/cache/        uv download cache (same drive as the venv)
  <ComfyUI>/venv/                    virtual environment: PyTorch for the detected GPU + the ComfyUI requirements
  <ComfyUI>/custom_nodes/ComfyUI-Universal-Seamless-Tiles/
  <ComfyUI>/models/{diffusion_models,text_encoders,vae}/<file>   from huggingface.co/Comfy-Org/Krea-2 (sha256 checked)"""
import hashlib
import http.client
import json
import os
import platform
import queue
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile

UA = "turbotiler"
UV_VERSION = "0.13.7"                                    # downloaded from its PyPI wheel (sha256 from the PyPI JSON API) when no uv is on PATH
UV_PYPI_JSON = f"https://pypi.org/pypi/uv/{UV_VERSION}/json"
PYTHON_VERSION = "3.12"
COMFY_GIT = "https://github.com/comfyanonymous/ComfyUI.git"
COMFY_ZIP = "https://codeload.github.com/comfyanonymous/ComfyUI/zip/refs/heads/master"       # used when git is missing or fails
NODE_NAME = "ComfyUI-Universal-Seamless-Tiles"
NODE_GIT = "https://github.com/OliverCrosby/ComfyUI-Universal-Seamless-Tiles.git"
NODE_ZIP = "https://codeload.github.com/OliverCrosby/ComfyUI-Universal-Seamless-Tiles/zip/refs/heads/main"
MODEL_BASE = "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/"      # <folder>/<file>
# kind -> models subfolders: the first is where a download goes, the others are older ComfyUI layouts that also count as installed
MODEL_KINDS = {"unet": ("diffusion_models", "unet"), "clip": ("text_encoders", "clip"), "vae": ("vae",)}
KNOWN_SIZES = {"krea2_turbo_int8_convrot.safetensors": 13492686496, "qwen3vl_4b_int8_convrot.safetensors": 4858559240,
               "qwen_image_vae.safetensors": 253806246}  # so the confirm dialog needs no network
# optional: PBR maps (Comfy Tatami), <models subfolder>/<file> -> bytes, same paths on Hugging Face
PBR_BASE = "https://huggingface.co/Comfy-Org/Comfy-Tatami/resolve/main/"
PBR_FILES = {
    "diffusion_models/qwen_image_edit_2509_int8_convrot.safetensors": 20499083752,
    "loras/comfy_tatami_ao.safetensors": 1703764632,
    "loras/comfy_tatami_basecolor.safetensors": 1703764632,
    "loras/comfy_tatami_height.safetensors": 1703764632,
    "loras/comfy_tatami_normal.safetensors": 1703764632,
    "loras/comfy_tatami_roughness.safetensors": 1703764632,
    "embeddings/marigold_v2_albedo_conditioning.safetensors": 2573432,
    "embeddings/marigold_v2_depth_conditioning.safetensors": 2422904,
    "embeddings/marigold_v2_normals_conditioning.safetensors": 2537592,
    "vae/marigold_v2_albedo_vae.safetensors": 253806278,
    "vae/marigold_v2_depth_log_stage2_vae.safetensors": 253806278,
    "vae/marigold_v2_normals_vae.safetensors": 253806278,
}
PBR_NODE_FILE = os.path.join("comfy_extras", "nodes_marigold.py")          # core node a ComfyUI that is too old does not have
# ComfyUI needs cu130 or newer on NVIDIA (its README); None = default PyPI wheels
TORCH_INDEX = {"cuda": "https://download.pytorch.org/whl/cu130", "rocm": "https://download.pytorch.org/whl/rocm7.2",
               "cpu": "https://download.pytorch.org/whl/cpu", "mac": None}
VENV_BYTES = {"cuda": 6.5e9, "rocm": 6.5e9, "cpu": 2.0e9, "mac": 2.0e9}   # rough growth of the uv cache, for the progress bar


def _win():
    return sys.platform == "win32"


# ---------------------------------------------------------------- detection
def venv_python(d):
    """python of the venv this add-on creates"""
    return os.path.join(d, "venv", "Scripts", "python.exe") if _win() else os.path.join(d, "venv", "bin", "python")


def find_python(d, override=""):
    """python that runs ComfyUI: the user's choice (preferences), else venv / .venv inside the folder, else python_embeded of the Windows
    portable build. None when missing."""
    if override and os.path.isfile(override):
        return override
    sub = ("Scripts", "python.exe") if _win() else ("bin", "python")
    cand = [os.path.join(d, "venv", *sub), os.path.join(d, ".venv", *sub)]
    if _win():
        cand += [os.path.join(os.path.dirname(d), "python_embeded", "python.exe"), os.path.join(d, "python_embeded", "python.exe")]
    for c in cand:
        if os.path.isfile(c):
            return c
    return None


def runtime_dir(d):
    return os.path.join(d, ".tiling_ai")


def venv_ok(d, override=""):
    """a usable python exists; a venv this add-on started but did not finish (.tiling_ai present, no marker) counts as missing"""
    py = find_python(d, override)
    if py is None:
        return False
    ours = os.path.isdir(runtime_dir(d)) and py == venv_python(d)
    return not ours or os.path.isfile(os.path.join(d, "venv", ".tiling_ai_complete"))


def model_path(d, kind, fname):
    """where a download goes"""
    return os.path.join(d, "models", MODEL_KINDS[kind][0], fname)


def find_model(d, kind, fname):
    for sub in MODEL_KINDS[kind]:
        p = os.path.join(d, "models", sub, fname)
        if os.path.isfile(p):
            return p
    return None


def detect_gpu():
    if sys.platform == "darwin":
        return "mac"
    if shutil.which("nvidia-smi") or (_win() and os.path.isfile(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe"))):
        return "cuda"
    if sys.platform.startswith("linux") and shutil.which("rocminfo"):
        return "rocm"
    return "cpu"


def platform_problem():
    """why the automatic Python / PyTorch install cannot work here, or None"""
    if sys.platform == "darwin" and platform.machine().lower() not in ("arm64", "aarch64"):
        return "PyTorch has no current builds for Intel Macs: install ComfyUI by hand and point the add-on at its folder and Python."
    if uv_wheel_tag() is None:
        return "This operating system / CPU is not supported by the automatic install: install ComfyUI by hand and point the add-on at it."
    return None


def check(d, names, python=""):
    """-> dict of booleans: comfy, venv, node, and one per model kind. names = {"unet": file, "clip": file, "vae": file}"""
    if not d:
        return {k: False for k in ("comfy", "venv", "node", *names)}
    r = {"comfy": os.path.isfile(os.path.join(d, "main.py"))}
    r["venv"] = venv_ok(d, python)
    r["node"] = os.path.isfile(os.path.join(d, "custom_nodes", NODE_NAME, "seamless_dit.py"))
    for k, f in names.items():
        r[k] = bool(f) and find_model(d, k, f) is not None
    return r


def check_pbr(d, python=""):
    """-> {"comfy", "venv", "nodes", and one per file of PBR_FILES: bool}"""
    r = {"comfy": bool(d) and os.path.isfile(os.path.join(d, "main.py")), "venv": bool(d) and venv_ok(d, python),
         "nodes": bool(d) and os.path.isfile(os.path.join(d, PBR_NODE_FILE))}
    r.update({f: bool(d) and os.path.isfile(os.path.join(d, "models", *f.split("/"))) for f in PBR_FILES})
    return r


def has_native_tiling(d):
    """ComfyUI 0.49+ has its own SeamlessTiling nodes"""
    return os.path.isfile(os.path.join(d, "comfy_extras", "nodes_seamless.py"))


def plan_pbr(d):
    """the missing model files, in the format of plan()"""
    st = check_pbr(d)
    return [(f, "Download model " + f.split("/")[1], b) for f, b in PBR_FILES.items() if not st[f]]


def is_ready(status):
    return all(status.values())


def missing_labels(status, names):
    lab = {"comfy": "ComfyUI", "venv": "Python environment", "node": "Seamless tile nodes"}
    lab.update({k: f"model {names[k]}" for k in names})
    return [lab[k] for k, v in status.items() if not v]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def remote_info(url, timeout=8):
    """(bytes, sha256 or None) of a downloadable file. Hugging Face answers the 'resolve' URL with a redirect that carries the size and the
    sha256 of the file (X-Linked-Size / X-Linked-ETag). (0, None) when unknown."""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
    try:
        try:
            with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:
                h = r.headers
        except urllib.error.HTTPError as e:
            if e.code not in (301, 302, 303, 307, 308):
                return 0, None
            h = e.headers
        size = int(h.get("X-Linked-Size") or 0)
        tag = (h.get("X-Linked-ETag") or "").strip('"')
        sha = tag.lower() if len(tag) == 64 and all(c in "0123456789abcdefABCDEF" for c in tag) else None
        if not size:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                size = int(r.headers.get("Content-Length") or 0)
        return size, sha
    except (OSError, ValueError, http.client.HTTPException):
        return 0, None


def model_url(kind, fname):
    return MODEL_BASE + f"{MODEL_KINDS[kind][0]}/{fname}"


def plan(d, names, python="", network=True):
    """what an install would do: [(step, description, bytes)]. network=False never blocks (unknown sizes are 0)."""
    st = check(d, names, python)
    out = []
    if not st["comfy"]:
        out.append(("comfy", "Download ComfyUI", 60_000_000))
    if not st["venv"]:
        g = detect_gpu()
        out.append(("venv", f"Install Python {PYTHON_VERSION}, PyTorch ({g}) and the ComfyUI requirements", int(VENV_BYTES[g])))
    if not st["node"]:
        out.append(("node", "Download the seamless tile nodes", 1_000_000))
    for k, f in names.items():
        if not st[k]:
            size = KNOWN_SIZES.get(f) or (remote_info(model_url(k, f), timeout=4)[0] if network else 0)
            out.append((k, f"Download model {f}", size))
    return out


def free_gb(path):
    p = os.path.abspath(path)
    while not os.path.exists(p) and os.path.dirname(p) != p:
        p = os.path.dirname(p)
    try:
        return shutil.disk_usage(p).free / 1e9
    except OSError:
        return 0.0


# ---------------------------------------------------------------- helpers
class Cancelled(Exception):
    pass


def _popen_kw():
    """own process group (so the whole tree can be killed) and no console window on Windows"""
    return {"creationflags": 0x08000000 | 0x00000200} if _win() else {"start_new_session": True}


def kill_tree(pid):
    try:
        if _win():
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=0x08000000)
        else:
            os.killpg(pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass


def clean_env():
    """environment for a child Python: Blender's own Python must not leak into it"""
    e = dict(os.environ)
    for k in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP"):
        e.pop(k, None)
    e["PYTHONNOUSERSITE"] = "1"
    return e


def _rmtree(path):
    """rmtree that also removes read-only files (git pack files on Windows)"""
    def onerror(func, p, exc):
        try:
            os.chmod(p, stat.S_IWRITE); func(p)
        except OSError:
            pass
    if os.path.islink(path):
        os.unlink(path)
    elif os.path.isdir(path):
        shutil.rmtree(path, onerror=onerror)


def _unique(path):
    if not os.path.exists(path):
        return path
    i = 2
    while os.path.exists(f"{path}{i}"):
        i += 1
    return f"{path}{i}"


def _sleep(seconds, cancel):
    t0 = time.time()
    while time.time() - t0 < seconds:
        if cancel():
            raise Cancelled()
        time.sleep(0.2)


def _run(cmd, log, cwd=None, cancel=None, env=None):
    """run a command, stream its output into `log` (callable). cancel() is polled every 0.3 s, also while the command prints nothing;
    a cancel kills the whole process tree."""
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                         encoding="utf-8", errors="replace", bufsize=1, **_popen_kw())
    q = queue.Queue()

    def reader():
        try:
            for line in p.stdout:
                q.put(line)
        finally:
            q.put(None)
    threading.Thread(target=reader, daemon=True).start()
    tail = []
    try:
        while True:
            if cancel and cancel():
                raise Cancelled()
            try:
                line = q.get(timeout=0.3)
            except queue.Empty:
                continue
            if line is None:
                break
            line = line.rstrip()
            if line:
                tail = (tail + [line])[-12:]
                log(line[:120])
    except BaseException:
        kill_tree(p.pid)
        p.wait()
        raise
    if p.wait() != 0:
        raise RuntimeError(f"{os.path.basename(cmd[0])} failed:\n" + "\n".join(tail[-6:]))


def _download_once(url, part, progress, cancel, chunk):
    """one GET into `part`; resumes only when the server confirms the part belongs to the same file (If-Range with the stored ETag).
    Returns the total size the server reported (0 = unknown)."""
    meta = part + ".meta"
    done = os.path.getsize(part) if os.path.exists(part) else 0
    tag = ""
    if done:
        try:
            with open(meta, encoding="utf-8") as f:
                tag = f.read().strip()
        except OSError:
            pass
        if not tag or tag.startswith("W/"):                   # nothing to verify the part against: start again
            done = 0
    headers = {"User-Agent": UA}
    if done:
        headers.update({"Range": f"bytes={done}-", "If-Range": tag})
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
        if done and r.status != 206:                          # the file changed, or the server ignores ranges
            done = 0
        elif done and (r.headers.get("ETag") or "") != tag:   # some CDNs ignore If-Range: compare ourselves
            os.remove(part)
            raise OSError("the remote file changed, starting again")
        length = int(r.headers.get("Content-Length") or 0)
        total = done + length if length else 0
        if not done:
            with open(meta, "w", encoding="utf-8") as f:
                f.write(r.headers.get("ETag") or "")
        with open(part, "ab" if done else "wb") as f:
            while True:
                b = r.read(chunk)
                if not b:
                    break
                f.write(b); done += len(b); progress(done, total)
                if cancel():
                    raise Cancelled()
    return total


def _sha256(path, cancel):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
            if cancel():
                raise Cancelled()
    return h.hexdigest().lower()


def download(url, dest, progress, cancel, expected=0, chunk=1 << 20, sha256=None, retries=5, log=None):
    """resumable download to dest (written to dest + '.part'); progress(done, total). A dropped connection is retried and resumed.
    The size (when known) and the sha256 (when given) are verified before the file gets its final name."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    last = None
    for attempt in range(retries):
        done = os.path.getsize(part) if os.path.exists(part) else 0
        if expected and done > expected:
            os.remove(part); done = 0
        try:
            total = expected
            if not (expected and done == expected):
                total = _download_once(url, part, progress, cancel, chunk) or expected
            size = os.path.getsize(part)
            if total and size != total:
                last = f"incomplete ({size} of {total} bytes)"
            else:
                if sha256:
                    if log:
                        log(f"Verifying {os.path.basename(dest)}...")
                    if _sha256(part, cancel) != sha256.lower():
                        os.remove(part)
                        raise ValueError("checksum mismatch")
                os.replace(part, dest)
                if os.path.exists(part + ".meta"):
                    os.remove(part + ".meta")
                return
        except Cancelled:
            raise
        except urllib.error.HTTPError as e:
            if e.code == 416 and os.path.exists(part):        # range not satisfiable: the part file is bad
                os.remove(part)
            last = e
        except (OSError, ValueError, http.client.HTTPException) as e:      # URLError, timeouts, resets, IncompleteRead
            last = e
        _sleep(2 + 2 * attempt, cancel)
    raise RuntimeError(f"Could not download {os.path.basename(dest)}: {last}. Start the install again to resume.")


def _safe_target(base, name):
    target = os.path.realpath(os.path.join(base, *name.split("/")))
    if os.path.commonpath([os.path.realpath(base), target]) != os.path.realpath(base):
        raise RuntimeError(f"Unsafe path in archive: {name}")
    return target


def extract_zip(path, dst, strip_top=True):
    """extract a zip into dst (members cannot escape it); strip_top drops the single top-level folder of a GitHub archive"""
    os.makedirs(dst, exist_ok=True)
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            if strip_top:
                name = name.split("/", 1)[1] if "/" in name else ""
            if not name:
                continue
            target = _safe_target(dst, name)
            if name.endswith("/"):
                os.makedirs(target, exist_ok=True); continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def _fetch_source(git_url, zip_url, stage, log, cancel, use_git=None):
    """source tree into the folder `stage` (removed first): git clone when git works, else the zip of the default branch"""
    _rmtree(stage)
    os.makedirs(os.path.dirname(stage), exist_ok=True)
    if shutil.which("git") if use_git is None else use_git:
        try:
            _run(["git", "clone", "--depth", "1", git_url, stage], log, cancel=cancel)
            return
        except (RuntimeError, OSError) as e:                   # e.g. the macOS git stub without the command line tools
            log(f"git failed ({str(e).splitlines()[-1][:60]}), downloading the zip instead")
            _rmtree(stage)
    tmp = stage + ".zip"
    for attempt in range(2):                                  # codeload sends no size: a cut download shows as a bad zip
        log("Downloading " + zip_url.split("/")[4] + "...")
        download(zip_url, tmp, lambda a, b: None, cancel)
        if zipfile.is_zipfile(tmp):
            break
        os.remove(tmp)
    else:
        raise RuntimeError("The downloaded archive is damaged; check the connection and start the install again.")
    extract_zip(tmp, stage)
    os.remove(tmp)


# ---------------------------------------------------------------- uv
def uv_path(d):
    return os.path.join(runtime_dir(d), "bin", "uv.exe" if _win() else "uv")


def find_uv(d):
    return uv_path(d) if os.path.isfile(uv_path(d)) else shutil.which("uv")


def uv_wheel_tag():
    arm = platform.machine().lower() in ("arm64", "aarch64")
    if _win():
        return "win_arm64" if arm else "win_amd64"
    if sys.platform == "darwin":
        return "macosx_11_0_arm64" if arm else "macosx_10_12_x86_64"
    if sys.platform.startswith("linux"):
        return "manylinux_2_17_aarch64" if arm else "manylinux_2_17_x86_64"
    return None


def _uv_env(d):
    e = clean_env()
    e.update(UV_PYTHON_INSTALL_DIR=os.path.join(runtime_dir(d), "python"), UV_CACHE_DIR=os.path.join(runtime_dir(d), "cache"),
             UV_NO_CONFIG="1", UV_LINK_MODE="copy" if _win() else "hardlink")
    return e


def install_uv(d, log, cancel):
    """standalone uv into <ComfyUI>/.tiling_ai/bin (from the PyPI wheel, sha256 checked). Returns its path."""
    uv = find_uv(d)
    if uv:
        return uv
    tag = uv_wheel_tag()
    if tag is None:
        raise RuntimeError(platform_problem())
    log("Downloading uv (Python installer)...")
    with urllib.request.urlopen(urllib.request.Request(UV_PYPI_JSON, headers={"User-Agent": UA}), timeout=30) as r:
        files = [f for f in json.load(r)["urls"] if f["filename"].endswith(".whl") and tag in f["filename"]]
    if not files:
        raise RuntimeError(f"No uv {UV_VERSION} build for this platform ({tag})")
    dst = uv_path(d)
    wheel = os.path.join(runtime_dir(d), "download", files[0]["filename"])
    download(files[0]["url"], wheel, lambda a, b: None, cancel, sha256=files[0]["digests"]["sha256"])
    with zipfile.ZipFile(wheel) as z:
        member = next((i for i in z.infolist() if os.path.basename(i.filename) == os.path.basename(dst)), None)
        if member is None:
            raise RuntimeError("uv binary not found in its wheel")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with z.open(member) as src, open(dst + ".part", "wb") as out:
            shutil.copyfileobj(src, out)
    if not _win():
        os.chmod(dst + ".part", 0o755)
    os.replace(dst + ".part", dst)
    shutil.rmtree(os.path.join(runtime_dir(d), "download"), ignore_errors=True)
    _run([dst, "--version"], log)                             # an unusable binary fails here, not in a later step
    return dst


# ---------------------------------------------------------------- steps
def install_comfy(d, log, cancel):
    if os.path.lexists(d) and (not os.path.isdir(d) or os.listdir(d)):
        raise RuntimeError(f"{d} is not empty and is not a ComfyUI folder. Pick an empty or new folder.")
    stage = d.rstrip("/\\") + ".unpack"
    _fetch_source(COMFY_GIT, COMFY_ZIP, stage, log, cancel)
    if os.path.isdir(d):
        os.rmdir(d)                                           # the empty folder the user made
    os.replace(stage, d)


def dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


class _Monitor:
    """progress of a step from the growth of a folder (uv prints no usable percentages)"""

    def __init__(self, folder, expected, progress):
        self.folder, self.expected, self.progress = folder, expected, progress
        self.start = dir_size(folder) if os.path.isdir(folder) else 0
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)

    def _loop(self):
        while not self._stop.wait(1.5):
            grown = max(dir_size(self.folder) - self.start, 0) if os.path.isdir(self.folder) else 0
            self.progress(min(grown / self.expected, 0.98))

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join(timeout=3)


def install_venv(d, log, cancel, gpu=None, progress=None):
    """uv (downloaded when missing) installs its own Python 3.12, creates <ComfyUI>/venv, then PyTorch for the GPU and the ComfyUI
    requirements. progress(0..1) is optional."""
    prob = platform_problem()
    if prob:
        raise RuntimeError(prob)
    gpu = gpu or detect_gpu()
    vdir = os.path.join(d, "venv")
    vpy = venv_python(d)
    if os.path.lexists(vdir) and not os.path.isfile(vpy):
        if os.path.isdir(runtime_dir(d)):
            _rmtree(vdir)                                     # our own unfinished venv
        else:
            os.rename(vdir, _unique(vdir + ".bak"))           # somebody else's folder: keep it
    os.makedirs(runtime_dir(d), exist_ok=True)                # marks the venv as ours (see venv_ok)
    uv = install_uv(d, log, cancel)
    env = _uv_env(d)
    with _Monitor(runtime_dir(d), VENV_BYTES[gpu], progress or (lambda f: None)):
        if not os.path.isfile(vpy):
            log(f"Installing Python {PYTHON_VERSION}...")
            _run([uv, "venv", "--python", PYTHON_VERSION, vdir], log, cancel=cancel, env=env)
        pip = [uv, "pip", "install", "--python", vpy]
        idx = TORCH_INDEX[gpu]
        log(f"Installing PyTorch ({gpu}), a large download...")
        _run(pip + ["torch", "torchvision", "torchaudio"] + (["--index-url", idx] if idx else []), log, cancel=cancel, env=env)
        log("Installing the ComfyUI requirements...")
        _run(pip + ["-r", os.path.join(d, "requirements.txt")], log, cancel=cancel, env=env)
    open(os.path.join(vdir, ".tiling_ai_complete"), "w").close()


def install_node(d, log, cancel):
    """the new copy is fetched first; an existing folder (a fork, a damaged copy) is kept as '<name>.disabled' (ComfyUI skips those)"""
    dest = os.path.join(d, "custom_nodes", NODE_NAME)
    stage = os.path.join(runtime_dir(d), "stage", NODE_NAME)
    _fetch_source(NODE_GIT, NODE_ZIP, stage, log, cancel)
    if not os.path.isfile(os.path.join(stage, "seamless_dit.py")):
        raise RuntimeError("The seamless tile nodes changed their layout (seamless_dit.py not found); please report this.")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.path.lexists(dest):
        os.rename(dest, _unique(dest + ".disabled"))
    os.replace(stage, dest)


def _download_model(url, dest, desc, size, frac, state, log, cancel):
    """one model file with its progress in state["msg"]"""
    rsize, sha = remote_info(url)
    t0 = time.time()
    start = [None]

    def prog(done, tot):
        if start[0] is None:
            start[0] = done                                   # resumed bytes do not count as speed
        frac(done / tot if tot else 0)
        speed = (done - start[0]) / max(time.time() - t0, 1e-3)
        state["msg"] = f"{desc}: {done / 1e9:.2f} / {tot / 1e9:.2f} GB ({speed / 1e6:.0f} MB/s)"
    download(url, dest, prog, cancel, expected=rsize or size, sha256=sha, log=log)


def _run_steps(steps, state, do, done_msg):
    """worker: state = dict(msg, frac, cancel, error, done). do(key, desc, size, frac, log, cancel) runs one step of a plan."""
    def log(m):
        state["msg"] = m

    def cancel():
        return state["cancel"]
    try:
        steps = steps()
        total = sum(max(b, 1) for _, _, b in steps) or 1
        base = 0.0
        for key, desc, size in steps:
            share = max(size, 1) / total
            state["msg"] = desc

            def frac(f, base=base, share=share):
                state["frac"] = base + share * f
            do(key, desc, size, frac, log, cancel)
            base += share
            state["frac"] = base
        state["msg"] = done_msg
    except Cancelled:
        state["msg"] = "Cancelled (starting it again resumes it)"
    except Exception as e:  # noqa: BLE001
        state["error"] = str(e) or type(e).__name__
    finally:
        state["done"] = True


def run_install(d, names, state, python=""):
    """worker. Order: comfy -> venv -> node -> models."""
    def do(key, desc, size, frac, log, cancel):
        if key == "comfy":
            install_comfy(d, log, cancel)
        elif key == "venv":
            install_venv(d, log, cancel, progress=frac)
        elif key == "node":
            install_node(d, log, cancel)
        else:
            _download_model(model_url(key, names[key]), model_path(d, key, names[key]), desc, size, frac, state, log, cancel)
    _run_steps(lambda: plan(d, names, python), state, do, "Setup complete")


def run_install_pbr(d, state):
    """worker: the model files of the PBR maps"""
    def do(key, desc, size, frac, log, cancel):
        _download_model(PBR_BASE + key, os.path.join(d, "models", *key.split("/")), desc, size, frac, state, log, cancel)
    _run_steps(lambda: plan_pbr(d), state, do, "PBR models installed")


if __name__ == "__main__":                                            # python installer.py <comfy folder>  -> prints the status
    nm = {"unet": "krea2_turbo_int8_convrot.safetensors", "clip": "qwen3vl_4b_int8_convrot.safetensors", "vae": "qwen_image_vae.safetensors"}
    print(json.dumps(check(sys.argv[1], nm), indent=1))
