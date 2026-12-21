"""run_install_pbr: downloads the 3 small PBR files (8 MB) for real, then cancel, then nothing left to do. Usage: python3 -I probe_pbr_dl.py"""
import importlib.util, os, tempfile
s = importlib.util.spec_from_file_location("installer", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "installer.py")); i = importlib.util.module_from_spec(s); s.loader.exec_module(i)
D = tempfile.mkdtemp(); i.PBR_FILES = {k: v for k, v in i.PBR_FILES.items() if k.startswith("embeddings/")}
def run(cancel):
    st = {"msg": "", "frac": 0.0, "cancel": cancel, "error": None, "done": False}; i.run_install_pbr(D, st); return st
print("RESULT cancelled", run(True), len(i.plan_pbr(D)))
print("RESULT install", run(False), "left", len(i.plan_pbr(D)))
print("RESULT sizes ok", all(os.path.getsize(os.path.join(D, "models", k)) == v for k, v in i.PBR_FILES.items()))
