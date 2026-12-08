#!/usr/bin/env python3
"""Build and assemble multi-platform FabricGate packages from designs/<name>/.

Usage:
    python scripts/pack.py <design> [--platform <board/runtime> ...] [--no-build]
    python scripts/pack.py --all [--no-build] [--skip-manual]
    python scripts/pack.py <design> --artifact-dir <board/runtime>=<dir>

Outputs:
    dist/<design>/fabricgate-index.yaml
    dist/<design>/README.md
    dist/<design>/<board>/<runtime>/manifest.yaml
    dist/<design>/<board>/<runtime>/<artifacts...>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DESIGNS_DIR = REPO_ROOT / "designs"
DIST_DIR = REPO_ROOT / "dist"

DESIGN_YAML_REQUIRED = frozenset({"name", "version", "summary", "license", "platforms"})
DESIGN_YAML_OPTIONAL = frozenset({"author", "repository", "docs", "tags", "allow_different_design_id"})
PLATFORM_REQUIRED = frozenset({"id", "source", "build"})
PLATFORM_OPTIONAL = frozenset({"device_family", "design_portability", "simulation", "notebook", "ui"})
BUILD_MODES = frozenset({"nanopynq", "manual"})
PORTABILITY_VALUES = frozenset({"axi-only", "board-specific", "io-constrained"})

DESIGN_NAME_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?/[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
SEMVER_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
PLATFORM_ID_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?/[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
URL_RE = re.compile(r"^https?://\S+$")
NOTEBOOK_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*\.ipynb$")
UI_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*\.fgui\.json$")
UI_MAX_BYTES = 256 * 1024

# Map nanopynq build.json tool package names to canonical FabricGate tool_requirements names.
_TOOL_NAME_MAP = (
    ("yowasp-yosys", "yosys"),
    ("yowasp-nextpnr-himbaechel-gowin", "nextpnr-himbaechel-gowin"),
    ("Apycula", "apicula"),
)


class PackError(Exception):
    """Raised when a design configuration, build, or assembled package is invalid."""


@dataclass(frozen=True)
class PlatformSpec:
    platform_id: str
    board: str
    runtime: str
    source: Path
    build: str
    device_family: str | None = None
    design_portability: str = "board-specific"
    simulation: bool = False  # also build and ship the browser simulation (.wasm) of this platform
    notebook: Path | None = None  # optional Jupyter notebook (.ipynb) shipped alongside the platform
    ui: Path | None = None  # optional declarative UI definition (.fgui.json) shipped alongside the platform


@dataclass(frozen=True)
class DesignSpec:
    slug: str
    design_dir: Path
    name: str
    version: str
    summary: str
    license: str
    author: str | None = None
    repository: str | None = None
    docs: str | None = None
    tags: tuple[str, ...] = ()
    allow_different_design_id: bool = False
    platforms: tuple[PlatformSpec, ...] = field(default_factory=tuple)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _is_placeholder_sha256(sha: str) -> bool:
    return len(sha) == 64 and len(set(sha)) == 1


def _dump_yaml(data: dict[str, Any]) -> bytes:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True).encode("utf-8")


def _extract_tool_requirements(build_json_path: Path) -> list[dict[str, Any]]:
    """Extract informational tool_requirements from nanopynq's build.json when present."""
    if not build_json_path.is_file():
        return []
    try:
        record = json.loads(build_json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    tools = record.get("tools")
    if not isinstance(tools, dict):
        return []
    reqs: list[dict[str, Any]] = []
    for pkg_name, canonical in _TOOL_NAME_MAP:
        ver = tools.get(pkg_name)
        if isinstance(ver, str) and ver:
            # Strip YoWASP packaging suffixes (e.g. "0.70.0.0.post1259" -> "0.70.0") for readable min_version.
            short = ver.split(".post", 1)[0]
            parts = short.split(".")
            if len(parts) == 4 and parts[3] == "0":
                short = ".".join(parts[:3])
            reqs.append({"tool": canonical, "min_version": short[:64]})
    return reqs


def load_design_spec(design_dir: Path) -> DesignSpec:
    """Read and validate designs/<slug>/design.yaml."""
    design_dir = design_dir.resolve()
    yaml_path = design_dir / "design.yaml"
    if not yaml_path.is_file():
        raise PackError(f"Missing design.yaml in {design_dir}")

    try:
        raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise PackError(f"Failed to read {yaml_path}: {exc}") from None

    if not isinstance(raw, dict):
        raise PackError(f"{yaml_path}: expected a YAML mapping")

    unknown = sorted(set(raw) - DESIGN_YAML_REQUIRED - DESIGN_YAML_OPTIONAL)
    if unknown:
        raise PackError(f"{yaml_path}: unknown key(s): {', '.join(unknown)}")
    missing = sorted(DESIGN_YAML_REQUIRED - set(raw))
    if missing:
        raise PackError(f"{yaml_path}: missing required key(s): {', '.join(missing)}")

    name = raw["name"]
    if not isinstance(name, str) or not DESIGN_NAME_RE.fullmatch(name):
        raise PackError(f"{yaml_path}: invalid name {name!r} (expected '<namespace>/<design>')")
    version = str(raw["version"])
    if not SEMVER_RE.fullmatch(version):
        raise PackError(f"{yaml_path}: invalid version {version!r} (expected X.Y.Z)")
    summary = raw["summary"]
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 200:
        raise PackError(f"{yaml_path}: summary must be a non-empty string up to 200 characters")
    license_expr = raw["license"]
    if not isinstance(license_expr, str) or not license_expr.strip():
        raise PackError(f"{yaml_path}: license must be a non-empty SPDX expression")

    for url_key in ("repository", "docs"):
        val = raw.get(url_key)
        if val is not None and (not isinstance(val, str) or not URL_RE.fullmatch(val)):
            raise PackError(f"{yaml_path}: {url_key} must be an http(s) URL, got {val!r}")

    tags_raw = raw.get("tags", [])
    if not isinstance(tags_raw, list) or not all(isinstance(t, str) and t for t in tags_raw):
        raise PackError(f"{yaml_path}: tags must be a list of non-empty strings")
    if len(tags_raw) > 10:
        raise PackError(f"{yaml_path}: at most 10 tags are allowed (got {len(tags_raw)})")

    allow_diff = raw.get("allow_different_design_id", False)
    if not isinstance(allow_diff, bool):
        raise PackError(f"{yaml_path}: allow_different_design_id must be a boolean")

    raw_platforms = raw["platforms"]
    if not isinstance(raw_platforms, list) or not raw_platforms:
        raise PackError(f"{yaml_path}: platforms must be a non-empty list")

    platforms: list[PlatformSpec] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(raw_platforms):
        if not isinstance(entry, dict):
            raise PackError(f"{yaml_path}: platforms[{idx}] must be a mapping")
        p_unknown = sorted(set(entry) - PLATFORM_REQUIRED - PLATFORM_OPTIONAL)
        if p_unknown:
            raise PackError(f"{yaml_path}: platforms[{idx}] unknown key(s): {', '.join(p_unknown)}")
        p_missing = sorted(PLATFORM_REQUIRED - set(entry))
        if p_missing:
            raise PackError(f"{yaml_path}: platforms[{idx}] missing key(s): {', '.join(p_missing)}")

        pid = entry["id"]
        if not isinstance(pid, str) or not PLATFORM_ID_RE.fullmatch(pid):
            raise PackError(f"{yaml_path}: platforms[{idx}].id invalid: {pid!r}")
        if pid in seen_ids:
            raise PackError(f"{yaml_path}: duplicate platform {pid!r}")
        seen_ids.add(pid)
        board, runtime = pid.split("/", 1)

        build_mode = entry["build"]
        if build_mode not in BUILD_MODES:
            raise PackError(
                f"{yaml_path}: platforms[{idx}].build must be one of {sorted(BUILD_MODES)}, got {build_mode!r}"
            )
        if build_mode == "nanopynq" and runtime != "nanopynq":
            raise PackError(
                f"{yaml_path}: platforms[{idx}] build='nanopynq' requires runtime 'nanopynq', got {runtime!r}"
            )

        src_rel = entry["source"]
        if not isinstance(src_rel, str) or not src_rel or Path(src_rel).is_absolute():
            raise PackError(f"{yaml_path}: platforms[{idx}].source must be a relative path")
        src_path = (design_dir / src_rel).resolve()
        if not src_path.is_relative_to(design_dir) or not src_path.is_dir():
            raise PackError(f"{yaml_path}: platforms[{idx}].source directory not found inside design: {src_rel!r}")

        portability = entry.get("design_portability", "board-specific")
        if portability not in PORTABILITY_VALUES:
            raise PackError(
                f"{yaml_path}: platforms[{idx}].design_portability must be one of {sorted(PORTABILITY_VALUES)}"
            )
        device_family = entry.get("device_family")
        if device_family is not None and (not isinstance(device_family, str) or not device_family):
            raise PackError(f"{yaml_path}: platforms[{idx}].device_family must be a non-empty string")

        simulation = entry.get("simulation", False)
        if not isinstance(simulation, bool):
            raise PackError(f"{yaml_path}: platforms[{idx}].simulation must be a boolean")
        if simulation and build_mode != "nanopynq":
            raise PackError(f"{yaml_path}: platforms[{idx}].simulation requires build 'nanopynq'")

        nb_raw = entry.get("notebook")
        notebook_path: Path | None = None
        if nb_raw is not None:
            if not isinstance(nb_raw, str) or not nb_raw or "\x00" in nb_raw or Path(nb_raw).is_absolute():
                raise PackError(f"{yaml_path}: platforms[{idx}].notebook must be a relative path")
            if build_mode != "nanopynq":
                raise PackError(f"{yaml_path}: platforms[{idx}].notebook requires build 'nanopynq'")
            nb_candidate = design_dir / nb_raw
            if not NOTEBOOK_NAME_RE.fullmatch(nb_candidate.name) or ".." in nb_candidate.name:
                raise PackError(
                    f"{yaml_path}: platforms[{idx}].notebook filename must match {NOTEBOOK_NAME_RE.pattern}: {nb_raw!r}"
                )
            if nb_candidate.is_symlink():
                raise PackError(f"{yaml_path}: platforms[{idx}].notebook must not be a symlink: {nb_raw!r}")
            nb_resolved = nb_candidate.resolve()
            if not nb_resolved.is_relative_to(design_dir) or not nb_resolved.is_file():
                raise PackError(f"{yaml_path}: platforms[{idx}].notebook file not found inside design: {nb_raw!r}")
            notebook_path = nb_resolved

        ui_raw = entry.get("ui")
        ui_path: Path | None = None
        if ui_raw is not None:
            if not isinstance(ui_raw, str) or not ui_raw or "\x00" in ui_raw or Path(ui_raw).is_absolute():
                raise PackError(f"{yaml_path}: platforms[{idx}].ui must be a relative path")
            if build_mode != "nanopynq":
                raise PackError(f"{yaml_path}: platforms[{idx}].ui requires build 'nanopynq'")
            ui_candidate = design_dir / ui_raw
            if not UI_NAME_RE.fullmatch(ui_candidate.name) or ".." in ui_candidate.name:
                raise PackError(
                    f"{yaml_path}: platforms[{idx}].ui filename must match {UI_NAME_RE.pattern}: {ui_raw!r}"
                )
            if ui_candidate.is_symlink():
                raise PackError(f"{yaml_path}: platforms[{idx}].ui must not be a symlink: {ui_raw!r}")
            ui_resolved = ui_candidate.resolve()
            if not ui_resolved.is_relative_to(design_dir) or not ui_resolved.is_file():
                raise PackError(f"{yaml_path}: platforms[{idx}].ui file not found inside design: {ui_raw!r}")
            if ui_resolved.stat().st_size > UI_MAX_BYTES:
                raise PackError(f"{yaml_path}: platforms[{idx}].ui exceeds {UI_MAX_BYTES} bytes: {ui_raw!r}")
            ui_path = ui_resolved

        platforms.append(
            PlatformSpec(
                platform_id=pid,
                board=board,
                runtime=runtime,
                source=src_path,
                build=build_mode,
                device_family=device_family,
                design_portability=portability,
                simulation=simulation,
                notebook=notebook_path,
                ui=ui_path,
            )
        )

    return DesignSpec(
        slug=design_dir.name,
        design_dir=design_dir,
        name=name,
        version=version,
        summary=summary,
        license=license_expr,
        author=raw.get("author"),
        repository=raw.get("repository"),
        docs=raw.get("docs"),
        tags=tuple(tags_raw),
        allow_different_design_id=allow_diff,
        platforms=tuple(platforms),
    )


def _run_nanopynq_build(src_dir: Path, nanopynq_python: str, *, no_crosscheck: bool = False, sim: bool = False) -> Path:
    cmd = [nanopynq_python, "-m", "nanopynq", "build", str(src_dir)]
    if sim:  # needs Verilator and Emscripten (em++) on PATH
        cmd.append("--sim")
    if no_crosscheck:
        cmd.append("--no-crosscheck")
    env = os.environ.copy()
    py_bin = str(Path(nanopynq_python).parent)
    if py_bin:
        env["PATH"] = py_bin + os.pathsep + env.get("PATH", "")
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        detail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        raise PackError(f"nanopynq build failed for {src_dir} (exit {proc.returncode}):\n{detail}")
    return src_dir / "dist"


def _pack_nanopynq_platform(
    spec: DesignSpec,
    plat: PlatformSpec,
    out_plat_dir: Path,
    *,
    no_build: bool,
    no_crosscheck: bool,
    nanopynq_python: str,
) -> tuple[bytes, str]:
    """Build (unless --no-build) and emit manifest.yaml + .fs + .npq; returns (manifest_bytes, design_id)."""
    dist_dir = (
        plat.source / "dist"
        if no_build
        else _run_nanopynq_build(plat.source, nanopynq_python, no_crosscheck=no_crosscheck, sim=plat.simulation)
    )
    if not dist_dir.is_dir():
        raise PackError(f"{plat.platform_id}: expected build output directory {dist_dir} (rerun without --no-build)")

    npq_files = sorted(dist_dir.glob("*.npq"))
    if len(npq_files) != 1:
        raise PackError(f"{plat.platform_id}: expected exactly one .npq in {dist_dir}, found {len(npq_files)}")
    npq_path = npq_files[0]
    npq_bytes = npq_path.read_bytes()
    try:
        npq_doc = json.loads(npq_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PackError(f"{plat.platform_id}: invalid JSON in {npq_path}: {exc}") from None

    if npq_doc.get("board") != plat.board:
        raise PackError(
            f"{plat.platform_id}: {npq_path.name} has board={npq_doc.get('board')!r}, expected {plat.board!r}"
        )
    bitstream_info = npq_doc.get("bitstream")
    if not isinstance(bitstream_info, dict) or not isinstance(bitstream_info.get("file"), str):
        raise PackError(f"{plat.platform_id}: {npq_path.name} missing bitstream.file")

    fs_name = bitstream_info["file"]
    fs_path = dist_dir / fs_name
    if not fs_path.is_file():
        raise PackError(f"{plat.platform_id}: bitstream {fs_path} referenced by {npq_path.name} not found")
    fs_bytes = fs_path.read_bytes()
    fs_sha = _sha256_bytes(fs_bytes)
    if bitstream_info.get("sha256") != fs_sha:
        raise PackError(
            f"{plat.platform_id}: {npq_path.name} bitstream.sha256 {bitstream_info.get('sha256')!r} != actual {fs_sha}"
        )

    out_plat_dir.mkdir(parents=True, exist_ok=True)
    (out_plat_dir / fs_name).write_bytes(fs_bytes)
    (out_plat_dir / npq_path.name).write_bytes(npq_bytes)

    manifest_data: dict[str, Any] = {
        "schema": "fabricgate-platform/v1",
        "runtime": "nanopynq",
        "board": plat.board,
    }
    if plat.device_family:
        manifest_data["device_family"] = plat.device_family
    manifest_data["design_ref"] = f"{spec.name}:{spec.version}"
    manifest_data["artifacts"] = {
        "bitstream": {"file": fs_name, "sha256": fs_sha},
        "metadata": {"file": npq_path.name, "sha256": _sha256_bytes(npq_bytes)},
    }
    if plat.simulation:
        manifest_data["simulation"] = _copy_simulation(plat, dist_dir, out_plat_dir)
    if plat.notebook is not None:
        manifest_data["notebook"] = _copy_notebook(plat, out_plat_dir)
    if plat.ui is not None:
        manifest_data["ui"] = _copy_ui(plat, out_plat_dir)
    manifest_data["design_portability"] = plat.design_portability
    tool_reqs = _extract_tool_requirements(dist_dir / "build.json")
    if tool_reqs:
        manifest_data["tool_requirements"] = tool_reqs

    manifest_bytes = _dump_yaml(manifest_data)
    (out_plat_dir / "manifest.yaml").write_bytes(manifest_bytes)
    design_id = str(npq_doc.get("design_id", ""))
    return manifest_bytes, design_id


def _copy_simulation(plat: PlatformSpec, dist_dir: Path, out_plat_dir: Path) -> dict[str, str]:
    """Copy the .wasm that build.json records for this build; returns the manifest's ``simulation`` entry."""
    try:
        record = json.loads((dist_dir / "build.json").read_text(encoding="utf-8")).get("simulation")
    except (OSError, ValueError, AttributeError):
        record = None
    name = record.get("file") if isinstance(record, dict) else None
    # A bare name: build.json is a build output, but it must not point outside dist/.
    if not isinstance(name, str) or not name.endswith(".wasm") or Path(name).name != name:
        raise PackError(
            f"{plat.platform_id}: {dist_dir / 'build.json'} records no simulation; "
            "build it with `nanopynq build --sim` (rerun without --no-build)"
        )
    wasm_path = dist_dir / name
    if not wasm_path.is_file():
        raise PackError(f"{plat.platform_id}: simulation {wasm_path} recorded in build.json not found")
    wasm_bytes = wasm_path.read_bytes()
    sha = _sha256_bytes(wasm_bytes)
    if record.get("sha256") != sha:
        raise PackError(f"{plat.platform_id}: {name} sha256 {sha} != build.json's {record.get('sha256')!r}")
    (out_plat_dir / name).write_bytes(wasm_bytes)
    return {"file": name, "sha256": sha}


def _copy_notebook(plat: PlatformSpec, out_plat_dir: Path) -> dict[str, str]:
    """Copy the platform's Jupyter notebook (.ipynb) into out_plat_dir; returns the manifest's ``notebook`` entry."""
    assert plat.notebook is not None
    nb_path = plat.notebook
    if not nb_path.is_file():
        raise PackError(f"{plat.platform_id}: notebook {nb_path} is not a regular file")
    nb_bytes = nb_path.read_bytes()
    sha = _sha256_bytes(nb_bytes)
    (out_plat_dir / nb_path.name).write_bytes(nb_bytes)
    return {"file": nb_path.name, "sha256": sha}


def _copy_ui(plat: PlatformSpec, out_plat_dir: Path) -> dict[str, str]:
    """Copy the platform's declarative UI (.fgui.json) into out_plat_dir; returns the manifest's ``ui`` entry."""
    assert plat.ui is not None
    ui_path = plat.ui
    if not ui_path.is_file():
        raise PackError(f"{plat.platform_id}: ui {ui_path} is not a regular file")
    ui_bytes = ui_path.read_bytes()
    if len(ui_bytes) > UI_MAX_BYTES:
        raise PackError(f"{plat.platform_id}: ui {ui_path.name} exceeds {UI_MAX_BYTES} bytes")
    sha = _sha256_bytes(ui_bytes)
    (out_plat_dir / ui_path.name).write_bytes(ui_bytes)
    return {"file": ui_path.name, "sha256": sha}


def _iter_manifest_artifact_entries(artifacts: dict[str, Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for val in artifacts.values():
        if isinstance(val, dict) and "file" in val:
            entries.append(val)
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, dict) and "file" in item:
                    entries.append(item)
    return entries


def _pack_manual_platform(
    spec: DesignSpec,
    plat: PlatformSpec,
    out_plat_dir: Path,
    artifact_dir: Path,
) -> bytes:
    """Import a manually built or previously pulled platform directory and align design_ref/sha256."""
    manifest_src = artifact_dir / "manifest.yaml"
    if not manifest_src.is_file():
        raise PackError(f"{plat.platform_id}: manual artifact directory {artifact_dir} is missing manifest.yaml")

    try:
        manifest_data = yaml.safe_load(manifest_src.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise PackError(f"{plat.platform_id}: failed to parse {manifest_src}: {exc}") from None

    if not isinstance(manifest_data, dict):
        raise PackError(f"{plat.platform_id}: {manifest_src} is not a YAML mapping")
    if manifest_data.get("board") != plat.board or manifest_data.get("runtime") != plat.runtime:
        raise PackError(
            f"{plat.platform_id}: manifest declares {manifest_data.get('board')}/{manifest_data.get('runtime')}, "
            f"expected {plat.platform_id}"
        )

    artifacts = manifest_data.get("artifacts")
    if not isinstance(artifacts, dict):
        raise PackError(f"{plat.platform_id}: manifest missing artifacts mapping")

    out_plat_dir.mkdir(parents=True, exist_ok=True)
    for entry in _iter_manifest_artifact_entries(artifacts):
        fname = entry["file"]
        if "/" in fname or "\\" in fname or fname in {".", ".."}:
            raise PackError(f"{plat.platform_id}: invalid artifact filename {fname!r}")
        src_file = artifact_dir / fname
        if not src_file.is_file():
            raise PackError(f"{plat.platform_id}: missing artifact file {src_file}")
        actual_sha = _sha256_file(src_file)
        declared_sha = str(entry.get("sha256", ""))
        if _is_placeholder_sha256(declared_sha) or not declared_sha:
            entry["sha256"] = actual_sha
        elif declared_sha != actual_sha:
            raise PackError(
                f"{plat.platform_id}: {fname} sha256 mismatch: declared {declared_sha}, actual {actual_sha}"
            )
        shutil.copyfile(src_file, out_plat_dir / fname)

    manifest_data["design_ref"] = f"{spec.name}:{spec.version}"
    if plat.device_family and not manifest_data.get("device_family"):
        manifest_data["device_family"] = plat.device_family

    manifest_bytes = _dump_yaml(manifest_data)
    (out_plat_dir / "manifest.yaml").write_bytes(manifest_bytes)
    return manifest_bytes


def verify_with_fabricgate(package_dir: Path) -> None:
    """Validate an assembled dist/<design>/ directory with fabricgate's own publisher checks."""
    from fabricgate.client.publisher import PublishError, collect_artifacts, load_design_index

    try:
        index, _ = load_design_index(package_dir)
        warnings: list[str] = []
        files = collect_artifacts(package_dir, index, sha_warnings=warnings)
    except (PublishError, ValueError, OSError) as exc:
        raise PackError(f"fabricgate validation failed for {package_dir}: {exc}") from None
    # Older fabricgate releases ignore top-level refs they predate and would push without those files.
    for key in [k for k in files if k.endswith(":manifest")]:
        manifest = yaml.safe_load(files[key])
        prefix = key.removesuffix(":manifest")
        sim = manifest.get("simulation")
        if sim and f"{prefix}:artifact:{sim['file']}" not in files:
            raise PackError(f"this fabricgate leaves out the simulation {sim['file']}; install fabricgate>=0.11.0")
        nb = manifest.get("notebook")
        if nb and f"{prefix}:artifact:{nb['file']}" not in files:
            raise PackError(f"this fabricgate leaves out the notebook {nb['file']}; install fabricgate>=0.12.0")
        ui = manifest.get("ui")
        if ui and f"{prefix}:artifact:{ui['file']}" not in files:
            raise PackError(f"this fabricgate leaves out the ui {ui['file']}; install fabricgate>=0.13.0")
    if warnings:
        raise PackError(f"fabricgate validation produced warnings for {package_dir}: {'; '.join(warnings)}")


def pack_design(
    design_dir: Path,
    *,
    output_root: Path = DIST_DIR,
    only_platforms: set[str] | None = None,
    artifact_dirs: dict[str, Path] | None = None,
    no_build: bool = False,
    no_crosscheck: bool = False,
    nanopynq_python: str = sys.executable,
    verify_fabricgate: bool = True,
) -> Path:
    """Build and assemble dist/<slug>/ for one design, validating before committing the output."""
    spec = load_design_spec(design_dir)
    readme_src = spec.design_dir / "README.md"
    if not readme_src.is_file():
        raise PackError(f"{spec.slug}: missing README.md at {readme_src}")
    try:
        readme_bytes = readme_src.read_bytes()
        readme_bytes.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PackError(f"{spec.slug}: README.md must be valid UTF-8: {exc}") from None

    selected = list(spec.platforms)
    if only_platforms:
        unknown_sel = sorted(only_platforms - {p.platform_id for p in spec.platforms})
        if unknown_sel:
            raise PackError(f"{spec.slug}: unknown --platform selection: {', '.join(unknown_sel)}")
        selected = [p for p in spec.platforms if p.platform_id in only_platforms]

    artifact_dirs = artifact_dirs or {}
    output_root.mkdir(parents=True, exist_ok=True)
    final_dir = output_root / spec.slug
    tmp_dir = Path(tempfile.mkdtemp(prefix=f".{spec.slug}-", dir=output_root))

    try:
        (tmp_dir / "README.md").write_bytes(readme_bytes)
        platform_entries: list[dict[str, Any]] = []
        nanopynq_design_ids: dict[str, str] = {}

        for plat in selected:
            out_plat_dir = tmp_dir / plat.board / plat.runtime
            if plat.build == "nanopynq":
                manifest_bytes, did = _pack_nanopynq_platform(
                    spec,
                    plat,
                    out_plat_dir,
                    no_build=no_build,
                    no_crosscheck=no_crosscheck,
                    nanopynq_python=nanopynq_python,
                )
                nanopynq_design_ids[plat.platform_id] = did
            elif plat.build == "manual":
                if plat.platform_id not in artifact_dirs:
                    raise PackError(
                        f"{spec.slug}: platform {plat.platform_id} uses build='manual'; "
                        f"pass --artifact-dir {plat.platform_id}=<path>"
                    )
                manifest_bytes = _pack_manual_platform(spec, plat, out_plat_dir, artifact_dirs[plat.platform_id])
            else:
                raise PackError(f"{spec.slug}: unsupported build mode {plat.build!r}")

            platform_entries.append(
                {
                    "platform": plat.platform_id,
                    "digest": f"sha256:{_sha256_bytes(manifest_bytes)}",
                }
            )

        if len(set(nanopynq_design_ids.values())) > 1 and not spec.allow_different_design_id:
            pairs = ", ".join(f"{k}={v}" for k, v in sorted(nanopynq_design_ids.items()))
            raise PackError(
                f"{spec.slug}: nanopynq platforms have mismatched design_id ({pairs}). "
                "Align IP/register definitions across boards, or set allow_different_design_id: true in design.yaml."
            )

        index_data: dict[str, Any] = {
            "schema": "fabricgate-index/v1",
            "name": spec.name,
            "version": spec.version,
            "summary": spec.summary,
            "license": spec.license,
        }
        if spec.author:
            index_data["author"] = spec.author
        if spec.repository:
            index_data["repository"] = spec.repository
        if spec.docs:
            index_data["docs"] = spec.docs
        if spec.tags:
            index_data["tags"] = list(spec.tags)
        index_data["platforms"] = platform_entries

        (tmp_dir / "fabricgate-index.yaml").write_bytes(_dump_yaml(index_data))

        if verify_fabricgate:
            verify_with_fabricgate(tmp_dir)

        if final_dir.exists():
            shutil.rmtree(final_dir)
        tmp_dir.rename(final_dir)
        return final_dir
    except BaseException:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise


def _parse_artifact_dirs(values: list[str]) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for item in values:
        pid, sep, raw_path = item.partition("=")
        if not sep or not pid or not raw_path:
            raise PackError(f"Invalid --artifact-dir {item!r}: expected <board/runtime>=<path>")
        if pid in result:
            raise PackError(f"Duplicate --artifact-dir for {pid!r}")
        p = Path(raw_path).resolve()
        if not p.is_dir():
            raise PackError(f"--artifact-dir path is not a directory: {p}")
        result[pid] = p
    return result


def discover_designs(designs_dir: Path = DESIGNS_DIR) -> list[Path]:
    if not designs_dir.is_dir():
        return []
    return sorted(p.parent for p in designs_dir.glob("*/design.yaml"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and assemble multi-platform FabricGate design packages.")
    parser.add_argument("designs", nargs="*", help="Design folder name(s) under designs/ (e.g. pwm crc32)")
    parser.add_argument("--all", action="store_true", help="Pack every design under designs/")
    parser.add_argument(
        "--platform", action="append", default=[], help="Restrict to specific <board/runtime> platform(s)"
    )
    parser.add_argument(
        "--artifact-dir",
        action="append",
        default=[],
        help="Artifact directory for a manual platform (<board/runtime>=<path>). Repeatable.",
    )
    parser.add_argument("--output-root", type=Path, default=DIST_DIR, help="Output root directory (default: dist/)")
    parser.add_argument(
        "--no-build", action="store_true", help="Reuse existing platforms/*/dist/ outputs without rebuilding"
    )
    parser.add_argument("--no-crosscheck", action="store_true", help="Pass --no-crosscheck to nanopynq build")
    parser.add_argument(
        "--skip-manual",
        action="store_true",
        help="When used with --all, skip manual platforms that have no --artifact-dir supplied",
    )
    parser.add_argument(
        "--nanopynq-python",
        default=os.environ.get("NANOPYNQ_PYTHON", sys.executable),
        help="Python interpreter that has nanopynq[build] installed (default: current Python or $NANOPYNQ_PYTHON)",
    )
    parser.add_argument(
        "--skip-fabricgate-check",
        action="store_true",
        help="Skip fabricgate publisher validation (for minimal environments without fabricgate installed)",
    )
    args = parser.parse_args(argv)

    if args.all and args.designs:
        parser.error("Cannot combine --all with explicit design names")
    if not args.all and not args.designs:
        parser.error("Specify one or more design names, or pass --all")

    try:
        artifact_dirs = _parse_artifact_dirs(args.artifact_dir)
        targets = discover_designs() if args.all else [DESIGNS_DIR / name for name in args.designs]
        if not targets:
            raise PackError(f"No designs found under {DESIGNS_DIR}")

        only_platforms = set(args.platform) if args.platform else None
        for design_dir in targets:
            spec = load_design_spec(design_dir)
            effective_platforms = only_platforms
            if args.all and args.skip_manual:
                runnable = {
                    p.platform_id for p in spec.platforms if p.build != "manual" or p.platform_id in artifact_dirs
                }
                if not runnable:
                    print(f"SKIP {spec.name} (manual-only platforms; no --artifact-dir given)")
                    continue
                effective_platforms = runnable if only_platforms is None else (only_platforms & runnable)
                if not effective_platforms:
                    continue

            out_dir = pack_design(
                design_dir,
                output_root=args.output_root,
                only_platforms=effective_platforms,
                artifact_dirs=artifact_dirs,
                no_build=args.no_build,
                no_crosscheck=args.no_crosscheck,
                nanopynq_python=args.nanopynq_python,
                verify_fabricgate=not args.skip_fabricgate_check,
            )
            print(f"OK   {spec.name}:{spec.version} -> {out_dir}")
    except PackError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
