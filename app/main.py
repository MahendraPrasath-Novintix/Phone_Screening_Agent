from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.screening import router as screening_router
from app.api.voice import router as voice_router
from app.api.webhooks import router as webhook_router
from app.database.repository import initialize


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize()
    yield


app = FastAPI(
    title="HireX AI Voice Screening Agent",
    version="0.1.0",
    description="Novintix candidate screening service. Use synthetic candidate data during development.",
    lifespan=lifespan,
)
app.include_router(screening_router)
app.include_router(webhook_router)
app.include_router(voice_router)


@app.get("/health", tags=["health"])
def health():
    return {"status": "ok"}
