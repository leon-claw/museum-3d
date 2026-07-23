# Museum 3D MVP

一个面向 Windows + PowerShell 的本地 Hunyuan3D 批处理工具：每张展品图片独立生成一个 GLB，并用独立的 Three.js 页面检查结果。

## 目录

- `scripts/setup-hunyuan.ps1`：使用 uv 创建项目内虚拟环境、拉取官方 Hunyuan3D-2 仓库并安装形状生成依赖。
- `scripts/run-generation.ps1`：PowerShell 入口；将一张或多张图片串行转换为 GLB。
- `scripts/generate_models.py`：生成核心，保存任务元数据与每张图片的独立结果。
- `web/index.html`：集成图片生成和本地 GLB 直接预览的工作台。

## 首次安装

在 **PowerShell** 中执行（需要已安装 Git、uv 和 NVIDIA 驱动）：

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\setup-hunyuan.ps1
```

脚本使用工作区内的 `.venv`，不会向全局 Python 安装包。默认将模型权重和 uv 下载缓存放到 `D:\museum-3d-cache`；可通过脚本的 `-CacheRoot` 参数覆盖。纹理模式使用 Hunyuan3D-Paint，并会在形状 GLB 之外输出 `*-textured.glb`；模型权重会在首次生成时由 Hugging Face 下载到该缓存目录。

如果 `Turbo` 权重因 FlashVDM 依赖而无法加载，先使用 `-Model mini` 验证环境，再根据官方仓库说明补齐 Turbo 依赖。

## 生成模型

```powershell
.\scripts\run-generation.ps1 -InputPath .\examples\artifact.jpg
```

多张图片会独立生成多个模型，而不是融合：

```powershell
.\scripts\run-generation.ps1 -InputPath .\photos\front.jpg, .\photos\side.jpg, .\photos\detail.jpg
```

默认是 `mini-turbo`。需要用完整 2.0 模型对照时：

```powershell
.\scripts\run-generation.ps1 -InputPath .\examples\artifact.jpg -Model full-turbo
```

结果会写入 `runs/<时间戳>/`：

- `input/`：复制的原始图片；
- `output/model-01.glb` 等：每张图片独立生成的模型；
- `metadata.json`：模型、种子、耗时、状态和错误摘要；
- `errors/`：单张失败时的完整 traceback。

不下载模型也可检查任务目录和元数据流程：

```powershell
.\scripts\run-generation.ps1 -InputPath .\examples\artifact.jpg -DryRun
```

## 网页生成与预览

```powershell
.\scripts\start-web.ps1
```

打开 `http://127.0.0.1:8090`。在“图片生成模型”模式上传图片即可生成带材质的 GLB；切换到“直接查看 GLB”可从浏览器本地读取现有模型，不会上传文件。页面会显示任务阶段和等待时间；生成完成后直接预览，并给出 GLB 的绝对文件路径。GPU 会串行处理任务以适配 16GB 显存。

局域网访问时运行：

```powershell
.\scripts\start-web.ps1 -BindAll
```

随后使用这台电脑的局域网 IP 加端口 `8090` 访问。该 MVP 不提供账号或公网安全防护，不要直接暴露到互联网。

## 注意

- 每张图片都按单图模型单独处理；它会补全不可见面，不代表文物的真实几何。
- 建议使用主体居中、背景干净、非透明/非镜面的展品图片。
- Hunyuan3D 的模型许可证和源图版权需要在公开发布前单独确认。
