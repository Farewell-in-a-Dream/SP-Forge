# SP Forge

Build Silver Palace character mods from Blender. Edit a body or hairstyle, connect materials to the original game slots, and package the selected meshes for one character. You can add hotkeys and color choices without opening the Unreal Editor interface.

**[Download SP Forge for Blender](https://github.com/Hajimicat-1/SP-Forge/releases/download/v1.4.15/sp_editable_import-1.4.15.zip)**  ·  [User guide](USER_GUIDE.md)  ·  [Release notes](https://github.com/Hajimicat-1/SP-Forge/releases/tag/v1.4.15)

The Blender interface is in **Simplified Chinese**. This guide describes the controls in English by position, icon and menu order.

**Game compatibility** — Direct loading from `~mods` failed in a reported test on game version 1.0.0.31. SP Forge builds and checks packages offline. It does not provide a game loader. Check compatibility with your game version before installing a mod.

## What to install

| What you want to do | What you need on Windows x64 |
| --- | --- |
| Import and edit | Blender 5.0, the SP Forge ZIP and your own UEFormat v10 `.uemodel` exports |
| Check and package a mod | The above, matching mesh properties, Unreal Engine **5.4.4**, standalone **CPython 3.14 x64**, and Visual Studio C++ Build Tools with MSVC and a Windows SDK |

Download **one SP Forge ZIP**. In Blender, go to **Edit → Preferences → Get Extensions → menu at the top right → Install from Disk**. Select the ZIP as downloaded. Enable **SP Forge - Silver Palace**. The GitHub source archives are for development.

UE includes the two Epic plugins the build uses. The ZIP contains the source for the SP Forge editor plugin. The first build compiles it locally and caches the result. No separate UE plugin download, manual project setup or game installation step is required to build a mod.

## First build

1. In the 3D Viewport, press **N** and select the tab beginning with **SP**. Expand the lower settings panel. Set the UE root directory and the standalone `python.exe` in fields three and four.
2. Use the top folder button to select `SilverPalace/Content/ArtRes/CharRes/Hero/<Character>`. Check a compatible `Body01` or `Hair01` mesh, then click the import button below the list.
3. Select the imported mesh in Object Mode. For a first test, choose **Mesh only** in the texture menu and **Selected meshes only** in the variant menu. Both are the third item in their menu. Leave batch export off.
4. In the row of two buttons above the build status, click the **check mark** on the left, review the output list, then click the **package** on the right. The build produces a ZIP with one or more matching sets of `.pak`, `.ucas` and `.utoc` files. Keep all sets from the same build together.

See the [control map](USER_GUIDE.md#find-the-controls), [body and hair recipes](USER_GUIDE.md#choose-what-to-package) and [troubleshooting guide](USER_GUIDE.md#troubleshooting).

## Changes in 1.4.15

The character and team screens can reuse a preview component and disable its post-process animation again. SP Forge now allows physics to recover after a short cooldown. Builds with physics and no switches get a lightweight, non-interactive preview controller. **Rebuild existing mods** to include this fix.

## Features and scope

- **Materials and outfits** — Assign each custom material to an original material instance. Use a separate connection for visibility. Cycle through parts in socket order, group parts that should appear together, and nest switches.
- **Motion** — Add bone chains to the body, paint weights on separated pieces, and merge the pieces into the original body before export. Choose a collision material to fit a small set of spheres to the selected surfaces.
- **Controls** — Link color presets on compatible material instances, add an optional panel background, and page through up to ten controls at a time. A shared panel can control both body and hair.
- **Packaging** — Build meshes with their textures or package selected PNGs on their own. Compatible State variants, same-look cross-directory `Boss/` variants, and optional extra target variants (`sp_extra_variants`, with ancestor-bone weight folding and shared panel controls) can reuse edited geometry. Check the export list to confirm which meshes and color choices are included.
- **Automatic game asset patching** — When a local game installation is available via `SP_GAME_DIR` or FModel settings (plus an Oodle library via `SP_OODLE_DLL`, FModel cache, or UE 5.4), the builder automatically reads the game IoStore containers to patch team-screen `CDA_PawnAvatar_*` visibility groups, route matching plot `PDA_*` actors (filtering foreign disguises and embedding co-skeleton follower bootstraps for card/dealer actors), clear conflicting `OverrideMaterials` in `CharShow_*_Role.umap`, and re-enable post-processing on `BP_*_CharShow`.

SP Forge targets specific skeletal mesh layouts. Distant LODs reuse edited LOD0 geometry. See [limitations](USER_GUIDE.md#limits-and-tested-scope) before starting a large project.

## Development

Run `python package.py` from the repository root to create the installable ZIP and its SHA-256 file in `dist/`. The packaging script needs Python 3.11 or newer. The mod builder uses CPython 3.14 x64. See [how a build works](USER_GUIDE.md#how-a-build-works) for the process and cache layout.

The Blender extension is licensed under [GPL-3.0-or-later](LICENSE). The bundled BLAKE3 Python module includes its [license](sp_editable_import/pipeline/blake3/LICENSE). The CityHash adaptation retains the [original notice](sp_editable_import/pipeline/sp_packageid.py). Unreal Engine and game assets are supplied separately by the user. This is an independent community project.
