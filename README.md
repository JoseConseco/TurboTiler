# Tiling Texture AI (Blender extension)

Generate seamless tiling textures and transparent decals with a local ComfyUI (Krea 2 Turbo), trace images into Bezier hair curves and
export curves to SVG. Sidebar tab **Tiling AI** in the 3D viewport. Blender 4.2 or newer.

## Install
1. Download the zip of the latest release (GitHub > Releases > Source code (zip)).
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
