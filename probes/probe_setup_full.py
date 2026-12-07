"""Fresh install end to end WITHOUT git and WITHOUT a uv on PATH (zip fallback + own uv + uv-managed Python), CPU PyTorch to keep it small.
Usage: python3 -I probe_setup_full.py <empty test folder>"""
import importlib.util, os, shutil, subprocess, sys, time
sp = importlib.util.spec_from_file_location("s", __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))), "installer.py")); s = importlib.util.module_from_spec(sp); sp.loader.exec_module(s)
D = os.path.join(sys.argv[1], "ComfyUI"); shutil.rmtree(sys.argv[1], ignore_errors=True); os.makedirs(sys.argv[1])
os.environ["PATH"] = "/usr/bin/nonexistent"                      # no git, no uv, no python
assert not shutil.which("git") and not shutil.which("uv")
last = [""]
def log(m): last[0] = m
nc = lambda: False
t = time.time(); s.install_comfy(D, log, nc); print("RESULT comfy (zip)", os.path.isfile(D + "/main.py"), os.path.isfile(D + "/requirements.txt"), "%.0fs" % (time.time() - t), flush=True)
s.install_node(D, log, nc); print("RESULT node (zip)", os.path.isfile(D + "/custom_nodes/" + s.NODE_NAME + "/seamless_dit.py"), flush=True)
t = time.time(); uv = s.install_uv(D, log, nc); print("RESULT uv", uv, last[0], "%.0fs" % (time.time() - t), flush=True)
print("RESULT venv_ok before", s.venv_ok(D), flush=True)
t = time.time(); s.install_venv(D, log, nc, gpu="cpu"); print("RESULT venv done %.0fs" % (time.time() - t), "venv_ok", s.venv_ok(D), flush=True)
r = subprocess.run([s.find_python(D), "-c", "import torch, sys, yaml, aiohttp; print(sys.version.split()[0], torch.__version__, sys.executable)"], capture_output=True, text=True)
print("RESULT import", r.returncode, r.stdout.strip(), r.stderr.strip()[-200:], flush=True)
print("RESULT check", s.check(D, {"unet": "a", "clip": "b", "vae": "c"}), flush=True)
r = subprocess.run([s.find_python(D), "main.py", "--cpu", "--quick-test-for-ci"], cwd=D, capture_output=True, text=True, timeout=300)
out = (r.stdout + r.stderr); print("RESULT comfy start rc", r.returncode, "seamless nodes loaded:", "Universal-Seamless-Tiles" in out, "| import failed" if "IMPORT FAILED" in out else "", flush=True)
