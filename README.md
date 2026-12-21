# TurboTiler (Blender extension)

Generate seamless tiling textures and transparent decals with a local ComfyUI (Krea 2 Turbo), make PBR materials from them, trace images into Bezier hair curves and
export curves to SVG. Blender 4.2 or newer.

![TurboTiler panel next to a generated tiling texture](docs/thumb.jpg)

## Location
3D Viewport > Sidebar (N) > **TurboTiler** tab. The settings (ComfyUI folder, models, updates) are in Preferences > Add-ons >
TurboTiler.

## How to use
Write a prompt, pick a material wording, an output folder and a name, then press **Generate**: the texture is saved as a JPG and
loaded into the file. Pick a reference image to redraw or improve an existing texture (Denoise sets how far the result may move away
from it), or choose *Decal (transparent)* to get a single artwork as a PNG with alpha. The **Trace to Curves** panel turns a black and
white or flat-colour image into Bezier hair curves and exports curves as SVG.

## PBR maps (optional)
The **PBR Maps** panel turns a flat texture (generated or your own) into basecolor, normal (OpenGL), height (16-bit), roughness and ambient
occlusion maps with [Comfy Tatami](https://huggingface.co/Comfy-Org/Comfy-Tatami) and builds a Principled BSDF material from them. The maps
are saved as PNG in the output folder and keep tiling. Sliders for normal, AO, roughness and height strength are at the bottom of the
panel, with a menu for how the height map is used: *Bump Only* works on any mesh (default without a normal map), *Displacement Only* moves the
surface and needs a dense mesh (default with a normal map; the height starts at 0 then). For flat prints set *Color* to *Original image* and lower *Normal*.

- *Download PBR models* gets about 30 GB into the ComfyUI folder. ComfyUI 0.46 or newer is needed.
- There is no metallic map; set Metallic in the material by hand.
- It works best on top-down textures with real relief (knits, stone, wood), not on photos of whole scenes.

## Install
TurboTiler is in the **Slop Forge** repository, so Blender installs it and shows its updates:
1. Blender > Preferences > Get Extensions. If you see *Allow Online Access*, click it.
2. Repositories menu (top right) > **+** > *Add Remote Repository*, paste
   `https://joseconseco.github.io/slop_forge/index.json` and click *Create*.
3. Search for TurboTiler and click *Install*.

Or drag the TurboTiler button from https://joseconseco.github.io/slop_forge/ into Blender, or download the zip from the
latest GitHub release and use *Install from Disk* (no update checks then).

After installing:
1. In the add-on preferences set **ComfyUI folder**: your existing ComfyUI, or an empty / new folder. *Install missing* downloads what is
   not there (ComfyUI, its own Python, PyTorch, the seamless tile nodes, the Krea 2 Turbo models: about 25 GB for a fresh install).
   Nothing is installed system-wide.

Tracing needs `potrace` (Linux: package `potrace`, macOS: `brew install potrace`, Windows: put `potrace.exe` into `bin/windows/` of the
add-on folder).

## Updates
Blender checks the Slop Forge repository: updates show in Preferences > Get Extensions (click *Update*).
Releases are made with `release.sh` of the slop_forge repository: `./release.sh ~/.config/blender/5.2/extensions/user_default/turbo_tiler <version>`.

License: GPL-3.0-or-later. potrace is GPL-2.0-or-later (https://potrace.sourceforge.net).
