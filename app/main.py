from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from app.api.routes import router
from app.config import settings
from app.infrastructure.db import init_db
from app.workflows.orchestrator import FulfillmentConflict

@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate()
    await init_db()
    yield

app = FastAPI(title=settings.app_name, version="0.2.0", lifespan=lifespan)
app.include_router(router)

@app.exception_handler(FulfillmentConflict)
async def fulfillment_conflict(request, error):
    return JSONResponse(status_code=409, content={"detail": str(error)})

@app.get("/", include_in_schema=False)
async def shopping_assistant():
    return RedirectResponse(url="/ui/shopper.html")

app.mount("/ui", StaticFiles(directory="ui", html=True), name="ui")
