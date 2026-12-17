import json
import os
import subprocess
import sys
import tempfile
from logging import INFO, WARNING, basicConfig, getLogger
from pathlib import Path, PureWindowsPath
from typing import Any, Dict, List, Optional

import structlog
from specklepy.api import operations
from specklepy.api.client import SpeckleClient
from specklepy.core.api.inputs import CreateModelInput, CreateVersionInput
from specklepy.core.api.models import Version
from specklepy.objects.base import Base
from specklepy.objects.data_objects import DataObject
from specklepy.objects.models.collections.collection import Collection
from specklepy.transports.server import ServerTransport

basicConfig(format="%(message)s", stream=sys.stdout, level=INFO)
# specklepy 3.0.1 logs every uploaded batch at INFO with a malformed call
# (message and args don't match), so logging dumps a "--- Logging error ---"
# traceback to stderr per batch. Fixed upstream later; until the pin moves,
# keep that logger to warnings.
getLogger("specklepy.transports.server.batch_sender").setLevel(WARNING)
# gql (specklepy's GraphQL client) logs every request and response body at INFO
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
        structlog.processors.CallsiteParameterAdder(
            {
                structlog.processors.CallsiteParameter.FILENAME,
                structlog.processors.CallsiteParameter.FUNC_NAME,
                structlog.processors.CallsiteParameter.LINENO,
            }
        ),
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(INFO),
    logger_factory=structlog.stdlib.LoggerFactory(),
    cache_logger_on_first_use=True,
)
LOG = structlog.get_logger()
DEFAULT_BRANCH = "uploads"

# RvtIO (github.com/IOExtend/RvtIO, MIT), a .NET command line tool that reads
# .rvt files without Revit. The Dockerfile publishes it (rvtio-build-stage) to
# src/rvt/rvtio; it runs as a subprocess, like the other importers' tools.
RVTIO_DLL = Path(
    os.environ.get(
        "RVTIO_DLL_PATH",
        Path(__file__).resolve().parent / "rvtio" / "RvtIO.Cli.dll",
    )
)
DOTNET = os.environ.get("DOTNET_BINARY_PATH", "dotnet")
# How long one rvtio run may take, in seconds. The service's own import time
# limit (30 min) applies on top.
RVTIO_TIMEOUT = int(os.environ.get("RVTIO_TIMEOUT_SECONDS", "1500"))
# Passed to rvtio's IFC export: IFC4 Design Transfer View with the Revit
# parameters as property sets, named as Revit shows them and in IFC units.
IFC_ARGS = [
    "--ifc-schema",
    "ifc4",
    "--ifc-mvd",
    "design-transfer-view-1.0",
    "--ifc-revit-parameters",
    "--ifc-revit-parameter-names",
    "display",
    "--ifc-revit-parameter-units",
    "ifc",
]


class RvtioError(Exception):
    """rvtio ran but could not read or export the file."""


def _strip_nul(text: str) -> str:
    # Postgres jsonb can't store U+0000 ("\u0000 cannot be converted to text")
    return text.replace("\x00", "")


def _strip_nul_in_tree(value: Any) -> Any:
    """Removes U+0000 from every string in a Speckle object tree, in place."""
    if isinstance(value, str):
        return _strip_nul(value)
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
                value[_strip_nul(key)] = cleaned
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


def _json_safe_value(value: Any) -> Any:
    if isinstance(value, str):
        return _strip_nul(value)
    if isinstance(value, dict):
        return {_strip_nul(str(k)): _json_safe_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe_value(item) for item in value]
    return value


def _rvtio_env() -> Dict[str, str]:
    env = dict(os.environ)
    # rvtio's runtimeconfig asks for server GC with a 1 GB gen0 budget, which
    # makes it take far more RAM than the import service has to spare
    env.setdefault("DOTNET_gcServer", "0")
    env.setdefault("DOTNET_SYSTEM_GLOBALIZATION_INVARIANT", "1")
    return env


