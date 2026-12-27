from __future__ import annotations

import json
import re
from typing import Any
from backend.brain.shared_guide import guide_prompt
from backend.brain.context import build_tenant_brain_context
from backend.brain.provider_config import (
    get_provider_config,
    save_provider_config,
)
from backend.brain.providers.base import AIProviderError
from backend.brain.provider import DEFAULT_MODELS, ProviderError, generate
from backend.brain.tools import search_real_estate_inventory
from backend.brain.understanding import (
    explicit_bedrooms_from_text,
    normalize_real_estate_terms,
)
from backend.core.security import decrypt_secret, encrypt_secret
from backend.tenant.service import tenant_conn


STATE_FIELDS = {
    "intent",
    "purpose",
    "area",
    "property_type",
    "bedrooms",
    "bathrooms",
    "budget_min",
    "budget_max",
    "furnishing",
    "customer_name",
    "customer_phone",
    "preferred_viewing_time",
}


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def _safe_json_object(text: str) -> dict[str, Any]:
    clean = str(text or "").strip()

    if clean.startswith("```"):
        clean = re.sub(r"^```(?:json)?", "", clean, flags=re.I).strip()
        clean = re.sub(r"```$", "", clean).strip()

    try:
        data = json.loads(clean)
        return data if isinstance(data, dict) else {}
    except Exception:
        match = re.search(r"\{.*\}", clean, flags=re.S)

        if not match:
            return {}

        try:
            data = json.loads(match.group(0))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def get_settings(
    tenant: dict[str, Any],
    include_secret: bool = False,
) -> dict[str, Any]:
    result = get_provider_config(
        tenant,
        include_secret=include_secret,
    )

    # Current Brain UI still expects `ollama_url`.
    result["ollama_url"] = result.get("endpoint")

    return result


def save_settings(
    tenant: dict[str, Any],
    data: dict[str, Any],
) -> dict[str, Any]:
    result = save_provider_config(
        tenant,
        data,
    )

    result["ollama_url"] = result.get("endpoint")

    return result


def _provider_friendly_error(exc: ProviderError) -> str:
    mapping = {
        "provider_unreachable": "The configured AI provider could not be reached.",
        "provider_timeout": "The AI provider took too long to respond.",
        "provider_key_missing": "An API key is required for the selected AI provider.",
        "provider_auth_failed": "The AI provider rejected the configured API key.",
        "model_or_endpoint_not_found": "The configured AI model or endpoint was not found.",
        "provider_rate_limited": "The AI provider is currently rate limited.",
        "provider_request_rejected": "The AI provider rejected the request.",
        "model_output_empty": "The AI model returned an empty response.",
        "provider_response_invalid": "The AI provider returned an invalid response.",
    }

    return mapping.get(exc.code, f"AI provider error: {exc.code}")


def _call_model(
    settings: dict[str, Any],
    prompt: str,
    *,
    structured: bool,
    max_tokens: int,
    temperature: float | None = None,
) -> str:
    try:
        return generate(
            prompt,
            provider=settings["provider"],
            model=settings["model"],
            api_key=settings.get("api_key"),
            ollama_url=settings.get("ollama_url"),
            temperature=(
                float(temperature)
                if temperature is not None
                else float(settings.get("temperature") or 0.35)
            ),
            structured=structured,
            max_tokens=max_tokens,
        )
    except ProviderError as exc:
        raise ValueError(
            _provider_friendly_error(exc)
        ) from exc


def test_provider(
    tenant: dict[str, Any],
) -> dict[str, Any]:
    config = get_provider_config(
        tenant,
        include_secret=True,
    )

    context = build_tenant_brain_context(
        tenant,
        {
            "id": "00000000-0000-0000-0000-000000000000",
            "full_name": "Provider Health Check",
            "role": "SYSTEM",
        },
    )

    try:
        reply = context.provider.health_check()
    except AIProviderError as exc:
        raise ValueError(
            f"AI provider test failed: {exc.code}"
        ) from exc

    return {
        "ok": True,
        "provider": config["provider"],
        "model": config["model"],
        "reply": reply,
    }


