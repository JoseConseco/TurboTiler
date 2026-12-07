"""Update the add-on from its GitHub releases (adapted from the update module of Cycles Baker / HairDeck).

A release = a tag like 0.2.1 (the `version` of blender_manifest.toml) on UPDATE_REPO, made by release.sh. The zip attached to the release
(built by Blender, files at the top level) is preferred; without one, the source zip GitHub makes for the tag is used (one top folder).
Standard library only, TLS certificates verified."""
import json
import os
import shutil
import tempfile
import tomllib
import zipfile
import urllib.request

import bpy

from . import installer

UPDATE_REPO = "JoseConseco/TurboTiler"
RELEASES_URL = f"https://api.github.com/repos/{UPDATE_REPO}/releases"
LATEST_COMMIT_URL = f"https://api.github.com/repos/{UPDATE_REPO}/zipball"
KEEP = (".git", ".vscode", ".vs")                         # never removed from the add-on folder (a developer's checkout)


def get_prefs():
    return bpy.context.preferences.addons[__package__].preferences


def installed_version():
    with open(os.path.join(os.path.dirname(__file__), "blender_manifest.toml"), "rb") as f:
        return tomllib.load(f)["version"]


def version_key(text):
    return tuple(int(p) if p.isdigit() else 0 for p in text.lstrip("v").split("."))


def get_releases():
    """releases, oldest first: dicts(version, release_date, download_url, release_notes)"""
    req = urllib.request.Request(RELEASES_URL, headers={"User-Agent": installer.UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.load(r)
    out = [dict(version=(r.get("tag_name") or "0.0.0").lstrip("v"), release_date=(r.get("published_at") or "")[:10],
                download_url=_asset_zip(r) or r.get("zipball_url", ""), release_notes=r.get("body") or "No release notes provided")
           for r in data if not r.get("draft")]
    out.sort(key=lambda r: version_key(r["version"]))
    return out


def _asset_zip(release):
    """URL of the built extension zip attached to a release, or None"""
    for a in release.get("assets") or []:
        if (a.get("name") or "").lower().endswith(".zip") and a.get("browser_download_url"):
            return a["browser_download_url"]
    return None


def install_zip(url):
    """download a release zip and replace the add-on's files with it (the old files go only after the new ones were unpacked and checked)"""
    current = os.path.dirname(os.path.abspath(__file__))
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, "update.zip")
        installer.download(url, archive, lambda a, b: None, lambda: False)
        src = os.path.join(tmp, "x")
        with zipfile.ZipFile(archive) as z:
            flat = "blender_manifest.toml" in z.namelist()        # a built extension zip; GitHub's source zips have one top folder
        installer.extract_zip(archive, src, strip_top=not flat)
        if not os.path.isfile(os.path.join(src, "blender_manifest.toml")) or not os.path.isfile(os.path.join(src, "__init__.py")):
            raise RuntimeError("The downloaded archive is not a TurboTiler release")
        new_top = set(os.listdir(src))
        checkout = os.path.isdir(os.path.join(current, ".git"))  # a developer's git checkout: files are only overwritten, nothing is removed
        for name in ([] if checkout else os.listdir(current)):
            if name.startswith(KEEP) or (name == "bin" and "bin" not in new_top):      # bin/ = a potrace the user put there
                continue
            path = os.path.join(current, name)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path, ignore_errors=True)
            else:
                os.unlink(path)
        for root, dirs, files in os.walk(src):
            dirs[:] = [d for d in dirs if not d.startswith(KEEP) and d != "__pycache__"]
            target = os.path.join(current, os.path.relpath(root, src))
            os.makedirs(target, exist_ok=True)
            for f in files:
                if not f.endswith(".pyc"):
                    shutil.copy2(os.path.join(root, f), os.path.join(target, f))
    bpy.utils.refresh_script_paths()


def _offline(prefs):
    if not bpy.app.online_access:
        prefs.update_text = "Online access is off: allow it in Preferences > System > Network"
        return True
    return False


class TTAI_OT_check_for_update(bpy.types.Operator):
    bl_idname = "tiling_ai.check_for_update"
    bl_label = "Check for Update"
    bl_description = "Look for a newer release on GitHub"

    def execute(self, context):
        prefs = get_prefs()
        if _offline(prefs):
            return {'CANCELLED'}
        try:
            releases = get_releases()
        except (RuntimeError, OSError, ValueError) as e:
            prefs.update_text = f"Could not reach GitHub: {e}"
            return {'CANCELLED'}
        if not releases:
            prefs.update_text = "No releases found"
            return {'CANCELLED'}
        latest, current = releases[-1], installed_version()
        prefs.update_exist = version_key(latest["version"]) > version_key(current)
        if prefs.update_exist:
            prefs.update_text = f"New version {latest['version']} ({latest['release_date']})\n{latest['release_notes']}"
        elif version_key(latest["version"]) == version_key(current):
            prefs.update_text = f"You have the latest version: {current}\n{latest['release_notes']}"
        else:
            prefs.update_text = f"You are ahead of the releases (yours {current}, latest {latest['version']})"
        return {'FINISHED'}


class TTAI_OT_update_addon(bpy.types.Operator):
    bl_idname = "tiling_ai.update_addon"
    bl_label = "Update"
    bl_description = "Download and install the latest release. Restart Blender afterwards"

    reinstall: bpy.props.BoolProperty(name="Reinstall", default=False, description="Reinstall the current version")
    daily_build: bpy.props.BoolProperty(name="Development Version", default=False)

    @classmethod
    def description(cls, context, properties):
        if properties.reinstall:
            return "Reinstall the current version of the add-on"
        if properties.daily_build:
            return "Get the latest development version (can be unstable)"
        return "Download and install the latest release. Restart Blender afterwards"

    def execute(self, context):
        prefs = get_prefs()
        if _offline(prefs):
            return {'CANCELLED'}
        try:
            if self.daily_build:
                url = LATEST_COMMIT_URL
            else:
                releases = get_releases()
                if self.reinstall:
                    url = next((r["download_url"] for r in releases if r["version"] == installed_version()), None)
                else:
                    url = releases[-1]["download_url"] if releases else None
            if not url:
                prefs.update_text = "There is nothing to download"
                return {'CANCELLED'}
            install_zip(url)
        except (RuntimeError, OSError, ValueError) as e:
            prefs.update_text = f"Update failed: {e}"
            return {'CANCELLED'}
        prefs.update_text = "Add-on updated. Restart Blender."
        prefs.update_exist = False
        self.report({'INFO'}, "TurboTiler updated. Restart Blender")
        return {'FINISHED'}


class TTAI_OT_rollback_addon(bpy.types.Operator):
    bl_idname = "tiling_ai.rollback_addon"
    bl_label = "Previous Version"
    bl_description = "Download and install the previous release (if there is one)"

    def execute(self, context):
        prefs = get_prefs()
        if _offline(prefs):
            return {'CANCELLED'}
        try:
            releases = get_releases()
            idx = next((i for i, r in enumerate(releases) if r["version"] == installed_version()), None)
            if idx is None or idx < 1:
                prefs.update_text = "No previous version found"
                return {'CANCELLED'}
            install_zip(releases[idx - 1]["download_url"])
        except (RuntimeError, OSError, ValueError) as e:
            prefs.update_text = f"Rollback failed: {e}"
            return {'CANCELLED'}
        prefs.update_text = f"Reverted to {releases[idx - 1]['version']}. Restart Blender."
        return {'FINISHED'}
