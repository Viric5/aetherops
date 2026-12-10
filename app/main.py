from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from app.api.routes import router
from app.config import settings
from app.infrastructure.db import init_db

@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate()
    await init_db()
    yield

app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.include_router(router)

@app.get("/", include_in_schema=False)
async def dashboard():
    return RedirectResponse(url="/ui/")

app.mount("/ui", StaticFiles(directory="ui", html=True), name="ui")