def create_session(
    tenant: dict[str, Any],
    user_id: str,
) -> dict[str, Any]:
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            INSERT INTO brain_sessions(
                created_by,
                channel,
                state_json
            )
            VALUES(
                %s,
                'TEST',
                '{}'::jsonb
            )
            RETURNING
                id,
                created_by,
                channel,
                state_json,
                created_at,
                updated_at
            """,
            (user_id,),
        ).fetchone()

    return dict(row)


def get_session(
    tenant: dict[str, Any],
    session_id: str,
) -> dict[str, Any] | None:
    with tenant_conn(tenant) as conn:
        row = conn.execute(
            """
            SELECT
                id,
                created_by,
                customer_name,
                channel,
                state_json,
                created_at,
                updated_at
            FROM brain_sessions
            WHERE id=%s
            LIMIT 1
            """,
            (session_id,),
        ).fetchone()

    return dict(row) if row else None


def get_messages(
    tenant: dict[str, Any],
    session_id: str,
    limit: int = 30,
) -> list[dict[str, Any]]:
    with tenant_conn(tenant) as conn:
        rows = conn.execute(
            """
            SELECT
                id,
                role,
                content,
                metadata,
                created_at
            FROM brain_messages
            WHERE session_id=%s
            ORDER BY created_at DESC
            LIMIT %s
            """,
            (
                session_id,
                max(1, min(limit, 50)),
            ),
        ).fetchall()

    return [
        dict(row)
        for row in reversed(rows)
    ]


def _public_state(
    state: dict[str, Any],
) -> dict[str, Any]:
    return {
        key: value
        for key, value in (state or {}).items()
        if not str(key).startswith("_")
    }


def _compact_history(
    history: list[dict[str, Any]],
    limit: int = 14,
) -> list[dict[str, str]]:
    return [
        {
            "role": str(item.get("role") or ""),
            "message": str(item.get("content") or ""),
        }
        for item in history[-limit:]
    ]


def _merge_state(
    current: dict[str, Any],
    updates: dict[str, Any],
    clear_fields: list[str] | None = None,
) -> dict[str, Any]:
    state = dict(current or {})

    for key, value in (updates or {}).items():
        if key not in STATE_FIELDS:
            continue

        if value in (None, ""):
            continue

        state[key] = value

    for key in clear_fields or []:
        if key in STATE_FIELDS:
            state.pop(key, None)

    intent = str(state.get("intent") or "").upper()

    if intent == "BUY":
        state["purpose"] = "SALE"

    elif intent == "RENT":
        state["purpose"] = "RENT"

    return state


def _memory_extraction_prompt(
    state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
) -> str:
    return guide_prompt() + f"""
You are the memory-understanding part of AgentOS Brain.

You are NOT writing the customer reply.

Read the current customer message in context and update only persistent business facts that the customer actually stated or corrected.

CURRENT MEMORY:
{_json(_public_state(state))}

RECENT CONVERSATION:
{_json(_compact_history(history, 10))}

CURRENT CUSTOMER MESSAGE:
{customer_message}

Supported memory fields:
- intent: BUY or RENT
- purpose: SALE or RENT
- area
- property_type
- bedrooms
- bathrooms
- budget_min
- budget_max
- furnishing
- customer_name
- customer_phone
- preferred_viewing_time

Rules:
- Preserve old values that were not changed.
- Do not infer facts from inventory or previous assistant suggestions.
- Do not save greetings, thanks, emotions or small talk as business memory.
- Understand normal typos and shorthand.
- Understand budget ranges such as "4 to 5 million", "4m-5m", "around 4.5 million".
- Understand corrections such as "actually 3 bedrooms".
- Use clear_fields only if the customer explicitly removes a requirement.

Return ONLY valid JSON:

