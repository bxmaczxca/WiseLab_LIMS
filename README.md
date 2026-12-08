# WiseLab-LIMS

制药 QC 实验室的私有部署平台。首版支持委托到 COA、审计追踪、系统内电子签名及内网知识库。阶段范围见 [场景与验收追溯](docs/traceability.md)。

## 本机演示

Python 3.12、Node.js 24。先安装后端依赖，设置演示环境并初始化数据：

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -r backend/requirements.txt
$env:WISELAB_MODE = "demo"
$env:WISELAB_LOCAL_DEV = "1"
$env:WISELAB_SQLITE = "1"
$env:WISELAB_DEMO_PASSWORD = Read-Host "设置本机演示密码，至少 12 字符" -MaskInput
.venv/Scripts/python.exe backend/manage.py migrate
.venv/Scripts/python.exe backend/manage.py seed_demo
.venv/Scripts/python.exe backend/manage.py run_jobs --once
.venv/Scripts/python.exe backend/manage.py runserver 127.0.0.1:8000
```

另开终端运行 `cd frontend`、`npm ci` 和 `npm run dev`，访问 [本机工作台](http://127.0.0.1:5173)。用 `demo-manager` 查看待办，按岗位切换至 `demo-requester`、`demo-custodian`、`demo-custodian2`、`demo-analyst`、`demo-reviewer`、`demo-approver`、`demo-admin` 或 `demo-it`。各账号使用初始化时设置的演示密码。首次生成报告或知识索引需运行后台任务，持续运行使用 `run_jobs`，本机演示可按需执行 `run_jobs --once`。

## Compose 私有部署

1. 将 [部署变量示例](deploy/.env.example) 复制为 `deploy/.env`，设置独立的环境名、数据库账号密码、Django 密钥、域名和可信 HTTPS 来源。提供 `tls.crt` 与 `tls.key`，并设置 `WISELAB_TLS_DIR`。演示用 `WISELAB_MODE=demo`，正式环境用 `production`。不同部署使用不同端口、卷和密钥。
2. 在 `deploy` 运行 `docker compose up -d --build`。应用默认映射到 `https://127.0.0.1:8443`。内网部署绑定批准的网卡及域名。
3. 在当前终端设置 `WISELAB_DEMO_PASSWORD`，然后执行 `docker compose exec -e WISELAB_DEMO_PASSWORD api python manage.py seed_demo`。正式实验室设置 `WISELAB_ADMIN_PASSWORD` 后执行 `docker compose exec -e WISELAB_ADMIN_PASSWORD api python manage.py setup_lab`。首次登录后，由系统管理员创建岗位账号，质量岗独立批准标准及知识文档。内网模型未配置时，知识库保留经权限过滤的关键词检索。使用兼容 OpenAI API 的内网 `/v1` 地址和已部署的嵌入、聊天模型开启问答。
4. MySQL 初始化脚本限定应用账号的数据操作权限，结构迁移由单独的一次性容器使用数据库管理账号执行。备份 MySQL、受控文件卷及部署配置，Qdrant 索引可根据获批文档重建。试点前用恢复副本复查报告与原始文件摘要、记录版本、签名和审计关联。正式接口、专题验证、现场恢复演练与真实 SOP 的批准按试点安排。

## 验证

`npm run build` 执行前端类型检查与产物构建。后端执行 `python backend/manage.py test lab`，用 `WISELAB_TESTING=1` 启用测试设置。可设置 `WISELAB_SQLITE=1` 进行轻量检查，MySQL 集成验收使用隔离的 MySQL 8.4，并为测试账号提供创建和删除测试库权限。测试覆盖常规与异常、权限、签名、审计、PDF 生成和知识文档的发布与撤回。
