"""Tests for scripts/pack.py and static validation of all designs under designs/."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import pack  # noqa: E402


def _make_fake_nanopynq_design(
    tmp_path: Path,
    *,
    design_id_9k: str = "0x12345678",
    design_id_20k: str = "0x12345678",
    allow_diff: bool = False,
) -> Path:
    design_dir = tmp_path / "demo"
    for board, did in (("tangnano9k", design_id_9k), ("tangnano20k", design_id_20k)):
        pdir = design_dir / "platforms" / f"{board}-nanopynq" / "dist"
        pdir.mkdir(parents=True)
        fs_bytes = f"// bitstream for {board}\n".encode()
        (pdir / "demo.fs").write_bytes(fs_bytes)
        npq = {
            "format": "nanopynq-design/2",
            "board": board,
            "bitstream": {
                "file": "demo.fs",
                "sha256": hashlib.sha256(fs_bytes).hexdigest(),
                "family": "gw1n" if board == "tangnano9k" else "gw2a",
            },
            "link": {"kind": "uart", "baudrate": 115200, "usb_vid": "0x0403", "usb_pid": "0x6010"},
            "design_id": did,
            "ips": {
                "sys": {
                    "base": "0x0",
                    "type": "nanopynq:sysinfo:1.1",
                    "registers": {
                        "id": {"offset": "0x0", "width": 32, "access": "ro"},
                        "version": {"offset": "0x4", "width": 32, "access": "ro"},
                        "design_id": {"offset": "0xc", "width": 32, "access": "ro"},
                    },
                }
            },
        }
        (pdir / "demo.npq").write_text(json.dumps(npq), encoding="utf-8")
        (pdir / "build.json").write_text(
            json.dumps({"tools": {"yowasp-yosys": "0.70.0.0.post1259", "Apycula": "0.32"}}),
            encoding="utf-8",
        )

    cfg = {
        "name": "fabricgate/demo",
        "version": "1.0.0",
        "summary": "Demo multi-platform design",
        "license": "MIT",
        "author": "FabricGate Project",
        "repository": "https://github.com/fabricgate/fabricgate-examples/tree/main/designs/demo",
        "tags": ["nanopynq", "demo"],
        "allow_different_design_id": allow_diff,
        "platforms": [
            {
                "id": "tangnano9k/nanopynq",
                "source": "platforms/tangnano9k-nanopynq",
                "build": "nanopynq",
                "device_family": "gw1n-9c",
            },
            {
                "id": "tangnano20k/nanopynq",
                "source": "platforms/tangnano20k-nanopynq",
                "build": "nanopynq",
                "device_family": "gw2a-18c",
            },
        ],
    }
    (design_dir / "design.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    (design_dir / "README.md").write_text("# Demo\n\nA multi-platform demo.\n", encoding="utf-8")
    return design_dir


def test_pack_multiplatform_nanopynq_no_build(tmp_path: Path) -> None:
    design_dir = _make_fake_nanopynq_design(tmp_path)
    out_root = tmp_path / "out"

    out = pack.pack_design(design_dir, output_root=out_root, no_build=True, verify_fabricgate=False)

    assert (out / "README.md").read_text(encoding="utf-8").startswith("# Demo")
    index = yaml.safe_load((out / "fabricgate-index.yaml").read_text(encoding="utf-8"))
    assert index["name"] == "fabricgate/demo"
    assert index["version"] == "1.0.0"
    assert [p["platform"] for p in index["platforms"]] == ["tangnano9k/nanopynq", "tangnano20k/nanopynq"]

    for entry in index["platforms"]:
        board, runtime = entry["platform"].split("/")
        manifest_path = out / board / runtime / "manifest.yaml"
        assert entry["digest"] == f"sha256:{hashlib.sha256(manifest_path.read_bytes()).hexdigest()}"
        manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
        assert manifest["design_ref"] == "fabricgate/demo:1.0.0"
        assert manifest["tool_requirements"] == [
            {"tool": "yosys", "min_version": "0.70.0"},
            {"tool": "apicula", "min_version": "0.32"},
        ]


def _opt_into_simulation(design_dir: Path, wasm: bytes | None, *, sha256: str | None = None) -> None:
    """Mark the 9K platform `simulation: true`; with *wasm*, add it to that platform's dist/ and build.json."""
    cfg_path = design_dir / "design.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["platforms"][0]["simulation"] = True
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    if wasm is None:
        return
    dist = design_dir / "platforms" / "tangnano9k-nanopynq" / "dist"
    (dist / "demo.wasm").write_bytes(wasm)
    record = json.loads((dist / "build.json").read_text(encoding="utf-8"))
    record["simulation"] = {"file": "demo.wasm", "sha256": sha256 or hashlib.sha256(wasm).hexdigest(), "abi": 1}
    (dist / "build.json").write_text(json.dumps(record), encoding="utf-8")


