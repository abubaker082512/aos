"""Deterministic, per-session customer closing flow for Website Brain.

Never treats a viewing inquiry as a confirmed appointment. State is kept in
conversation _system (not globals) so individual customers are isolated.
"""
from __future__ import annotations
import re
from typing import Any

YES = re.compile(r"^(?:yes|yeah|yep|sure|ok|okay|please|interested|i am interested|i'm interested|(?:yes|yeah|yep|sure|ok|okay)(?:,?\s+)(?:(?:i am|i'm)\s+)?interested|i'd like to|i would like to|haan|han|ji|jee|yes please)[.! ]*$", re.I)
NO = re.compile(r"^(?:no|no thanks|not now|later|not interested|nah)[.! ]*$", re.I)
CALLBACK = re.compile(r"\b(?:agent|someone|call\s*me|contact\s*me|follow\s*up|callback|call\s*back)\b", re.I)
VIEWING = re.compile(
    r"\b(?:viewing|visit|tour|see (?:it|the property)|book|schedule|"
    r"view\s+(?:this|the|it|here|in person))\b",
    re.I,
)
GENERIC_VIEWING_CONFIRM = re.compile(
    r"^(?:(?:yes|yeah|yep|sure|ok|okay)(?:[,.! ]+(?:please )?(?:schedule|book)(?: it| this property)?)?|"
    r"(?:please )?(?:schedule|book)(?: it| this property)|"
    r"i want to (?:view|visit)(?: it| this property| here))$",
    re.I,
)
INTEREST = re.compile(r"\b(?:interested|like (?:this|it|that one)|want (?:this|it|that one)|choose (?:this|it|that one))\b", re.I)
DECLINE_INTEREST = re.compile(r"\b(?:not interested|no thanks|not now|later|nah)\b", re.I)
PHONE = re.compile(r"(?<!\w)(\+?\d[\d\s().-]{5,22}\d)(?!\w)")

def phone_from(message: str) -> str | None:
    for match in PHONE.finditer(message or ""):
        value = match.group(1).strip()
        digits = re.sub(r"\D", "", value)
        if 7 <= len(digits) <= 15:
            return ("+" if value.startswith("+") else "") + digits
    return None

def _sys(state: dict[str, Any]) -> dict[str, Any]:
    return dict(state.get("_system") or {})

def before_action(state: dict[str, Any], message: str) -> dict[str, Any]:
    """Override only a narrow reply to an already-offered next step."""
    stage = _sys(state).get("closing_stage")
    text = (message or "").strip()
    ph = phone_from(text)
    positive_interest = bool(INTEREST.search(text) and not DECLINE_INTEREST.search(text))
    wants_visit = bool(VIEWING.search(text) and _sys(state).get("focused_property_id"))
    accepts_viewing_offer = stage == "ASK_VIEWING" and (
        YES.fullmatch(text) or VIEWING.search(text) or positive_interest
    )
    if accepts_viewing_offer or wants_visit:
        if state.get("customer_phone"):
            return {"kind": "confirmed_contact", "stage": "COMPLETE", "reason": "VIEWING"}
        return {"kind": "ask_phone", "stage": "ASK_PHONE", "reason": "VIEWING"}
    if stage == "ASK_ALTERNATIVES" and CALLBACK.search(text):
        if state.get("customer_phone"):
            return {"kind": "confirm_contact", "stage": "ASK_CONTACT_CONFIRM", "reason": "ALTERNATIVE_FOLLOWUP"}
        return {"kind": "ask_phone", "stage": "ASK_PHONE", "reason": "ALTERNATIVE_FOLLOWUP"}
    if stage == "ASK_CONTACT_CONFIRM" and YES.fullmatch(text):
        return {"kind": "confirmed_contact", "stage": "ASK_PREFERRED_TIME"}
    if stage == "ASK_CONTACT_CONFIRM" and NO.fullmatch(text):
        return {"kind": "ask_corrected_phone", "stage": "ASK_PHONE"}
    if stage == "ASK_CONTACT_CONFIRM" and ph:
        return {"kind": "link_phone", "phone": ph, "stage": "COMPLETE", "reason": "VIEWING"}
    if stage in {"ASK_VIEWING", "ASK_ALTERNATIVES", "ASK_PHONE", "ASK_WHATSAPP", "ASK_WHATSAPP_NUMBER"} and NO.fullmatch(text):
        return {"kind": "decline", "stage": "CLOSED"}
    if stage == "ASK_PHONE" and ph:
        return {"kind": "link_phone", "phone": ph, "stage": "ASK_WHATSAPP"}
    if stage == "ASK_WHATSAPP" and ph:
        return {"kind": "whatsapp_number", "phone": ph, "stage": "COMPLETE"}
    if stage == "ASK_WHATSAPP" and YES.fullmatch(text):
        return {"kind": "same_whatsapp", "stage": "COMPLETE"}
    if stage == "ASK_WHATSAPP" and (NO.fullmatch(text) or re.search(r"\b(different|another|separate)\b", text, re.I)):
        return {"kind": "ask_whatsapp", "stage": "ASK_WHATSAPP_NUMBER"}
    if stage == "ASK_WHATSAPP_NUMBER" and text.lower() in {"skip", "no whatsapp", "calls only"}:
        return {"kind": "skip_whatsapp", "stage": "COMPLETE"}
    if stage == "ASK_WHATSAPP_NUMBER" and ph:
        return {"kind": "whatsapp_number", "phone": ph, "stage": "COMPLETE"}
    if stage == "ASK_PREFERRED_TIME" and text and not NO.fullmatch(text):
        preferred_time = (
            None if GENERIC_VIEWING_CONFIRM.fullmatch(text) else text[:300]
        )
        return {"kind": "preferred_time", "preferred_time": preferred_time, "stage": "COMPLETE"}
    if stage == "ASK_PREFERRED_TIME" and NO.fullmatch(text):
        return {"kind": "preferred_time", "preferred_time": None, "stage": "COMPLETE"}
    return {}

