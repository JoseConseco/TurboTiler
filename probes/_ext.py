"""Enable the extension in a headless Blender (--factory-startup) and expose its modules: `import _ext; t = _ext.core`."""
import importlib

import addon_utils

PKG = "bl_ext.user_default.tiling_texture_ai"
addon_utils.enable(PKG, default_set=True, persistent=False)      # default_set: the preferences exist; nothing is saved
core = importlib.import_module(PKG + ".core")
tracing = importlib.import_module(PKG + ".tracing")
installer = importlib.import_module(PKG + ".installer")
update_addon = importlib.import_module(PKG + ".update_addon")
