# SP Forge 1.3.3 user guide for Windows

**Game compatibility** — Direct loading from `~mods` failed in a reported test on game version 1.0.0.31. SP Forge builds and checks packages offline. It does not provide a game loader. The team preview update still needs in-game confirmation.

SP Forge lets you edit a Silver Palace character in Blender and start a local Unreal Engine build from the same sidebar. The interface is in Simplified Chinese. The control names below are English descriptions. Use the icons, colors and menu positions to find them.

[Setup](#install-and-configure) · [Control map](#find-the-controls) · [Import](#prepare-your-source-files) · [Materials](#edit-a-part) · [Outfits](#switch-between-outfits) · [Linked colors](#link-colors-within-one-mesh) · [Hair and body](#choose-what-to-package) · [Build](#build-and-check-the-result) · [Troubleshooting](#troubleshooting)

## Install and configure

### For editing

1. Use **Windows x64** and **Blender 5.0**. Testing used Blender 5.0.1.
2. Download [`sp_editable_import-1.3.3.zip`](https://github.com/Hajimicat-1/SP-Forge/releases/download/v1.3.3/sp_editable_import-1.3.3.zip) from the release assets. Leave it zipped. Restart Blender after updating an existing installation.
3. In Blender, open **Edit → Preferences → Get Extensions**. Open the menu at the upper right, choose **Install from Disk**, and select the ZIP. Enable **SP Forge** if needed.
4. Move the pointer over the 3D Viewport and press **N**. Open the sidebar tab beginning with **SP**. The top panel heading includes **SP Forge**.

You can import and edit a compatible mesh without Unreal Engine. Bring your own exported files. The extension contains no models, textures or game data.

### For packaging

Install these components before the first build. You only need one SP Forge download.

| Component | What to select |
| --- | --- |
| Unreal Engine 5.4.4 | Use the Windows editor installation with UnrealBuildTool, the bundled .NET runtime, the editor scripting plugins and UnrealPak. The builder checks the exact patch version. |
| CPython 3.14 x64 | Use the standard standalone Windows build. The bundled BLAKE3 module targets CPython 3.14 x64. Blender and UE each have their own Python runtime for other steps. |
| Visual Studio C++ Build Tools | Install the Desktop development with C++ workload, MSVC v143 x64/x86 tools and a Windows 10 or 11 SDK. The full Visual Studio IDE is optional. |


Expand the **lower settings panel** in the SP sidebar. Its six fields appear in this order.

| Position | Setting | Suggested value |
| --- | --- | --- |
| 1 | Package name | `FirstHair` or leave blank for automatic naming. Use up to 48 letters A–Z, digits or underscores. |
| 2 | Output directory | A writable folder outside the source tree and any game `Paks` folder. |
| 3 | UE 5.4 | Select the installation root containing `Engine`, for example `D:\Epic Games\UE_5.4`. |
| 4 | Python | Select the standalone interpreter, for example `C:\Python314\python.exe`. |
| 5 | Keep FBX | Leave off unless you need the intermediate export for diagnosis. |
| 6 | Test panel in UE | Leave on to exercise generated controls and check saved settings. |

These settings belong to the Blender scene. Save the `.blend` to keep them. On a different machine, check the UE and Python paths again. Allow time for the first build to compile the editor modules. You can leave the Unreal Editor closed.

## Find the controls

The top panel changes with the active object and editing mode. This map shows the main controls in **Object Mode** after import. Extra preview controls appear on some meshes.

```text
SP Forge
  [Folder icon]     Choose character folder
  [ ] Body01        Mesh list, one checkbox per file
  [ ] Hair01
  [Import icon]     Import checked meshes

  Active mesh       Slot, UV and bone counts
  [Refresh icon]    Sync parts, mesh JSON and external images
  [Folder icon]     Open source directory
  [Node icon]       Open character graph in a separate window
  [Modifier] [F8]   Panel shortcut

  [Menu 1]          Texture scope
  [Menu 2]          State variants
  [ ]               Include other selected meshes
  [Select icon]     Select visible regular parts for this character
  [Check mark]      [Package icon]
   Check export      Build mod
  Status and output folder
```

If you see a **plus** button under the mesh statistics instead of the build controls, press **Tab** to return to Object Mode. In Edit Mode the plus button creates a part from the selected faces.

## Prepare your source files

Use your own UEFormat v10 skeletal mesh exports, for example from FModel. Preserve the exported paths and filenames. Here is a sample layout. The actual subfolders depend on the character.

```text
SilverPalace/Content/ArtRes/CharRes/Hero/
  CharacterName/                         <- choose this folder
    Default/Role/
      Meshes/Combat/
        SK_CharacterDefault_C_Body01.uemodel
        SK_CharacterDefault_C_Body01.json
        SK_CharacterDefault_C_Hair01.uemodel
        SK_CharacterDefault_C_Hair01.json
      Materials/                         material instance JSON files
      Textures/                          PNG images and optional texture properties
```

1. Click the **top folder button** and select the character folder immediately inside `Hero`. Keep the original path intact. The project records source paths and file hashes.
2. Check the meshes you want. The standard body is often preselected. For a hair-only project, clear the body checkbox and check `Hair01`.
3. Click the import button beneath the list. Select the imported mesh in Object Mode. Save your work to a separate project directory.

### Add mesh JSON after import

You can start editing before exporting the properties. Put the matching SkeletalMesh `.json`, `.props.json` or `.uasset.json` beside its `.uemodel` file with exactly the same base name. A material instance JSON describes a different asset and cannot supply the mesh properties.

Select the mesh in Object Mode and wait a few seconds. The refresh button, opening the graph and checking the export also trigger a check for missing metadata. A check mark below the refresh button confirms that the mesh JSON was read. Save the project again. The builder checks the bound file path and content digest again during export. If a source file changes while a job is running, run the export check again and rebuild. If the package name, sections or previously confirmed references conflict, check that the mesh and JSON came from the same export. Keep a copy of the project before changing source files.

## Edit a part

Edit LOD0 on the imported object. Keep its armature, rest pose, bone names and hierarchy. Apply your own geometry modifiers before export. Leave the armature and SP preview modifiers in place. Keep a single armature modifier with vertex groups enabled. The build uses a temporary copy. The active shape key preview is ignored and your actual shape mix is baked. The dedicated cloak preview key is excluded on recognized relative-key profiles.

### Skin weights

SP Forge uses the bone groups on the current Blender mesh. The build changes only its temporary copy. For each vertex, it drops each individual influence below `0.02` before normalizing the remaining values. Exactly `0.02` qualifies. For example, `0.20`, `0.30` and `0.01` become `0.40`, `0.60` and `0`. Auxiliary groups such as masks are excluded from skinning. The threshold is applied once to painted inputs. Normalization can yield a smaller final value.

If no influence survives on a vertex, SP Forge interpolates along polygon edges, giving closer neighbors more weight. If an entire disconnected piece has no usable paint, it borrows the nearest painted vertex on the same mesh. A loose painted vertex can supply a mesh with no painted face vertices. The exporter never restores missing weights from the original file or borrows weights from another object. The only missing-weight case that stops export is a whole mesh without a single qualifying bone influence. Skeleton and file integrity checks still apply.

Look at `weights.source` in `verified.json` for the numbers of dropped influences, affected vertices, normalized vertices, interpolated vertices and nearest-vertex transfers. Automatic mapping can also produce `weights.mapped`. The cooked check verifies section-local bone indices and sums of 255 for 8-bit weights or 65,535 for 16-bit weights. Test motion in game. Intentional small influences are also removed, and a distant or overlapping piece may follow an unexpected bone.

Use the node icon to open the **character graph**. Each mesh has a separate frame. Blue nodes represent Blender materials, green nodes represent original material instances, and amber nodes are switches. Keep all connections inside the same mesh frame.

| Desired behavior | Connection |
| --- | --- |
| Follow the original slot, with no hotkey | Blue material → green instance |
| Give a part its own visibility key | Blue material → amber switch → green instance |
| Hide several parts together | Connect the custom materials to one switch leading to their shared instance. |

To create a part, enter Edit Mode, select faces from one material slot and click the **plus** button. Name the part. Clear the checkbox in that dialog for a direct connection, or keep it checked to insert a switch. You can also assign a new Blender material by hand, return to Object Mode and connect its node.

Direct links keep the material separate in Blender. Outside a material group, those faces follow the original slot used to split the part. If several slots share the same material instance and the source is ambiguous, select the original slot in the blue material node and check the export plan. A grouped part gets a separate section so its outfit can hide it. They follow the game's visibility rules for that slot. A direct link and a switched part can share the same target. Leave a new material disconnected only if it has no faces.

### Switch between outfits

Start with the body mesh frame. Leave any always-visible skin connected directly to its original instance, outside the outfit groups. Work on custom materials only. The original locked slots keep their native bindings.

1. For outfit A, connect each optional part through a small visibility switch to its own green material instance. Connect fixed pieces of that outfit straight to their instances. The parts can use different instances.
2. Select the small switches and any fixed custom materials for A. Click **Add Material Group** in the graph header, beside the switch button. Name the new group **Day**. Keep every material connection in place. The extra group output carries membership. Select a switch or its material once to avoid duplicate membership.
3. Repeat for outfit B and name it **Evening**. Keep both groups inside the same mesh frame.
4. Put Day above Evening, select both group nodes and click **Insert Switch**. It becomes a master switch. Set its caption and a free combination, for example `Ctrl+7`. Leave its material output unconnected.
5. Run the export check. The first input on the master switch is the default. The shortcut connects selected groups from top to bottom, then left to right. With manual wiring, the order of the input sockets determines the cycle.

| Control | Day selected | Evening selected |
| --- | --- | --- |
| `Ctrl+7` on the master | Switch to Evening | Switch to Day |
| `Ctrl+1` on a Day jacket | Toggle jacket | Disabled |
| `Ctrl+2` on an Evening belt | Disabled | Toggle belt |
| Ungrouped skin | Visible under the original slot rules | Visible under the original slot rules |

A master can cycle through more than two groups. For nested variations, create a second master for two accessory groups and connect its group output to Day. Switching outfits preserves each child setting. Inactive controls are disabled, including keyboard shortcuts. The panel displays the current group name and position. Saving restores the choice and child settings on the next load. Renaming or reordering groups can reset the saved choice.

A group needs at least one part with faces. A master needs at least two distinct groups. Keep each child in one branch. Check for empty groups, muted links, circular paths or small switches spanning different outfits if export stops.

### Hotkeys and colors

The default panel key is **F8**. The default switch key is **F7**. Give each independent control a unique combination. You can add Alt, Ctrl or Shift. Number-row keys and numpad keys are distinct. The shared panel supports up to 32 controls across the character. A build with no switches or palettes needs no panel.

For a color cycle, put alternate PNGs beside the original base color texture. On the green instance node click the plus button labeled with **PNG**, choose the images and set a key. The original is the first choice. Where the material has distinct front and back colors, selecting the original restores both. Save edited images to disk before building. Use a texture mode that includes the palette.

### Link colors within one mesh

Give two or more green material instances **on the same mesh** the same complete key combination. They share one panel button and one saved index. The first participating instance in original material-slot order supplies the button title. Give the instances the same caption if you want a predictable label. Each instance keeps its own ordered PNG list. The images do not have to be identical.

| Instance | Key | Choice 1 | Choice 2 | Choice 3 |
| --- | --- | --- | --- | --- |
| Body trim | `Alt+1` | Original trim | `Trim_Blue.png` | `Trim_Gold.png` |
| Body cloth | `Alt+1` | Original cloth | `Cloth_Navy.png` | `Cloth_Red.png` |
| Hair | `Alt+3` | Original hair | `Hair_Dark.png` | `Hair_Light.png` |

Pressing `Alt+1` once selects blue trim and navy cloth together. Press again for gold trim and red cloth. The third press restores each original, including separate back-face textures where present. Each palette must have **the same number of choices, counting the original**. A three-choice list paired with four choices stops the build. The check names the combination, the conflicting instances and their counts. A color-only mesh also supports this feature.

A body and a hair mesh may share the same panel in a joint package. Their color controls must have different shortcuts even when the lists have equal lengths. The same restriction applies to any two independent meshes. Keep the panel key, master switches and visibility keys unique. To toggle several visibility sections together, connect those materials to one small switch.

## Choose what to package

In Object Mode, the first menu in the build section sets **texture scope**. Its options appear in this order.

| Position | Mode | What the builder includes |
| --- | --- | --- |
| 1 | All textures | Eligible PNGs in the character's texture folders, including files for unselected parts. Keep backups elsewhere. |
| 2 | Changed only | Changes against the import baseline, plus images required by configured palettes. |
| 3 | Mesh only | Geometry and any visibility switches. Use this for a first test without color options. |
| 4 | Selected parts, default on first import in a new scene | Local PNGs referenced by the selected parts' material instance JSON files, plus configured palettes. Missing local textures keep their original game references. |

Texture scope is independent of mesh selection. If two parts reference the same texture path, replacing it can affect both. Normal maps use BC5 and supported color or data textures use BC7. Width and height must be multiples of four. Ordinary PNGs with fewer than 65,536 pixels in total are skipped. A required palette image below this threshold blocks the build.

The second menu controls **State variants**. All three choices retain their original order.

| Position | Mode | Result |
| --- | --- | --- |
| 1 | Automatic State mapping | Retains compatible State geometry for unchanged regions. Changed islands are matched geometrically. Paint-only edits use nearby vertices in the same original slot. |
| 2 | Use the current appearance for all variants | Reuses the regular mesh FBX for every automatically included compatible State sibling. The final check compares the cooked LOD data, including sections and skin weights. |
| 3 | Selected meshes only | Skips automatic sibling discovery. |

**To replace the whole body and hair**, leave the matching `_StateNN_` files and their metadata in their original source folders. Import the regular `Body01` and `Hair01` only. Select both, enable batch export and choose option 2. Check that the export preview lists the expected siblings. An explicitly selected State mesh takes priority and is exported independently, so leave it out of the selection for this workflow. A part without a matching State file only gets its regular package. The builder requires compatible skeletons, materials and metadata. Each replacement keeps its own game package path.

| Goal | Active object and selection | Batch checkbox | Suggested texture option |
| --- | --- | --- | --- |
| Body only | Make `Body01` active | Off | 3 for geometry only |
| Hair only | Make `Hair01` active | Off | 4 for hair textures or 3 for geometry only |
| Body and hair together | Select both meshes from the same character with one active | On | 4 for referenced textures |

The wide button below the batch checkbox selects all visible regular parts for the current character and turns on batch export. Review the list for unintended accessories. The graph can contain more parts than you choose to package.

## Build and check the result

1. Click the **check mark** on the left. Check the mesh names, automatically added variants, direct links, switches and texture count. If you only want hair, make sure no body mesh is listed.
2. Click the **package icon** on the right. Watch the status underneath. The first build may spend several minutes compiling local editor modules and preparing Unreal data. Leave your source files in place until the job finishes.
3. Click the folder button below the status. On success it opens `package/`, containing the matching `.pak`, `.ucas` and `.utoc` files. The parent build directory contains the distributable ZIP and `verified.json`.
4. Keep all three files from one build together. Avoid loading two mods that target the same package paths. The builder leaves deployment to you.

With the output field empty, SP Forge normally uses `SP_Builds` next to the saved `.blend`, or under your Documents directory for an unsaved scene. Share the finished mod ZIP only when you have permission to distribute its contents. The build folder can contain temporary meshes, local paths and diagnostic logs.

### Check a rebuilt mod in the game

Save the project, restart Blender after updating the extension and build a fresh ZIP. Keep only one set of files targeting each resource active during a test. Change a visibility switch and a color, then leave and re-enter the team screen with the panel closed. Check the character screen separately. The controller periodically checks for replacement components in the same Unreal world. A newly spawned preview can take a moment to update. A preview in a separate world or one that never starts a controller may still need investigation.

For hair with effects, compare the unmodified game, a mesh-only hair export with no controls, and the combined export. Check the effect location at several distances. Hair processing uses the source mesh metadata. It rebuilds supported sampling regions against the edited sections and retains their shadow and ray-tracing flags. Hair with no authored regions receives no added effect regions.

## How a build works

1. Blender saves temporary copies of the selected objects and a build plan. A standalone Python 3.14 process manages the job. A background Blender process prepares FBX files from the copies.
2. The builder creates a temporary UE project. On the first run UnrealBuildTool compiles the project and the included SP Forge C++ editor plugin. Matching modules are reused from `%LOCALAPPDATA%\SPForge\Editor`. Changing the engine path, build ID or template content selects a new cache entry.
3. `UnrealEditor-Cmd.exe` loads the temporary project. Epic's **Python Editor Script Plugin** and **Editor Scripting Utilities** are enabled there. The import script prepares meshes and textures. SP Forge's `SPPanel` commandlet generates animation and UI assets when controls are present. With testing enabled, `SPCheck` exercises the controls and checks saved state in a fresh process where applicable.
4. UE cooks the requested assets and `UnrealPak` creates the containers. The worker updates the target mesh and container layout, then reads the results back to verify sections, references, LODs, textures and hashes before publishing the local output.

The editor plugin stays on the build machine. The mod ZIP contains no editor DLLs. You do not need to install a plugin in the game or copy files into the engine's plugin directory.

## Team previews in 1.3.3

A matching preview can restore saved choices even if it has no recent render timestamp. The controller keeps the panel closed during a short period with no visible input owner. It checks attached actors and applies saved sections and palettes to matching components without opening the panel. It releases the cursor on losing the active target. It stops retrying after repeated empty searches. A different world still needs its own running controller or animation host.

## Animation and loading

Rebuild any older mod that uses shortcuts. The animation host now requests the panel asynchronously. A body with a native post-process animation keeps that reference. During loading, the mesh uses its default outfit selection. The panel restores saved choices when ready. The editor test checks material assignments and pose propagation before and after that transition. The final package check also verifies public object references for the skeleton, physics assets, post-process class and material instances.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Missing materials or a frozen A-pose | Close the game and remove previous packages for the same mesh. Test the new package alone. If the issue persists, compare with a mesh-only build using native post-processing and record which views are affected. |
| No SP tab | Enable the extension, open a 3D Viewport and press **N**. Confirm Blender 5.0 and the release ZIP. |
| No meshes found | Select the folder directly under `Hero`. The extension searches for `.uemodel` files under `Meshes`. Use UEFormat v10. If the importer reports a missing Zstandard module, re-export uncompressed or with GZIP. |
| The check button fails before packaging | Confirm the UE root contains `Engine/Binaries/Win64/UnrealEditor-Cmd.exe`. Select a standalone 64-bit Python 3.14 executable. Verify that each required mesh has its matching JSON. |
| Engine mismatch | Select the root folder of your Windows UE 5.4.4 installation. SP Forge rebuilds the editor modules when the build ID changes. |
| First compilation fails | Read `logs/EditorBuild.console.log`. Check the C++ workload, Windows SDK, and the engine's bundled .NET and UnrealBuildTool files. Restart Blender after installing build tools. |
| Geometry is missing or a shortcut affects the wrong part | Check the face assignment and the complete node path within the mesh frame. A direct connection follows the original slot's visibility. Verify the planned target in the export check. |
| Hair export includes body textures | Set texture scope to option 4 or 3. Option 1 scans the whole character. Existing scenes keep their previous scope. For option 4, supply the material instance JSON files. |
| A variant fails validation | Try variant option 3. Compare the skeleton, slot order, material paths and LOD metadata before attempting automatic mapping. |
| The build stopped | Open the build folder using the button below the status. Start with `status.txt` and the last lines of `worker.log`, then inspect the corresponding file in `logs/`. Redact personal paths before posting logs. |

## Limits and tested scope

- The 1.3.3 export pipeline was checked with Blender 5.0.1, UE 5.4.4 and CPython 3.14 x64. Tests covered Ashley body and hair, grouped outfits, linked color buttons, closed-panel updates, persistence, late JSON loading and Munin body variants.
- Ashley was the only real hair source available. Synthetic two-LOD tests covered hair without special effects, empty or missing dynamic parameters and repeated materials. Unsupported structures such as weighted hair sampling, bone-filtered regions, ambiguous derived slots, cloth or native morph targets may stop export. The body export path does not reconstruct area-weighted sampling regions.
- Distant levels reuse the edited LOD0 geometry at the recorded screen-size thresholds. Complex meshes may cost more to render at a distance.
- Container checks and editor tests do not establish in-game compatibility. Appearance, physics and controls still need testing in the intended game version.
