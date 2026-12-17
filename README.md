# SP Forge

Build Silver Palace character mods from Blender. Edit a body or hairstyle, connect materials to the original game slots, and package the selected meshes into a single mod. You can add hotkeys and color choices without opening the Unreal Editor interface.

**[Download SP Forge for Blender](https://github.com/Hajimicat-1/SP-Forge/releases/download/v1.3.3/sp_editable_import-1.3.3.zip)**  ·  [User guide](USER_GUIDE.md)  ·  [Release notes](https://github.com/Hajimicat-1/SP-Forge/releases/tag/v1.3.3)

The Blender interface is in **Simplified Chinese**. This guide describes the controls in English by position, icon and menu order.

**Game compatibility** — Direct loading from `~mods` failed in a reported test on game version 1.0.0.31. SP Forge builds and checks packages offline. It does not provide a game loader. The team preview update still needs in-game confirmation.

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
4. In the row of two buttons above the build status, click the **check mark** on the left, review the output list, then click the **package** on the right. The completed build contains a ZIP with a matching `.pak`, `.ucas` and `.utoc`.

See the [illustrated control map](USER_GUIDE.md#find-the-controls), [body and hair recipes](USER_GUIDE.md#choose-what-to-package) and [troubleshooting guide](USER_GUIDE.md#troubleshooting).

## Features and scope

- Switch complete outfits with a master switch. Each outfit keeps its own part settings.
- Link color presets with one hotkey when the material instances belong to the same mesh and have equal preset counts.
- Normalize painted weights on export. Influences below `0.02` are discarded. Vertices that lose every influence borrow weights from the edited mesh.

- Connect a custom material directly to its original material instance to follow that slot's visibility. Add a switch only for parts that need independent control.
- Export a hairstyle on its own, or select it alongside the body. Filter textures by the selected parts and deduplicate shared files.
- Add missing SkeletalMesh JSON after import. The extension checks it against the original mesh before updating the project.
- Map compatible State variants, normalize export weights and build a shared panel for hotkeys and color presets.

SP Forge targets specific skeletal mesh layouts. The current build has been tested offline with Blender 5.0.1 and UE 5.4.4. Export tests include standalone hair, a combined body and hair build, and readback of generated packages. **In-game appearance and physics remain unverified.** Distant LODs reuse edited LOD0 geometry. See [limitations](USER_GUIDE.md#limits-and-tested-scope) before starting a large project.

## Development

Run `python package.py` from the repository root to create the installable ZIP and its SHA-256 file in `dist/`. The packaging script needs Python 3.11 or newer. The mod builder uses CPython 3.14 x64. See [how a build works](USER_GUIDE.md#how-a-build-works) for the process and cache layout.

The Blender extension is licensed under [GPL-3.0-or-later](LICENSE). The bundled BLAKE3 Python module includes its [license](sp_editable_import/pipeline/blake3/LICENSE). The CityHash adaptation retains the [original notice](sp_editable_import/pipeline/sp_packageid.py). Unreal Engine and game assets are supplied separately by the user. This is an independent community project.
