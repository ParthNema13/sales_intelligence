"""Calls the LLM configured in .env once and prints exactly what came back.

    python scripts/check_llm.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from app.research.llm import get_llm_client  # noqa: E402


async def main() -> int:
    c = get_llm_client()
    if c is None:
        print("NOT CONFIGURED: set LLM_PROVIDER, LLM_API_KEY and LLM_MODEL in .env")
        return 1
    print(f"provider={c.provider} model={c.model} url={getattr(c, 'url', '?')}")
    payload = {"model": c.model, "max_tokens": 300, **getattr(c, "extra", {}),
               "messages": [{"role": "user", "content": 'Reply with exactly this JSON and nothing else: {"ok": true}'}]}
    async with httpx.AsyncClient(timeout=60) as h:
        r = await h.post(c.url, headers={"Authorization": f"Bearer {c.api_key}"}, json=payload)
    print("HTTP", r.status_code)
    try:
        body = r.json()
    except Exception:  # noqa: BLE001
        print(r.text[:500]); return 1
    if r.status_code >= 400:
        print("ERROR:", body.get("error", body)); return 1
    ch = body["choices"][0]
    print("finish_reason:", ch.get("finish_reason"))
    print("content:", repr(ch["message"].get("content")))
    print("usage:", body.get("usage"))
    return 0


sys.exit(asyncio.run(main()))
