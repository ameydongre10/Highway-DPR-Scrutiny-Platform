"""Admin User & Role Management, System Settings, and Synthetic Benchmark Controller."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import ALL_ROLES, hash_password, require_roles
from app.models.core import User
from app.schemas.api import UserCreate, UserOut, UserRoleUpdate

router = APIRouter(prefix="/admin", tags=["User Management & System Settings"])
settings = get_settings()


@router.get("/users", response_model=List[UserOut])
def list_users(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN"])),
):
    return db.query(User).order_by(User.created_at.asc()).all()


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN"])),
):
    if db.query(User).filter((User.username == payload.username) | (User.email == payload.email)).first():
        raise HTTPException(status_code=409, detail="Username or email already registered")
    user = User(
        username=payload.username,
        email=payload.email,
        full_name=payload.full_name,
        role=payload.role,
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(user)
    db.flush()
    record_audit_event(
        db,
        user_id=current_user.id,
        user_role=current_user.role,
        action="USER_CREATED",
        justification=f"Created user '{user.username}' with role {user.role}",
    )
    db.commit()
    db.refresh(user)
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user_role(
    user_id: str,
    payload: UserRoleUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN"])),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.role is not None:
        user.role = payload.role
    if payload.is_active is not None:
        user.is_active = payload.is_active
    record_audit_event(
        db,
        user_id=current_user.id,
        user_role=current_user.role,
        action="USER_UPDATED",
        justification=f"Updated user '{user.username}' role={user.role} active={user.is_active}",
    )
    db.commit()
    db.refresh(user)
    return user


@router.get("/settings")
def get_system_settings(
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    """Expose sanitized non-secret runtime configuration for System Settings page."""
    return {
        "app_name": settings.APP_NAME,
        "app_env": settings.APP_ENV,
        "storage_backend": settings.STORAGE_BACKEND,
        "celery_eager_mode": settings.CELERY_TASK_ALWAYS_EAGER,
        "database_dialect": "sqlite" if settings.DATABASE_URL.startswith("sqlite") else "postgresql",
        "max_upload_size_mb": settings.MAX_UPLOAD_SIZE_MB,
        "vision_assist_enabled": settings.VISION_ASSIST_ENABLED,
        "demo_credentials_exposed": settings.ENABLE_PUBLIC_DEMO_CREDENTIALS and settings.APP_ENV != "production",
        "air_gapped_ready": not settings.VISION_ASSIST_ENABLED,
    }


@router.post("/benchmarks/seed")
def trigger_benchmark_seed(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "LEAD_ENGINEER"])),
):
    """Ensure synthetic NH-44 and sanitized NH-753B benchmark packages are seeded and scrutinized."""
    from app.benchmarks.seed import seed_benchmarks_and_users

    summary = seed_benchmarks_and_users(db, force_reseed_benchmarks=True)
    return summary
