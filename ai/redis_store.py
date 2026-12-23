"""Best-effort Redis storage for short-lived conversation, MCP, and LLM metadata."""
import hashlib
import json
import os

from langchain_core.callbacks import BaseCallbackHandler

_client = None


def _redis():
    global _client
    if _client is None:
        try:
            from redis.asyncio import Redis
            _client = Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)
        except Exception:
            return None
    return _client


async def save_conversation(history):
    client = _redis()
    if client:
        try:
            await client.set("max:conversation", json.dumps(history), ex=3600)
        except Exception:
            pass


async def load_conversation():
    client = _redis()
    if client:
        try:
            value = await client.get("max:conversation")
            return json.loads(value) if value else []
        except Exception:
            pass
    return []


async def clear_conversation():
    client = _redis()
    if client:
        try:
            await client.delete("max:conversation")
        except Exception:
            pass


def _cacheable_tool(name):
    # Only tools whose names clearly identify read-only filesystem queries.
    return name in {"list_allowed_directories", "list_directory", "list_directory_with_sizes",
                    "directory_tree", "search_files", "get_file_info", "read_file",
                    "read_text_file", "read_multiple_files"}


async def call_mcp_tool(tool, args):
    client = _redis()
    key = "max:mcp:" + hashlib.sha256((tool.name + json.dumps(args, sort_keys=True, default=str)).encode()).hexdigest()
    if client and _cacheable_tool(tool.name):
        try:
            cached = await client.get(key)
            if cached is not None:
                return json.loads(cached)
        except Exception:
            pass
    result = await tool.ainvoke(args)
    if client and _cacheable_tool(tool.name):
        try:
            await client.set(key, json.dumps(result, default=str), ex=30)
        except Exception:
            pass
    return result


class LLMCallTracker(BaseCallbackHandler):
    """Count calls and latency without retaining prompts or model responses."""
    def on_llm_start(self, serialized, prompts, *, run_id, **kwargs):
        import time
        self._starts = getattr(self, "_starts", {})
        self._starts[str(run_id)] = time.monotonic()

    def on_llm_end(self, response, *, run_id, **kwargs):
        import asyncio
        import time
        started = getattr(self, "_starts", {}).pop(str(run_id), time.monotonic())
        async def record():
            client = _redis()
            if client:
                try:
                    pipe = client.pipeline()
                    pipe.incr("max:llm:calls")
                    pipe.hincrby("max:llm:stats", "latency_ms_total", int((time.monotonic() - started) * 1000))
                    await pipe.execute()
                except Exception:
                    pass
        try:
            asyncio.get_running_loop().create_task(record())
        except RuntimeError:
            pass
