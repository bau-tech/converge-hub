# File Import Service

## Description of how this works

A micro-service which polls a Postgres database table `file_uploads` for new records and processes them.

It retrieves a referenced file from an S3 bucket and stores it in a local directory for parsing.

It hands the file to the importer for its type (see [Importers](#importers)). The importers are separate programs, written in Python, .NET or Node.js, and are run as shell commands.

The parsers are responsible for extracting the necessary data from the files and storing it in the database. They are also responsible for creating a new Speckle model if necessary.

The service is then responsible for updating the status of the `file_uploads` table, and for posting a Postgres notification.

## Importers

Each upload is handed to one importer, chosen by its file extension in `src/controller/daemon.ts`. An importer is a separate program: it converts the file to Speckle objects, sends them to the server and creates the model version.

| File type | Importer | Reads the file with | What you get |
| --- | --- | --- | --- |
| IFC `.ifc` | `src/ifc-python/import_file.py` | `speckleifc`, Speckle's IFC converter (part of `specklepy`), built on IfcOpenShell | The spatial structure as the model tree, element properties, levels, and repeated geometry stored once as instances. [Details](#ifc-importer) |
| Zipped IFC `.ifczip` | `src/ifczip/import_file.py` | the IFC importer, after unpacking | The same result as the `.ifc` inside. [Details](#ifczip-importer) |
| Revit `.rvt` (experimental) | `src/rvt/import_file.py` | [RvtIO](https://github.com/IOExtend/RvtIO), no Revit needed | Geometry, materials, Revit parameters, quantities and storeys for project files the reader can decode; file metadata only for the rest. [Details](#rvt-importer-experimental) |
| SketchUp `.skp` | `src/skp/import_file.py` | [OpenSKP](https://github.com/iamahsanmehmood/openskp) | A collection per tag, components as instances, materials. [Details](#skp-importer) |
| Rhino `.3dm` | `src/rhino/import_file.py` | [rhino3dm](https://github.com/mcneel/rhino3dm) | Layers as collections, blocks as instances, meshes, curves and points; Breps as the render meshes saved in the file. [Details](#rhino-3dm-importer) |
| STL `.stl` | `src/stl/import_file.py` | numpy-stl | One mesh. |
| OBJ `.obj` | `src/obj/import_file.py` | the parser in `src/obj/obj_file.py` | Meshes with the materials of the `.mtl` files. |

Two older IFC importers are still in the image and are used only when the file name asks for them: `*.legacyimporter.ifc` goes to the Node.js parser in `src/ifc`, `*.dotnetimporter.ifc` to the .NET parser in `src/ifc-dotnet`.

### RVT importer (experimental)

`src/rvt/import_file.py` reads `.rvt` files with [RvtIO](https://github.com/IOExtend/RvtIO) (MIT; also uses OpenMcdf, MPL-2.0, and SharpZipLib, MIT), a .NET tool that reads Revit files directly, so no Revit install or license is involved. It runs as a subprocess, like the other importers' tools, and is built from a pinned commit in the Dockerfile (`rvtio-build-stage`, `RVTIO_REVISION`, currently the v0.9.0 tag).

- **Project files get geometry.** `rvtio` writes an IFC4 Design Transfer View model with typed elements, their bodies, materials, base quantities and the Revit parameters as property sets (named as Revit shows them, in IFC units), which the importer hands to `speckleifc`, the same importer `.ifc` uploads use. RvtIO reads Revit 2020-2026 files and opens 2027 files with partial support (its own statement). `--allow-partial` is on: a file that hit a reader limit gets the geometry that was read.
- **The Revit file's own metadata** (release, build, save info, worksharing, external references; user names redacted) and rvtio's run report (how much of the file was read, how many elements reached the IFC, geometry quality, what was skipped and why) are added to the model as an `Objects.Data.RevitFile` object.
- **Anything rvtio can't export** falls back to a metadata-only import (just that object). A file rvtio can't even read fails the import.
- Environment: `RVTIO_DLL_PATH` (set in the image), `RVTIO_TIMEOUT_SECONDS` (default 1500). The tool runs with workstation GC (`DOTNET_gcServer=0`): its own default, server GC with a 1 GB gen0 budget, is too hungry for this service.
- `rvt-rs-patches/` is left over from the earlier rvt-rs based importer (which drew every beam as a box) and is no longer used.

### Navisworks importer (experimental)

`src/nwc/import_file.py` reads Navisworks `.nwc`, `.nwd` and `.nwf` files with [NwcIO](https://github.com/IOExtend/NwcIO) (MIT, clean-room, no Navisworks needed), built from a pinned commit in the Dockerfile (`nwcio-build-stage`, `NWCIO_REVISION`, the v0.21.0 tag) and run as a subprocess.

- NwcIO writes an IFC4 model (every mesh a tessellated `IfcBuildingElementProxy`: Navisworks keeps no IFC classes) and a JSON dump of the scene tree. NwcIO's IFC carries only mesh statistics as properties, so the importer copies the scene tree's real properties (an exported IFC model's property sets, Revit parameters, ...) from the mesh's node and its ancestors onto the IFC products, grouped by property class, plus the node path (`Navisworks / Path`). `speckleifc`, the importer `.ifc` uploads use, then makes Speckle objects of it.
- The file's info, mesh/material counts and XRefs are added as an `Objects.Data.NavisworksFile` object.
- Not every file reads: NwcIO fails with a "not a valid Navisworks container" error on some (in our samples one MEP `.nwc` and one `.nwd`); the import then fails with NwcIO's message. Federated `.nwf` files that point at other models need those models next to them, which an upload doesn't provide.
- The upload is an extension-less temp file, so the dispatcher passes the type in `NWC_FILE_TYPE`. Environment: `NWCIO_DLL_PATH` (set in the image), `NWCIO_TIMEOUT_SECONDS` (default 1500).

### SKP importer

`src/skp/import_file.py` reads SketchUp `.skp` files with [OpenSKP](https://github.com/iamahsanmehmood/openskp) (MIT, clean-room, no SketchUp or Trimble SDK), straight into Speckle objects — no IFC in between, which would only flatten the component instancing and turn every loose edge into its own object. The layout follows Speckle's own SketchUp connector: a collection per tag, each placed component/group an `InstanceProxy` whose definition is meshed once (one mesh per material) and listed in `instanceDefinitionProxies`, materials in `renderMaterialProxies`, loose edges as polylines, attribute dictionaries (dynamic components) as instance properties. OpenSKP reads SketchUp 2013–2018, 2020, 2021 and 2025 files; V3/V4/V6 and 2019 files currently fail to parse (OpenSKP issue #284).

### Rhino (3DM) importer

`src/rhino/import_file.py` reads Rhino `.3dm` files with McNeel's own [rhino3dm](https://github.com/mcneel/rhino3dm) (MIT, openNURBS; no Rhino install or license) straight into Speckle objects, laid out like Speckle's own Rhino connector: nested collections for the layer tree, each object a `DataObject` (its name, layer, user strings) whose `displayValue` is its geometry, blocks as `InstanceProxy`s with `instanceDefinitionProxies`, materials — or the display colour where there is none — in `renderMaterialProxies`, in the file's own units.

- Meshes, curves (sampled to polylines), points and point clouds convert directly; SubDs are meshed from their subdivided control net.
- **Breps and extrusions show the render meshes Rhino cached in the file.** rhino3dm can't mesh NURBS itself (McNeel confirmed no standalone mesher is planned, rhino3dm#743). Files saved normally from Rhino with a shaded view carry those meshes; a "Save Small" file, or one written by another program, doesn't — such objects are kept with their properties but without geometry, and counted on the `Objects.Data.RhinoFile` object (`brepsWithoutRenderMeshes`). Meshing them ourselves (NURBS + trims → OpenCASCADE) is the planned next step.
- Text, dots, lights, hatches, dimensions and other annotations are skipped (counted in `skippedTypes`).

Point clouds use `Objects.Geometry.Pointcloud` with a flat `points` list, what the viewer draws — specklepy 3's own `PointCloud` holds `Point` objects under a type name the viewer doesn't know.

### IFC importer

`src/ifc-python/import_file.py` converts `.ifc` files with `speckleifc`, Speckle's IFC converter built on IfcOpenShell. It ships inside `specklepy` (pinned in `requirements.txt`), so updating specklepy updates the converter.

speckleifc's own entry point (`python -m speckleifc`) reports through the server's model ingestion API, which the open-source server doesn't have. The script does the same without it: convert, send the objects, create the version. The Revit and IFCZIP importers go through the same converter.

### IFCZIP importer

`src/ifczip/import_file.py` unpacks the `.ifc` inside an `.ifczip` (the largest one if there are several, ignoring `__MACOSX` entries) and runs the IFC importer on it, so the result is identical to uploading the plain `.ifc`.

## Dev setup

### Building/Running the .NET importer

Requirements:

- Ubuntu 24+

Do this on Ubuntu/OSX to install dotnet:

```bash
# Add microsoft package repo
sudo apt update && sudo apt install -y wget apt-transport-https
wget https://packages.microsoft.com/config/ubuntu/$(lsb_release -rs)/packages-microsoft-prod.deb -O packages-microsoft-prod.deb
sudo dpkg -i packages-microsoft-prod.deb

# Install dotnet sdk 8
sudo apt update
sudo apt install -y dotnet-sdk-8.0

# Verify version
dotnet --version
```

Do this to build:

```bash
cd ./packages/fileimport-service/src/ifc-dotnet

dotnet publish ifc-converter.csproj -c Release -o output/
```
