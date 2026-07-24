"""Serial image-to-GLB runner for the Hunyuan3D museum MVP."""

from __future__ import annotations

import argparse
import gc
import json
import shutil
import sys
import traceback
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
MODELS = {
    "mini-turbo": {
        "repository": "tencent/Hunyuan3D-2mini",
        "subfolder": "hunyuan3d-dit-v2-mini-turbo",
    },
    "mini": {
        "repository": "tencent/Hunyuan3D-2mini",
        "subfolder": "hunyuan3d-dit-v2-mini",
    },
    "full-turbo": {
        "repository": "tencent/Hunyuan3D-2",
        "subfolder": "hunyuan3d-dit-v2-0-turbo",
    },
    "full": {
        "repository": "tencent/Hunyuan3D-2",
        "subfolder": "hunyuan3d-dit-v2-0",
    },
}
MULTIVIEW_MODEL = {
    "repository": "tencent/Hunyuan3D-2mv",
    "subfolder": "hunyuan3d-dit-v2-mv",
}
VIEW_ORDER = ("front", "back", "left", "right")


@dataclass
class JobResult:
    index: int
    input_file: str
    copied_input: str
    output_file: str | None
    status: str
    seconds: float
    raw_output_file: str | None = None
    texture_status: str | None = None
    texture_error_file: str | None = None
    texture_error_summary: str | None = None
    error_file: str | None = None
    error_summary: str | None = None
    input_files: dict[str, str] | None = None
    copied_inputs: dict[str, str] | None = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate textured GLB files with Hunyuan3D.")
    parser.add_argument("--input", action="append", help="Single-view input; repeat to generate independent models.")
    parser.add_argument("--mv-front", help="Required front image for one multiview fused model.")
    parser.add_argument("--mv-back", help="Optional back image for multiview fusion.")
    parser.add_argument("--mv-left", help="Optional left image for multiview fusion.")
    parser.add_argument("--mv-right", help="Optional right image for multiview fusion.")
    parser.add_argument("--model", choices=MODELS, default="mini-turbo")
    parser.add_argument("--seed", type=int, default=1234)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--run-root",
        type=Path,
        help="Optional explicit task directory. It must not exist yet.",
    )
    parser.add_argument("--remove-background", action="store_true")
    parser.add_argument(
        "--texture",
        action="store_true",
        help="Generate a second, textured GLB with Hunyuan3D-Paint. Requires the local CUDA rasterizer extension.",
    )
    parser.add_argument(
        "--texture-resolution",
        type=int,
        choices=(512, 1024, 2048),
        default=1024,
        help="Texture and render resolution. 1024 is the recommended setting for a 16 GB laptop GPU.",
    )
    parser.add_argument(
        "--texture-max-faces",
        type=int,
        default=40000,
        help="Face count used for texture baking; the original geometry-only GLB is still preserved.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Create a test task without importing Hunyuan3D.")
    return parser.parse_args()


def validate_inputs(paths: list[str]) -> list[Path]:
    valid: list[Path] = []
    for raw_path in paths:
        path = Path(raw_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Input file does not exist: {path}")
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            allowed = ", ".join(sorted(IMAGE_EXTENSIONS))
            raise ValueError(f"Unsupported image format: {path.name}. Allowed: {allowed}")
        valid.append(path)
    return valid


def validate_multiview_inputs(raw_views: dict[str, str | None]) -> dict[str, Path]:
    if not raw_views.get("front"):
        raise ValueError("Multiview generation requires --mv-front.")
    selected = {name: value for name, value in raw_views.items() if value}
    if len(selected) < 2:
        raise ValueError("Multiview generation requires 2–4 images, including the front view.")
    return {
        name: validate_inputs([value])[0]
        for name in VIEW_ORDER
        if (value := selected.get(name)) is not None
    }


def create_run_root(project_root: Path) -> Path:
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    run_root = project_root / "runs" / timestamp
    suffix = 1
    while run_root.exists():
        run_root = project_root / "runs" / f"{timestamp}_{suffix:02d}"
        suffix += 1
    (run_root / "input").mkdir(parents=True)
    (run_root / "output").mkdir()
    (run_root / "errors").mkdir()
    return run_root


def create_run_root_at(run_root: Path) -> Path:
    """Create an explicit task directory for integrations such as the local web UI."""
    if run_root.exists():
        raise FileExistsError(f"Task directory already exists: {run_root}")
    (run_root / "input").mkdir(parents=True)
    (run_root / "output").mkdir()
    (run_root / "errors").mkdir()
    return run_root


def copy_inputs(inputs: list[Path], run_root: Path) -> list[Path]:
    copied: list[Path] = []
    for index, source in enumerate(inputs, start=1):
        destination = run_root / "input" / f"input-{index:02d}{source.suffix.lower()}"
        shutil.copy2(source, destination)
        copied.append(destination)
    return copied


def copy_multiview_inputs(inputs: dict[str, Path], run_root: Path) -> dict[str, Path]:
    copied: dict[str, Path] = {}
    for view in VIEW_ORDER:
        source = inputs.get(view)
        if source is None:
            continue
        destination = run_root / "input" / f"{view}{source.suffix.lower()}"
        shutil.copy2(source, destination)
        copied[view] = destination
    return copied


def make_shape_pipeline(model_name: str) -> Any:
    try:
        from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline
    except ImportError as error:
        raise RuntimeError(
            "Hunyuan3D is not installed in this environment. Run scripts/setup-hunyuan.ps1 first."
        ) from error

    config = MODELS[model_name]
    pipeline = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
        config["repository"],
        subfolder=config["subfolder"],
        use_safetensors=True,
        device="cuda",
    )
    if model_name.endswith("-turbo"):
        pipeline.enable_flashvdm()
    return pipeline


