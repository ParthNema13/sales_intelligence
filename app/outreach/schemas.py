from typing import Literal

from pydantic import BaseModel, Field

# label, default word limit, whether it is an email (has a subject line)
MESSAGE_TYPES = {
    "cold_email": {"label": "cold email", "max_words": 130, "email": True},
    "follow_up": {"label": "follow-up email", "max_words": 80, "email": True},
    "linkedin": {"label": "LinkedIn connection message", "max_words": 60, "email": False},
    "intro": {"label": "short introduction email", "max_words": 90, "email": True},
}


class GenerateRequest(BaseModel):
    customer_id: str = Field(min_length=12, max_length=40)
    research_report_id: str | None = None
    message_type: Literal["cold_email", "follow_up", "linkedin", "intro"] = "cold_email"
    target_role: str = Field("", max_length=100)
    target_name: str = Field("", max_length=100)
    tone: Literal["professional", "friendly", "direct", "consultative"] = "professional"
    call_to_action: str = Field("", max_length=200)
    additional_prompt: str = Field("", max_length=1000)
    max_words: int | None = Field(None, ge=30, le=250)


class DraftUpdate(BaseModel):
    subject: str = Field("", max_length=200)
    body: str = Field(..., min_length=1, max_length=5000)
