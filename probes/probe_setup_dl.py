"""download(): interrupt + resume (If-Range) + sha256 from Hugging Face, stale .part handling; git path of install_comfy / install_node. Usage: python3 -I probe_setup_dl.py <test folder>"""
import importlib.util, os, shutil, sys, time
sp = importlib.util.spec_from_file_location("s", __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))), "installer.py")); s = importlib.util.module_from_spec(sp); sp.loader.exec_module(s)
T = sys.argv[1]; shutil.rmtree(T, ignore_errors=True); os.makedirs(T)
url = s.model_url("vae", "qwen_image_vae.safetensors"); dest = T + "/vae.safetensors"
size, sha = s.remote_info(url); print("RESULT info", size, sha[:12] if sha else None, flush=True)
n = {"c": 0}
def cancel_after(): n["c"] += 1; return n["c"] > 20
try: s.download(url, dest, lambda a, b: None, cancel_after, expected=size, sha256=sha)
except s.Cancelled: print("RESULT interrupted at", os.path.getsize(dest + ".part"), "meta", open(dest + ".part.meta").read()[:20], flush=True)
got = []
s.download(url, dest, lambda a, b: got.append(a), lambda: False, expected=size, sha256=sha)
print("RESULT resumed from", got[0] - (1 << 20), "final", os.path.getsize(dest) == size, "meta gone", not os.path.exists(dest + ".part.meta"), flush=True)
# stale part of another file: garbage + a wrong ETag -> must restart, checksum must pass
os.remove(dest); open(dest + ".part", "wb").write(b"x" * 5_000_000); open(dest + ".part.meta", "w").write('"not-the-etag"')
got = []; s.download(url, dest, lambda a, b: got.append(a), lambda: False, expected=size, sha256=sha)
print("RESULT stale part restarted", got[0] <= (1 << 20), "ok", os.path.getsize(dest) == size, flush=True)
# wrong checksum is refused
try: s.download(url, T + "/bad.safetensors", lambda a, b: None, lambda: False, expected=size, sha256="0" * 64, retries=1); print("RESULT bad sha accepted (BUG)")
except RuntimeError as e: print("RESULT bad sha refused:", str(e)[:60], "| file exists", os.path.exists(T + "/bad.safetensors"), flush=True)
D = T + "/ComfyUI"; log = lambda m: None
os.makedirs(D)                                                  # an empty folder the user made
s.install_comfy(D, log, lambda: False); print("RESULT comfy (git)", os.path.isfile(D + "/main.py"), os.path.isdir(D + "/.git"), flush=True)
old = D + "/custom_nodes/" + s.NODE_NAME; os.makedirs(old); open(old + "/mine.txt", "w").write("user fork")
s.install_node(D, log, lambda: False)
print("RESULT node", os.path.isfile(old + "/seamless_dit.py"), "old kept:", os.path.isfile(old + ".disabled/mine.txt"), "status", s.check(D, {"vae": "x"}), flush=True)
try: s.install_comfy(T + "/vae.safetensors", log, lambda: False)
except RuntimeError as e: print("RESULT non-folder refused:", str(e)[:50])
# cancel while a command prints nothing
t = time.time()
try: s._run([sys.executable, "-c", "import time; time.sleep(30)"], log, cancel=lambda: time.time() - t > 1)
except s.Cancelled: print("RESULT silent command cancelled after %.1fs" % (time.time() - t))
