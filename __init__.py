# ruff: noqa: F821
#  Tiling Texture AI - tiling textures, transparent decals and traced curves with a local ComfyUI (Krea 2 Turbo)
#  (c) 2026 Bartosz Styperek
#
# ##### BEGIN GPL LICENSE BLOCK #####
#  This program is free software; you can redistribute it and/or modify it under the terms of the GNU General Public
#  License as published by the Free Software Foundation; either version 3 of the License, or (at your option) any later
#  version. This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY.
# ##### END GPL LICENSE BLOCK #####

if "bpy" in locals():
    import importlib

    for _mod in (installer, tracing, core, update_addon):
        importlib.reload(_mod)
else:
    from . import core, installer, tracing, update_addon  # noqa: F401

import bpy  # noqa: E402, F401 - its presence in locals() marks a reload

from . import auto_load  # noqa: E402

auto_load.init()


def register():
    auto_load.register()


def unregister():
    auto_load.unregister()


if __name__ == "__main__":
    register()
