# TurboTiler (Blender extension)

Generate seamless tiling textures and transparent decals with a local ComfyUI (Krea 2 Turbo), trace images into Bezier hair curves and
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

## Install
TurboTiler is in the **Turbo Extensions** repository, so Blender installs it and shows its updates:
1. Blender > Preferences > Get Extensions. If you see *Allow Online Access*, click it.
2. Repositories menu (top right) > **+** > *Add Remote Repository*, paste
   `https://joseconseco.github.io/turbo_extensions/index.json` and click *Create*.
3. Search for TurboTiler and click *Install*.

Or drag the TurboTiler button from https://joseconseco.github.io/turbo_extensions/ into Blender, or download the zip from the
latest GitHub release and use *Install from Disk* (no update checks then).

After installing:
1. In the add-on preferences set **ComfyUI folder**: your existing ComfyUI, or an empty / new folder. *Install missing* downloads what is
   not there (ComfyUI, its own Python, PyTorch, the seamless tile nodes, the Krea 2 Turbo models: about 25 GB for a fresh install).
   Nothing is installed system-wide.

Tracing needs `potrace` (Linux: package `potrace`, macOS: `brew install potrace`, Windows: put `potrace.exe` into `bin/windows/` of the
add-on folder).

## Updates
Blender checks the Turbo Extensions repository: updates show in Preferences > Get Extensions (click *Update*).
Releases are made with `release.sh` of the turbo_extensions repository: `./release.sh ~/.config/blender/extensions/user_default/turbo_tiler <version>`.

License: GPL-3.0-or-later. potrace is GPL-2.0-or-later (https://potrace.sourceforge.net).
