"""FastAPI application entrypoint for DPR SENTINEL."""

from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import admin, audit, auth, documents, findings, projects, reports, scrutiny
from app.core.config import get_settings
from app.core.database import Base, SessionLocal, engine
import app.models  # noqa: F401

settings = get_settings()


def bootstrap_admin_if_configured(db) -> bool:
    """Create initial production ADMIN from environment secrets if not already present."""
    if not settings.BOOTSTRAP_ADMIN_USERNAME or not settings.BOOTSTRAP_ADMIN_PASSWORD:
        return False
    if len(settings.BOOTSTRAP_ADMIN_PASSWORD) < 10:
        raise ValueError("BOOTSTRAP_ADMIN_PASSWORD must be at least 10 characters.")

    from app.core.audit import record_audit_event
    from app.core.security import hash_password
    from app.models.core import User

    existing = db.query(User).filter(User.username == settings.BOOTSTRAP_ADMIN_USERNAME).first()
    if existing:
        return False

    admin_user = User(
        username=settings.BOOTSTRAP_ADMIN_USERNAME,
        email=settings.BOOTSTRAP_ADMIN_EMAIL or f"{settings.BOOTSTRAP_ADMIN_USERNAME}@nhai.local",
        full_name="NHAI Chief Administrator",
        role="ADMIN",
        password_hash=hash_password(settings.BOOTSTRAP_ADMIN_PASSWORD),
        is_active=True,
    )
    db.add(admin_user)
    db.flush()
    record_audit_event(
        db,
        user_id=admin_user.id,
        user_role="SYSTEM",
        action="BOOTSTRAP_ADMIN_CREATED",
        justification=f"Provisioned initial ADMIN '{admin_user.username}' from environment configuration.",
    )
    db.commit()
    return True


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        bootstrap_admin_if_configured(db)
        from app.benchmarks.seed import seed_benchmarks_and_users
        seed_benchmarks_and_users(db, force_reseed_benchmarks=False)
    finally:
        db.close()
    yield


app = FastAPI(
    title="DPR SENTINEL — NHAI Deterministic Scrutiny Workbench",
    version="1.0.0",
    description="Deterministic Neuro-Symbolic Platform for Automated Review of Highway DPRs.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.get("/health")
def health():
    return {"status": "ok", "service": settings.APP_NAME, "env": settings.APP_ENV}


app.include_router(auth.router, prefix=settings.API_V1_PREFIX)
app.include_router(projects.router, prefix=settings.API_V1_PREFIX)
app.include_router(documents.router, prefix=settings.API_V1_PREFIX)
app.include_router(scrutiny.router, prefix=settings.API_V1_PREFIX)
app.include_router(findings.router, prefix=settings.API_V1_PREFIX)
app.include_router(audit.router, prefix=settings.API_V1_PREFIX)
app.include_router(reports.router, prefix=settings.API_V1_PREFIX)
app.include_router(admin.router, prefix=settings.API_V1_PREFIX)
