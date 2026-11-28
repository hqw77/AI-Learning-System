"""后端配置: 环境变量 / .env 覆盖下面的默认值; 默认值只够本地跑, 上线要逐项核对. """

from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # DeepSeek: 必填. sk-xxx 只是占位符, 不换真实 key 时出题与复盘在首次调用就失败
    deepseek_api_key: str = "sk-xxx"
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"

    # Tavily 联网搜索: key 留空则联网被静默跳过(只打 warning), 出题照常但无参考资料
    tavily_api_key: str = ""
    enable_web_search: bool = True

    # DashScope Embedding: 知识库 RAG 用. 留空时上传照样成功, 后台向量化才失败(文档状态 failed)
    dashscope_api_key: str = ""
    dashscope_embedding_model: str = "text-embedding-v4"
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"

    # 知识库 / 向量存储: 两个目录都相对启动时的 cwd, 换目录启动会在新位置建一个空库
    chroma_persist_dir: str = "./data/chroma"
    kb_upload_dir: str = "./data/uploads"
    kb_max_documents_per_user: int = 10
    kb_max_file_size_mb: int = 10
    kb_chunk_size: int = 1000
    kb_chunk_overlap: int = 150
    kb_retrieve_top_k: int = 4

    # 题目配图: 千问-文生图, 任何一步失败只跳过配图, 不影响出题(见 image_service)
    dashscope_image_model: str = "qwen-image-2.0"
    # 生图专用 Key: 留空回退 dashscope_api_key.
    # 坑: sk-ws- 开头的工作空间 Key 按用途限权, Embedding 与生图可能得配两把.
    dashscope_image_api_key: str = ""
    # 生图走原生 DashScope 接口, 与上面 OpenAI 兼容模式的 base_url 不是同一个地址
    # 留空则自动从 dashscope_base_url 派生: 把 /compatible-mode/v1 换成 /api/v1
    dashscope_image_base_url: str = ""
    image_gen_size: str = "512*512"
    image_gen_daily_limit: int = 20
    image_gen_max_concurrency: int = 5

    # 腾讯云 COS: 持久化 AI 配图. 下面四项任一为空, 上传直接抛错 -> 配图静默失败
    cos_secret_id: str = ""
    cos_secret_key: str = ""
    cos_region: str = ""
    cos_bucket: str = ""
    cos_upload_prefix: str = "quiz-images/"
    # 可选: 自定义访问域名(如 CDN), 留空用 COS 默认域名
    cos_domain: str = ""

    # App: app_debug 同时控制 uvicorn 的 reload, 上线必须关
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    app_debug: bool = True

    # JWT: jwt_secret 用默认值等于不设防; token 没有刷新机制, 过期只能重登
    jwt_secret: str = "change-me-in-production"
    jwt_expire_minutes: int = 43200  # 30 天

    # 微信小程序: 留空时 /user/login 直接抛 AuthenticationError("微信登录未配置")
    wechat_app_id: str = ""
    wechat_app_secret: str = ""

    # MySQL: 默认 root/123456 只够本地; mysql_auto_init=true 会在启动时建库建表
    mysql_host: str = "localhost"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = "123456"
    mysql_database: str = "ai_learn"
    mysql_charset: str = "utf8mb4"
    mysql_pool_minsize: int = 1
    mysql_pool_maxsize: int = 10
    mysql_auto_init: bool = True

    # Log: DEBUG 会把检索与提示词细节打出来, 生产用 INFO
    log_level: str = "INFO"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
