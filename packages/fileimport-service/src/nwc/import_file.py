"""
Navisworks importer (.nwc, .nwd, .nwf): NwcIO (github.com/IOExtend/NwcIO, MIT,
clean-room, no Navisworks needed) reads the file and writes an IFC4 model
(every mesh a tessellated IfcBuildingElementProxy) next to a JSON dump of the
scene tree. NwcIO's IFC carries only mesh statistics as properties, while the
real Navisworks properties (the IFC property sets a model was exported with,
Revit parameters, ...) sit on the scene tree's nodes. This script copies
them onto the IFC products, hands the IFC to speckleifc (the importer .ifc
uploads use) and commits the result as a version.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from logging import INFO, WARNING, basicConfig, getLogger
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import structlog
from specklepy.api import operations
from specklepy.api.client import SpeckleClient
from specklepy.core.api.inputs import CreateModelInput, CreateVersionInput
from specklepy.core.api.models import Version
from specklepy.objects.base import Base
from specklepy.objects.data_objects import DataObject
from specklepy.transports.server import ServerTransport

basicConfig(format="%(message)s", stream=sys.stdout, level=INFO)
getLogger("specklepy.transports.server.batch_sender").setLevel(WARNING)
getLogger("gql.transport.requests").setLevel(WARNING)

structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.UnicodeDecoder(),
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(INFO),
    logger_factory=structlog.stdlib.LoggerFactory(),
    cache_logger_on_first_use=True,
)
LOG = structlog.get_logger()

NWCIO_DLL = Path(
    os.environ.get(
        "NWCIO_DLL_PATH",
        Path(__file__).resolve().parent / "nwcio" / "NwcIO.Cli.dll",
    )
)
DOTNET = os.environ.get("DOTNET_BINARY_PATH", "dotnet")
NWCIO_TIMEOUT = int(os.environ.get("NWCIO_TIMEOUT_SECONDS", "1500"))
SUPPORTED_TYPES = ("nwc", "nwd", "nwf")
# NwcIO's IFC has one pset with the mesh's statistics; the JSON mesh id is in it
NWC_PSET = "Pset_NwcElementProperties"
MESH_ID_PROPERTY = "SourceMeshId"
# a node's properties can run into the hundreds; keep what a viewer can show
MAX_PROPERTIES_PER_ELEMENT = 400


class NwcioError(Exception):
    """nwcio ran but could not read or export the file."""


def _tail(text: Optional[str], lines: int = 6) -> str:
    return "\n".join((text or "").strip().splitlines()[-lines:])


def _file_type(file_path: str, message: Optional[str] = None) -> str:
    """The upload sits in a temp file literally named "file": the dispatcher
    passes the real type in NWC_FILE_TYPE; the version message ("File upload:
    Tower.nwd") is the fallback."""
    for candidate in (
        os.environ.get("NWC_FILE_TYPE", ""),
        Path(message or "").suffix.lstrip("."),
        Path(file_path).suffix.lstrip("."),
    ):
        if candidate.lower() in SUPPORTED_TYPES:
            return candidate.lower()
    raise NwcioError("The file is not a Navisworks .nwc, .nwd or .nwf file")


def run_nwcio(source: str, file_type: str, work_dir: str) -> Tuple[str, str]:
    """Has nwcio read the file and write its IFC4 and JSON. Returns the two
    paths. nwcio decides the format by the extension, so it gets a link."""
    if not NWCIO_DLL.is_file():
        raise NwcioError(f"nwcio is not installed at {NWCIO_DLL}")
    linked = str(Path(work_dir) / f"upload.{file_type}")
    try:
        os.link(source, linked)
    except OSError:
        shutil.copyfile(source, linked)
    json_path = str(Path(work_dir) / "model.json")
    ifc_path = str(Path(work_dir) / "model.ifc")
    env = dict(os.environ)
    # NwcIO's runtimeconfig asks for server GC; keep it small like rvtio's
    env.setdefault("DOTNET_gcServer", "0")
    env.setdefault("DOTNET_SYSTEM_GLOBALIZATION_INVARIANT", "1")
    try:
        result = subprocess.run(
            [DOTNET, str(NWCIO_DLL), linked, json_path, "--ifc", ifc_path, "--ifc-schema", "IFC4"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=NWCIO_TIMEOUT,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as ex:
        raise NwcioError(f"nwcio took longer than {NWCIO_TIMEOUT} s") from ex
    if result.returncode != 0 or not Path(ifc_path).is_file() or not Path(json_path).is_file():
        raise NwcioError(
            f"nwcio exited with {result.returncode}: {_tail(result.stderr or result.stdout)}"
        )
    return json_path, ifc_path


# ----------------------------------------------------------------- properties


def index_nodes(root: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    """Every node of the scene tree by id, each with a "_parent" link."""
    nodes: Dict[int, Dict[str, Any]] = {}
    stack: List[Tuple[Dict[str, Any], Optional[Dict[str, Any]]]] = [(root, None)]
    while stack:
        node, parent = stack.pop()
        node["_parent"] = parent
        if isinstance(node.get("id"), int):
            nodes[node["id"]] = node
        for child in node.get("children") or []:
            stack.append((child, node))
    return nodes


def node_chain(node: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The node and its ancestors, nearest first, without the model and
    project roots (their properties describe the file, not the element)."""
    chain: List[Dict[str, Any]] = []
    while node is not None:
        if node.get("class") not in ("Model", "LcIFCProject"):
            chain.append(node)
        node = node.get("_parent")
    return chain


def _clean_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (bool, int, float)):
        return value
    text = str(value).replace("\x00", "")
    return text if text != "" else None


def collect_properties(chain: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Property sets for one element: its own properties and those of its
    ancestors, grouped by the property's class (Navisworks' tab/category), the
    nearest value winning when a name repeats. Plus the node path."""
    psets: Dict[str, Dict[str, Any]] = {}
    chain = list(chain)
    count = 0
    for node in chain:
        for prop in node.get("properties") or []:
            name, group = prop.get("name"), prop.get("class") or "Navisworks"
            value = _clean_value(prop.get("value"))
            if not isinstance(name, str) or not name or value is None:
                continue
            target = psets.setdefault(group, {})
            if name in target:
                continue
            if count >= MAX_PROPERTIES_PER_ELEMENT:
                break
            target[name] = value
            count += 1
    path = " / ".join(
        str(n.get("name")) for n in reversed(chain) if n.get("name")
    )
    if path:
        psets.setdefault("Navisworks", {})["Path"] = path
    return {k: v for k, v in psets.items() if v}


def _pset_name(group: str) -> str:
    return group if group.startswith("Pset_") or group == "Navisworks" else f"Navisworks {group}"


def merge_properties(ifc_file: Any, doc: Dict[str, Any]) -> int:
    """Copies the scene tree's properties onto the IFC products nwcio wrote.
    Returns how many products got some."""
    import ifcopenshell.api.pset
    import ifcopenshell.util.element

    tree = doc.get("sceneTree")
    root = tree if isinstance(tree, dict) else (tree[0] if tree else None)
    if root is None:
        return 0
    nodes = index_nodes(root)
    mesh_node = {m.get("id"): m.get("nodeId") for m in doc.get("meshes") or []}
    merged = 0
    for product in ifc_file.by_type("IfcProduct"):
        existing = ifcopenshell.util.element.get_psets(product).get(NWC_PSET) or {}
        node_id = mesh_node.get(existing.get(MESH_ID_PROPERTY))
        node = nodes.get(node_id) if node_id is not None else None
        if node is None:
            continue
        psets = collect_properties(node_chain(node))
        for group, properties in psets.items():
            pset = ifcopenshell.api.pset.add_pset(
                ifc_file, product=product, name=_pset_name(group)
            )
            ifcopenshell.api.pset.edit_pset(ifc_file, pset=pset, properties=properties)
        if psets:
            merged += 1
    return merged


# --------------------------------------------------------------------- speckle


class _QuietProgress:
    """speckleifc reports progress to a model ingestion API this server
    doesn't have: swallow the reports."""

    def report(self, progress_message: str, progress: Optional[float]) -> None:
        pass

    def should_report_progress(self) -> bool:
        return False


def _file_object(file_name: str, doc: Dict[str, Any], merged: int) -> DataObject:
    return DataObject.of_type(
        "Objects.Data.NavisworksFile",
        name=file_name,
        properties={
            "importer": "NwcIO",
            "fileInfo": doc.get("file"),
            "meshCount": doc.get("meshCount"),
            "materialCount": doc.get("materialCount"),
            "elementsWithProperties": merged,
            "xrefs": doc.get("xrefs"),
        },
        displayValue=[],
    )


def _display_name(message: Optional[str], file_path: str) -> str:
    prefix = "File upload: "
    if message and message.startswith(prefix) and message[len(prefix):].strip():
        return message[len(prefix):].strip()
    return Path(file_path).name


def convert_nwc(file_path: str, message: Optional[str] = None) -> Base:
    from speckleifc.ifc_geometry_processing import open_ifc
    from speckleifc.importer import ImportJob

    file_type = _file_type(file_path, message)
    display_name = _display_name(message, file_path)
    with tempfile.TemporaryDirectory(prefix="nwcio-") as work_dir:
        json_path, ifc_path = run_nwcio(file_path, file_type, work_dir)
        doc = json.loads(Path(json_path).read_text(encoding="utf-8"))
        ifc_file = open_ifc(ifc_path)
        try:
            merged = merge_properties(ifc_file, doc)
        except Exception as ex:
            # properties only: the geometry is still worth importing
            LOG.warning("Merging Navisworks properties failed: %s", ex)
            merged = 0
        LOG.info("Navisworks properties added to %s products", merged)
        root = ImportJob(ifc_file, _QuietProgress()).convert()

    root.name = display_name
    elements = getattr(root, "elements", None)
    if isinstance(elements, list):
        elements.append(_file_object(display_name, doc, merged))
    return root


def _strip_nul_in_tree(value: Any) -> Any:
    # Postgres jsonb can't store U+0000
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, Base):
        for name in value.get_member_names():
            member = getattr(value, name, None)
            if isinstance(member, (str, Base, dict, list)):
                cleaned = _strip_nul_in_tree(member)
                if cleaned is not member:
                    setattr(value, name, cleaned)
        return value
    if isinstance(value, dict):
        for key in list(value.keys()):
            cleaned = _strip_nul_in_tree(value[key])
            if isinstance(key, str) and "\x00" in key:
                del value[key]
                value[key.replace("\x00", "")] = cleaned
            elif cleaned is not value[key]:
                value[key] = cleaned
        return value
    if isinstance(value, list):
        for i, item in enumerate(value):
            cleaned = _strip_nul_in_tree(item)
            if cleaned is not item:
                value[i] = cleaned
        return value
    return value


def import_nwc(
    file_path: str,
    project_id: str,
    model_id: Optional[str],
    branch_name: str,
    commit_message: str,
) -> Version:
    root = convert_nwc(file_path, commit_message)
    _strip_nul_in_tree(root)

    client = SpeckleClient(
        host=os.getenv("SPECKLE_SERVER_URL", "127.0.0.1:3000"), use_ssl=False
    )
    token = os.environ["USER_TOKEN"]
    if not token:
        raise Exception('Expected an env var "USER_TOKEN"')
    client.authenticate_with_token(token)

    if model_id:
        model = client.model.get(model_id, project_id)
    else:
        model = client.model.create(
            CreateModelInput(
                name=branch_name,
                description="File upload branch" if branch_name == "uploads" else "",
                project_id=project_id,
            )
        )

    transport = ServerTransport(client=client, stream_id=project_id)
    object_id = operations.send(base=root, transports=[transport], use_default_cache=False)
    return client.version.create(
        CreateVersionInput(
            object_id=object_id,
            model_id=model.id,
            project_id=project_id,
            message=(commit_message or "Navisworks file upload"),
            source_application="Navisworks",
        )
    )


if __name__ == "__main__":
    (
        file_path,
        tmp_results_path,
        _,
        project_id,
        branch_name,
        commit_message,
        _,
        model_id,
        _,
    ) = sys.argv[1:]
    try:
        LOG.info("ImportNWC argv[1:]:%s", sys.argv[1:])
        version = import_nwc(file_path, project_id, model_id, branch_name, commit_message)
        results: Dict[str, Any] = {"success": True, "commitId": version.id}
    except Exception as ex:
        LOG.exception(ex)
        results = {"success": False, "error": str(ex)}

    Path(tmp_results_path).write_text(json.dumps(results))
