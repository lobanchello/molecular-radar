from fastapi import FastAPI

from radar.api.health import router as health_router

app = FastAPI(
	title="Molecular Radar API",
	description="API for the Molecular Radar application",
	version="0.1.0"
)
app.include_router(health_router)