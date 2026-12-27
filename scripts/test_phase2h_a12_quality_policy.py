from __future__ import annotations
import sys
from pathlib import Path
PROJECT_ROOT=Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path: sys.path.insert(0,str(PROJECT_ROOT))
from backend.brain import agent_runtime

def check(label,actual,expected):
    if actual!=expected: raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")

def main():
    plan={"scope":"BUSINESS","intent":"property_search","response_language":"Urdu","memory_set":{"purpose":"RENT","area":"Dubai Marina","property_type":"apartment","bedrooms":2},"memory_clear":[],"action_name":"NONE","action_arguments":{"property_id":None,"reference_number":None,"media_type":None,"location":None},"reply":"search?","reason":"model asked permission"}
    updated=agent_runtime.apply_memory_plan({},plan["memory_set"],[])
    validated=agent_runtime._validate_brain_plan(plan=plan,current_state={},updated_state=updated)
    check("complete search",validated["action_name"],agent_runtime.ACTION_SEARCH)

    current={"purpose":"RENT","area":"Dubai Marina","bedrooms":2,"_system":{"last_shown_property_ids":["11111111-1111-1111-1111-111111111111"]}}
    plan={"scope":"GENERAL_UTILITY","intent":"weather","response_language":"English","memory_set":{},"memory_clear":[],"action_name":"WEATHER","action_arguments":{"property_id":None,"reference_number":None,"media_type":None,"location":"Lahore"},"reply":"","reason":"weather"}
    updated=agent_runtime.apply_memory_plan(current,{},[])
    agent_runtime._validate_brain_plan(plan=plan,current_state=current,updated_state=updated)
    check("preserve area",updated["area"],"Dubai Marina")
    check("preserve bedrooms",updated["bedrooms"],2)

    plan={"scope":"BUSINESS","intent":"property_media","response_language":"English","memory_set":{},"memory_clear":[],"action_name":"GET_PROPERTY_MEDIA","action_arguments":{"property_id":None,"reference_number":None,"media_type":None,"location":None},"reply":"","reason":"media"}
    updated={"area":"Dubai Marina","purpose":"RENT"}
    validated=agent_runtime._validate_brain_plan(plan=plan,current_state=updated,updated_state=updated)
    check("ungrounded media",validated["action_name"],agent_runtime.ACTION_NONE)
    print("\nPASS")
    print("Phase 2H-A12 Brain-first conversation-quality policy checks passed.")
if __name__=="__main__": main()
