from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import secrets
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence
from uuid import uuid4

from ..config import PipelineConfig
from ..errors import ConfigurationError, ExternalServiceError
from .client import ComfyClient
from .workflow_loader import Workflow, load_workflow

logger = logging.getLogger(__name__)


def _prepare_upload_image(path: Path, upload_dir: Path, slot_name: str) -> tuple[Path, str | None]:
    """Composite transparent references onto solid white before ComfyUI LoadImage strips alpha.

    Returns the file to upload and, when it was flattened, the SHA-256 of that flattened copy."""
    from PIL import Image

    if path.suffix.lower() == ".glb":  # a 3D model input is uploaded as it is
        return path, None
    with Image.open(path) as opened:
        # RGBA/LA carry an alpha band; palette and RGB images may carry a tRNS transparent colour instead.
        if "A" not in opened.getbands() and "transparency" not in opened.info:
            return path, None
        rgba = opened.convert("RGBA")
    alpha_min, _ = rgba.getchannel("A").getextrema()
    if alpha_min >= 255:
        return path, None
    flattened = Image.alpha_composite(Image.new("RGBA", rgba.size, (255, 255, 255, 255)), rgba).convert("RGB")
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / f"{slot_name}_{path.stem}_whitebg.png"
    flattened.save(dest)
    return dest, hashlib.sha256(dest.read_bytes()).hexdigest()


def _slot_images(workflow: Workflow, images: Sequence[Any] | Mapping[str, Any]) -> dict[str, Any]:
    """Map extra reference images to the workflow's slots: a list fills them in order, a mapping by slot name."""
    names = [slot["binding"] for slot in workflow.reference_slots]
    if len(images) > len(names):
        raise ConfigurationError(f"Workflow '{workflow.name}' accepts at most {len(names)} extra reference image(s).")
    if not isinstance(images, Mapping):
        return dict(zip(names, images))
    if set(images) - set(names):
        raise ConfigurationError(f"Workflow '{workflow.name}' has no reference slot named {sorted(set(images) - set(names))}.")
    return {name: images[name] for name in names if name in images}


def patch_workflow(
    workflow: Workflow,
    *,
    prompt: str,
    seed: int,
    negative_prompt: str = "",
    input_image: str | None = None,
    filename_prefix: str | None = None,
    lora_strength: float | None = None,
    workflow_inputs: Mapping[str, Any] | None = None,
    reference_images: Sequence[str] | Mapping[str, str] = (),
) -> dict[str, Any]:
    graph = copy.deepcopy(workflow.api_prompt)
    filled = _slot_images(workflow, reference_images)
    slot_names = {slot["binding"] for slot in workflow.reference_slots}
    if slot_names & set(workflow_inputs or {}):
        raise ConfigurationError("Reference slots are filled only from reference_images.")
    values: dict[str, Any] = {
        "prompt": prompt if workflow.prompt_input else None,
        "negative_prompt": negative_prompt,
        "seed": seed,
        "input_image": input_image,
        "filename_prefix": filename_prefix,
        "lora_strength": lora_strength,
    }
    override_names = set(workflow_inputs or {})
    values.update(workflow_inputs or {})
    values.update(filled)
    for name, value in values.items():
        binding = workflow.bindings.get(name)
        if value is None:
            if binding is not None and binding.get("required"):
                raise ConfigurationError(f"Workflow '{workflow.name}' requires a value for '{name}'.")
            continue
        if name in {"lora_strength", "cfg"} and not math.isfinite(float(value)):
            raise ConfigurationError(f"Workflow input '{name}' must be a finite number.")
        if name in {"width", "height", "steps"} and int(value) <= 0:
            raise ConfigurationError(f"Workflow input '{name}' must be greater than zero.")
        if binding is None:
            if name in {"prompt", "seed"}:
                raise ConfigurationError(f"Workflow '{workflow.name}' is missing its required '{name}' binding.")
            if name == "lora_strength":
                raise ConfigurationError(f"Workflow '{workflow.name}' does not declare a 'lora_strength' binding.")
            if name == "input_image":
                raise ConfigurationError(
                    f"Workflow '{workflow.name}' does not accept an input image; choose one that declares input_image."
                )
            if name in override_names:
                raise ConfigurationError(f"Workflow '{workflow.name}' does not declare a '{name}' binding.")
            continue
        graph[binding["node"]]["inputs"][binding["input"]] = value
    for name, binding in workflow.bindings.items():
        if binding.get("required") and name not in values:
            raise ConfigurationError(f"Workflow '{workflow.name}' requires a value for '{name}'.")
    # Empty slots leave the graph; the loader checked that nothing else still links into them.
    for slot in workflow.reference_slots:
        if slot["binding"] in filled:
            continue
        for node_id in slot["nodes"]:
            graph.pop(node_id, None)
        for target in slot["detach"]:
            graph[target["node"]]["inputs"].pop(target["input"], None)
    return graph