def test_pack_ships_the_simulation_of_a_platform_that_opts_in(tmp_path: Path) -> None:
    design_dir = _make_fake_nanopynq_design(tmp_path)
    wasm = b"\0asm\x01\0\0\0"
    _opt_into_simulation(design_dir, wasm)

    # With fabricgate's own checks: they take the simulation as one of the platform's files.
    out = pack.pack_design(design_dir, output_root=tmp_path / "out", no_build=True)

    plat = out / "tangnano9k" / "nanopynq"
    assert (plat / "demo.wasm").read_bytes() == wasm
    manifest = yaml.safe_load((plat / "manifest.yaml").read_text(encoding="utf-8"))
    assert manifest["simulation"] == {"file": "demo.wasm", "sha256": hashlib.sha256(wasm).hexdigest()}
    # The platform that did not opt in has none.
    other = yaml.safe_load((out / "tangnano20k" / "nanopynq" / "manifest.yaml").read_text(encoding="utf-8"))
    assert "simulation" not in other
    assert not list((out / "tangnano20k" / "nanopynq").glob("*.wasm"))


def test_pack_refuses_a_missing_or_changed_simulation(tmp_path: Path) -> None:
    design_dir = _make_fake_nanopynq_design(tmp_path)
    _opt_into_simulation(design_dir, None)
    with pytest.raises(pack.PackError, match="records no simulation"):
        pack.pack_design(design_dir, output_root=tmp_path / "out", no_build=True, verify_fabricgate=False)

    _opt_into_simulation(design_dir, b"\0asm", sha256="0" * 64)
    with pytest.raises(pack.PackError, match="!= build"):
        pack.pack_design(design_dir, output_root=tmp_path / "out", no_build=True, verify_fabricgate=False)


def test_simulation_is_for_nanopynq_builds_only(tmp_path: Path) -> None:
    design_dir = _make_fake_nanopynq_design(tmp_path)
    cfg_path = design_dir / "design.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["platforms"][0] |= {"build": "manual", "simulation": True}
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    with pytest.raises(pack.PackError, match="simulation requires build 'nanopynq'"):
        pack.load_design_spec(design_dir)


def _opt_into_notebook(design_dir: Path, relpath: str = "demo.ipynb", content: bytes | None = None) -> None:
    cfg_path = design_dir / "design.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["platforms"][0]["notebook"] = relpath
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    if content is not None:
        nb_path = design_dir / relpath
        nb_path.parent.mkdir(parents=True, exist_ok=True)
        nb_path.write_bytes(content)


