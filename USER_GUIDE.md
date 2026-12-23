# SP Forge 1.5.0 user guide for Windows

**Game compatibility** — Direct loading from `~mods` failed in a reported test on game version 1.0.0.31. SP Forge builds and checks packages offline. It does not provide a game loader. The new scene compatibility behavior has been checked in the editor. In-game behavior needs separate verification.

SP Forge lets you edit a Silver Palace character in Blender and start a local Unreal Engine build from the same sidebar. The interface is in Simplified Chinese. The control names below are English descriptions. Use the icons, colors and menu positions to find them.

[Setup](#install-and-configure) · [Control map](#find-the-controls) · [Import](#prepare-your-source-files) · [Materials](#assign-materials-and-control-visibility) · [Outfits](#switch-between-outfits) · [Linked colors](#link-colors-within-one-mesh) · [Shape keys](#bone-driven-shape-keys) · [Physics](#add-a-physics-chain) · [Collision](#fit-collision-spheres-to-a-material) · [Hair and body](#choose-what-to-package) · [PNG only](#package-selected-pngs) · [Previews](#team-previews-and-physics) · [Build](#build-and-check-the-result) · [Troubleshooting](#troubleshooting)

## Install and configure

### For editing

1. Use **Windows x64** and **Blender 5.0**. Testing used Blender 5.0.1.
2. Download [`sp_editable_import-1.5.0.zip`](https://github.com/Hajimicat-1/SP-Forge/releases/download/v1.5.0/sp_editable_import-1.5.0.zip) from the release assets. Leave it zipped. Restart Blender after updating an existing installation.
3. In Blender, open **Edit → Preferences → Get Extensions**. Open the menu at the upper right, choose **Install from Disk**, and select the ZIP. Enable **SP Forge - Silver Palace** if needed.
4. Move the pointer over the 3D Viewport and press **N**. Open the sidebar tab beginning with **SP**. The top panel heading includes **SP Forge**.

You can import and edit a compatible mesh without Unreal Engine. Bring your own exported files. The extension contains no models, textures or game data.

### For packaging

Install these components before the first build. You only need one SP Forge download.

| Component | What to select |
| --- | --- |
| Unreal Engine 5.4.4 | Use the Windows editor installation with UnrealBuildTool, the bundled .NET runtime, the editor scripting plugins and UnrealPak. The builder checks the exact patch version. |
| CPython 3.14 x64 | Use the standard standalone Windows build. The bundled BLAKE3 module targets CPython 3.14 x64. Blender and UE each have their own Python runtime for other steps. |
| Visual Studio C++ Build Tools | Install the Desktop development with C++ workload, MSVC v143 x64/x86 tools and a Windows 10 or 11 SDK. The full Visual Studio IDE is optional. |


Expand the **lower settings panel** in the SP sidebar. The optional [panel background](#hotkeys-and-colors) comes first. The build settings follow in this order.

| Position | Setting | Suggested value |
| --- | --- | --- |
| 1 | Package name | `FirstHair` or leave blank for automatic naming. Use up to 48 letters A–Z, digits or underscores. |
| 2 | Output directory | A writable folder outside the source tree and any game `Paks` folder. |
| 3 | UE 5.4 | Select the installation root containing `Engine`, for example `D:\Epic Games\UE_5.4`. |
| 4 | Python | Select the standalone interpreter, for example `C:\Python314\python.exe`. |
| 5 | Search across folders | Off by default. Look for the same body under other character subfolders and matching Boss folders. |
| 6 | Extra variant meshes | Optional semicolon- or newline-separated `.uemodel` paths for cross-directory or reduced-skeleton variants (automatic ancestor-bone weight folding and shared panel controls). |
| 7 | Plot actor directory | Optional local folder containing extracted plot `PDA_*` `.uasset` files; leave blank to read automatically from local game containers when configured. |
| 8 | Keep FBX | Leave off unless you need the intermediate export for diagnosis. |
| 9 | Test panel in UE | Leave on to exercise generated controls and check saved settings. |

These settings belong to the Blender scene. Save the `.blend` to keep them. On a different machine, check the UE and Python paths again. Allow time for the first build to compile the editor modules. You can leave the Unreal Editor closed.

## Find the controls

The top panel changes with the active object and editing mode. This map shows the main controls in **Object Mode** after import. Extra preview controls appear on some meshes.

```text
SP Forge
  [Folder icon]     Choose character folder
  [Image icon]      Package selected PNGs without importing a mesh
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
  [Batch menu]      Body and hair packaging, visible when checked
  [Select icon]     Select visible regular parts for this character
  [Check mark]      [Package icon]
   Check export      Build mod
  Status and output folder

Physics chains      Add bones, paint weights and set up collision
Shape keys          Configure bone-driven morphs (BAKE / MANUAL / FOLLOW / ANIMATED)
Build settings      Panel artwork, output and tool paths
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

Edit LOD0 on the imported object. Keep its armature and the names, hierarchy and rest pose of the original bones. Register any added bones as [physics chains](#add-a-physics-chain). Apply your own geometry modifiers before export. Leave the armature and SP preview modifiers in place. Keep a single armature modifier with vertex groups enabled. The build uses a temporary copy. The active shape key preview is ignored and your actual shape mix is baked. The dedicated cloak preview key is excluded on recognized relative-key profiles.

### Skin weights

SP Forge uses the bone groups on the current Blender mesh. The build changes only its temporary copy. For each vertex, it drops each individual influence below `0.02` before normalizing the remaining values. Exactly `0.02` qualifies. For example, `0.20`, `0.30` and `0.01` become `0.40`, `0.60` and `0`. Auxiliary groups such as masks are excluded from skinning. The threshold is applied once to painted inputs. Normalization can yield a smaller final value.

If no influence survives on a vertex, SP Forge interpolates along polygon edges, giving closer neighbors more weight. If an entire disconnected piece has no usable paint, it borrows the nearest painted vertex on the same mesh. A loose painted vertex can supply a mesh with no painted face vertices. The exporter never restores missing weights from the original file or borrows weights from another object. The only missing-weight case that stops export is a whole mesh without a single qualifying bone influence. Skeleton and file integrity checks still apply.

Look at `weights.source` in `verified.json` for the numbers of dropped influences, affected vertices, normalized vertices, interpolated vertices and nearest-vertex transfers. Automatic mapping can also produce `weights.mapped`. The cooked check verifies section-local bone indices and sums of 255 for 8-bit weights or 65,535 for 16-bit weights. Test motion in game. Intentional small influences are also removed, and a distant or overlapping piece may follow an unexpected bone.

### Assign materials and control visibility

Use the node icon to open the **character graph**. Each mesh has a separate frame. Blue nodes represent Blender materials, green nodes represent original material instances and amber nodes are switches. Keep all wires inside one frame. Locked original slots retain their native bindings.

To create a custom part, enter Edit Mode, select faces from one slot and click the **plus** button. Name the part. The checkbox adds a visibility switch. Clear it if you want to group the part later. Both choices keep the original material assignment. You can also assign a new Blender material by hand and connect its node in Object Mode.

Each custom material has two outputs. Follow the socket colors on the blue material node.

| Output | Where to connect it | Result |
| --- | --- | --- |
| Green material assignment | Directly to one original material instance | Required for every custom material with faces. Several parts can use the same instance. |
| Purple visibility control | Leave open | Faces follow the original slot's visibility and parameters. |
| Purple visibility control | A switch | One input toggles on and off. Multiple inputs cycle from top to bottom, then all off. |
| Purple visibility control | A material group, then a switch | The group shows its members together. Each member can use a different instance. |

Keep the green wire in place when you add a switch or group. Only parts under a switch get independent sections. For a direct assignment with several possible original slots, choose the intended slot on the blue node. Check the export plan before building.

**Upgrading an older graph** — Save a copy of your project first. Sync converts older switch-to-instance paths to direct assignments where the target is clear. Review the purple inputs. If several parts should toggle together, wrap them in one group and feed that group into a single switch input.

### Switch between outfits

Leave always-visible skin outside both outfits. Give each custom material its green assignment first.

1. Select the jacket material and click **Insert Switch**. Give it `Ctrl+1`. Select that switch and the fixed Day pieces, then click **Add Material Group**. Name it **Day**. Select the switch only once, leaving its input material out of the selection.
2. Repeat for **Evening**, with a belt switch on `Ctrl+2`. Keep both groups in the body frame.
3. Place Day above Evening, select both groups and click **Insert Switch**. Give the new switch `Ctrl+7`. Leave its purple output open. Check that Day feeds its first input.
4. Run the export check. With no saved choice, Day appears first. Each press of `Ctrl+7` advances one step.

| Current choice | `Ctrl+7` selects | Jacket key | Belt key |
| --- | --- | --- | --- |
| Day | Evening | Toggle | Disabled |
| Evening | All off | Disabled | Toggle |
| All off | Day | Disabled | Disabled |

All off hides just the branches of this switch. Switching outfits preserves each child's choice. A switch can mix groups, individual materials and other switches. For example, put a scarf and a collar on two inputs of a child switch and connect its output to Day. Within Day, that child cycles through scarf, collar and neither.

For unconnected selections the graph uses top-to-bottom order, then left to right. Wrapping existing siblings follows their parent socket order. After wiring, input order determines the cycle. Keep each purple output connected to at most one parent and each input to one child. Remove empty branches, muted links and cycles. Renaming or reordering choices may reset saved selections.

### Hotkeys and colors

Press **F8** to open or close the panel. A new switch starts with the first available shortcut, beginning with **F7**. Give independent controls unique keys. You can add Alt, Ctrl or Shift. Number-row keys and numpad keys are distinct.

The panel shows up to ten buttons per page. With more than ten, use the previous and next buttons to wrap between pages. The export check counts shared color buttons once. Drag the top strip to move the panel. Saved choices and position return on the next load.

For a custom background, expand **Build settings**, choose a PNG or JPEG and adjust opacity. Keep the image outside the character's `Textures` folders to avoid including it twice. SP Forge packages a copy up to 2,048 pixels on its longest side. The panel fills its frame with a centered crop. Clear the path or set opacity to zero to restore the default. Builds without panel controls ignore this field.

For a color cycle, put alternate PNGs beside the original base color texture. On the green instance node click the plus button labeled with **PNG**, choose the images and set a key. The original is the first choice. Where the material has distinct front and back colors, selecting the original restores both. Save edited images to disk before building. Use a texture mode that includes the palette.

### Link colors within one mesh

Give two or more green material instances **on the same mesh** the same complete key combination. They share one panel button and one saved index. The first participating instance in original material-slot order supplies the button title. Give the instances the same caption if you want a predictable label. Each instance keeps its own ordered PNG list. The images do not have to be identical.

| Instance | Key | Choice 1 | Choice 2 | Choice 3 |
| --- | --- | --- | --- | --- |
| Body trim | `Alt+1` | Original trim | `Trim_Blue.png` | `Trim_Gold.png` |
| Body cloth | `Alt+1` | Original cloth | `Cloth_Navy.png` | `Cloth_Red.png` |
| Hair | `Alt+3` | Original hair | `Hair_Dark.png` | `Hair_Light.png` |

Pressing `Alt+1` once selects blue trim and navy cloth together. Press again for gold trim and red cloth. The third press restores each original, including separate back-face textures where present. Each palette must have **the same number of choices, counting the original**. A three-choice list paired with four choices stops the build. The check names the combination, the conflicting instances and their counts. A color-only mesh also supports this feature.

A body and a hair mesh may share the same panel in a joint package. Their color controls must have different shortcuts even when the lists have equal lengths. The same restriction applies to any two independent meshes. Use one panel key for the character and reserve a unique shortcut for each switch. To toggle several parts together, connect their group to one switch input.

## Bone-driven shape keys

Expand **形态键（骨骼驱动）** in the SP sidebar to turn Blender relative shape keys into runtime controls without relying on native UE `UMorphTarget` assets.

1. Author relative shape keys on the mesh in Blender (leave `Basis` as the rest shape). Click **同步形态键** to populate the list.
2. Choose a mode per shape key:
   - **静态烘焙 (`BAKE`, default)** — Bakes the current value into the exported rest mesh (`0` extra bones).
   - **手动滑杆 (`MANUAL`)** — Adds a `0..1` slider to the in-game `WBP_Cloak` panel (saved per character).
   - **跟随槽位/开关 (`FOLLOW`)** — Automatically drives `0` or `1` from a SP-Forge material slot visibility or switch/outfit choice, with optional inversion. In multi-mesh builds, matching `FOLLOW` shape keys on companion meshes inherit the same follow binding automatically.
   - **循环动画 (`ANIMATED`)** — Ping-pongs continuously between `0` and `1` with a speed slider (`0.1..2.0`) and Play/Pause checkbox, phase-synchronized across peers even while the panel is closed.
3. Optional **联动组 (`group`)** lets multiple keys share one control (`SYNC` moves together; `SEQUENCE` ramps sequentially in list order), and **条件开关** gates any key so it evaluates to `0` when its predicate is inactive.

During export, SP Forge decomposes each runtime shape key into parent-exclusive `SP_MB_*` helper bones (`<= 8` influences/vertex, `<= 256` bones/section, `0` native `UMorphTarget` assets) driven by additive `ModifyBone` nodes in `ABP_CloakHost`.

## Add a physics chain

For a swinging sleeve or pendant, select the imported body and expand **Physics chains** in the SP sidebar. Work on a copy of the project. These tools edit the real rig and vertex groups.

1. Click **Add Physics Bone**. The new head starts at the world origin in armature Edit Mode. Use **G** and **R** to position the bone. **Append Child** extends the chain from the tip. Shift-click to set the length.
2. Choose a native anchor bone and click **Attach Current Chain**. The root must be a direct child of that bone. Keep segments connected, with deformation enabled and the tip free. Use separate chains for separate strands. Use **Register Custom Chain** for bones you added by hand.
3. Click **Return to Mesh**. Use the paint icon next to each segment to paint its group. A chain with no qualifying weight on a face vertex is skipped for that mesh.
4. Start with automatic damping. It keeps the original response through four segments and increases damping progressively up to eight. Choose enhanced damping for short chains that shake, or legacy response to reproduce the 1.4.12 range. Adjust gravity, stiffness, swing limits and simulation blend, then test motion.
5. Run the export check. Look for the anchor, first bone and segment count. Disabling physics or setting blend to zero keeps a weighted chain static.

**Separated pieces** — Pieces with suffixes such as `.001` share physics group updates. Paint the active piece. New material nodes appear after rejoining. Select the pieces and select the original unnumbered body last, then press **Ctrl+J** in Object Mode. Refresh the main graph, connect any new materials and export from the original object.

**Removing bones** — **Delete Last Segment** removes the last plugin-created child and discards its group weights without redistributing them. If you delete a child in armature Edit Mode, return to Object Mode and use **Sync Physics Vertex Groups** to check for leftover groups. Inspect the remaining joints. **Delete Physics Chain** transfers the chain's weights to its native anchor across meshes sharing the rig, including hidden meshes. Check the anchor before confirming. Locked groups can block cleanup.

### Fit collision spheres to a material

To keep a sleeve away from the torso, select the sleeve chain and expand its collision settings.

1. Pick the Blender material assigned to the **torso faces**. You can also select its slot and use **Take Active Material**. An empty slot supplies no surface. No extra graph wire is needed.
2. Leave the follow bone blank to partition triangles by native bone weights. Choose a native bone explicitly if every sphere in this record should follow that one bone.
3. Start with four spheres and 2 mm of expansion. Click **Generate / Update Collision**, then use the eye icon to inspect the green outlines and check which bones they follow. Repeat for the other sleeve.
4. Check the constraint count before building. Four segments and four spheres give 16 pairs. Each chain has a budget of eight spheres across all records.

Fitting includes the body and its separated pieces, including hidden pieces. The result is a snapshot. Regenerate with the same material after changing geometry, shape keys, assignments or follow bones. You can adjust expansion directly. Hiding an outfit or removing its source material leaves existing spheres active. Uncheck a record to disable it or use **X** to remove it. Review legacy object records to avoid duplicate collisions.

Expansion grows the fitted spheres. **Contact radius** adds thickness to the moving chain. **Simulation radius** controls inertia. These one-way sphere constraints can reduce clipping. Thin surfaces, fast motion and large gaps between proxies can still let geometry intersect.

## Export an accessory

Choose an imported accessory mesh as the active object and leave batch export off for a standalone mod. A compatible asset such as Faessy’s Hat01 has a skeleton and rendering physics, with no native body physics, shadow physics or post-process reference. Keep its original SkeletalMesh JSON next to the `.uemodel`. The mesh name does not have to end with Hat01. Existing projects can use the same import.

The builder checks the original material slots, socket parameters and LOD settings, then rebuilds supported area-weighted sampling regions from cooked triangles. When packaging a body, hair and accessories together with separate hair output, accessories stay in the main package.

## Choose what to package

In Object Mode, the first menu in the build section sets **texture scope**. Its options appear in this order.

| Position | Mode | What the builder includes |
| --- | --- | --- |
| 1 | All textures | Eligible PNGs in the character's texture folders, including files for unselected parts. Keep backups elsewhere. |
| 2 | Changed only | Changes against the import baseline, plus images required by configured palettes. |
| 3 | Mesh only | Geometry, configured physics and visibility switches. Remove color cycles or select a mode that includes their images. |
| 4 | Selected parts, default on first import in a new scene | Local PNGs referenced by the selected parts' material instance JSON files, plus configured palettes. Missing local textures keep their original game references. |

Texture scope is independent of mesh selection. If two parts reference the same texture path, replacing it can affect both. Normal maps use BC5 and supported color or data textures use BC7. Width and height must be multiples of four. Ordinary PNGs with fewer than 65,536 pixels in total are skipped. A required palette image below this threshold blocks the build.

The second menu controls **State variants**. All three choices retain their original order.

| Position | Mode | Result |
| --- | --- | --- |
| 1 | Automatic State mapping | Retains compatible State geometry for unchanged regions. Changed islands are matched geometrically. Paint-only edits use nearby vertices in the same original slot. |
| 2 | Use the current appearance for all variants | Reuses the regular mesh FBX for every automatically included compatible State sibling. The final check compares the cooked LOD data, including sections and skin weights. |
| 3 | Selected meshes only | Ignores State discovery, cross-directory search and saved extra target paths. Scene compatibility still runs. |

**To replace the whole body and hair**, leave the matching `_StateNN_` files and their metadata in their original source folders. Import the regular `Body01` and `Hair01` only. Select both, enable batch export and choose option 2. Check that the export preview lists the expected siblings. An explicitly selected State mesh takes priority and is exported independently, so leave it out of the selection for this workflow. A part without a matching State file only gets its regular package. The builder requires compatible skeletons, materials and metadata. Each replacement keeps its own game package path.

| Goal | Active object and selection | Batch checkbox | Suggested texture option |
| --- | --- | --- | --- |
| Body only | Make `Body01` active | Off | 3 for geometry only |
| Hair only | Make `Hair01` active | Off | 4 for hair textures or 3 for geometry only |
| Body and hair together | Select both meshes from the same character with one active | On | 4 for referenced textures |

The wide button below the batch checkbox selects all visible regular parts for the current character and turns on batch export. Review the list for unintended accessories. The graph can contain more parts than you choose to package.

### Package body and hair together

Select both meshes and enable batch export to reveal the body and hair menu. A warning about missing hair colors means the hair mesh was left out. Selecting a wider texture scope alone cannot add its controls.

| Mode | What to expect |
| --- | --- |
| Automatic | For eligible Ashley builds, try one container and fall back to separate containers if the rebuilt header lacks the tested eight bytes of trailing padding. Other characters use the standard layout. |
| Separate hair | The body and hair share a panel when configured. Hair goes into a separate `_Hair_99_P` set. Extra textures may form a third `_Tex_99_P` set. |
| Standard combined | Force a single set without automatic fallback. If Ashley freezes in an A-pose, try Automatic or Separate hair. |

In supported joint builds the body panel can drive a color-only hair mesh while preserving its native animation settings. Automatic merging for Ashley requires hair without active custom simulation and either no hair controls or a palette the body can drive. Check the finished ZIP for the actual layout.

### Package selected PNGs

For a texture replacement alone, configure the build settings and click the **image icon** below the character folder button. Select one or more PNGs from a single character's exported `Textures` folder and confirm to start building. No mesh import is needed. Use a distinct package name if you also build a mesh mod.

The builder preserves the selected game paths and disables streaming for these images. The same size and compression rules apply. Large resident textures can increase video memory use. If every image is too small, the builder stops. Check that another active package does not replace the same textures.

## Build and check the result

1. Click the **check mark** on the left. Check the mesh names, automatically added variants, direct links, switches and texture count. If you only want hair, make sure no body mesh is listed.
2. Click the **package icon** on the right. Watch the status underneath. The first build may spend several minutes compiling local editor modules and preparing Unreal data. Leave your source files in place until the job finishes.
3. Click the folder button below the status. On success it opens `package/`. Each container has a matching `.pak`, `.ucas` and `.utoc`. The parent build directory contains the distributable ZIP and `verified.json`.
4. Keep **every set in the ZIP** together. A split build can contain six or nine files. Remove the previous build as a unit before testing a replacement. Avoid loading two mods that target the same package paths. The builder leaves deployment to you.

With the output field empty, SP Forge normally uses `SP_Builds` next to the saved `.blend`, or under your Documents directory for an unsaved scene. Share the finished mod ZIP only when you have permission to distribute its contents. The build folder can contain temporary meshes, local paths and diagnostic logs.

### Check a rebuilt mod in the game

Save the project, restart Blender after updating the extension and build a fresh ZIP. Keep only one set of files targeting each resource active during a test. Change a visibility switch and a color, then leave and re-enter the team screen with the panel closed. Check the character screen separately. The controller periodically checks for replacement components in the same Unreal world. A newly spawned preview can take a moment to update. A preview in a separate world or one that never starts a controller may still need investigation.

For hair with effects, compare the unmodified game, a mesh-only hair export with no controls, and the combined export. Check the effect location at several distances. Hair processing uses the source mesh metadata. It rebuilds supported sampling regions against the edited sections and retains their shadow and ray-tracing flags. Hair with no authored regions receives no added effect regions.

## How a build works

1. Blender saves temporary copies of the selected objects and a build plan. A standalone Python 3.14 process manages the job. A background Blender process prepares FBX files from the copies.
2. The builder creates a temporary UE project. On the first run `pipeline/editor_build.py` invokes UnrealBuildTool to compile the project and the included SP Forge C++ editor plugin locally. Matching modules are reused from `%LOCALAPPDATA%\SPForge\Editor`. Changing the engine path, build ID or template content selects a new cache entry.
3. `UnrealEditor-Cmd.exe` loads the temporary project. Epic's **Python Editor Script Plugin** and **Editor Scripting Utilities** are enabled there. The import script prepares meshes and textures. SP Forge's `SPPanel` commandlet generates animation and UI assets for controls or active physics. `SPCheck` verifies active chains, anchors and configured collision pairs even when panel testing is off. With panel testing enabled, it also exercises controls and checks saved state in a fresh process where applicable.
4. UE cooks the requested assets and `UnrealPak` creates the containers. The worker updates the target mesh and container layout, then reads the results back to verify sections, references, LODs, textures and hashes before publishing the local output.

The editor plugin stays on the build machine. The mod ZIP contains no editor DLLs. You do not need to install a plugin in the game or copy files into the engine's plugin directory.

## Team previews and physics

Rebuild older packages to include the new preview logic. The animation host loads its widget asynchronously. A body with native post-processing keeps a reference to it. During loading, the mesh uses its default outfit selection.

| Build | Preview behavior |
| --- | --- |
| Switches or palettes | The panel restores saved sections and colors even while closed. With active physics it also handles preview recovery. |
| Active physics without controls | `ABP_CloakHost` loads `WBP_SPMotion`. This invisible helper has no buttons, hotkeys, cursor capture or panel save data. |
| No controls and no active physics | A silent helper is included only if extra sections must follow native visibility. |

Version 1.4.15 can restore post-processing again when the game reuses the same preview component and disables it repeatedly. A short retry delay prevents continuous attempts. Allow a moment after changing screens. Recovery requires a visible, updating component with post-processing disabled. Paused components, followers, components with bone updates stopped and components with ticking disabled are left alone.

### Automatic game container patching (Team, CharShow, Plot)

Team visibility, showcase and story checks are automatic for eligible body builds. Hair-only, accessory-only and standalone PNG exports skip body-specific scene processing. The builder reads available game assets locally and puts applicable overrides in the mod. Game files remain unchanged.

The worker looks for an existing game installation through `SP_GAME_DIR` or the local FModel configuration, and for Oodle in the configured UE installation, FModel data or an explicit `SP_OODLE_DLL` location. You can also provide exported actor and team files in the scene's plot directory or the character's `SP_Actors` folder. Each build reads the current files. The worker does not reuse old extracted scene assets based on mesh size or name.

Open **查看场景兼容清单** in the build status area to see `compatibility.txt`. Check the entries for missing inputs, skipped actors, companion meshes and any extra packages. When the game source is unavailable, the worker uses available local inputs and reports the coverage gap. Check for overlapping package paths before installing multiple mods.

- **Team and plot-proxy visibility (`CDA_PawnAvatar_*`)** — Scans both `InstanceCharacterData/` and `PlotProxy/Character/` to register resident added slots and default-visible switchable slots into the character's `MainBody` visibility groups so parts remain visible on team and office/plot screens without any external loader module.
- **Character showcase and cutscenes (`CharShow`, `Ultimate`, `GaCha`, `SeqRes`, `InteractableObjectActor`)** — Clears conflicting `OverrideMaterials` slots on `CharShow_<Hero>_Role.umap` (only when a non-placeholder slot conflicts with the level override; otherwise no `.umap` is emitted) and clears `bDisablePostProcessBlueprint` on target body components across showcase, ultimate, gacha, sequence, and interactable Blueprints/levels.
- **Plot actors, budgeted-tick recovery and co-skeleton followers (`PDA_*`)** — Routes same-character plot actors (including actors without an explicit native post-process reference when a single `PABP` is present) to `ABP_CloakHost`, wakes null-`PostProcessAnimInstance` and throttled `USkeletalMeshComponentBudgeted` peers while keeping paused/frozen team proxies disabled, runs a persistent adaptive `SPWakeHost` watchdog (`0.15s <-> 0.5s`) on `ABP_CloakHost`, filters foreign disguise actors, and preserves card/dealer actors while embedding `ABP_SPFollowEntry` into an eligible co-skeleton accessory (verified with `SPCheck -FollowTest` and `SPCheck -CheckMorphs`).

Test several trips between gameplay, team preview and character view. Check that colors, physics and visibility survive re-entry. A preview in a separate world with no active controller still needs an entry point.

### Cross-directory and reduced-skeleton variants

**自动搜索跨目录变体** starts off. Enabling this option checks other subfolders of the same Hero and matching Boss directories for compatible bodies. The automatic check compares source geometry, topology, UVs, material sections and rest pose. The same-directory State workflow is independent.

For a specific target, enter one or more paths to compatible Hero, Boss or NPC bodies in **额外变体网格**. This works with automatic search off. Use a single regular Body source. The active object may be an accessory if that body is also selected. An ambiguous source stops the build. The retarget operation runs on a disposable copy, maps missing bones to compatible ancestors and shares controls with the source. A smaller skeleton can change deformation. Review each target and test its animation before distributing a mod.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Missing materials or a frozen A-pose | Close the game and remove previous packages for the same mesh. Test the new package alone. If the issue persists, compare with a mesh-only build using native post-processing and record which views are affected. |
| No SP tab | Enable the extension, open a 3D Viewport and press **N**. Confirm Blender 5.0 and the release ZIP. |
| No meshes found | Select the folder directly under `Hero`. The extension searches for `.uemodel` files under `Meshes`. Use UEFormat v10. If the importer reports a missing Zstandard module, re-export uncompressed or with GZIP. |
| The check button fails before packaging | Confirm the UE root contains `Engine/Binaries/Win64/UnrealEditor-Cmd.exe`. Select a standalone 64-bit Python 3.14 executable. Verify that each required mesh has its matching JSON. |
| Engine mismatch | Select the root folder of your Windows UE 5.4.4 installation. SP Forge rebuilds the editor modules when the build ID changes. |
| First compilation fails | Read `logs/EditorBuild.console.log`. Check the C++ workload, Windows SDK, and the engine's bundled .NET and UnrealBuildTool files. Restart Blender after installing build tools. |
| Geometry is missing or a shortcut affects the wrong part | Check the face assignment and the complete node path within the mesh frame. Check the green assignment separately from the purple branch. Group parts before a switch if they should appear together. Verify the planned target in the export check. |
| A chain stays still | Check for a skipped or static chain in the export plan. Verify the anchor, painted weights, physics checkbox and nonzero blend. Rebuild and repeat the preview test. |
| Collision follows the wrong area | Check the actual face material and follow bones. Regenerate the record and inspect its green outlines. |
| Hair export includes body textures | Set texture scope to option 4 or 3. Option 1 scans the whole character. Existing scenes keep their previous scope. For option 4, supply the material instance JSON files. |
| A variant fails validation | Try variant option 3. Compare the skeleton, slot order, material paths and LOD metadata before attempting automatic mapping. |
| The build stopped | Open the build folder using the button below the status. Start with `status.txt` and the last lines of `worker.log`, then inspect the corresponding file in `logs/`. Redact personal paths before posting logs. |

## Limits and tested scope

- Testing used Blender 5.0.1, UE 5.4.4 and CPython 3.14 x64. The 1.5.0 checks included an accessory-only build, batch packaging, team previews and a physics-only build. Earlier game feedback applies to earlier builds.
- Real hair testing used Ashley. Synthetic two-LOD tests covered hair without special effects, empty or missing dynamic parameters and repeated materials. Unsupported structures such as weighted whole-mesh sampling, bone-filtered regions, ambiguous derived slots, cloth or native morph targets may stop export. The body export path does not reconstruct area-weighted sampling regions.
- Distant levels reuse the edited LOD0 geometry at the recorded screen-size thresholds. Complex meshes may cost more to render at a distance.
- Container checks and editor tests do not establish in-game compatibility. Appearance, physics and controls still need testing in the intended game version.