def make_multiview_pipeline() -> Any:
    try:
        from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline
    except ImportError as error:
        raise RuntimeError(
            "Hunyuan3D is not installed in this environment. Run scripts/setup-hunyuan.ps1 first."
        ) from error

    model_source = MULTIVIEW_MODEL["repository"]
    try:
        from huggingface_hub import snapshot_download

        model_source = snapshot_download(
            repo_id=MULTIVIEW_MODEL["repository"],
            allow_patterns=[
                f"{MULTIVIEW_MODEL['subfolder']}/config.yaml",
                f"{MULTIVIEW_MODEL['subfolder']}/model.fp16.safetensors",
            ],
        )
    except ImportError:
        pass

    return Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
        model_source,
        subfolder=MULTIVIEW_MODEL["subfolder"],
        use_safetensors=True,
        device="cuda",
    )


def make_texture_pipeline(texture_resolution: int) -> Any:
    try:
        from hy3dgen.texgen import Hunyuan3DPaintPipeline
    except ImportError as error:
        raise RuntimeError(
            "Hunyuan3D-Paint is unavailable. Build the texture extensions with scripts/setup-texture.ps1."
        ) from error

    try:
        pipeline = Hunyuan3DPaintPipeline.from_pretrained(
            "tencent/Hunyuan3D-2",
            subfolder="hunyuan3d-paint-v2-0-turbo",
        )
    except ModuleNotFoundError as error:
        if error.name in {"custom_rasterizer", "custom_rasterizer_kernel", "mesh_processor"}:
            raise RuntimeError(
                "The Hunyuan3D-Paint native extensions are not built. "
                "Install CUDA Toolkit 12.8, then run scripts/setup-texture.ps1."
            ) from error
        raise

    # The upstream defaults are 2048. 1024 keeps VRAM use practical on a 16 GB laptop GPU.
    pipeline.config.render_size = texture_resolution
    pipeline.config.texture_size = texture_resolution
    pipeline.render.set_default_render_resolution(texture_resolution)
    pipeline.render.set_default_texture_resolution(texture_resolution)
    pipeline.enable_model_cpu_offload()
    return pipeline


def clear_cuda_cache() -> None:
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass


def prepare_image(image_path: Path, remove_background: bool) -> Any:
    try:
        from PIL import Image
        from hy3dgen.rembg import BackgroundRemover
    except ImportError as error:
        raise RuntimeError("Hunyuan3D image preprocessing dependencies are unavailable.") from error

    image = Image.open(image_path)
    # The upstream Gradio application removes the background for RGB inputs by default.
    if remove_background or image.mode == "RGB":
        image = BackgroundRemover()(image.convert("RGB"))
    return image


def generate_mesh(pipeline: Any, image: Any, seed: int, inference_steps: int = 5) -> Any:
    try:
        import torch
    except ImportError as error:
        raise RuntimeError("PyTorch is required for Hunyuan3D inference.") from error

    try:
        from hy3dgen.shapegen.pipelines import export_to_trimesh
    except ImportError as error:
        raise RuntimeError("Hunyuan3D image preprocessing dependencies are unavailable.") from error

    generator = torch.Generator().manual_seed(seed)
    output = pipeline(
        image=image,
        num_inference_steps=inference_steps,
        guidance_scale=5.0,
        generator=generator,
        octree_resolution=256,
        num_chunks=8000,
        output_type="mesh",
    )
    return export_to_trimesh(output)[0]


