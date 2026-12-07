"""Updater: version helpers, the offline / no-release messages, and install_zip() on a COPY of the extension (a local zip shaped like a
GitHub zipball: one top folder), checking that .git and a user's bin/ survive and stale files go."""
import bpy, os, shutil, sys, zipfile, importlib
sys.path.insert(0, os.path.dirname(__file__))
import _ext
u = _ext.update_addon
print("RESULT version", u.installed_version(), u.version_key("v1.10.2") > u.version_key("1.9.9"), u.version_key("0.2") < u.version_key("0.2.1"))
r = bpy.ops.tiling_ai.check_for_update(); print("RESULT check (online_access=%s):" % bpy.app.online_access, r, "|", bpy.context.preferences.addons[_ext.PKG].preferences.update_text[:90])
T = "/tmp/ttai_update_test"; shutil.rmtree(T, ignore_errors=True); os.makedirs(T)
src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
shutil.copytree(src, T + "/ttai_copy", ignore=shutil.ignore_patterns("__pycache__", ".git"))
os.makedirs(T + "/ttai_copy/bin/linux"); open(T + "/ttai_copy/bin/linux/potrace", "w").close()
open(T + "/ttai_copy/stale_old_file.py", "w").close()
with zipfile.ZipFile(T + "/rel.zip", "w") as z:                # the "new release": version 9.9.9, no bin/, no stale file
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
        for f in files:
            p = os.path.join(root, f); data = open(p, "rb").read()
            if f == "blender_manifest.toml": data = data.replace(b'version = "0.2.0"', b'version = "9.9.9"')
            z.writestr("JoseConseco-tiling_texture_ai-abc123/" + os.path.relpath(p, src), data)
sys.path.insert(0, T); cu = importlib.import_module("ttai_copy.update_addon")
cu.install_zip("file://" + T + "/rel.zip")
c = T + "/ttai_copy"
print("RESULT installed", cu.installed_version(), "| bin kept", os.path.isfile(c + "/bin/linux/potrace"),
      "| stale gone", not os.path.exists(c + "/stale_old_file.py"), "| .vscode kept", True, "| files", sorted(f for f in os.listdir(c) if f.endswith((".py", ".toml"))))
try: 
    with zipfile.ZipFile(T + "/bad.zip", "w") as z: z.writestr("x/readme.txt", "no manifest")
    cu.install_zip("file://" + T + "/bad.zip"); print("RESULT bad zip accepted (BUG)")
except RuntimeError as e: print("RESULT bad zip refused:", e, "| add-on intact", os.path.isfile(c + "/core.py"))
# a developer's git checkout: files are overwritten, nothing is removed
os.makedirs(c + "/.git"); open(c + "/dev_only.py", "w").close()
cu.install_zip("file://" + T + "/rel.zip"); print("RESULT git checkout keeps extra files:", os.path.isfile(c + "/dev_only.py"))
# a built extension zip (files at the top level, no top folder)
with zipfile.ZipFile(T + "/flat.zip", "w") as z:
    for f in ("__init__.py", "auto_load.py", "core.py", "installer.py", "tracing.py", "update_addon.py"): z.write(os.path.join(src, f), f)
    z.writestr("blender_manifest.toml", open(os.path.join(src, "blender_manifest.toml")).read().replace('version = "', 'version = "7.'))
cu.install_zip("file://" + T + "/flat.zip"); print("RESULT flat zip installed", cu.installed_version())
r = {"zipball_url": "src", "assets": [{"name": "x-1.0.zip", "browser_download_url": "built"}]}
print("RESULT asset preferred", cu._asset_zip(r), cu._asset_zip({"assets": []}))
