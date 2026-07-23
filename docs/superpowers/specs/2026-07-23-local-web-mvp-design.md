# 本地图片转 3D 网页 MVP

## 目标

提供一个仅在本机或局域网使用的网页：用户上传一张展品图片，后台使用现有的 Hunyuan3D 单图流程生成带材质的 GLB，完成后在同一页面预览，并显示生成文件的绝对路径。

## 架构

- `scripts/web_server.py`：FastAPI 服务。负责上传、单任务串行队列、状态 API、模型文件下载和静态网页。
- `web/index.html`：上传、阶段提示、进度轮询和 Three.js GLB 预览界面。
- `scripts/start-web.ps1`：使用项目 `.venv` 与既有 D 盘缓存环境启动服务；默认绑定 `127.0.0.1`，使用 `-BindAll` 时绑定局域网地址。
- `scripts/generate_models.py`：保留为唯一推理实现。Web 服务通过 Python 进程调用它，固定 `--texture`，不复制模型推理代码。

## 任务流

1. 前端只接受一张受支持的图片，POST 到 `/api/jobs`。
2. 服务保存图片并创建任务 ID；若 GPU 正忙，任务状态为 `queued`。
3. 后台串行执行生成器。状态依次为 `queued`、`preparing`、`generating_shape`、`generating_texture`、`exporting`、`completed` 或 `failed`。
4. 因上游没有可靠百分比，页面显示当前阶段、已等待时间和对应的等待提示词，而不虚构进度百分比。
5. 成功后 API 从任务的 `metadata.json` 读取最终 GLB，返回任务状态、绝对路径和模型 URL；页面直接加载该 URL 预览。

## 错误与边界

- 单任务队列避免 16GB 显存并发推理。
- 文件格式与大小在上传时校验；错误以 JSON 返回并在页面显示。
- 推理失败时保留任务目录、`metadata.json` 和完整错误日志路径。
- 不包含账号、持久化数据库、公网安全措施或多图融合。

## 验收

- 上传单张 JPG/PNG/WebP/BMP 后能看到排队/阶段提示。
- 完成后页面加载带材质 GLB，并展示可复制的绝对输出路径。
- 已运行任务不会阻塞服务状态接口；后续任务显示排队。
- 可通过 `start-web.ps1 -BindAll` 从局域网设备访问。
