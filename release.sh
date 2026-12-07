#!/usr/bin/env bash
# Make a release: ./release.sh 0.2.1 [--dry-run] [--notes "text" | --notes-file file.md]
#
# Writes the version into blender_manifest.toml, builds the extension zip with Blender, commits "Release <version>", tags it, pushes the
# branch and the tag, and creates the GitHub release with the zip attached. Release notes (shown by the in-Blender updater) = the commit
# subjects since the previous tag, unless you give --notes "text" or --notes-file file.md.
# --dry-run does everything up to the build and then puts the manifest back: nothing is committed, tagged or pushed.
# Needs: git, gh (logged in), Blender 4.2+ (the `blender` on PATH, or BLENDER=/path/to/blender ./release.sh ...).
set -euo pipefail
die() { echo "release.sh: $*" >&2; exit 1; }
cd "$(dirname "$0")"

ver="${1:-}"; dry=0; notes=""; notes_file=""
shift || true
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) dry=1 ;;
        --notes) notes="${2:?--notes needs a text}"; shift ;;
        --notes-file) notes_file="${2:?--notes-file needs a file}"; shift ;;
        *) die "unknown option $1" ;;
    esac
    shift
done
[ -z "$notes_file" ] || [[ "$notes_file" = /* ]] || notes_file="$OLDPWD/$notes_file"      # relative to where it was called
[ -z "$notes_file" ] || [ -f "$notes_file" ] || die "notes file not found: $notes_file"
[[ "$ver" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "usage: ./release.sh <major.minor.patch> [--dry-run]"

BLENDER="${BLENDER:-blender}"
command -v "$BLENDER" >/dev/null || die "Blender not found ('$BLENDER'): set BLENDER=/path/to/blender"
command -v gh >/dev/null || die "gh not found"
git rev-parse --git-dir >/dev/null 2>&1 || die "this folder is not a git repository"

cur=$(sed -n 's/^version = "\(.*\)"/\1/p' blender_manifest.toml | head -1)
[ -n "$cur" ] || die "no version in blender_manifest.toml"
# the same version as the manifest is fine as long as it was never released (the first release)
[ "$(printf '%s\n%s\n' "$cur" "$ver" | sort -V | tail -1)" = "$ver" ] || die "version $ver is older than the current $cur"
[ -z "$(git status --porcelain)" ] || die "uncommitted changes: commit or stash them first"
git rev-parse -q --verify "refs/tags/$ver" >/dev/null && die "tag $ver already exists"
branch=$(git rev-parse --abbrev-ref HEAD)
if [ "$dry" = 0 ]; then
    git remote get-url origin >/dev/null 2>&1 || die "no 'origin' remote: create the GitHub repository first (gh repo create)"
    gh auth status >/dev/null 2>&1 || die "gh is not logged in (gh auth login)"
fi

out=$(mktemp -d)
restore() { git checkout -q -- blender_manifest.toml 2>/dev/null || true; rm -rf "$out"; }
trap restore EXIT                                   # any failure before the commit puts the manifest back

sed -i "s/^version = \".*\"/version = \"$ver\"/" blender_manifest.toml
"$BLENDER" --factory-startup --command extension build --source-dir . --output-dir "$out" >"$out/build.log" 2>&1 \
    || { tail -5 "$out/build.log" >&2; die "the extension build failed"; }
zip=$(ls "$out"/*.zip 2>/dev/null | head -1)
[ -n "$zip" ] || { tail -5 "$out/build.log" >&2; die "the build made no zip"; }
echo "built $(basename "$zip") ($(du -h "$zip" | cut -f1)): $(unzip -Z1 "$zip" | tr '\n' ' ')"

if [ "$dry" = 1 ]; then
    echo "dry run: $cur -> $ver on branch $branch looks fine; nothing was committed, tagged or pushed"
    exit 0
fi

prev_tag=$(git describe --tags --abbrev=0 2>/dev/null || true)
if [ -n "$notes_file" ]; then notes=$(cat "$notes_file")
elif [ -z "$notes" ]; then
    range=${prev_tag:+$prev_tag..HEAD}
    notes=$(git log $range --no-merges --pretty='- %s' | grep -v -E '^- Release [0-9]' || true)
    [ -n "$notes" ] || notes="Release $ver"
fi
git diff --quiet || git commit -q -am "Release $ver"     # nothing to commit when the manifest already had this version
trap 'rm -rf "$out"' EXIT                           # the version is committed now: keep it
git tag "$ver"
git push -q origin "$branch" "$ver" || { git tag -d "$ver" >/dev/null; die "git push failed (the tag was removed again; fix the remote / login and run this again)"; }
gh release create "$ver" "$zip" --title "$ver" --notes "$notes"
echo "released $ver"
