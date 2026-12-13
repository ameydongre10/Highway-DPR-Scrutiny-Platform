"""Authentication endpoints with JWT short-lived access tokens & refresh-token rotation."""

from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import (
    create_access_token,
    create_refresh_token,
    get_current_user,
    hash_password,
    hash_token,
    login_rate_limiter,
    verify_password,
)
from app.models.core import RefreshToken, User
from app.schemas.api import LoginRequest, PublicRegisterRequest, RefreshRequest, TokenResponse, UserOut

router = APIRouter(prefix="/auth", tags=["Authentication"])
settings = get_settings()


@router.get("/demo-info")
def get_demo_info():
    """Expose privileged demo hints ONLY in non-production; expose read-only viewer sandbox flag."""
    demo_enabled = settings.ENABLE_PUBLIC_DEMO_CREDENTIALS and settings.APP_ENV != "production"
    base = {
        "demo_enabled": demo_enabled,
        "viewer_sandbox_enabled": settings.ENABLE_VIEWER_SANDBOX,
    }
    if not demo_enabled:
        return base
    return {
        **base,
        "notice": "Synthetic benchmark & local evaluation mode only. Disabled in production.",
        "accounts": [
            {"username": "admin_nhai", "role": "ADMIN"},
            {"username": "lead_eng", "role": "LEAD_ENGINEER"},
            {"username": "reviewer_1", "role": "REVIEWER"},
            {"username": "consultant_dpr", "role": "CONSULTANT"},
            {"username": "viewer_hq", "role": "VIEWER"},
        ],
    }


@router.post("/viewer-sandbox", response_model=TokenResponse)
def login_viewer_sandbox(request: Request, db: Session = Depends(get_db)):
    """Sign in strictly as read-only VIEWER for public synthetic benchmark exploration."""
    if not settings.ENABLE_VIEWER_SANDBOX:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Read-only viewer sandbox is disabled on this deployment.",
        )

    from app.benchmarks.seed import ensure_viewer_sandbox_seeded

    viewer = ensure_viewer_sandbox_seeded(db)
    access_token = create_access_token(viewer.id, viewer.username, viewer.role)
    raw_refresh = create_refresh_token()
    rt = RefreshToken(
        user_id=viewer.id,
        token_hash=hash_token(raw_refresh),
        expires_at=datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(rt)
    record_audit_event(
        db,
        user_id=viewer.id,
        user_role=viewer.role,
        action="VIEWER_SANDBOX_LOGIN",
        justification="Authenticated read-only VIEWER sandbox session",
    )
    db.commit()

    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        user=UserOut.model_validate(viewer),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def public_register(payload: PublicRegisterRequest, request: Request, db: Session = Depends(get_db)):
    """Public self-registration strictly provisions read-only VIEWER role (prevents privilege escalation)."""
    client_ip = request.client.host if request.client else "unknown"
    login_rate_limiter.check_and_record(f"reg:{client_ip}")

    uname = payload.username.strip()
    email = payload.email.strip().lower()
    if db.query(User).filter((User.username == uname) | (User.email == email)).first():
        raise HTTPException(status_code=409, detail="Username or email already registered")

    user = User(
        username=uname,
        email=email,
        full_name=payload.full_name.strip(),
        role="VIEWER",  # Strictly hardcoded; ADMIN must promote via /api/v1/admin/users/{id}
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(user)
    db.flush()

    access_token = create_access_token(user.id, user.username, user.role)
    raw_refresh = create_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(raw_refresh),
            expires_at=datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
    )
    record_audit_event(
        db,
        user_id=user.id,
        user_role=user.role,
        action="PUBLIC_VIEWER_REGISTERED",
        justification=f"Self-registered read-only VIEWER account '{user.username}'",
    )
    db.commit()
    db.refresh(user)

    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        user=UserOut.model_validate(user),
    )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    client_ip = request.client.host if request.client else "unknown"
    ident = payload.username.strip()
    rate_key = f"{client_ip}:{ident.lower()}"
    login_rate_limiter.check_and_record(rate_key)

    user = db.query(User).filter((User.username == ident) | (User.email == ident)).first()
    if not user or not user.is_active or not verify_password(payload.password, user.password_hash):
        record_audit_event(
            db,
            user_id=user.id if user else None,
            user_role=user.role if user else "ANONYMOUS",
            action="LOGIN_FAILED",
            justification=f"Failed login attempt for username '{payload.username}' from {client_ip}",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    login_rate_limiter.reset(rate_key)
    access_token = create_access_token(user.id, user.username, user.role)
    raw_refresh = create_refresh_token()
    rt = RefreshToken(
        user_id=user.id,
        token_hash=hash_token(raw_refresh),
        expires_at=datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(rt)
    record_audit_event(
        db,
        user_id=user.id,
        user_role=user.role,
        action="LOGIN_SUCCESS",
        justification=f"Authenticated user {user.username}",
    )
    db.commit()

    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        user=UserOut.model_validate(user),
    )


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(payload: RefreshRequest, db: Session = Depends(get_db)):
    """Rotate refresh token securely; revoke chain if reuse is detected."""
    t_hash = hash_token(payload.refresh_token)
    rt = db.query(RefreshToken).filter(RefreshToken.token_hash == t_hash).first()
    if not rt:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")

    now = datetime.now(timezone.utc)
    exp = rt.expires_at if rt.expires_at.tzinfo else rt.expires_at.replace(tzinfo=timezone.utc)
    if rt.revoked or exp < now:
        # Token reuse attempt: revoke all active tokens for user
        db.query(RefreshToken).filter(RefreshToken.user_id == rt.user_id).update({"revoked": True})
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token expired or revoked")

    user = db.query(User).filter(User.id == rt.user_id).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user")

    new_raw = create_refresh_token()
    new_hash = hash_token(new_raw)
    rt.revoked = True
    rt.replaced_by_hash = new_hash

    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=new_hash,
            expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
    )
    db.commit()

    return TokenResponse(
        access_token=create_access_token(user.id, user.username, user.role),
        refresh_token=new_raw,
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        user=UserOut.model_validate(user),
    )


@router.post("/logout")
def logout(payload: RefreshRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    t_hash = hash_token(payload.refresh_token)
    rt = db.query(RefreshToken).filter(RefreshToken.token_hash == t_hash, RefreshToken.user_id == current_user.id).first()
    if rt:
        rt.revoked = True
    record_audit_event(
        db,
        user_id=current_user.id,
        user_role=current_user.role,
        action="LOGOUT",
        justification=f"User {current_user.username} logged out",
    )
    db.commit()
    return {"status": "logged_out"}


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)):
    return UserOut.model_validate(current_user)
