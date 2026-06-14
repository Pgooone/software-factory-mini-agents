"""应用配置（pydantic-settings）。

全部带本地默认值，零 .env 也能启动；云端通过环境变量覆盖。
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ---- 数据库 ----
    # 本地默认 SQLite；云端切 postgresql+asyncpg://sfmini:***@postgres:5432/sfmini
    database_url: str = "sqlite+aiosqlite:///./sfmini.db"

    # ---- 事件总线 ----
    # memory（默认，进程内）| redis（设置 redis_url 后可用）
    event_backend: str = "memory"
    redis_url: str = "redis://localhost:6379/0"

    # 强制 NullPool（测试用：每次新连接、用完即关，避免跨事件循环复用连接）
    db_null_pool: bool = False

    # ---- 工件 blob 存储 ----
    blob_dir: str = "./data/blob"

    # ---- 鉴权（单工作区 Bearer）----
    auth_bearer_token: str = "dev-single-workspace-token"

    # ---- 密钥加密（AES-256-GCM 主密钥，base64 的 32 字节）----
    # 支持 "base64:xxxx" 或纯 base64。本地默认 dev key，生产务必覆盖。
    secrets_master_key: str = "base64:c2ZtaW5pLWRldi1tYXN0ZXIta2V5LTMyYnl0ZXMhISE="

    # ---- LLM Provider ----
    # stub（默认，离线确定性）| anthropic | pi（内嵌 pi-agent-core 的 agent-service）
    # 默认保持 stub：本地零依赖 + CI 回归底线。需 Pi 时显式设 LLM_PROVIDER=pi。
    llm_provider: str = "stub"
    llm_api_key: str = ""
    llm_model: str = "claude-3-5-sonnet-20241022"

    # ---- Pi agent-service 基址（Phase 1+ pi provider 用）----
    # 本地默认 localhost；云端 docker-compose 覆盖为 http://agent-service:9100/v1
    pi_base: str = "http://localhost:9100/v1"
    pi_ws_base: str = "ws://localhost:9100/v1"

    # ---- Planner 路径总开关（P1b⑦）----
    # 默认关：handle() 中 Planner+ResumableScheduler 旁路不进，现有顺序生成路径
    # 一字不改（零回归）。显式置 True（PLANNER_ENABLED=1）才走规划生成整个三件套。
    planner_enabled: bool = False

    # ---- Critic 评审 + 返工环总开关（P2）----
    # 默认全关：state_machine 产物落库前不进 Critic 关卡，字节级退回 P1 行为（零回归）。
    # 显式置 True 才启用 LLM 评审与自治返工。
    critic_enabled: bool = False
    rework_enabled: bool = False
    # Critic 通过阈值：独立于 RTM 覆盖率门限 COVERAGE_GATE=0.85（services/rtm.py）。
    # LLM 评分不可复现、语义与覆盖率无关，绝不复用 0.85；此为待校准初值（P2 R2-2）。
    critic_pass_score: float = 0.7
    # 返工硬上限：超过即升级人工（建 pending + hitl.request），防 LLM 抖动死循环。
    max_rework_rounds: int = 2


settings = Settings()
