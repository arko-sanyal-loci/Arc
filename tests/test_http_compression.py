import gzip

import httpx
import pytest
from fastapi import FastAPI, Request
from starlette.middleware.gzip import GZipMiddleware

from core.http_compression import GzipRequestMiddleware


@pytest.mark.asyncio
async def test_gzip_json_round_trip_and_bounded_expansion():
    app = FastAPI()
    app.add_middleware(GZipMiddleware, minimum_size=1)
    app.add_middleware(GzipRequestMiddleware)

    @app.post("/echo")
    async def echo(request: Request):
        return {"message": (await request.json())["message"]}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        data = gzip.compress(b'{"message":"hello"}')
        response = await client.post("/echo", content=data,
                                     headers={"Content-Encoding": "gzip", "Accept-Encoding": "gzip"})
        assert response.status_code == 200
        assert response.json() == {"message": "hello"}
        bad = await client.post("/echo", content=b"not-gzip",
                                headers={"Content-Encoding": "gzip"})
        assert bad.status_code == 400
        bomb = await client.post("/echo", content=gzip.compress(b"x" * (9 * 1024 * 1024)),
                                 headers={"Content-Encoding": "gzip"})
        assert bomb.status_code == 413
