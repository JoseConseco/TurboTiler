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
1. Download `turbo_tiler-<version>.zip` from the latest release (GitHub > Releases).
2. Blender > Preferences > Get Extensions > arrow menu > *Install from Disk*, pick the zip.
3. Allow online access (Preferences > System > Network).
4. In the add-on preferences set **ComfyUI folder**: your existing ComfyUI, or an empty / new folder. *Install missing* downloads what is
   not there (ComfyUI, its own Python, PyTorch, the seamless tile nodes, the Krea 2 Turbo models: about 25 GB for a fresh install).
   Nothing is installed system-wide.

Tracing needs `potrace` (Linux: package `potrace`, macOS: `brew install potrace`, Windows: put `potrace.exe` into `bin/windows/` of the
add-on folder).

## Updates
Add-on preferences > *Check for Update* looks at the GitHub releases of this repository and installs the newest one
(*Previous Version* goes back one release, *Development Version* takes the current main branch). Restart Blender after an update.

License: GPL-3.0-or-later. potrace is GPL-2.0-or-later (https://potrace.sourceforge.net).
