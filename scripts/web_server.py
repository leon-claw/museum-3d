"""Local FastAPI UI for single-image and multiview Hunyuan3D workflows."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


PROJECT_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = PROJECT_ROOT / "web"
UPLOAD_ROOT = PROJECT_ROOT / "web_uploads"
RUNS_ROOT = PROJECT_ROOT / "runs"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
STAGE_MESSAGES = {
    "queued": "任务已创建，正在等待 GPU。",
    "preparing": "正在校验图片并准备 Hunyuan3D 运行环境。",
    "generating_shape": "正在生成 3D 几何。",
    "generating_texture": "正在从原图推断材质并烘焙纹理，这是耗时最长的阶段。",
    "exporting": "正在导出带材质的 GLB 文件。",
    "completed": "模型与材质均已生成，可以开始预览。",
    "failed": "生成失败；任务目录和错误日志已保留，便于排查。",
}


@dataclass
class Job:
    id: str
    kind: str
    original_names: dict[str, str]
    upload_paths: dict[str, Path]
    run_root: Path
    log_path: Path
    status: str = "queued"
    stage: str = "queued"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: datetime | None = None
    finished_at: datetime | None = None
    output_path: Path | None = None
    raw_output_path: Path | None = None
    texture_status: str | None = None
    texture_error: str | None = None
    error: str | None = None


app = FastAPI(title="Museum 3D Local MVP")
app.mount("/assets", StaticFiles(directory=WEB_ROOT), name="assets")
jobs: dict[str, Job] = {}
job_queue: asyncio.Queue[str] = asyncio.Queue()
active_job_id: str | None = None
worker_task: asyncio.Task[None] | None = None
submission_lock = asyncio.Lock()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def set_stage(job: Job, stage: str) -> None:
    job.status = "running" if stage not in {"completed", "failed", "queued"} else stage
    job.stage = stage


def read_final_result(job: Job) -> None:
    metadata_path = job.run_root / "metadata.json"
    if not metadata_path.is_file():
        return
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    results = metadata.get("results", [])
    if not results:
        return
    result = results[0]
    output_file = result.get("output_file")
    raw_output_file = result.get("raw_output_file")
    if output_file:
        job.output_path = job.run_root / output_file
    if raw_output_file:
        job.raw_output_path = job.run_root / raw_output_file
    job.texture_status = result.get("texture_status")
    job.texture_error = result.get("texture_error_summary")
    if result.get("status") != "success":
        job.error = result.get("error_summary") or result.get("texture_error_summary")


async def run_job(job: Job) -> None:
    job.started_at = utc_now()
    set_stage(job, "preparing")
    command = [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "generate_models.py"),
        "--seed",
        "1234",
        "--project-root",
        str(PROJECT_ROOT),
        "--run-root",
        str(job.run_root),
        "--texture",
        "--texture-resolution",
        "1024",
        "--texture-max-faces",
        "40000",
    ]
    if job.kind == "multiview":
        for view in ("front", "back", "left", "right"):
            if view in job.upload_paths:
                command.extend([f"--mv-{view}", str(job.upload_paths[view])])
    else:
        command.extend(
            [
                "--input",
                str(job.upload_paths["image"]),
                "--model",
                "mini-turbo",
            ]
        )
    job.log_path.parent.mkdir(parents=True, exist_ok=True)
    with job.log_path.open("w", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            command,
            cwd=PROJECT_ROOT,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
        set_stage(job, "generating_shape")
        raw_name = "model-mv.glb" if job.kind == "multiview" else "model-01.glb"
        while process.poll() is None:
            if (job.run_root / "output" / raw_name).is_file():
                set_stage(job, "generating_texture")
            await asyncio.sleep(1)

    read_final_result(job)
    job.finished_at = utc_now()
    if process.returncode == 0 and job.output_path is not None and job.output_path.is_file():
        set_stage(job, "exporting")
        await asyncio.sleep(0.15)
        set_stage(job, "completed")
        return

    set_stage(job, "failed")
    if job.error is None:
        job.error = f"生成进程退出，退出码 {process.returncode}。请查看日志：{job.log_path}"


async def queue_worker() -> None:
    global active_job_id
    while True:
        job_id = await job_queue.get()
        active_job_id = job_id
        job = jobs.get(job_id)
        try:
            if job is not None:
                await run_job(job)
        except Exception as error:  # Keep the queue alive for the next task.
            if job is not None:
                job.error = f"{type(error).__name__}: {error}"
                job.finished_at = utc_now()
                set_stage(job, "failed")
        finally:
            active_job_id = None
            job_queue.task_done()


@app.on_event("startup")
async def start_worker() -> None:
    global worker_task
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    if worker_task is None:
        worker_task = asyncio.create_task(queue_worker())


@app.on_event("shutdown")
async def stop_worker() -> None:
    if worker_task is not None:
        worker_task.cancel()


def job_payload(job: Job) -> dict[str, object]:
    now = job.finished_at or utc_now()
    elapsed = (now - (job.started_at or job.created_at)).total_seconds()
    queue_position = 0
    if job.status == "queued":
        queued_ids = list(job_queue._queue)  # noqa: SLF001 - local FIFO queue, used for UI only.
        queue_position = queued_ids.index(job.id) + 1 if job.id in queued_ids else 1
        if active_job_id is not None:
            queue_position += 1
    return {
        "id": job.id,
        "kind": job.kind,
        "original_name": next(iter(job.original_names.values())),
        "original_names": job.original_names,
        "view_count": len(job.original_names) if job.kind == "multiview" else 1,
        "status": job.status,
        "stage": job.stage,
        "message": job_message(job),
        "elapsed_seconds": round(elapsed),
        "queue_position": queue_position,
        "created_at": job.created_at.isoformat(),
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "output_path": str(job.output_path) if job.output_path else None,
        "raw_output_path": str(job.raw_output_path) if job.raw_output_path else None,
        "texture_status": job.texture_status,
        "partial_success": job.status == "completed" and job.texture_status == "failed",
        "texture_error": job.texture_error,
        "model_url": f"/api/jobs/{job.id}/model" if job.output_path else None,
        "log_path": str(job.log_path),
        "error": job.error,
    }


def job_message(job: Job) -> str:
    if job.stage == "generating_shape" and job.kind == "multiview":
        return f"正在融合 {len(job.upload_paths)} 个固定视角并生成 3D 几何。"
    if job.stage == "completed" and job.texture_status == "failed":
        return "几何模型已生成，但材质生成失败；已加载无材质 GLB。"
    return STAGE_MESSAGES[job.stage]


def current_operation() -> Job | None:
    if active_job_id and active_job_id in jobs:
        job = jobs[active_job_id]
        if job.status in {"queued", "running"}:
            return job
    return next((job for job in jobs.values() if job.status in {"queued", "running"}), None)


def reject_if_busy() -> None:
    current = current_operation()
    if current is not None:
        label = "多视图融合" if current.kind == "multiview" else "单图生成"
        raise HTTPException(
            status_code=409,
            detail={
                "message": f"{label}正在运行。当前任务结束前不能提交另一个生成任务。",
                "job_id": current.id,
                "kind": current.kind,
            },
        )


async def validate_upload(upload: UploadFile) -> tuple[str, str, bytes]:
    original_name = Path(upload.filename or "upload").name
    suffix = Path(original_name).suffix.lower()
    if suffix not in IMAGE_EXTENSIONS:
        allowed = ", ".join(sorted(IMAGE_EXTENSIONS))
        raise HTTPException(status_code=415, detail=f"仅支持 {allowed} 格式的图片。")
    content = await upload.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail=f"{original_name} 是空文件。")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"{original_name} 超过 20 MB。")
    return original_name, suffix, content


async def register_job(kind: str, uploads: dict[str, UploadFile]) -> Job:
    job_id = uuid.uuid4().hex[:12]
    validated: dict[str, tuple[str, str, bytes]] = {}
    for slot, upload in uploads.items():
        validated[slot] = await validate_upload(upload)

    original_names = {slot: item[0] for slot, item in validated.items()}
    upload_paths = {
        slot: UPLOAD_ROOT / f"{job_id}-{slot}{item[1]}" for slot, item in validated.items()
    }
    for slot, path in upload_paths.items():
        path.write_bytes(validated[slot][2])

    job = Job(
        id=job_id,
        kind=kind,
        original_names=original_names,
        upload_paths=upload_paths,
        run_root=RUNS_ROOT / (f"web_mv_{job_id}" if kind == "multiview" else f"web_{job_id}"),
        log_path=UPLOAD_ROOT / f"{job_id}.log",
    )
    jobs[job_id] = job
    await job_queue.put(job_id)
    return job


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(WEB_ROOT / "index.html")


@app.post("/api/jobs", status_code=202)
async def create_job(image: UploadFile = File(...)) -> dict[str, object]:
    async with submission_lock:
        reject_if_busy()
        return job_payload(await register_job("single", {"image": image}))


@app.post("/api/multiview-jobs", status_code=202)
async def create_multiview_job(
    front: UploadFile = File(...),
    back: UploadFile | None = File(None),
    left: UploadFile | None = File(None),
    right: UploadFile | None = File(None),
) -> dict[str, object]:
    uploads = {
        name: upload
        for name, upload in {
            "front": front,
            "back": back,
            "left": left,
            "right": right,
        }.items()
        if upload is not None
    }
    if len(uploads) < 2:
        raise HTTPException(status_code=400, detail="多视图融合至少需要正面图和另一个视角，共 2–4 张。")
    async with submission_lock:
        reject_if_busy()
        return job_payload(await register_job("multiview", uploads))


@app.get("/api/active-operation")
async def get_active_operation() -> dict[str, object]:
    current = current_operation()
    return {
        "busy": current is not None,
        "operation": job_payload(current) if current is not None else None,
    }


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str) -> dict[str, object]:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在；服务重启后旧任务不会保留在内存列表中。")
    return job_payload(job)


@app.get("/api/jobs/{job_id}/model")
async def get_model(job_id: str) -> FileResponse:
    job = jobs.get(job_id)
    if job is None or job.output_path is None or not job.output_path.is_file():
        raise HTTPException(status_code=404, detail="带材质的 GLB 尚未生成。")
    return FileResponse(job.output_path, media_type="model/gltf-binary", filename=job.output_path.name)
