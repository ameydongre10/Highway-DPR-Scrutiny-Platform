"""Pydantic v2 API schemas for DPR SENTINEL."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, EmailStr, Field


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    user: "UserOut"


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=4, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str


class PublicRegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=128)
    password: str = Field(..., min_length=8, max_length=128)


class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=128)
    role: str = Field(..., pattern="^(ADMIN|LEAD_ENGINEER|REVIEWER|CONSULTANT|VIEWER)$")
    password: str = Field(..., min_length=8, max_length=128)


class UserRoleUpdate(BaseModel):
    role: Optional[str] = Field(None, pattern="^(ADMIN|LEAD_ENGINEER|REVIEWER|CONSULTANT|VIEWER)$")
    is_active: Optional[bool] = None


class UserOut(BaseModel):
    id: str
    username: str
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class ProjectCreate(BaseModel):
    project_code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=3, max_length=255)
    nh_number: str = Field(..., min_length=2, max_length=64)
    state: str = Field(..., min_length=2, max_length=64)
    road_configuration: str = "4-LANE_DIVIDED"
    terrain_type: str = "PLAIN"
    design_speed_kmph: int = 100
    rule_pack_id: str = "IRC:SP:84-2019"
    start_chainage_m: float = 0.0
    end_chainage_m: float = 0.0
    package_code: Optional[str] = None
    package_title: Optional[str] = None
    consultant_name: Optional[str] = None


class ProjectOut(BaseModel):
    id: str
    project_code: str
    name: str
    nh_number: str
    state: str
    road_configuration: str
    terrain_type: str
    design_speed_kmph: int
    rule_pack_id: str
    start_chainage_m: float
    end_chainage_m: float
    is_synthetic_benchmark: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class RevisionCreate(BaseModel):
    revision_label: str = Field(..., min_length=1, max_length=32)
    notes: str = ""


class RevisionOut(BaseModel):
    id: str
    project_id: str
    revision_label: str
    revision_number: int
    notes: str
    gate1_status: str
    gate2_status: str
    gate2_remarks: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class Gate2SignOffRequest(BaseModel):
    decision: str = Field(..., pattern="^(SIGNED_OFF|REJECTED)$")
    remarks: str = Field(..., min_length=5, max_length=2000)


class ScheduleDeviationCreate(BaseModel):
    track: str = "MCW"
    start_chainage_m: float
    end_chainage_m: float
    parameter: str
    approved_value: float
    unit: str = ""
    approval_reference: str
    notes: str = ""


class FindingDecisionCreate(BaseModel):
    decision: str = Field(..., pattern="^(APPROVED|REJECTED|COMMENT)$")
    justification: str = Field(..., min_length=3, max_length=2000)


class EvidenceOut(BaseModel):
    id: str
    document_id: str
    document_filename: Optional[str] = None
    document_sha256: str
    page_number: int
    bbox: Optional[Dict[str, float]] = None
    comparison_role: str
    extracted_snippet: str
    coordinates_available: bool


class DecisionOut(BaseModel):
    id: str
    user_id: str
    user_role: str
    decision: str
    justification: str
    created_at: datetime

    model_config = {"from_attributes": True}


class FindingOut(BaseModel):
    id: str
    finding_code: str
    project_id: str
    revision_id: str
    category: str
    severity: str
    proof_class: str
    gate_1_blocker: bool
    title: str
    description: str
    rule_id: Optional[str] = None
    rule_version: Optional[str] = None
    clause_ref: Optional[str] = None
    verification_method: str
    extracted_value: str
    expected_value: str
    track: Optional[str] = None
    chainage_m: Optional[float] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    financial_impact_inr: Decimal
    ai_assisted: bool
    ai_tainted: bool
    schedule_d_suppressed: bool
    fingerprint_sha256: str
    status: str
    created_at: datetime
    evidences: List[EvidenceOut] = []
    decisions: List[DecisionOut] = []

    model_config = {"from_attributes": True}
