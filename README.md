# Museum 3D MVP

一个面向 Windows + PowerShell 的本地 Hunyuan3D 工作台：支持单图生成、多视图融合为同一个 GLB，以及直接检查本地 GLB。

> 项目状态：半成品 / MVP。当前目标是验证从图片到 3D 模型与 Three.js 预览的流程，不是生产级软件；接口、模型参数、错误恢复、资产管理和部署安全仍可能调整。

## 目录

- `scripts/setup-hunyuan.ps1`：使用 uv 创建项目内虚拟环境、拉取官方 Hunyuan3D-2 仓库并安装形状生成依赖。
- `scripts/run-generation.ps1`：PowerShell 入口；将一张或多张图片串行转换为 GLB。
- `scripts/generate_models.py`：生成核心，保存任务元数据与每张图片的独立结果。
- `web/index.html`：三个 Tab 共用一个 Three.js 预览区的本地工作台。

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

打开 `http://127.0.0.1:8090`。左侧提供三个并列 Tab：

- “单图生成”：使用 Hunyuan3D-2mini Turbo 生成带材质 GLB；
- “多视图融合”：将正面图和 1–3 张背面/左侧/右侧图交给 Hunyuan3D-2mv，融合成同一个 GLB，正面图用于材质；
- “直接查看 GLB”：从浏览器本地读取现有模型，不上传文件。

三个操作共用右侧 Three.js 预览区。页面会显示真实任务阶段和等待时间；生成完成后自动预览，并给出 GLB 的绝对文件路径。任一生成任务运行时，其他输入和提交操作会锁定，后端也会拒绝并发任务，以适配 16GB 显存。

局域网访问时运行：

```powershell
.\scripts\start-web.ps1 -BindAll
```

随后使用这台电脑的局域网 IP 加端口 `8090` 访问。该 MVP 不提供账号或公网安全防护，不要直接暴露到互联网。

## 注意

- 每张图片都按单图模型单独处理；它会补全不可见面，不代表文物的真实几何。
- 建议使用主体居中、背景干净、非透明/非镜面的展品图片。
- Hunyuan3D 的模型许可证和源图版权需要在公开发布前单独确认。

## Background image demo 复刻

项目还包含一个独立的 impress.js 风格背景图演示页面，复现原页面的超大世界地图、空间飞行、键盘导航、overview、跳过背景过渡和代码说明页：

```powershell
.\scripts\start-background-demo.ps1
```

打开 `http://127.0.0.1:8091/background-demo/`。局域网访问可使用：

```powershell
.\scripts\start-background-demo.ps1 -BindAll
```

页面导航：`←` / `→` 或 `PageUp` / `PageDown` 切换步骤，`Esc` 或 `Home` 进入 overview，`Space` 前进。
