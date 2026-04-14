from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import settings
from app.core.browser_manager import browser_manager
from app.routers import dashboard, ui_tests, api_tests, selectors, reports, websocket
from app.routers import pr_analyser, settings as settings_router, release_notes


@asynccontextmanager
async def lifespan(application: FastAPI):
    await browser_manager.start()
    yield
    await browser_manager.stop()


app = FastAPI(
    title=settings.APP_TITLE,
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory="app/static"), name="static")

templates = Jinja2Templates(directory="app/templates")

app.include_router(dashboard.router)
app.include_router(ui_tests.router)
app.include_router(api_tests.router)
app.include_router(selectors.router)
app.include_router(reports.router)
app.include_router(pr_analyser.router)
app.include_router(settings_router.router)
app.include_router(release_notes.router)
app.include_router(websocket.router)
