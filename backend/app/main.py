import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.database import init_db
from app.core.timeseries import init_timeseries_db
from app.routers import assistant, calendar, lights, meals, picnic, recipes, sensors, shopping, spending, tasks, thermostats, vacations, vacuum
from app.services.ble_sensors import run_ble_sensor_loop
from app.services.grocery_sync import run_grocery_sync_loop
from app.services.ics_sync import run_ics_sync_loop
from app.services.sensor_history import run_sensor_sampler_loop
from app.services.shelly_trv import run_trv_poll_loop
from app.services.speaker import run_speaker_loop
from app.services.vacation import run_vacation_loop
from app.services.vacuum_scheduler import run_vacuum_scheduler_loop
from app.services.wiz_lights import run_wiz_poll_loop

# Set up before anything logs, so lines from startup are not lost.
logging.basicConfig(level=logging.INFO, format="%(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    await init_timeseries_db()
    sync_task = asyncio.create_task(run_ics_sync_loop())
    vacuum_task = asyncio.create_task(run_vacuum_scheduler_loop())
    sensor_task = asyncio.create_task(run_ble_sensor_loop())
    history_task = asyncio.create_task(run_sensor_sampler_loop())
    trv_task = asyncio.create_task(run_trv_poll_loop())
    grocery_task = asyncio.create_task(run_grocery_sync_loop())
    vacation_task = asyncio.create_task(run_vacation_loop())
    wiz_task = asyncio.create_task(run_wiz_poll_loop())
    speaker_task = asyncio.create_task(run_speaker_loop(app))
    yield
    sync_task.cancel()
    vacuum_task.cancel()
    sensor_task.cancel()
    history_task.cancel()
    trv_task.cancel()
    grocery_task.cancel()
    vacation_task.cancel()
    wiz_task.cancel()
    speaker_task.cancel()
    for task in (sync_task, vacuum_task, sensor_task, history_task, trv_task, grocery_task, vacation_task, wiz_task, speaker_task):
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="OurHome API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(recipes.router, prefix="/api/v1")
app.include_router(meals.router, prefix="/api/v1")
app.include_router(shopping.router, prefix="/api/v1")
app.include_router(calendar.router, prefix="/api/v1")
app.include_router(vacuum.router, prefix="/api/v1")
app.include_router(vacations.router, prefix="/api/v1")
app.include_router(sensors.router, prefix="/api/v1")
app.include_router(tasks.router, prefix="/api/v1")
app.include_router(picnic.router, prefix="/api/v1")
app.include_router(thermostats.router, prefix="/api/v1")
app.include_router(lights.router, prefix="/api/v1")
app.include_router(spending.router, prefix="/api/v1")
app.include_router(assistant.router, prefix="/api/v1")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/api/v1/config")
async def config():
    return {"user1_name": settings.user1_name, "user2_name": settings.user2_name}
