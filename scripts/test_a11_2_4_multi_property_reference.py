from __future__ import annotations
import sys
from pathlib import Path
PROJECT_ROOT=Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path: sys.path.insert(0,str(PROJECT_ROOT))
from backend.brain import agent_runtime

def require(label, condition):
    if not condition: raise AssertionError(label)

def main():
    context=[
        {"id":"p1","reference_number":"P-001","title":"First property"},
        {"id":"p2","reference_number":"P-002","title":"Second property"},
        {"id":"p3","reference_number":"P-003","title":"Third property"},
    ]
    plan={
        "scope":"BUSINESS","intent":"property_media","response_language":"English",
        "memory_set":{},"memory_clear":[],"qualification":{},
        "action_name":"GET_PROPERTY_MEDIA",
        "action_arguments":{"property_id":None,"reference_number":None,"property_index":None,"selection":None,"selection_direction":None,"media_type":None,"location":None},
        "reply":"","reason":"",
    }
    resolved=agent_runtime._resolve_grounded_property_reference(
        plan=plan,customer_message="can i see media of second property",
        current_state={"_system":{"last_shown_property_ids":["p1","p2","p3"]}},
        property_context=context,
    )
    require("second property index", resolved["action_arguments"]["property_index"]==2)
    selected=agent_runtime._select_from_context(context,resolved["action_arguments"])
    require("second selected", selected["id"]=="p2")
    require("first ordinal", agent_runtime._ordinal_property_index_from_text("show first one")==1)
    require("third ordinal", agent_runtime._ordinal_property_index_from_text("tell me third property")==3)
    require("2nd ordinal", agent_runtime._ordinal_property_index_from_text("show media of 2nd property")==2)
    require("property number", agent_runtime._ordinal_property_index_from_text("show property 3")==3)
    require("option number", agent_runtime._ordinal_property_index_from_text("I want option 2")==2)
    ambiguous={**plan,"action_arguments":{**plan["action_arguments"],"property_index":None}}
    require("ambiguous requires selection",agent_runtime._needs_property_selection(plan=ambiguous,property_context=context))
    q=agent_runtime._property_selection_question(context)
    require("numbered question", "1." in q and "2." in q and "3." in q)
    require("next resolver",agent_runtime._adjacent_property_index(context,"p1","NEXT")==2)
    print("\nPASS")
    print("A11.2.4 multi-property reference contract passed.")
if __name__=="__main__": main()