def _write_json(path: Path, value: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _setting(config: PipelineConfig, key: str, default: Any) -> Any:
    return config.section("comfyui").get(key, default)


def run_workflow(
    config: PipelineConfig,
    *,
    workflow_name: str,
    prompt: str,
    seed: int | None = None,
    negative_prompt: str = "",
    input_image: Path | None = None,
    output_dir: Path | None = None,
    filename_prefix: str | None = None,
    lora_strength: float | None = None,
    workflow_inputs: Mapping[str, Any] | None = None,
    reference_images: Sequence[Path] | Mapping[str, Path] = (),
) -> list[Path]:
    chosen_seed = secrets.randbits(32) if seed is None else seed
    if chosen_seed < 0 or chosen_seed > 18_446_744_073_709_551_615:
        raise ConfigurationError("Seed must be an unsigned 64-bit integer.")

    workflow = load_workflow(workflow_name, config.root / "config" / "workflows")
    if workflow.prompt_input and not prompt.strip():
        raise ConfigurationError("Prompt must not be empty.")
    client = ComfyClient(
        str(_setting(config, "base_url", "http://127.0.0.1:8188")),
        request_timeout=float(_setting(config, "request_timeout_seconds", 30)),
        execution_timeout=float(_setting(config, "execution_timeout_seconds", 1800)),
        poll_interval=float(_setting(config, "poll_interval_seconds", 1)),
    )
    stats = client.check_connection()
    comfy_version = stats.get("system", {}).get("comfyui_version")
    logger.info("Connected to ComfyUI%s.", f" {comfy_version}" if comfy_version else "")

    # 지정된 출력 폴더 충돌은 큐에 넣기 전에 확인한다. 큐 등록 뒤에 실패하면 추적되지 않는 작업이 서버에 남는다.
    if output_dir is not None:
        output_dir = Path(output_dir).expanduser().resolve()
        output_dir.mkdir(parents=True, exist_ok=False)
    reserved_dir = output_dir
    upload_dir = (output_dir / "_comfy_upload") if output_dir is not None else Path(tempfile.mkdtemp(prefix="comfy_upload_"))
    try:
        input_image_sha256 = hashlib.sha256(input_image.read_bytes()).hexdigest() if input_image else None
        if reference_images and input_image is None:
            raise ConfigurationError("Extra reference images need an input image to edit.")
        slot_images = _slot_images(workflow, reference_images)
        references = [{"order": index, "role": "reference", "slot": slot, "path": str(Path(path).resolve()),
                       "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest()}
                      for index, (slot, path) in enumerate(slot_images.items(), start=1)]
        input_flattened_sha256 = None
        if input_image:
            prepared_input, input_flattened_sha256 = _prepare_upload_image(Path(input_image), upload_dir, "source")
            uploaded_image = client.upload_image(prepared_input)
        else:
            uploaded_image = None
        for row, path in zip(references, slot_images.values()):
            prepared_ref, ref_flattened_sha256 = _prepare_upload_image(Path(path), upload_dir, f"ref{row['order']}")
            row["uploaded"] = client.upload_image(prepared_ref)
            if ref_flattened_sha256:
                row["flattened_white_bg"] = True
                row["flattened_sha256"] = ref_flattened_sha256
        api_prompt = patch_workflow(
            workflow,
            prompt=prompt,
            seed=chosen_seed,
            negative_prompt=negative_prompt,
            input_image=uploaded_image,
            filename_prefix=filename_prefix or f"pixelpipe/{workflow_name}",
            lora_strength=lora_strength,
            workflow_inputs=workflow_inputs,
            reference_images={row["slot"]: row["uploaded"] for row in references},
        )
        client_id = str(uuid4())
        prompt_id = client.queue_prompt(api_prompt, client_id)
    except BaseException:
        if output_dir is None:
            shutil.rmtree(upload_dir, ignore_errors=True)
        # 큐 등록 전 실패면 방금 만든 빈 폴더를 지워 같은 경로로 다시 실행할 수 있게 한다.
        if reserved_dir is not None:
            shutil.rmtree(reserved_dir / "_comfy_upload", ignore_errors=True)
            if not any(reserved_dir.iterdir()):
                reserved_dir.rmdir()
        raise
    if output_dir is None:
        shutil.rmtree(upload_dir, ignore_errors=True)

    if output_dir is None:
        output_dir = (config.path_for("workspace", "intermediate") / f"comfy_{prompt_id}").expanduser().resolve()
        output_dir.mkdir(parents=True, exist_ok=False)
    metadata: dict[str, Any] = {
        "status": "RUNNING",
        "workflow": workflow.name,
        "workflow_path": str(workflow.path),
        "workflow_sha256": workflow.sha256,
        "workflow_version": workflow.version,
        "models": workflow.models or {},
        "generation_parameters": {
            **(workflow.defaults or {}),
            **{name: value for name, value in (workflow_inputs or {}).items() if value is not None},
            "seed": chosen_seed,
            "lora_strength": lora_strength,
        },
        "prompt": prompt,
        "negative_prompt": negative_prompt,
        "seed": chosen_seed,
        "lora_strength": lora_strength,
        "prompt_id": prompt_id,
        "client_id": client_id,
        "comfyui_base_url": client.base_url,
        "comfyui_version": comfy_version,
        "input_image": str(input_image.resolve()) if input_image else None,
        "input_image_sha256": input_image_sha256,
        **({"input_image_flattened_white_bg": True, "input_image_flattened_sha256": input_flattened_sha256}
           if input_flattened_sha256 else {}),
        "uploaded_input_image": uploaded_image,
        **({"reference_images": references} if references else {}),
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "artifacts": [],
    }
    _write_json(output_dir / "generation.json", metadata)
    (output_dir / "workflow.json").write_text(
        json.dumps(api_prompt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    try:
        image_outputs = client.wait_for_outputs(prompt_id, workflow.output_nodes)
        saved_paths: list[Path] = []
        for index, image_output in enumerate(image_outputs, start=1):
            server_name = Path(image_output["filename"]).name
            suffix = Path(server_name).suffix or ".png"
            destination = output_dir / f"{index:03d}_{Path(server_name).stem}{suffix}"
            if suffix.lower() == ".png":
                client.download_image(image_output, destination)
            else:
                client.download_asset(image_output, destination)
            saved_paths.append(destination)
        metadata["status"] = "COMPLETED"
        metadata["artifacts"] = [str(path) for path in saved_paths]
        metadata["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
        _write_json(output_dir / "generation.json", metadata)
        return saved_paths
    except BaseException as exc:
        # 디스크 오류·중단 등 어떤 실패도 RUNNING으로 남기지 않는다.
        metadata["status"] = "FAILED"
        metadata["error"] = str(exc) if isinstance(exc, ExternalServiceError) else f"{type(exc).__name__}: {exc}"
        metadata["failed_at_utc"] = datetime.now(timezone.utc).isoformat()
        _write_json(output_dir / "generation.json", metadata)
        raise
