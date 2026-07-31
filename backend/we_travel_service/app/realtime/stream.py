import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from .bus import CHANNEL, get_async_redis

router = APIRouter()


@router.get("/realtime/stream")
async def stream(request: Request):
    async def event_generator():
        redis_client = get_async_redis()
        pubsub = redis_client.pubsub()
        await pubsub.subscribe(CHANNEL)
        try:
            yield "retry: 3000\n\n"
            while True:
                if await request.is_disconnected():
                    break
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15.0)
                if message and message.get("type") == "message":
                    yield f"data: {message['data']}\n\n"
                else:
                    # Keepalive comment so idle proxies/load balancers don't time
                    # the connection out while waiting for the next real event.
                    yield ": keepalive\n\n"
        finally:
            await pubsub.unsubscribe(CHANNEL)
            await pubsub.aclose()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
