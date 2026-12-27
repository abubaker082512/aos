# AgentOS Guide-First Staging Build — 26 Oct 2026

This is a staging/testing build, not a verified live production release.
The project is based on your uploaded project (4). The existing tenant, property,
CRM and viewing code is preserved. The Guide-led planner now permits a complete
structured output instead of cutting JSON off after 128 tokens.

## Setup on Windows
1. Extract this ZIP to a NEW folder. Do not overwrite the working app.
2. Restore the previous functioning `.env` (including the EXACT APP_SECRET / Fernet
   encryption key used with the original tenant database); do not invent a new key.
3. Use the same PostgreSQL master and tenant databases from the working environment.
4. Run `.\setup.cmd` if `.venv` doesn't exist, then `.\run.cmd`.
5. Confirm `ollama list` includes `qwen3:4b`.

Suggested `.env` testing options:
```
AGENTOS_BRAIN_TRACE=true
AGENTOS_LLM_CONTEXT=8192
AGENTOS_LLM_NUM_PREDICT=700
AGENTOS_LLM_TIMEOUT=180
AGENTOS_FAST_LOCAL_TEST=false
AGENTOS_AI_FIRST_CONVERSATION=true
```

## Expected logs
RECEIVED > GUIDE_LOADED > CONTEXT_READY > PLANNING_READY >
MODEL_DECISION > ACTION_VALIDATED > TOOL_DISPATCH > RESPONSE_READY

## Important
This code has passed static compilation/ZIP checks only; there is no accessible
Windows PostgreSQL/Ollama stack here, so actual chat behavior and database writes
are not certified. Inspect the test matrix `CHAT_TEST_SCENARIOS.md` and compare
property results against YOUR current tenant inventory. Do not assume screenshot
listing APEX-TEST-2001 is still available. The model may require further tuning
or a stronger variant after measured testing.

The Guide is runtime instruction context, not fine-tuning or self-training.