def test_pack_ships_the_notebook_of_a_platform_that_opts_in(tmp_path: Path) -> None:
    design_dir = _make_fake_nanopynq_design(tmp_path)
    nb = b'{"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": []}'
    _opt_into_notebook(design_dir, "notebooks/demo.ipynb", nb)

    # With fabricgate's own checks: fabricgate>=0.12.0 takes the notebook as one of the platform's files.
    out = pack.pack_design(design_dir, output_root=tmp_path / "out", no_build=True)

    plat = out / "tangnano9k" / "nanopynq"
    assert (plat / "demo.ipynb").read_bytes() == nb
    manifest = yaml.safe_load((plat / "manifest.yaml").read_text(encoding="utf-8"))
    assert manifest["notebook"] == {"file": "demo.ipynb", "sha256": hashlib.sha256(nb).hexdigest()}
    assert "notebook" not in manifest["artifacts"]
    other = yaml.safe_load((out / "tangnano20k" / "nanopynq" / "manifest.yaml").read_text(encoding="utf-8"))
    assert "notebook" not in other
    assert not list((out / "tangnano20k" / "nanopynq").glob("*.ipynb"))


def test_verify_with_fabricgate_catches_dropped_notebook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    design_dir = _make_fake_nanopynq_design(tmp_path)
    nb = b'{"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": []}'
    _opt_into_notebook(design_dir, "demo.ipynb", nb)
    out = pack.pack_design(design_dir, output_root=tmp_path / "out", no_build=True, verify_fabricgate=False)

    # Simulate an older fabricgate that ignores `notebook` and omits it from collected artifacts.
    from fabricgate.client import publisher

    real_collect = publisher.collect_artifacts

    def _collect_without_notebook(*args: object, **kwargs: object) -> dict[str, bytes]:
        files = real_collect(*args, **kwargs)  # type: ignore[arg-type]
        return {k: v for k, v in files.items() if not k.endswith(":artifact:demo.ipynb")}

    monkeypatch.setattr(publisher, "collect_artifacts", _collect_without_notebook)
    with pytest.raises(pack.PackError, match=r"leaves out the notebook demo\.ipynb"):
        pack.verify_with_fabricgate(out)


def test_pack_refuses_invalid_notebook_specs(tmp_path: Path) -> None:
    design_dir = _make_fake_nanopynq_design(tmp_path)
    _opt_into_notebook(design_dir, "demo.py", b"print(1)")
    with pytest.raises(pack.PackError, match="notebook filename must match"):
        pack.load_design_spec(design_dir)

    _opt_into_notebook(design_dir, ".ipynb", b"{}")
    with pytest.raises(pack.PackError, match="notebook filename must match"):
        pack.load_design_spec(design_dir)

    _opt_into_notebook(design_dir, "missing.ipynb", None)
    with pytest.raises(pack.PackError, match="file not found inside design"):
        pack.load_design_spec(design_dir)

    outside = tmp_path / "outside.ipynb"
    outside.write_bytes(b"{}")
    _opt_into_notebook(design_dir, "../outside.ipynb", None)
    with pytest.raises(pack.PackError, match="file not found inside design"):
        pack.load_design_spec(design_dir)

    link = design_dir / "link.ipynb"
    link.symlink_to(outside)
    _opt_into_notebook(design_dir, "link.ipynb", None)
    with pytest.raises(pack.PackError, match="must not be a symlink"):
        pack.load_design_spec(design_dir)

    ext_dir = tmp_path / "ext"
    ext_dir.mkdir()
    (ext_dir / "escape.ipynb").write_bytes(b"{}")
    (design_dir / "ext_link").symlink_to(ext_dir)
    _opt_into_notebook(design_dir, "ext_link/escape.ipynb", None)
    with pytest.raises(pack.PackError, match="file not found inside design"):
        pack.load_design_spec(design_dir)

    cfg_path = design_dir / "design.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["platforms"][0] |= {"build": "manual", "notebook": "demo.ipynb"}
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    with pytest.raises(pack.PackError, match="notebook requires build 'nanopynq'"):
        pack.load_design_spec(design_dir)


def test_pack_rejects_mismatched_design_id_by_default(tmp_path: Path) -> None:
    design_dir = _make_fake_nanopynq_design(tmp_path, design_id_9k="0x11111111", design_id_20k="0x22222222")
    with pytest.raises(pack.PackError, match="mismatched design_id"):
        pack.pack_design(design_dir, output_root=tmp_path / "out", no_build=True, verify_fabricgate=False)