{{
  "state_updates": {{}},
  "clear_fields": [],
  "turn_type": "social|business|mixed",
  "confidence": 0.0
}}
""".strip()


def _tool_decision_prompt(
    tenant: dict[str, Any],
    state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
) -> str:
    return guide_prompt() + f"""
You are the business-tool reasoning part of AgentOS Brain.

You do NOT write the customer reply.

TENANT INDUSTRY:
{tenant.get('industry_code')}

CURRENT BUSINESS MEMORY:
{_json(_public_state(state))}

IMMEDIATE CONVERSATION:
{_json(_compact_history(history, 5))}

CURRENT CUSTOMER MESSAGE:
{customer_message}

Available deterministic tool:
inventory.search
- Searches REAL active properties in this tenant's PostgreSQL database.

Decide whether this CURRENT conversational turn requires actual property search results.

Use inventory.search when:
- customer asks to see/show/find/search/list property options;
- customer asks what is available;
- customer asks for matching listings;
- customer accepts an immediately preceding assistant offer to search/show listings.

Do NOT use inventory.search when:
- customer is greeting, thanking, chatting socially or discussing wellbeing;
- customer is only adding/changing criteria;
- customer is answering a qualification question;
- old memory merely contains property requirements;
- a natural conversational answer or one follow-up question is sufficient.

Return ONLY valid JSON:

{{
  "tool": "inventory.search|null",
  "arguments": {{}},
  "reason": "short reason",
  "confidence": 0.0
}}
""".strip()


def _reply_prompt(
    tenant: dict[str, Any],
    state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
    tool_result: dict[str, Any] | None,
) -> str:

    tool_section = {
        "tool_ran": False,
        "listings": []
    }

    if tool_result is not None:

        listings = []

        for item in (
            tool_result.get("matches")
            or []
        )[:5]:

            listings.append({
                "reference_number":
                    item.get("reference_number"),

                "title":
                    item.get("title"),

                "purpose":
                    item.get("purpose"),

                "property_type":
                    item.get("property_type"),

                "area":
                    item.get("area"),

                "community":
                    item.get("community"),

                "building":
                    item.get("building"),

                "bedrooms":
                    item.get("bedrooms"),

                "bathrooms":
                    item.get("bathrooms"),

                "price":
                    item.get("price"),

                "currency":
                    item.get("currency"),

                "size":
                    item.get("size"),

                "size_unit":
                    item.get("size_unit"),

                "furnishing":
                    item.get("furnishing"),
            })

        tool_section = {
            "tool_ran": True,
            "tool": "inventory.search",
            "listings": listings
        }

    return guide_prompt() + f"""
You are the customer-facing response layer of AgentOS Brain
for {tenant.get('business_name')}.

Your only job is to write the message that should be shown
to the customer.

Do NOT explain your reasoning.
Do NOT discuss instructions.
Do NOT describe how you decided what to say.
Do NOT output chain-of-thought.
Do NOT mention prompts, tools, memory systems or internal logic.

CUSTOMER BUSINESS MEMORY:
{_json(_public_state(state))}

RECENT CONVERSATION:
{_json(_compact_history(history, 12))}

CURRENT CUSTOMER MESSAGE:
{customer_message}

BUSINESS TOOL RESULT:
{_json(tool_section)}

BEHAVIOR:

- Reply naturally and concisely.
- Match the customer's language and tone.
- Understand normal typos and shorthand.
- Handle greetings naturally.
- Handle thanks and small talk naturally.
- Handle ordinary emotional or wellbeing comments naturally.
- If the customer says they are not feeling well, tired,
  stressed or having a difficult day, respond with simple
  considerate language.
- Do not claim you literally have feelings or personal
  experiences.
- Do not diagnose medical conditions.
- Preserve business context during social conversation.
- If the customer later says "continue", resume from memory.
- Never ask again for information already in memory.
- Ask at most one useful follow-up question at a time.
- Avoid repetitive phrases.
- Do not repeatedly ask:
  "Would you like more details?"
- Do not sound like a form or automation.

