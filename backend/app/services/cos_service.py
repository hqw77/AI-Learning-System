"""腾讯云 COS 对象存储: 只用来存 AI 生成的题目配图.

图片不落本地磁盘而是先传 COS 再返回 URL: 容器重启不丢文件, 小程序端也能直连 CDN.
"""

from __future__ import annotations

import asyncio
from functools import lru_cache

import structlog
from qcloud_cos import CosConfig, CosS3Client

from app.core.config import get_settings

logger = structlog.get_logger()


# 客户端内部维护连接池, 进程内复用一份即可; 配置只在启动时读一次, 改了要重启
@lru_cache
def _get_cos_client() -> CosS3Client:
    settings = get_settings()
    config = CosConfig(
        Region=settings.cos_region,
        SecretId=settings.cos_secret_id,
        SecretKey=settings.cos_secret_key,
        Scheme="https",
    )
    return CosS3Client(config)


def _build_public_url(key: str) -> str:
    settings = get_settings()
    # 配了自定义域名(CDN)就用它; 否则回落到 bucket 默认域名, 地域写错就是 404
    if settings.cos_domain:
        return f"https://{settings.cos_domain}/{key}"
    return f"https://{settings.cos_bucket}.cos.{settings.cos_region}.myqcloud.com/{key}"


def _put_object_sync(data: bytes, key: str, content_type: str) -> None:
    settings = get_settings()
    client = _get_cos_client()
    client.put_object(
        Bucket=settings.cos_bucket,
        Body=data,
        Key=key,
        ContentType=content_type,
    )


async def upload_image_bytes(data: bytes, key: str, content_type: str = "image/png") -> str:
    """上传图片字节并返回公网 URL; COS 未配置时直接抛, 由调用方决定是否降级.

    COS SDK 是同步阻塞的, 必须走 to_thread, 否则一次上传就卡住整个事件循环.
    """
    settings = get_settings()
    if not (settings.cos_secret_id and settings.cos_secret_key and settings.cos_bucket and settings.cos_region):
        raise RuntimeError("COS 未配置，无法上传图片")

    await asyncio.to_thread(_put_object_sync, data, key, content_type)
    url = _build_public_url(key)
    logger.info("cos_upload_success", key=key)
    return url