def _run_rvtio(args: List[str]) -> subprocess.CompletedProcess:
    if not RVTIO_DLL.is_file():
        raise RvtioError(f"rvtio is not installed at {RVTIO_DLL}")
    try:
        return subprocess.run(
            [DOTNET, str(RVTIO_DLL), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=RVTIO_TIMEOUT,
            env=_rvtio_env(),
            check=False,
        )
    except subprocess.TimeoutExpired as ex:
        raise RvtioError(f"rvtio took longer than {RVTIO_TIMEOUT} s") from ex


def _tail(text: Optional[str], lines: int = 8) -> str:
    return "\n".join((text or "").strip().splitlines()[-lines:])


def read_file_info(file_path: str) -> Dict[str, Any]:
    """The file's own metadata (Revit release, build, save info, worksharing,
    external references, ...) from `rvtio info`, without decoding any
    geometry. User names and path segments are redacted by rvtio."""
    result = _run_rvtio(["info", file_path, "--json", "--redact"])
    if result.returncode != 0:
        raise RvtioError(
            f"rvtio info exited with {result.returncode}: {_tail(result.stderr or result.stdout)}"
        )
    try:
        info = json.loads(result.stdout)
    except ValueError as ex:
        raise RvtioError(f"rvtio info did not write JSON: {ex}") from ex
    if isinstance(info, list):
        info = info[0] if info else {}
    if not isinstance(info, dict):
        raise RvtioError("rvtio info wrote an unexpected JSON document")
    if info.get("status") not in (None, "ok"):
        raise RvtioError(f"rvtio could not read the file: {info.get('error')}")
    return info


def write_ifc(file_path: str, ifc_path: str, report_path: str) -> Dict[str, Any]:
    """Has rvtio export the file to IFC4 and returns its run report.
    --allow-partial: a file that hit a reader limit gets the geometry that was
    read instead of failing outright; the report says how much that was."""
    result = _run_rvtio(
        [file_path, "--ifc", ifc_path, *IFC_ARGS, "--allow-partial", "--report", report_path]
    )
    if result.returncode != 0 or not Path(ifc_path).is_file():
        raise RvtioError(
            f"rvtio exited with {result.returncode}: {_tail(result.stderr or result.stdout)}"
        )
    try:
        return json.loads(Path(report_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _report_summary(report: Dict[str, Any]) -> Dict[str, Any]:
    """The parts of rvtio's run report worth keeping on the model: how much of
    the file was read and how much of it reached the IFC."""
    export = report.get("export") or {}
    skipped_by_class = [
        {k: item.get(k) for k in ("class", "reason", "count")}
        for item in (export.get("skippedByClass") or [])
        if isinstance(item, dict)
    ]
    return {
        "status": report.get("status"),
        "elementTable": report.get("elements"),
        "streams": report.get("streams"),
        "exportedElements": export.get("exported"),
        "consideredElements": export.get("considered"),
        "exportedFraction": export.get("exportedFraction"),
        "geometryQuality": export.get("geometry"),
        "skippedByClass": skipped_by_class,
    }


def _file_info_object(
    file_path: str, info: Dict[str, Any], report: Optional[Dict[str, Any]]
) -> DataObject:
    """The RVT file's own metadata and how much of it was imported, kept next
    to the geometry."""
    properties: Dict[str, Any] = {
        "fileInfo": _json_safe_value(info),
        "importer": "RvtIO",
    }
    if report is not None:
        properties["export"] = _json_safe_value(_report_summary(report))
    return DataObject.of_type(
        "Objects.Data.RevitFile",
        name=Path(file_path).name,
        properties=properties,
        displayValue=[],
    )


class _QuietProgress:
    """speckleifc reports conversion progress to the server's model ingestion
    API, which this server doesn't have: swallow the reports."""

    def report(self, progress_message: str, progress: Optional[float]) -> None:
        pass

    def should_report_progress(self) -> bool:
        return False


def convert_rvt_geometry(file_path: str, info: Dict[str, Any]) -> Optional[Base]:
    """
    Real geometry: rvtio reads the project and writes an IFC4 model with typed
    elements, their bodies, materials, quantities and Revit parameters, which
    Speckle's own IFC importer (speckleifc, also used for .ifc uploads) turns
    into Speckle objects.

    Returns None when speckleifc isn't available -- the caller then falls back
    to the metadata-only import. Raises RvtioError when rvtio can't export.
    """
    try:
        from speckleifc.ifc_geometry_processing import open_ifc
        from speckleifc.importer import ImportJob
    except ImportError as ex:
        LOG.warning("speckleifc is not importable, importing metadata only: %s", ex)
        return None

    with tempfile.TemporaryDirectory(prefix="rvtio-") as work_dir:
        ifc_path = str(Path(work_dir) / "model.ifc")
        report = write_ifc(file_path, ifc_path, str(Path(work_dir) / "report.json"))
        summary = _report_summary(report)
        LOG.info(
            "rvtio exported %s of %s elements (%s)",
            summary["exportedElements"],
            summary["consideredElements"],
            summary["status"],
        )
        ifc_file = open_ifc(ifc_path)
        root = ImportJob(ifc_file, _QuietProgress()).convert()

    # The IFC project is named after the file's original path on the author's
    # machine (e.g. "E:\\Projects\\Tower.rvt") -- keep just the file name
    root_name = getattr(root, "name", None)
    if isinstance(root_name, str) and root_name:
        root.name = PureWindowsPath(root_name).name
    elements = getattr(root, "elements", None)
    if isinstance(elements, list):
        file_info = _file_info_object(file_path, info, report)
        # The upload sits in a temp file literally named "file" on the server;
        # the root carries the real file name
        if isinstance(root.name, str) and root.name:
            file_info.name = root.name
        elements.append(file_info)
    return root


def convert_rvt_metadata(file_path: str, info: Dict[str, Any]) -> Collection:
    """Fallback when there is no geometry: just the file's metadata."""
    return Collection(
        name=Path(file_path).name,
        elements=[_file_info_object(file_path, info, None)],
    )


def import_rvt(
    file_path: str,
    project_id: str,
    model_id: Optional[str],
    branch_name: str,
    commit_message: str,
) -> Version:
    # Raises when rvtio can't even read the file's metadata: not a Revit file
    info = read_file_info(file_path)
    speckle_root: Optional[Base] = None
    try:
        speckle_root = convert_rvt_geometry(file_path, info)
    except Exception as ex:
        LOG.warning("RVT geometry import failed, importing metadata only: %s", ex)
    if speckle_root is None:
        speckle_root = convert_rvt_metadata(file_path, info)
    _strip_nul_in_tree(speckle_root)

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
        model_create_input = CreateModelInput(
            name=branch_name,
            description="File upload branch" if branch_name == "uploads" else "",
            project_id=project_id,
        )
        model = client.model.create(model_create_input)

    transport = ServerTransport(client=client, stream_id=project_id)
    object_id = operations.send(
        base=speckle_root, transports=[transport], use_default_cache=False
    )

    create_commit = CreateVersionInput(
        object_id=object_id,
        model_id=model.id,
        project_id=project_id,
        message=(commit_message or "RVT file upload"),
        source_application="RVT",
    )
    version = client.version.create(create_commit)

    return version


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
        LOG.info("ImportRVT argv[1:]:%s", sys.argv[1:])
        version = import_rvt(file_path, project_id, model_id, branch_name, commit_message)
        results: Dict[str, Any] = {"success": True, "commitId": version.id}
    except Exception as ex:
        LOG.exception(ex)
        results = {"success": False, "error": str(ex)}

    Path(tmp_results_path).write_text(json.dumps(results))