def test_pack_allows_mismatched_design_id_when_opted_in(tmp_path: Path) -> None:
    design_dir = _make_fake_nanopynq_design(
        tmp_path, design_id_9k="0x11111111", design_id_20k="0x22222222", allow_diff=True
    )
    out = pack.pack_design(design_dir, output_root=tmp_path / "out", no_build=True, verify_fabricgate=False)
    assert (out / "fabricgate-index.yaml").is_file()


def test_pack_manual_platform_updates_design_ref_and_checks_sha(tmp_path: Path) -> None:
    design_dir = tmp_path / "blink"
    (design_dir / "platforms" / "shrike-lite-programmer").mkdir(parents=True)
    cfg = {
        "name": "fabricgate/blink",
        "version": "1.1.0",
        "summary": "Blink LED example",
        "license": "MIT",
        "platforms": [
            {
                "id": "shrike-lite/programmer",
                "source": "platforms/shrike-lite-programmer",
                "build": "manual",
            }
        ],
    }
    (design_dir / "design.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    (design_dir / "README.md").write_text("# Blink\n", encoding="utf-8")

    art_dir = tmp_path / "manual-in"
    art_dir.mkdir()
    bit_bytes = b"\x00\x01\x02\x03"
    (art_dir / "blink.bin").write_bytes(bit_bytes)
    (art_dir / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "schema": "fabricgate-platform/v1",
                "runtime": "programmer",
                "board": "shrike-lite",
                "design_ref": "fabricgate/blink:1.0.0",
                "artifacts": {"bitstream": {"file": "blink.bin", "sha256": "a" * 64}},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    out = pack.pack_design(
        design_dir,
        output_root=tmp_path / "out",
        artifact_dirs={"shrike-lite/programmer": art_dir},
        verify_fabricgate=False,
    )
    manifest = yaml.safe_load((out / "shrike-lite" / "programmer" / "manifest.yaml").read_text(encoding="utf-8"))
    assert manifest["design_ref"] == "fabricgate/blink:1.1.0"
    assert manifest["artifacts"]["bitstream"]["sha256"] == hashlib.sha256(bit_bytes).hexdigest()


def test_pack_repo_blink_from_its_manifest_template(tmp_path: Path) -> None:
    from fabricgate.models.platform_manifest import ProgrammerManifest, parse_platform_manifest

    template = pack.DESIGNS_DIR / "blink" / "platforms" / "shrike-lite-programmer" / "manifest.yaml"
    art_dir = tmp_path / "artifacts"
    art_dir.mkdir()
    (art_dir / "manifest.yaml").write_bytes(template.read_bytes())
    bit_bytes = b"dummy ForgeFPGA bitstream"
    (art_dir / "blink.bin").write_bytes(bit_bytes)
    out_root = tmp_path / "dist"

    # Through the CLI, with fabricgate's own publisher checks.
    argv = ["blink", "--artifact-dir", f"shrike-lite/programmer={art_dir}", "--output-root", str(out_root)]
    assert pack.main(argv) == 0

    out = out_root / "blink"
    plat = out / "shrike-lite" / "programmer"
    assert (plat / "blink.bin").read_bytes() == bit_bytes
    manifest_bytes = (plat / "manifest.yaml").read_bytes()
    index = yaml.safe_load((out / "fabricgate-index.yaml").read_text(encoding="utf-8"))
    assert index["name"] == "fabricgate/blink"
    assert index["platforms"] == [
        {"platform": "shrike-lite/programmer", "digest": f"sha256:{hashlib.sha256(manifest_bytes).hexdigest()}"}
    ]

    manifest = parse_platform_manifest(manifest_bytes.decode("utf-8"))
    assert isinstance(manifest, ProgrammerManifest)
    assert manifest.design_ref == "fabricgate/blink:1.0.0"
    assert manifest.device_family == "slg47910"
    assert manifest.artifacts.bitstream.file == "blink.bin"
    assert manifest.artifacts.bitstream.sha256 == hashlib.sha256(bit_bytes).hexdigest()
    # The models ignore unknown fields, so look for them here.
    raw = yaml.safe_load(manifest_bytes)
    assert set(raw) <= {f.alias or name for name, f in ProgrammerManifest.model_fields.items()}
    assert set(raw["artifacts"]) == {"bitstream"}


def test_all_repo_designs_have_valid_specs_and_readmes() -> None:
    designs = pack.discover_designs()
    assert len(designs) >= 5
    for d in designs:
        spec = pack.load_design_spec(d)
        assert spec.name == f"fabricgate/{d.name}"
        assert spec.repository == f"https://github.com/fabricgate/fabricgate-examples/tree/main/designs/{d.name}"
        readme = (d / "README.md").read_text(encoding="utf-8")
        assert readme.startswith("# ")
        # Board-agnostic naming: design slug should not contain board names.
        for board_word in ("tangnano", "tangmega", "pynq-z", "zcu", "ebaz", "te0802", "shrike"):
            assert board_word not in d.name
        # Every opted-in declarative UI must parse cleanly with fabricgate>=0.13.0.
        from fabricgate.models.declarative_ui import parse_declarative_ui_bytes

        for plat in spec.platforms:
            if plat.ui is not None:
                parse_declarative_ui_bytes(plat.ui.read_bytes())


def test_pack_nanopynq_platform_ui_validation_and_copy(tmp_path: Path) -> None:
    design_dir = tmp_path / "demo"
    plat_src = design_dir / "platforms" / "tangnano9k-nanopynq"
    (plat_src / "dist").mkdir(parents=True)
    ui_bytes = (
        b'{"format":"fabricgate-ui/v1","panels":[{"id":"p","title":"P",'
        b'"widgets":[{"id":"w","type":"toggle","label":"Run","target":"ip.ctrl"}]}]}'
    )
    (design_dir / "demo.fgui.json").write_bytes(ui_bytes)
    (design_dir / "README.md").write_text("# Demo\n", encoding="utf-8")
    cfg: dict[str, object] = {
        "name": "fabricgate/demo",
        "version": "1.0.0",
        "summary": "Demo",
        "license": "MIT",
        "platforms": [
            {
                "id": "tangnano9k/nanopynq",
                "source": "platforms/tangnano9k-nanopynq",
                "build": "nanopynq",
                "ui": "demo.fgui.json",
            }
        ],
    }
    plat_cfg: dict[str, object] = cfg["platforms"][0]  # type: ignore[index]
    (design_dir / "design.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    spec = pack.load_design_spec(design_dir)
    assert spec.platforms[0].ui == (design_dir / "demo.fgui.json").resolve()

    # Copy helper emits exact sha256 and copies file
    out_plat = tmp_path / "out_plat"
    out_plat.mkdir()
    entry = pack._copy_ui(spec.platforms[0], out_plat)
    assert entry == {"file": "demo.fgui.json", "sha256": hashlib.sha256(ui_bytes).hexdigest()}
    assert (out_plat / "demo.fgui.json").read_bytes() == ui_bytes

    # Uppercase suffix rejected
    plat_cfg["ui"] = "demo.FGUI.JSON"
    (design_dir / "demo.FGUI.JSON").write_bytes(ui_bytes)
    (design_dir / "design.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    with pytest.raises(pack.PackError, match="ui filename must match"):
        pack.load_design_spec(design_dir)

    # Oversized file rejected
    plat_cfg["ui"] = "big.fgui.json"
    (design_dir / "big.fgui.json").write_bytes(b" " * (pack.UI_MAX_BYTES + 1))
    (design_dir / "design.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    with pytest.raises(pack.PackError, match="exceeds"):
        pack.load_design_spec(design_dir)

    # Symlink rejected
    link = design_dir / "link.fgui.json"
    link.symlink_to(design_dir / "demo.fgui.json")
    plat_cfg["ui"] = "link.fgui.json"
    (design_dir / "design.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    with pytest.raises(pack.PackError, match="symlink"):
        pack.load_design_spec(design_dir)
