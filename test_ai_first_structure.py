from pathlib import Path
import ast
p=Path(__file__).parent/'app/backend/brain/agent_runtime.py'
s=p.read_text()
ast.parse(s)
assert 'def _ai_first_conversation_enabled()' in s
assert 'def _ai_narration_enabled()' in s
assert 'AGENTOS_AI_TOOL_REPLIES' in s
assert 'not _ai_narration_enabled()' in s
assert 'def _generate_tool_reply(' in s
assert 'website_closing.before_action' in s
assert 'website_handoff.save_request' in s
assert 'website_contact.sync_conversation_lead' in s
assert 'Never invent property facts' in s
print('PASS: static AI-first architecture, safe action continuity and syntax')
