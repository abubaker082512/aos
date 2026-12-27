# AgentOS — Viewing & Lead Integration Repair

This patch corrects a data-model/UI mismatch: the Brain creates `brain_agent_requests` (pending requests), while the Viewings page displays `viewings` (scheduled appointments only). A pending request is **not** a confirmed booking.

## Apply without replacing your project or credentials
1. Back up your current project and Apex tenant DB. Stop run.cmd.
2. Copy the five updated `backend/` files from this ZIP into your existing project, preserving paths. This is based on the latest full project package plus the most recent handoff storage fix. If local code differs, merge changes instead of overwriting newer work.
3. Ensure your tenant DB has `leads.whatsapp_phone` and `brain_agent_requests`, and the app role has SELECT/INSERT/UPDATE privileges. Existing migrations/grants are not re-run here.
4. Run `python -m compileall backend/brain/channels/website_handoff.py backend/tenant/viewing_service.py backend/tenant/routes.py`; restart `.\run.cmd`; hard refresh with Ctrl+Shift+R.
5. View `http://127.0.0.1:8000/t/apex/viewings`. Pending Brain requests should now be visible in a separate table, not in Upcoming/Confirmed counts.

## Database verification (Apex tenant DB)
```sql
SELECT id,full_name,phone,whatsapp_phone,updated_at FROM public.leads ORDER BY updated_at DESC LIMIT 15;
SELECT r.id,r.lead_id,l.phone,l.whatsapp_phone,r.property_id,r.request_type,r.preferred_time_text,r.status,r.created_at
FROM public.brain_agent_requests r JOIN public.leads l ON l.id=r.lead_id ORDER BY r.created_at DESC LIMIT 15;
SELECT COUNT(*) FROM public.viewings;
```

## Important limitations
- This doesn't automatically assign an agent, notify anyone, or create a confirmed `viewings` row. A staff member must confirm an actual date/time.
- If contact info still fails to persist, inspect the corresponding Website Brain API and server traceback: UI changes cannot repair incorrect lead linkage, missing permissions, or runtime exceptions.
- If `focused_property_id` is empty, the supplied handoff code refuses to create a property-specific request. Verify the Brain selection state.
- This patch has only been statically checked here, not tested against your running Windows PostgreSQL/Ollama.