def generate_textured_mesh(pipeline: Any, mesh: Any, image: Any, max_faces: int) -> Any:
    try:
        from hy3dgen.shapegen.postprocessors import FaceReducer
    except ImportError as error:
        raise RuntimeError("Hunyuan3D mesh post-processing dependencies are unavailable.") from error

    reduced_mesh = FaceReducer()(mesh, max_facenum=max_faces)
    return pipeline(reduced_mesh, image)


def write_metadata(run_root: Path, metadata: dict[str, Any]) -> None:
    path = run_root / "metadata.json"
    path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    args = parse_args()
    single_selected = bool(args.input)
    raw_views = {
        "front": args.mv_front,
        "back": args.mv_back,
        "left": args.mv_left,
        "right": args.mv_right,
    }
    multiview_selected = any(raw_views.values())
    if single_selected == multiview_selected:
        raise ValueError("Choose either --input or multiview arguments, but not both.")

    kind = "multiview" if multiview_selected else "single"
    inputs = validate_inputs(args.input) if single_selected else []
    view_inputs = validate_multiview_inputs(raw_views) if multiview_selected else {}
    run_root = (
        create_run_root_at(args.run_root.resolve())
        if args.run_root is not None
        else create_run_root(args.project_root.resolve())
    )
    copied_inputs = copy_inputs(inputs, run_root) if single_selected else []
    copied_views = copy_multiview_inputs(view_inputs, run_root) if multiview_selected else {}
    started_at = datetime.now(timezone.utc).isoformat()
    results: list[JobResult] = []
    pipeline: Any | None = None
    model_config = MULTIVIEW_MODEL if multiview_selected else MODELS[args.model]

    metadata: dict[str, Any] = {
        "started_at": started_at,
        "finished_at": None,
        "kind": kind,
        "model_key": "multiview" if multiview_selected else args.model,
        "model": model_config,
        "seed": args.seed,
        "remove_background": args.remove_background,
        "input_views": {name: path.name for name, path in view_inputs.items()} or None,
        "texture": {
            "enabled": args.texture,
            "pipeline": "tencent/Hunyuan3D-2/hunyuan3d-paint-v2-0-turbo" if args.texture else None,
            "resolution": args.texture_resolution if args.texture else None,
            "max_faces": args.texture_max_faces if args.texture else None,
        },
        "dry_run": args.dry_run,
        "results": [],
    }
    write_metadata(run_root, metadata)

    if not args.dry_run and not args.texture:
        try:
            pipeline = make_multiview_pipeline() if multiview_selected else make_shape_pipeline(args.model)
        except Exception as error:
            message = "Model initialization failed. Check the environment, CUDA, model download, and Turbo dependencies."
            (run_root / "errors" / "initialization.txt").write_text(
                f"{message}\n\n{traceback.format_exc()}", encoding="utf-8"
            )
            metadata["initialization_error"] = f"{type(error).__name__}: {error}"
            metadata["finished_at"] = datetime.now(timezone.utc).isoformat()
            write_metadata(run_root, metadata)
            print(f"{message}\nTask folder: {run_root}", file=sys.stderr)
            return 2

    work_items: list[tuple[int, str, Any, Any, str]] = []
    if multiview_selected:
        work_items.append((1, view_inputs["front"].name, copied_views, view_inputs, "model-mv"))
    else:
        work_items.extend(
            (index, inputs[index - 1].name, image_path, inputs[index - 1], f"model-{index:02d}")
            for index, image_path in enumerate(copied_inputs, start=1)
        )

    for index, input_name, copied_source, original_source, output_stem in work_items:
        output_path = run_root / "output" / f"{output_stem}.glb"
        textured_output_path = run_root / "output" / f"{output_stem}-textured.glb"
        started = perf_counter()
        texture_status = None
        texture_error_file = None
        texture_error_summary = None
        try:
            if args.dry_run:
                copied_input = (
                    str(copied_source["front"].relative_to(run_root))
                    if multiview_selected
                    else str(copied_source.relative_to(run_root))
                )
                results.append(
                    JobResult(
                        index=index,
                        input_file=input_name,
                        copied_input=copied_input,
                        output_file=None,
                        status="dry-run",
                        seconds=perf_counter() - started,
                        input_files={name: path.name for name, path in view_inputs.items()} or None,
                        copied_inputs={
                            name: str(path.relative_to(run_root)) for name, path in copied_views.items()
                        } or None,
                    )
                )
                continue
            else:
                shape_pipeline = pipeline
                if args.texture:
                    shape_pipeline = (
                        make_multiview_pipeline()
                        if multiview_selected
                        else make_shape_pipeline(args.model)
                    )
                assert shape_pipeline is not None
                if multiview_selected:
                    image = {
                        name: prepare_image(path, args.remove_background)
                        for name, path in copied_source.items()
                    }
                else:
                    image = prepare_image(copied_source, args.remove_background)
                mesh = generate_mesh(
                    shape_pipeline,
                    image,
                    args.seed,
                    inference_steps=30 if multiview_selected else 5,
                )
                mesh.export(output_path)

                texture_status = None
                texture_error_file = None
                texture_error_summary = None
                if args.texture:
                    # Shape and Paint are loaded separately so their large diffusion weights do not overlap in VRAM.
                    del shape_pipeline
                    clear_cuda_cache()
                    try:
                        texture_pipeline = make_texture_pipeline(args.texture_resolution)
                        textured_mesh = generate_textured_mesh(
                            texture_pipeline,
                            mesh,
                            image["front"] if multiview_selected else image,
                            args.texture_max_faces,
                        )
                        textured_mesh.export(textured_output_path)
                        texture_status = "success"
                    except Exception as texture_error:
                        texture_error_path = run_root / "errors" / f"{output_stem}-texture.txt"
                        texture_error_path.write_text(traceback.format_exc(), encoding="utf-8")
                        texture_status = "failed"
                        texture_error_file = str(texture_error_path.relative_to(run_root))
                        texture_error_summary = f"{type(texture_error).__name__}: {texture_error}"
                    finally:
                        if "texture_pipeline" in locals():
                            del texture_pipeline
                        clear_cuda_cache()
            results.append(
                JobResult(
                    index=index,
                    input_file=input_name,
                    copied_input=(
                        str(copied_source["front"].relative_to(run_root))
                        if multiview_selected
                        else str(copied_source.relative_to(run_root))
                    ),
                    output_file=str(
                        (textured_output_path if args.texture and texture_status == "success" else output_path)
                        .relative_to(run_root)
                    ),
                    status="success",
                    seconds=perf_counter() - started,
                    raw_output_file=str(output_path.relative_to(run_root)),
                    texture_status=texture_status,
                    texture_error_file=texture_error_file,
                    texture_error_summary=texture_error_summary,
                    input_files={name: path.name for name, path in view_inputs.items()} or None,
                    copied_inputs={
                        name: str(path.relative_to(run_root)) for name, path in copied_views.items()
                    } or None,
                )
            )
        except Exception as error:
            error_path = run_root / "errors" / f"{output_stem}.txt"
            error_path.write_text(traceback.format_exc(), encoding="utf-8")
            results.append(
                JobResult(
                    index=index,
                    input_file=input_name,
                    copied_input=(
                        str(copied_source["front"].relative_to(run_root))
                        if multiview_selected
                        else str(copied_source.relative_to(run_root))
                    ),
                    output_file=None,
                    status="failed",
                    seconds=perf_counter() - started,
                    error_file=str(error_path.relative_to(run_root)),
                    error_summary=f"{type(error).__name__}: {error}",
                    input_files={name: path.name for name, path in view_inputs.items()} or None,
                    copied_inputs={
                        name: str(path.relative_to(run_root)) for name, path in copied_views.items()
                    } or None,
                )
            )
        finally:
            clear_cuda_cache()
            metadata["results"] = [asdict(result) for result in results]
            write_metadata(run_root, metadata)

    metadata["finished_at"] = datetime.now(timezone.utc).isoformat()
    metadata["results"] = [asdict(result) for result in results]
    write_metadata(run_root, metadata)
    succeeded = sum(result.status in {"success", "dry-run"} for result in results)
    noun = "multiview model" if multiview_selected else "image(s)"
    print(f"Completed {succeeded}/{len(results)} {noun}. Task folder: {run_root}")
    return 0 if succeeded else 1


if __name__ == "__main__":
    raise SystemExit(main())
