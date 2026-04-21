# literature-extractor

异步文献元数据提取与持久化流水线：**PDF → 大模型（Qwen3-Flash）→ 结构化入库**。

## 特性

- SQLAlchemy 2.0 async ORM（默认 SQLite，一行切换 Postgres）
- Pydantic v2 严格校验 LLM 输出
- OpenAI-compatible 客户端调用 Qwen（DashScope）
- 分层架构：`core / models / services / database / main`
- Tenacity 指数退避重试、loguru 结构化日志

## 快速开始

```bash
# 1. 创建虚拟环境（推荐）
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate # macOS / Linux

# 2. 安装依赖
pip install -r requirements.txt
# 需要开发/测试工具：pip install -r requirements-dev.txt

# 3. 配置环境变量
cp .env.example .env
# 编辑 .env，填入 LLM_API_KEY

# 4. 运行（提取 dataset/ 下所有 PDF 并入库）
python -m app.main ./dataset
# 或者提取单个文件
python -m app.main ./dataset/测试文献/指南、专家共识/xxx.pdf
```

## 架构

```
app/
├── core/          配置、日志、异常
├── models/        ORM + Pydantic Schemas
├── services/      PDF 读取、LLM 调用、业务编排
├── database.py    async engine / sessionmaker / 依赖项
└── main.py        CLI 入口
```

## 数据字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| title | str | 文献标题 |
| authors | list[str] | 作者 |
| publication_year | int \| null | 发表年份 |
| journal_title | str \| null | 期刊（学位论文为空） |
| keywords | list[str] | 关键词 |
| abstract | str | 摘要 |

## 切换数据库

在 `.env` 中把 `DATABASE_URL` 替换为：

```
postgresql+asyncpg://user:pass@host:5432/literature
```

首次启动会自动建表（见 `app/database.py::init_db`）。
