from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
import structlog
from src.core.config import settings
from src.core.database import init_db, close_db
from src.api.v1 import (auth, pumps, attendants, events, sales, reconciliation,
                    dashboard, live, crm, udhaar, admin, tank, reports, wallet, logistic,
                    employee, investor, hydrotesting, accounting, credit,
                    inventory, payment, invoice_api, subscriptions, admin_subscriptions,
                    announcements, attendance_mgmt, leave_mgmt, salary_mgmt, shifts,
                    user_wallet, webhooks, compliance, platform_content, support, copilot,
                    monitoring)
from src.api.v1 import settings as settings_router
from src.api.v1 import stock_register
from src.services.invoice_scheduler import start_scheduler, stop_scheduler

log = structlog.get_logger()

from fastapi.staticfiles import StaticFiles
import os

load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    prod_issues = settings.validate_production_security()
    if prod_issues:
        for issue in prod_issues:
            log.critical("Unsafe production configuration detected", issue=issue)
        raise RuntimeError("Unsafe production configuration; fix all reported settings before startup")

    database_initialized = False
    scheduler_started = False
    try:
        await init_db()
        database_initialized = True
        log.info("MongoDB connected successfully")

        start_scheduler()
        scheduler_started = True

        if settings.is_dev_seeding_enabled():
            from src.db.models.support import seed_support_tickets
            await seed_support_tickets()
            log.info("Support tickets checked/seeded successfully")
        else:
            log.info("Skipping demo support ticket seeding outside development environment")

        if settings.is_dev_seeding_enabled():
            from src.db.models.platform_content import seed_platform_content
            await seed_platform_content()
            log.info("Development platform statistics and testimonials seeded successfully")
        else:
            log.info("Skipping development platform content seeding")

        yield
    except Exception as exc:
        log.error("Application startup failed", error=str(exc), exc_info=True)
        raise
    finally:
        if scheduler_started:
            stop_scheduler()
        if database_initialized:
            await close_db()


app = FastAPI(
    title="Fuelflux Backend",
    description="AI-Powered Petrol Pump Management System",
    version="1.0.0",
    lifespan=lifespan
)
os.makedirs("public/uploads/logos", exist_ok=True)
app.mount("/uploads", StaticFiles(directory="public/uploads"), name="uploads")

if settings.is_production():
    _base_cors_origins = [
        origin.strip().rstrip("/")
        for origin in (settings.CORS_ORIGINS or "").split(",")
        if origin.strip()
    ]
    _allow_origin_regex = None
else:
    _base_cors_origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
        "http://localhost:3002",
        "http://127.0.0.1:3002",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "https://fuelflux-sand.vercel.app",
        "https://fuelfluxweb-2-main.vercel.app",
    ]
    if settings.CORS_ORIGINS:
        _base_cors_origins.extend(
            origin.strip().rstrip("/")
            for origin in settings.CORS_ORIGINS.split(",")
            if origin.strip()
        )
    _allow_origin_regex = r"^https?://(localhost|127\.0\.0\.1)(:[0-9]+)?$|^https://.*\.vercel\.app$|^https://[a-zA-Z0-9-]+\.ngrok(-free)?\.(app|dev|io)$"

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(dict.fromkeys(_base_cors_origins)),
    allow_origin_regex=_allow_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=()")
    return response

# Include Routers
app.include_router(auth.router, prefix=settings.API_V1_STR, tags=["auth"])
app.include_router(pumps.router, prefix=settings.API_V1_STR, tags=["pumps"])
app.include_router(attendants.router, prefix=settings.API_V1_STR, tags=["attendants"])
app.include_router(events.router, prefix=settings.API_V1_STR)
app.include_router(sales.router, prefix=settings.API_V1_STR)
app.include_router(reconciliation.router, prefix=settings.API_V1_STR)
app.include_router(dashboard.router, prefix=settings.API_V1_STR)
app.include_router(accounting.router, prefix=settings.API_V1_STR)
app.include_router(crm.router, prefix=settings.API_V1_STR)
app.include_router(invoice_api.router, prefix=settings.API_V1_STR)
app.include_router(udhaar.router, prefix=settings.API_V1_STR)
app.include_router(admin.router, prefix=settings.API_V1_STR)
app.include_router(tank.router, prefix=settings.API_V1_STR)
app.include_router(reports.router, prefix=settings.API_V1_STR)
app.include_router(wallet.router, prefix=settings.API_V1_STR)
app.include_router(logistic.router, prefix=settings.API_V1_STR)
app.include_router(employee.router, prefix=settings.API_V1_STR)
app.include_router(investor.router, prefix=settings.API_V1_STR)
app.include_router(investor.admin_router, prefix=settings.API_V1_STR)
app.include_router(hydrotesting.router, prefix=settings.API_V1_STR)
app.include_router(live.router, prefix=settings.API_V1_STR)
app.include_router(credit.router, prefix=settings.API_V1_STR)
app.include_router(payment.router, prefix=settings.API_V1_STR)
app.include_router(inventory.router, prefix=settings.API_V1_STR)
app.include_router(stock_register.router, prefix=settings.API_V1_STR)
app.include_router(settings_router.router, prefix=settings.API_V1_STR)
app.include_router(subscriptions.router, prefix=settings.API_V1_STR)
app.include_router(admin_subscriptions.router, prefix=settings.API_V1_STR)
# Workforce management
app.include_router(announcements.router, prefix=settings.API_V1_STR)
app.include_router(attendance_mgmt.router, prefix=settings.API_V1_STR)
app.include_router(leave_mgmt.router, prefix=settings.API_V1_STR)
app.include_router(salary_mgmt.router, prefix=settings.API_V1_STR)
app.include_router(shifts.router, prefix=settings.API_V1_STR)
app.include_router(user_wallet.router, prefix=settings.API_V1_STR)
app.include_router(webhooks.router, prefix=settings.API_V1_STR)
app.include_router(compliance.router, prefix=settings.API_V1_STR)
app.include_router(platform_content.router, prefix=settings.API_V1_STR)
app.include_router(support.router, prefix=settings.API_V1_STR)
app.include_router(copilot.router, prefix=settings.API_V1_STR)
app.include_router(monitoring.router, prefix=settings.API_V1_STR)




@app.get("/")
@app.get("/health")
@app.get(f"{settings.API_V1_STR}/health")
async def root():
    return {"message": "Fuelflux Backend is running 🚀", "status": "healthy", "db": "MongoDB"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)