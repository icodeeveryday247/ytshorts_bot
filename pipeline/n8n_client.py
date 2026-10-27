"""n8n Automation Dispatcher & Webhook Client for Shorts Studio Pro.
Enables bidirectional communication between Shorts Studio Pro and n8n Cloud.
Dispatches lifecycle events (detected, rendered, published, error) to n8n workflows.
"""
import logging
import asyncio
import aiohttp
from typing import Any
import config

logger = logging.getLogger(__name__)

async def send_callback(callback_url: str, payload: dict[str, Any], timeout: int = 15) -> bool:
    """
    Sends an HTTP POST webhook callback with job results to n8n or any third-party webhook listener.
    """
    if not callback_url:
        return False

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "ShortsStudioPro-WebhookDispatcher/2.0"
    }
    if config.WEBHOOK_SECRET:
        headers["X-Webhook-Secret"] = config.WEBHOOK_SECRET

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.post(callback_url, json=payload, headers=headers) as resp:
                if resp.status in (200, 201, 202, 204):
                    logger.info(f"Successfully dispatched webhook callback to {callback_url} (HTTP {resp.status})")
                    return True
                else:
                    text = await resp.text()
                    logger.warning(f"Webhook callback to {callback_url} returned HTTP {resp.status}: {text[:200]}")
                    return False
    except Exception as e:
        logger.warning(f"Failed to deliver webhook callback to {callback_url}: {e}")
        return False

async def dispatch_event(event_type: str, data: dict[str, Any]) -> bool:
    """
    Dispatches a structured event to n8n Cloud webhook endpoint if N8N_URL is configured.
    Examples of event_type:
    - 'video.rendered': Video is ready for review or distribution
    - 'video.published': Video published to YouTube (trigger cross-posting to TikTok/IG/FB)
    - 'post.detected': New video detected on monitored source
    - 'post.discarded': Post rejected by user
    """
    webhook_url = getattr(config, "N8N_WEBHOOK_URL", "")
    if not webhook_url:
        if not getattr(config, "N8N_URL", ""):
            return False
        base_url = config.N8N_URL.rstrip('/')
        webhook_url = f"{base_url}/webhook/shorts-event"

    payload = {
        "event": event_type,
        "timestamp": asyncio.get_event_loop().time(),
        "data": data
    }

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "ShortsStudioPro-n8nClient/2.0"
    }
    if config.N8N_API_KEY:
        headers["Authorization"] = f"Bearer {config.N8N_API_KEY}"
    if config.WEBHOOK_SECRET:
        headers["X-Webhook-Secret"] = config.WEBHOOK_SECRET

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.post(webhook_url, json=payload, headers=headers) as resp:
                if resp.status in (200, 201, 202, 204):
                    logger.info(f"Dispatched n8n event '{event_type}' to {webhook_url}")
                    return True
                else:
                    logger.debug(f"n8n event dispatch '{event_type}' returned HTTP {resp.status}")
                    return False
    except Exception as e:
        logger.debug(f"n8n event dispatch skipped or unreachable: {e}")
        return False
