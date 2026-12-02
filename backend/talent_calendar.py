"""FastAPI router for Step 5c Google Calendar slot lookup, deep-links, and Meet booking."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request, Response

from backend.auth import get_or_create_current_user
from backend.talent import (
    AvailabilityCheckPayload,
    ScheduleInterviewPayload,
    check_candidate_availability,
    get_candidate_calendar_booking_info,
    list_google_calendar_events,
    run_talent_op,
    schedule_candidate_interview,
)

router = APIRouter(prefix="/talent/calendar", tags=["Talent Calendar"])


@router.get("/events")
def calendar_events(
    request: Request,
    response: Response,
    time_min: str | None = Query(default=None),
    time_max: str | None = Query(default=None),
    max_results: int = Query(default=15, ge=1, le=50),
) -> dict:
    """List upcoming Google Calendar events so HR can inspect free slots before booking."""
    user, _ = get_or_create_current_user(request, response)
    return run_talent_op(
        lambda: list_google_calendar_events(
            user_id=user["id"],
            organization_id=user["organization_id"],
            time_min=time_min,
            time_max=time_max,
            max_results=max_results,
        )
    )


@router.get("/candidates/{candidate_id}/booking-link")
def candidate_booking_link(
    candidate_id: str,
    request: Request,
    response: Response,
    start_time: str | None = Query(default=None),
    duration_minutes: int = Query(default=45, ge=15, le=180),
    interviewer_emails: str = Query(default=""),
    notes: str | None = Query(default=None),
) -> dict:
    """Return a pre-filled Google Calendar compose URL and saved event link for a candidate."""
    user, _ = get_or_create_current_user(request, response)
    interviewers = [e.strip() for e in interviewer_emails.split(",") if e.strip()]
    return run_talent_op(
        lambda: get_candidate_calendar_booking_info(
            organization_id=user["organization_id"],
            user_id=user["id"],
            candidate_id=candidate_id,
            start_time=start_time,
            duration_minutes=duration_minutes,
            interviewer_emails=interviewers,
            notes=notes,
        )
    )


@router.post("/candidates/{candidate_id}/availability")
def calendar_check_availability(
    candidate_id: str,
    payload: AvailabilityCheckPayload,
    request: Request,
    response: Response,
) -> dict:
    """Check interviewer Google Calendar Free/Busy availability."""
    user, _ = get_or_create_current_user(request, response)
    return run_talent_op(
        lambda: check_candidate_availability(
            organization_id=user["organization_id"],
            user_id=user["id"],
            candidate_id=candidate_id,
            payload=payload,
            actor_name=user.get("display_name") or user.get("email") or user["id"],
        )
    )


@router.post("/candidates/{candidate_id}/book")
def calendar_book_interview(
    candidate_id: str,
    payload: ScheduleInterviewPayload,
    request: Request,
    response: Response,
) -> dict:
    """Create Google Calendar + Google Meet event and send candidate invite via Gmail."""
    user, _ = get_or_create_current_user(request, response)
    return run_talent_op(
        lambda: schedule_candidate_interview(
            organization_id=user["organization_id"],
            user_id=user["id"],
            candidate_id=candidate_id,
            payload=payload,
            actor_name=user.get("display_name") or user.get("email") or user["id"],
        )
    )
