import asyncio
import json
import redis
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from .bus import CHANNEL, get_async_redis

router = APIRouter()


@router.get("/realtime/stream")
async def stream(request: Request):
    async def event_generator():
        redis_client = get_async_redis()
        pubsub = redis_client.pubsub()
        try:
            await pubsub.subscribe(CHANNEL)
            yield "retry: 10000\n\n"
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
        except (redis.RedisError, ConnectionError, OSError) as e:
            print(f"[Realtime Stream - we_travel] Redis connection failed (is Redis running?): {e}")
            yield "event: error\ndata: Realtime updates unavailable (Redis offline)\n\n"
            return
        finally:
            try:
                await pubsub.unsubscribe(CHANNEL)
            except Exception:
                pass
            try:
                await pubsub.aclose()
            except Exception:
                pass

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
