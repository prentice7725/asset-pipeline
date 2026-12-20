from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from assetpipe._ported.aseprite_bridge.runner import build_game_master_revision, build_master, export_static_png, find_aseprite

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "tests" / "assets"


def test_executable_discovery_uses_config_then_environment_then_path(tmp_path):
    configured = tmp_path / "configured.exe"
    env_path = tmp_path / "env.exe"
    path_dir = tmp_path / "bin"
    path_dir.mkdir()
    path_exe = path_dir / "Aseprite.exe"
    for path in (configured, env_path, path_exe):
        path.write_bytes(b"fixture")
        path.chmod(0o755)  # POSIX의 shutil.which는 실행 권한이 있는 파일만 찾는다.

    assert find_aseprite(str(configured), environ={"ASEPRITE_PATH": str(env_path)}, path_value=str(path_dir)).path == configured.resolve()
    assert find_aseprite(None, environ={"ASEPRITE_PATH": str(env_path)}, path_value=str(path_dir)).path == env_path.resolve()
    assert find_aseprite(None, environ={}, path_value=str(path_dir)).path == path_exe.resolve()


def test_real_aseprite_single_frame_round_trip(tmp_path):
    executable = find_aseprite()
    if executable is None:
        pytest.skip("Aseprite is not installed; real integration is unavailable.")
    report = build_master(
        executable,
        source=ASSETS / "true_pixel_art.png",
        frames=[],
        output_dir=tmp_path / "single",
        project_root=ROOT,
        character_id="test_character",
        tag_name="static",
        pivot="32,60",
    )

    assert report["status"] == "PASS"
    assert report["frames"] == 1
    assert report["pixel_integrity"]["exact_rgba_match"] is True
    assert report["pixel_integrity"]["changed_pixels"] == 0
    assert report["verified_layers"] == ["Pixel"]
    assert report["verified_tags"] == ["static"]
    assert report["verified_slices"] == ["character_pivot"]
    assert report["frame_durations_ms"] == [100]
    export_report = export_static_png(
        executable,
        report["master"],
        tmp_path / "export.png",
        expected_source=ASSETS / "true_pixel_art.png",
    )
    assert export_report["exact_rgba_match"] is True
    assert export_report["changed_pixels"] == 0
    assert export_report["dimensions"] == [64, 64]


def test_real_aseprite_adds_frames_and_exports_json_metadata(tmp_path):
    executable = find_aseprite()
    if executable is None:
        pytest.skip("Aseprite is not installed; real integration is unavailable.")
    report = build_master(
        executable,
        source=ASSETS / "true_pixel_art.png",
        frames=[ASSETS / "downscaled_illustration.png"],
        output_dir=tmp_path / "animated",
        project_root=ROOT,
        character_id="test_character",
        tag_name="walk",
        frame_duration_ms=120,
    )

    assert report["status"] == "PASS"
    assert report["frames"] == 2
    assert report["sprite_sheet_dimensions"] == {"width": 128, "height": 64}
    assert report["verified_layers"] == ["Pixel"]
    assert report["verified_tags"] == ["walk"]
    assert report["frame_durations_ms"] == [120, 120]
    assert report["pixel_integrity"]["exact_rgba_match"] is True
    assert [frame["changed_pixels"] for frame in report["pixel_integrity"]["frames"]] == [0, 0]


def test_real_aseprite_supports_phase6_pixel_master_layer_name(tmp_path):
    executable = find_aseprite()
    if executable is None:
        pytest.skip("Aseprite is not installed; real integration is unavailable.")
    report = build_master(
        executable,
        source=ASSETS / "true_pixel_art.png",
        frames=[],
        output_dir=tmp_path / "phase6",
        project_root=ROOT,
        character_id="test_character",
        tag_name="static",
        pixel_layer_name="PIXEL_MASTER",
    )

    assert report["layer_names"] == ["PIXEL_MASTER"]
    assert report["verified_layers"] == ["PIXEL_MASTER"]
    assert report["pixel_integrity"]["exact_rgba_match"] is True


def test_real_aseprite_builds_transparent_game_master_with_reference_layer(tmp_path):
    executable = find_aseprite()
    if executable is None:
        pytest.skip("Aseprite is not installed; real integration is unavailable.")
    pixel = Image.new("RGBA", (160, 160), (255, 253, 240, 0))
    ImageDraw.Draw(pixel).rectangle((58, 20, 101, 139), fill=(185, 60, 35, 255))
    pixel_path = tmp_path / "game_master.png"
    pixel.save(pixel_path)
    background = Image.new("RGBA", (160, 160), (255, 253, 240, 255))
    ImageDraw.Draw(background).rectangle((58, 20, 101, 139), fill=(185, 60, 35, 255))
    background_path = tmp_path / "background_reference.png"
    background.save(background_path)
    game_master = build_game_master_revision(
        executable,
        pixel_png=pixel_path,
        background_png=background_path,
        output_dir=tmp_path / "static_revision",
        project_root=ROOT,
        character_id="test_character",
    )
    assert game_master["status"] == "PASS"
    assert game_master["default_visible_layers"] == ["PIXEL_MASTER"]
    assert {"PIXEL_MASTER", "BACKGROUND_REFERENCE"}.issubset(set(game_master["layer_names"]))
    assert game_master["pixel_integrity"]["exact_rgba_match"] is True


@pytest.mark.skipif(__import__("os").name == "nt", reason="POSIX shell launcher fixture")
def test_non_utf8_or_korean_output_never_escapes_as_decode_error(tmp_path):
    # 한글 경로나 깨진 바이트가 출력에 섞여도 Aseprite 단계가 UnicodeDecodeError로 죽지 않아야 한다.
    import sys
    from assetpipe._ported.aseprite_bridge.runner import AsepriteExecutable, get_version
    script = tmp_path / "fake_aseprite.py"
    script.write_text("import sys\nsys.stdout.buffer.write('Aseprite 1.3 C:/사용자/'.encode('utf-8') + b'\\xff\\n')\n", encoding="utf-8")
    launcher = tmp_path / "aseprite"
    launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
    launcher.chmod(0o755)
    version = get_version(AsepriteExecutable(launcher, "test"))
    assert version.startswith("Aseprite 1.3 C:/사용자/") and "\ufffd" in version