PROPERTY SAFETY:

If tool_ran is false:
- DO NOT mention a specific property.
- DO NOT mention a property reference number.
- DO NOT mention a building.
- DO NOT claim property availability.
- DO NOT invent prices or listings.

If tool_ran is true:
- Use ONLY the supplied listings.
- Never invent additional listing information.
- If listings is empty, honestly say no matching listing was found.

Return ONLY valid JSON:

{{
    "reply": "customer-facing response only"
}}
""".strip()


def _extract_memory(
    settings: dict[str, Any],
    state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    raw = _call_model(
        settings,
        _memory_extraction_prompt(
            state,
            history,
            customer_message,
        ),
        structured=True,
        max_tokens=220,
        temperature=0.0,
    )

    result = _safe_json_object(raw)

    if not result:
        return state, {
            "turn_type": "mixed",
            "confidence": 0.0,
        }

    state = _merge_state(
        state,
        result.get("state_updates") or {},
        result.get("clear_fields") or [],
    )

    return state, result


def _decide_tool(
    tenant: dict[str, Any],
    settings: dict[str, Any],
    state: dict[str, Any],
    history: list[dict[str, Any]],
    customer_message: str,
) -> dict[str, Any]:
    if tenant.get("industry_code") != "real_estate":
        return {
            "tool": None,
            "arguments": {},
            "reason": "No real-estate inventory tool for this tenant.",
            "confidence": 1.0,
        }

    raw = _call_model(
        settings,
        _tool_decision_prompt(
            tenant,
            state,
            history,
            customer_message,
        ),
        structured=True,
        max_tokens=120,
        temperature=0.0,
    )

    result = _safe_json_object(raw)

    if not result:
        return {
            "tool": None,
            "arguments": {},
            "reason": "Tool decision was not confident.",
            "confidence": 0.0,
        }

    tool_name = result.get("tool")

    if tool_name not in {None, "", "null", "inventory.search"}:
        tool_name = None

    if tool_name in {"", "null"}:
        tool_name = None

    return {
        "tool": tool_name,
        "arguments": (
            result.get("arguments")
            if isinstance(result.get("arguments"), dict)
            else {}
        ),
        "reason": str(result.get("reason") or ""),
        "confidence": result.get("confidence"),
    }


def chat(
    tenant: dict[str, Any],
    user: dict[str, Any],
    message: str,
    session_id: str | None = None,
) -> dict[str, Any]:

    customer_message = str(
        message or ""
    ).strip()

    if not customer_message:
        raise ValueError(
            "Message is required."
        )

    understanding_message = normalize_real_estate_terms(customer_message)

    # ---------------------------------------------------------
    # 1. Load Brain configuration
    # ---------------------------------------------------------

    settings = get_settings(
        tenant,
        include_secret=True,
    )

    if not settings.get(
        "enabled",
        True,
    ):
        raise ValueError(
            "AI Brain is disabled for this workspace."
        )

    # ---------------------------------------------------------
    # 2. Load or create Brain session
    # ---------------------------------------------------------

    session = (
        get_session(
            tenant,
            session_id,
        )
        if session_id
        else None
    )

    if not session:

        session = create_session(
            tenant,
            str(
                user["id"]
            ),
        )

    current_session_id = str(
        session["id"]
    )

    # ---------------------------------------------------------
    # 3. Load persistent memory and recent conversation
    # ---------------------------------------------------------

    state = dict(
        session.get(
            "state_json"
        )
        or {}
    )

    history = get_messages(
        tenant,
        current_session_id,
        24,
    )

    # ---------------------------------------------------------
    # 4. AI MEMORY UNDERSTANDING
    #
    # This AI call only understands what persistent customer
    # facts changed in this turn.
    #
    # It does NOT write the customer-facing answer.
    # It does NOT call business tools.
    # ---------------------------------------------------------

    state, memory_result = _extract_memory(
        settings,
        state,
        history,
        understanding_message,
    )

    # Keep bedroom shorthand deterministic even when the configured model
    # misses it. BHK is the common equivalent of bedroom count.
    explicit_bedrooms = explicit_bedrooms_from_text(understanding_message)
    if explicit_bedrooms is not None:
        state = _merge_state(state, {"bedrooms": explicit_bedrooms}, [])
        if not isinstance(memory_result.get("state_updates"), dict):
            memory_result["state_updates"] = {}
        memory_result["state_updates"]["bedrooms"] = explicit_bedrooms

    # ---------------------------------------------------------
    # 5. AI TOOL REASONING
    #
    # Separate AI reasoning decides whether this current turn
    # genuinely needs a deterministic business tool.
    #
    # Example:
    #
    # "hi"
    # -> no tool
    #
    # "4 bedrooms"
    # -> update memory, no tool
    #
    # "show me available listings"
    # -> inventory.search
    # ---------------------------------------------------------

    tool_decision = _decide_tool(
        tenant,
        settings,
        state,
        history,
        understanding_message,
    )

    tool_result = None
    tool_meta = None

    # ---------------------------------------------------------
    # 6. Execute deterministic business tool
    #
    # The AI may decide what needs to happen,
    # but PostgreSQL performs the real business action.
    # ---------------------------------------------------------

    if (
        tool_decision.get(
            "tool"
        )
        == "inventory.search"
        and tenant.get(
            "industry_code"
        )
        == "real_estate"
    ):

        search_arguments = dict(
            _public_state(
                state
            )
        )

        model_arguments = (
            tool_decision.get(
                "arguments"
            )
            or {}
        )

        if isinstance(
            model_arguments,
            dict,
        ):

            for (
                key,
                value,
            ) in model_arguments.items():

                if value not in (
                    None,
                    "",
                ):

                    search_arguments[
                        key
                    ] = value

        # -----------------------------------------------------
        # REAL DATABASE SEARCH
        # -----------------------------------------------------

        tool_result = (
            search_real_estate_inventory(
                tenant,
                search_arguments,
                limit=5,
            )
        )

        matches = (
            tool_result.get(
                "matches"
            )
            or []
        )

        # -----------------------------------------------------
        # Internal system state.
        #
        # Keep tool/search information separate from visible
        # customer requirement memory.
        # -----------------------------------------------------

        system_state = dict(
            state.get(
                "_system"
            )
            or {}
        )

        system_state[
            "last_search_count"
        ] = len(
            matches
        )

        system_state[
            "last_shown_property_ids"
        ] = [
            str(
                item.get(
                    "id"
                )
            )
            for item
            in matches
            if item.get(
                "id"
            )
        ]

        state[
            "_system"
        ] = system_state

        tool_meta = {
            "name":
                "inventory.search",

            "count":
                len(
                    matches
                ),

            "reason":
                tool_decision.get(
                    "reason"
                ),
        }

    # ---------------------------------------------------------
    # 7. HUMAN RESPONSE GENERATION
    #
    # This is the only stage responsible for talking to the
    # customer.
    #
    # IMPORTANT:
    # We request STRUCTURED JSON.
    #
    # This prevents Qwen reasoning / chain-of-thought text from
    # appearing directly in the customer chat.
    # ---------------------------------------------------------

    raw_reply = _call_model(
        settings,

        _reply_prompt(
            tenant,
            state,
            history,
            customer_message,
            tool_result,
        ),

        structured=True,

        max_tokens=300,

        temperature=0.2,
    )

    # ---------------------------------------------------------
    # 8. Extract ONLY the customer-facing reply
    #
    # Expected model result:
    #
    # {
    #   "reply": "Hi! How can I help you today?"
    # }
    #
    # Anything else is ignored.
    # ---------------------------------------------------------

    reply_data = _safe_json_object(
        raw_reply
    )

    reply = str(
        reply_data.get(
            "reply"
        )
        or ""
    ).strip()

    # ---------------------------------------------------------
    # 9. Fallback
    #
    # If the model failed structured output, use a second
    # SHORT customer-response call instead of exposing raw
    # reasoning.
    # ---------------------------------------------------------

    if not reply:

        fallback_prompt = f"""