def after_action(state: dict[str, Any], reply: str, *, action: str,
                 tool_result: dict[str, Any] | None, intervention: dict[str, Any] | None,
                 lead_linked: bool, contact_saved: bool = False, request_saved: bool = False) -> tuple[dict[str, Any], str]:
    system = _sys(state)
    intervention = intervention or {}
    kind = intervention.get("kind")
    if kind:
        system["closing_stage"] = intervention["stage"]
        if intervention.get("reason"):
            system["closing_reason"] = intervention["reason"]
        if kind == "confirmed_contact" and not request_saved:
            system["closing_stage"] = "ASK_CONTACT_CONFIRM"
        elif kind == "confirmed_contact" and request_saved:
            system["closing_stage"] = "COMPLETE"
        elif kind in {"same_whatsapp", "whatsapp_number"}:
            if kind == "same_whatsapp" and state.get("customer_phone"):
                system["customer_whatsapp"] = state["customer_phone"]
            elif kind == "whatsapp_number":
                system["customer_whatsapp"] = intervention["phone"]
            if system.get("closing_reason") == "VIEWING":
                system["closing_stage"] = "ASK_PREFERRED_TIME"
        elif kind == "skip_whatsapp" and system.get("closing_reason") == "VIEWING":
            system["closing_stage"] = "ASK_PREFERRED_TIME"
        elif kind == "link_phone":
            if not (lead_linked and contact_saved):
                system["closing_stage"] = "ASK_PHONE"
            elif system.get("closing_reason") == "VIEWING" and request_saved:
                system["closing_stage"] = "COMPLETE"
        elif kind == "decline":
            system["closing_stage"] = "CLOSED"
        elif kind == "preferred_time":
            system["closing_stage"] = "COMPLETE"
    elif action == "GET_PROPERTY_LOCATION" and isinstance(tool_result, dict) and (tool_result.get("property") or tool_result.get("properties")):
        system["closing_stage"] = "ASK_VIEWING"
    elif action == "SEARCH_PROPERTIES" and isinstance(tool_result, dict) and tool_result.get("location_fallback"):
        system["closing_stage"] = "ASK_ALTERNATIVES"
    elif action == "SEARCH_PROPERTIES":
        system.pop("closing_stage", None)
        system.pop("closing_reason", None)
    state = dict(state)
    state["_system"] = system
    return state, reply
