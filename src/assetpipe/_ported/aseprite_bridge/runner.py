from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from PIL import Image, UnidentifiedImageError

from ..errors import PixelPipelineError


class AsepriteError(PixelPipelineError):
    """Aseprite could not be located, invoked, or verified."""


@dataclass(frozen=True)
class AsepriteExecutable:
    path: Path
    source: str


def _pixel_values(image: Image.Image) -> list[Any]:
    values = image.get_flattened_data() if hasattr(image, "get_flattened_data") else image.getdata()
    return list(values)


def find_aseprite(
    configured: str | None = None,
    *,
    environ: dict[str, str] | None = None,
    path_value: str | None = None,
) -> AsepriteExecutable | None:
    env = os.environ if environ is None else environ
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return AsepriteExecutable(candidate.resolve(), "config")
    env_path = env.get("ASEPRITE_PATH")
    if env_path:
        candidate = Path(env_path).expanduser()
        if candidate.is_file():
            return AsepriteExecutable(candidate.resolve(), "ASEPRITE_PATH")
    for name in ("aseprite", "Aseprite.exe", "aseprite.exe"):
        found = shutil.which(name, path=path_value if path_value is not None else env.get("PATH"))
        if found:
            return AsepriteExecutable(Path(found).resolve(), "PATH")
    roots = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Aseprite" / "Aseprite.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Aseprite" / "Aseprite.exe",
        Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Programs" / "Aseprite" / "Aseprite.exe",
    ]
    for candidate in roots:
        if candidate.is_file():
            return AsepriteExecutable(candidate.resolve(), "common_install_location")
    return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run(command: Sequence[str], timeout: int) -> subprocess.CompletedProcess[str]:
    try:
        # Windows 기본 코드 페이지(cp949 등)로 엄격하게 디코딩하면 한글 경로 출력에서 UnicodeDecodeError가 난다.
        return subprocess.run(command, check=False, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AsepriteError(f"Aseprite command failed to launch or timed out: {exc}") from exc


def get_version(executable: AsepriteExecutable, timeout: int = 30) -> str:
    result = _run([str(executable.path), "--version"], timeout)
    if result.returncode != 0:
        raise AsepriteError(f"Aseprite --version exited {result.returncode}: {result.stderr.strip()}")
    return (result.stdout or result.stderr).strip()


def _parse_xy(value: str | None) -> tuple[int, int] | None:
    if value is None:
        return None
    try:
        x, y = (int(part.strip()) for part in value.split(",", maxsplit=1))
    except (TypeError, ValueError) as exc:
        raise AsepriteError("Pivot must be supplied as x,y integers.") from exc
    return x, y


def build_master(
    executable: AsepriteExecutable,
    *,
    source: str | Path,
    frames: Sequence[str | Path],
    output_dir: str | Path,
    project_root: str | Path,
    character_id: str,
    tag_name: str = "static",
    pixel_layer_name: str = "Pixel",
    frame_duration_ms: int = 100,
    pivot: str | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    source_path = Path(source).expanduser().resolve()
    frame_paths = [Path(frame).expanduser().resolve() for frame in frames]
    output = Path(output_dir).expanduser().resolve()
    lua_path = Path(project_root).resolve() / "scripts" / "aseprite" / "build_master.lua"
    if not source_path.is_file():
        raise AsepriteError(f"Source PNG does not exist: {source_path}")
    if not lua_path.is_file():
        raise AsepriteError(f"Aseprite Lua helper is missing: {lua_path}")
    if output.exists():
        raise AsepriteError(f"Aseprite output directory already exists: {output}")
    if not character_id.strip() or not tag_name.strip() or not pixel_layer_name.strip():
        raise AsepriteError("Character ID, tag name and pixel layer name must not be empty.")
    if frame_duration_ms < 1:
        raise AsepriteError("Frame duration must be a positive number of milliseconds.")
    output.mkdir(parents=True)
    master_path = output / "master.aseprite"
    sheet_path = output / "sheet.png"
    sheet_json_path = output / "sheet.json"
    command = [str(executable.path), "--batch", str(source_path)]
    script_params = [
        ("layer_name", pixel_layer_name),
        ("tag_name", tag_name),
        ("frame_duration_ms", str(frame_duration_ms)),
    ]
    for index, frame_path in enumerate(frame_paths, start=2):
        if not frame_path.is_file():
            raise AsepriteError(f"Additional frame PNG does not exist: {frame_path}")
        script_params.append((f"frame_{index}", str(frame_path)))
    pivot_xy = _parse_xy(pivot)
    if pivot_xy is not None:
        script_params.extend((("pivot_x", str(pivot_xy[0])), ("pivot_y", str(pivot_xy[1]))))
    for name, value in script_params:
        command.extend(("--script-param", f"{name}={value}"))
    command.extend(("--script", str(lua_path), "--save-as", str(master_path)))
    build_result = _run(command, timeout)
    if build_result.returncode != 0 or not master_path.is_file():
        raise AsepriteError(
            f"Aseprite master build failed (exit {build_result.returncode}).\n"
            f"stdout: {build_result.stdout.strip()}\nstderr: {build_result.stderr.strip()}"
        )
    layer_result = _run([str(executable.path), "--batch", "--list-layers", str(master_path)], timeout)
    tag_result = _run([str(executable.path), "--batch", "--list-tags", str(master_path)], timeout)
    if layer_result.returncode != 0 or pixel_layer_name not in layer_result.stdout.splitlines():
        raise AsepriteError(f"Aseprite master is missing the required {pixel_layer_name} layer: {layer_result.stdout.strip()}")
    if tag_result.returncode != 0 or tag_name not in tag_result.stdout.splitlines():
        raise AsepriteError(f"Aseprite master is missing tag '{tag_name}': {tag_result.stdout.strip()}")
    slice_result = None
    if pivot_xy is not None:
        slice_result = _run([str(executable.path), "--batch", "--list-slices", str(master_path)], timeout)
        if slice_result.returncode != 0 or "character_pivot" not in slice_result.stdout.splitlines():
            raise AsepriteError(f"Aseprite master is missing the configured character_pivot slice: {slice_result.stdout.strip()}")
    export_command = [
        str(executable.path), "--batch", str(master_path),
        "--sheet", str(sheet_path), "--sheet-type", "horizontal", "--data", str(sheet_json_path),
    ]
    export_result = _run(export_command, timeout)
    if export_result.returncode != 0 or not sheet_path.is_file() or not sheet_json_path.is_file():
        raise AsepriteError(
            f"Aseprite sprite-sheet export failed (exit {export_result.returncode}).\n"
            f"stdout: {export_result.stdout.strip()}\nstderr: {export_result.stderr.strip()}"
        )
    try:
        with Image.open(source_path) as source_image:
            original = source_image.convert("RGBA")
        with Image.open(sheet_path) as exported_image:
            exported = exported_image.convert("RGBA")
        sheet_data = json.loads(sheet_json_path.read_text(encoding="utf-8"))
    except (OSError, UnidentifiedImageError, json.JSONDecodeError) as exc:
        raise AsepriteError(f"Could not decode Aseprite round-trip output: {exc}") from exc
    expected_count = 1 + len(frame_paths)
    if isinstance(sheet_data, dict) and isinstance(sheet_data.get("frames"), (dict, list)):
        exported_frames = list(sheet_data["frames"].values()) if isinstance(sheet_data["frames"], dict) else sheet_data["frames"]
        exported_count = len(exported_frames)
    else:
        raise AsepriteError("Aseprite JSON export did not contain a frames object/list.")
    expected_width = original.width * expected_count
    if exported_count != expected_count or exported.size != (expected_width, original.height):
        raise AsepriteError(
            f"Sprite sheet dimensions/frame count mismatch: got {exported.width}x{exported.height} with {exported_count} frames; "
            f"expected {expected_width}x{original.height} with {expected_count} frames."
        )
    frame_durations = [int(item.get("duration", -1)) for item in exported_frames]
    if any(duration != frame_duration_ms for duration in frame_durations):
        raise AsepriteError(f"Aseprite frame durations do not match the requested {frame_duration_ms}ms: {frame_durations}")
    frame_integrity = []
    for index, source_frame in enumerate([source_path, *frame_paths]):
        try:
            with Image.open(source_frame) as image:
                expected = image.convert("RGBA")
        except (OSError, UnidentifiedImageError) as exc:
            raise AsepriteError(f"Cannot decode source frame '{source_frame}': {exc}") from exc
        x0 = index * original.width
        actual = exported.crop((x0, 0, x0 + original.width, original.height))
        expected_pixels = _pixel_values(expected)
        actual_pixels = _pixel_values(actual)
        diff = sum(1 for left, right in zip(expected_pixels, actual_pixels) if left != right)
        frame_integrity.append({"frame": index + 1, "source": str(source_frame), "changed_pixels": diff, "exact_rgba_match": diff == 0})
    diff = sum(item["changed_pixels"] for item in frame_integrity)
    if diff:
        raise AsepriteError(f"Aseprite round trip changed {diff} pixels across exported frames; expected exact RGBA integrity.")
    version = get_version(executable, timeout=min(timeout, 30))
    report = {
        "schema_version": 1,
        "status": "PASS",
        "aseprite_path": str(executable.path),
        "aseprite_discovery_source": executable.source,
        "aseprite_version": version,
        "character_id": character_id,
        "source_png": str(source_path),
        "source_sha256": _sha256(source_path),
        "source_dimensions": {"width": original.width, "height": original.height},
        "master": str(master_path),
        "master_sha256": _sha256(master_path),
        "layer_names": [pixel_layer_name],
        "tag": {"name": tag_name, "from": 1, "to": expected_count, "direction": "forward"},
        "pivot": {"x": pivot_xy[0], "y": pivot_xy[1]} if pivot_xy is not None else None,
        "frame_duration_ms": frame_duration_ms,
        "frame_durations_ms": frame_durations,
        "frames": expected_count,
        "sprite_sheet": str(sheet_path),
        "sprite_sheet_dimensions": {"width": exported.width, "height": exported.height},
        "json_metadata": str(sheet_json_path),
        "pixel_integrity": {"comparison": "each source PNG vs corresponding exported frame", "changed_pixels": diff, "exact_rgba_match": diff == 0, "frames": frame_integrity},
        "verified_layers": layer_result.stdout.splitlines(),
        "verified_tags": tag_result.stdout.splitlines(),
        "verified_slices": slice_result.stdout.splitlines() if slice_result is not None else [],
        "stdout": {"build": build_result.stdout.strip(), "export": export_result.stdout.strip()},
        "stderr": {"build": build_result.stderr.strip(), "export": export_result.stderr.strip()},
    }
    report_path = output / "aseprite_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def export_static_png(
    executable: AsepriteExecutable,
    master: str | Path,
    destination: str | Path,
    *,
    expected_source: str | Path,
    timeout: int = 120,
) -> dict[str, Any]:
    master_path = Path(master).expanduser().resolve()
    output_path = Path(destination).expanduser().resolve()
    expected_path = Path(expected_source).expanduser().resolve()
    if not master_path.is_file():
        raise AsepriteError(f"Aseprite master does not exist: {master_path}")
    if not expected_path.is_file():
        raise AsepriteError(f"Expected source PNG does not exist: {expected_path}")
    if output_path.exists():
        raise AsepriteError(f"Static export already exists; refusing to overwrite it: {output_path}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result = _run([str(executable.path), "--batch", str(master_path), "--save-as", str(output_path)], timeout)
    if result.returncode != 0 or not output_path.is_file():
        raise AsepriteError(
            f"Aseprite PNG export failed (exit {result.returncode}).\n"
            f"stdout: {result.stdout.strip()}\nstderr: {result.stderr.strip()}"
        )
    try:
        with Image.open(expected_path) as opened:
            expected = opened.convert("RGBA")
        with Image.open(output_path) as opened:
            exported = opened.convert("RGBA")
    except (OSError, UnidentifiedImageError) as exc:
        raise AsepriteError(f"Aseprite export is not a readable PNG: {exc}") from exc
    if exported.size != expected.size:
        raise AsepriteError(f"Aseprite export dimensions changed: expected {expected.size}, got {exported.size}.")
    expected_pixels = _pixel_values(expected)
    exported_pixels = _pixel_values(exported)
    changed = sum(1 for before, after in zip(expected_pixels, exported_pixels) if before != after)
    if changed:
        raise AsepriteError(f"Aseprite static PNG export changed {changed} pixels; exact RGBA match was required.")
    alpha = _pixel_values(exported.getchannel("A"))
    alpha_counts = Counter(alpha)
    return {
        "status": "PASS",
        "master": str(master_path),
        "expected_source": str(expected_path),
        "export_png": str(output_path),
        "sha256": _sha256(output_path),
        "dimensions": [exported.width, exported.height],
        "changed_pixels": changed,
        "exact_rgba_match": True,
        "alpha": {
            "unique_values": sorted(alpha_counts),
            "transparent_pixels": alpha_counts.get(0, 0),
            "opaque_pixels": alpha_counts.get(255, 0),
            "semi_transparent_pixels": sum(value for alpha_value, value in alpha_counts.items() if alpha_value not in (0, 255)),
        },
        "unique_visible_colors": len({pixel[:3] for pixel in _pixel_values(exported) if pixel[3] > 0}),
        "stdout": result.stdout.strip(),
        "stderr": result.stderr.strip(),
    }


def build_game_master_revision(
    executable: AsepriteExecutable,
    *,
    pixel_png: str | Path,
    background_png: str | Path,
    output_dir: str | Path,
    project_root: str | Path,
    character_id: str,
    background_opacity: int = 96,
    timeout: int = 120,
) -> dict[str, Any]:
    pixel_path = Path(pixel_png).expanduser().resolve()
    background_path = Path(background_png).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    script = Path(project_root).resolve() / "scripts" / "aseprite" / "build_game_master.lua"
    for path in (pixel_path, background_path, script):
        if not path.is_file():
            raise AsepriteError(f"Game master input/helper does not exist: {path}")
    if output.exists():
        raise AsepriteError(f"Game master output directory already exists: {output}")
    if not 0 <= background_opacity <= 255:
        raise AsepriteError("background_opacity must be in the range 0..255.")
    output.mkdir(parents=True)
    master = output / f"{character_id}_game_master.aseprite"
    export = output / "GAME_MASTER_EXPORT.png"
    command = [str(executable.path), "--batch", str(pixel_path), "--script-param", "pixel_layer_name=PIXEL_MASTER", "--script-param", "background_layer_name=BACKGROUND_REFERENCE", "--script-param", f"background_path={background_path}", "--script-param", f"background_opacity={background_opacity}", "--script", str(script), "--save-as", str(master)]
    built = _run(command, timeout)
    if built.returncode != 0 or not master.is_file():
        raise AsepriteError(f"Aseprite transparent game master build failed (exit {built.returncode}).\nstdout: {built.stdout.strip()}\nstderr: {built.stderr.strip()}")
    layer_result = _run([str(executable.path), "--batch", "--list-layers", str(master)], timeout)
    all_layer_result = _run([str(executable.path), "--batch", "--all-layers", "--list-layers", str(master)], timeout)
    if layer_result.returncode != 0 or layer_result.stdout.splitlines() != ["PIXEL_MASTER"]:
        raise AsepriteError(f"Game export layer list must contain only PIXEL_MASTER by default: {layer_result.stdout.strip()}")
    if all_layer_result.returncode != 0 or not {"PIXEL_MASTER", "BACKGROUND_REFERENCE"}.issubset(set(all_layer_result.stdout.splitlines())):
        raise AsepriteError(f"Game master revision is missing its background reference layer: {all_layer_result.stdout.strip()}")
    exported = _run([str(executable.path), "--batch", str(master), "--layer", "PIXEL_MASTER", "--save-as", str(export)], timeout)
    if exported.returncode != 0 or not export.is_file():
        raise AsepriteError(f"Could not export PIXEL_MASTER as a game PNG (exit {exported.returncode}).\n{exported.stderr.strip()}")
    try:
        with Image.open(pixel_path) as opened:
            expected = opened.convert("RGBA")
        with Image.open(export) as opened:
            actual = opened.convert("RGBA")
    except (OSError, UnidentifiedImageError) as exc:
        raise AsepriteError(f"Game master export is not a readable PNG: {exc}") from exc
    changed = sum(left != right for left, right in zip(_pixel_values(expected), _pixel_values(actual)))
    if expected.size != actual.size or changed:
        raise AsepriteError(f"PIXEL_MASTER export changed from its transparent source ({changed} pixel channels).")
    return {
        "status": "PASS",
        "master": str(master),
        "master_sha256": _sha256(master),
        "pixel_source": str(pixel_path),
        "background_reference_source": str(background_path),
        "export": str(export),
        "dimensions": [actual.width, actual.height],
        "layer_names": all_layer_result.stdout.splitlines(),
        "default_visible_layers": layer_result.stdout.splitlines(),
        "game_export_layer": "PIXEL_MASTER",
        "background_reference_visibility": "hidden by default; excluded by explicit PIXEL_MASTER export",
        "pixel_integrity": {"changed_pixels": changed, "exact_rgba_match": changed == 0},
        "background_reference_opacity": background_opacity,
        "aseprite_version": get_version(executable, timeout=min(timeout, 30)),
    }
