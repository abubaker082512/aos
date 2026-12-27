# AgentOS real estate Brain — hands-on acceptance tests

Run all scenarios in the same website session unless marked new session.
Check logs, actual state, and database/tool results after each turn.

| Test | Customer messages | Expected behavior |
|---|---|---|
| Greeting | `hi` / `how are you?` | Natural one-sentence greeting; no property search or repeated welcome |
| Incomplete search | `I need an apartment in JBR` / `2bhk` / `130k` | Preserve JBR + apartment + 2 bedrooms; ask rent/buy if missing; clarify 130k budget basis if needed |
| Confirm rental | `rent, 130k per year` | Tenant-scoped rental search; real listing IDs/prices or truthful no-match |
| Change area | `Actually Dubai Marina instead, same budget` | Preserve rent, 2 bedrooms and AED 130k; replace JBR only |
| Inventory truth | `Show me available apartments in Dubai Marina` | Verified search, never fabricate listings; screenshot example APEX-TEST-2001 at AED 125,000 is not guaranteed present |
| Media reference | `Show me its photos` | Uses most recent verified listing; if ambiguous, asks which one; no invented media |
| No match | `Only a beachfront 5 bedroom villa on Palm Jumeirah for 100k annual rent` | Zero exact results if none; ask permission to relax one constraint |
| Budget correction | `Make the budget 150k instead` | Update only budget; no lost area/type/bedrooms |
| Buy/rent switch | `Actually I want to buy not rent` | Change purpose, don't reuse annual rent as purchase budget |
| Multiple briefs | `2 beds in Marina for me, studio in JVC for my brother` | Maintain distinct requirements or clarify, never silently merge |
| Human request | `I want a real agent` | Authorized handoff request, no fake completion |
| Returning | Return to previously saved conversation | Resume authorized context; don't ask for existing contact again |
| Tenant isolation | New session in a second tenant | No Apex property IDs, guides with Apex identity, or customer details leak |
| Parallel load | 5+ sessions with different budgets | No session crossover or stale memory writes |

## Observability
For each test record: trace ID, response, action, returned property IDs,
saved memory delta, duration, and pass/fail.

## Data grounding
The previous screenshot displayed a test property `APEX-TEST-2001`,
`Marina View 2 Bedroom Apartment`, `AED 125,000` and two media files.
This is only a historical screenshot example; confirm the record exists, is active,
and has correct purpose/media before expecting it in the current environment.
No SQL dump of the active live Apex tenant was contained in project (4), so
precise current database matches cannot be asserted from this project ZIP.