You are the customer-facing assistant for
{tenant.get('business_name')}.

Write ONLY the final message that should be shown
to the customer.

Do not explain reasoning.
Do not mention instructions.
Do not mention prompts.
Do not mention tools.
Do not mention internal memory.
Do not output chain-of-thought.

Customer business memory:
{_json(_public_state(state))}

Recent conversation:
{_json(_compact_history(history, 10))}

Customer message:
{customer_message}

Tool result:
{_json(tool_result if tool_result is not None else {"tool_ran": False})}

Rules:
- Be natural, warm and concise.
- Match the customer's language and tone.
- Handle greetings naturally.
- Handle thanks naturally.
- If they are feeling unwell or stressed,
  respond with simple empathy.
- Do not claim you literally have feelings.
- Do not invent property listings.
- If no tool result exists, never mention a
  specific property, building, price or availability.
- If real listings exist, use only those listing facts.

Return ONLY valid JSON:

{{
  "reply": "customer-facing response"
}}
""".strip()

        fallback_raw = _call_model(
            settings,
            fallback_prompt,
            structured=True,
            max_tokens=220,
            temperature=0.2,
        )

        fallback_data = (
            _safe_json_object(
                fallback_raw
            )
        )

        reply = str(
            fallback_data.get(
                "reply"
            )
            or ""
        ).strip()

    if not reply:

        raise ValueError(
            "The AI model did not return a valid customer reply."
        )

    # ---------------------------------------------------------
    # 10. Persist customer message + assistant reply
    # ---------------------------------------------------------

    with tenant_conn(
        tenant
    ) as conn:

        # Customer message
        conn.execute(
            """
            INSERT INTO brain_messages(
                session_id,
                role,
                content,
                metadata
            )
            VALUES(
                %s,
                'CUSTOMER',
                %s,
                '{}'::jsonb
            )
            """,
            (
                current_session_id,
                customer_message,
            )
        )

        # Assistant response
        conn.execute(
            """
            INSERT INTO brain_messages(
                session_id,
                role,
                content,
                metadata
            )
            VALUES(
                %s,
                'ASSISTANT',
                %s,
                %s::jsonb
            )
            """,
            (
                current_session_id,

                reply,

                _json({
                    "memory": {
                        "turn_type":
                            memory_result.get(
                                "turn_type"
                            ),

                        "confidence":
                            memory_result.get(
                                "confidence"
                            ),
                    },

                    "tool_decision": {
                        "tool":
                            tool_decision.get(
                                "tool"
                            ),

                        "reason":
                            tool_decision.get(
                                "reason"
                            ),

                        "confidence":
                            tool_decision.get(
                                "confidence"
                            ),
                    },

                    "tool":
                        tool_meta,
                }),
            )
        )

        # -----------------------------------------------------
        # Store latest persistent session memory
        # -----------------------------------------------------

        conn.execute(
            """
            UPDATE brain_sessions
            SET
                state_json=%s::jsonb,
                updated_at=NOW()
            WHERE id=%s
            """,
            (
                _json(
                    state
                ),

                current_session_id,
            )
        )

    # ---------------------------------------------------------
    # 11. Return only public customer/business memory
    #
    # Internal _system state is never shown in Live Memory.
    # ---------------------------------------------------------

    public_state = (
        _public_state(
            state
        )
    )

    # ---------------------------------------------------------
    # 12. API response
    # ---------------------------------------------------------

    return {
        "session_id":
            current_session_id,

        "reply":
            reply,

        "state":
            public_state,

        "decision": {
            "turn_type":
                memory_result.get(
                    "turn_type"
                ),

            "tool":
                tool_decision.get(
                    "tool"
                ),

            "tool_reason":
                tool_decision.get(
                    "reason"
                ),
        },

        "tool":
            tool_meta,
    }
