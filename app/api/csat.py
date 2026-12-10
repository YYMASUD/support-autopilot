from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.services.csat import get_survey, record_response
from app.ui.templating import render, verify_csrf

router = APIRouter(prefix="/csat", tags=["csat"])


@router.get("/{token}")
def survey_page(token: str, request: Request, session: Session = Depends(get_session)):
    survey = get_survey(session, token)
    if survey is None:
        return render(
            request,
            "csat.html",
            survey=None,
            missing=True,
            submitted=False,
            status_code=404,
        )
    return render(
        request,
        "csat.html",
        survey=survey,
        missing=False,
        submitted=survey.submitted_at is not None,
    )


@router.post("/{token}")
def submit_survey(
    token: str,
    request: Request,
    score: int = Form(default=0),
    comment: str = Form(default="", max_length=2000),
    csrf_token: str = Form(default=""),
    session: Session = Depends(get_session),
):
    verify_csrf(request, csrf_token)
    survey = get_survey(session, token)
    if survey is None:
        return render(
            request,
            "csat.html",
            survey=None,
            missing=True,
            submitted=False,
            status_code=404,
        )

    if survey.submitted_at is not None:
        return render(request, "csat.html", survey=survey, missing=False, submitted=True)

    if score not in {1, 2, 3, 4, 5}:
        return render(
            request,
            "csat.html",
            survey=survey,
            missing=False,
            submitted=False,
            error="Please choose a rating between 1 and 5.",
            status_code=422,
        )

    record_response(session, token, score, comment)
    return render(request, "csat.html", survey=survey, missing=False, submitted=True)
