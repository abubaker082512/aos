from html import escape
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "AgentOS_Project_Handoff_Guide_With_UI.docx"


def run(text, bold=False, color=None, size=None, italic=False):
    props = []
    if bold:
        props.append("<w:b/>")
    if italic:
        props.append("<w:i/>")
    if color:
        props.append(f'<w:color w:val="{color}"/>')
    if size:
        props.append(f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>')
    rpr = f"<w:rPr>{''.join(props)}</w:rPr>" if props else ""
    lines = str(text).split("\n")
    content = "<w:br/>".join(f'<w:t xml:space="preserve">{escape(line)}</w:t>' for line in lines)
    return f'<w:r>{rpr}{content}</w:r>'


def para(text="", *, style=None, bold=False, color=None, size=None, italic=False, after=100, before=0):
    ppr = f'<w:pPr><w:spacing w:before="{before}" w:after="{after}" w:line="280" w:lineRule="auto"/>'
    if style:
        ppr += f'<w:pStyle w:val="{style}"/>'
    ppr += "</w:pPr>"
    content = "" if text == "" else run(text, bold=bold, color=color, size=size, italic=italic)
    return f"<w:p>{ppr}{content}</w:p>"


def rich_para(parts, *, after=100):
    return '<w:p><w:pPr><w:spacing w:after="%s" w:line="280" w:lineRule="auto"/></w:pPr>%s</w:p>' % (
        after, "".join(run(text, **opts) for text, opts in parts)
    )


def heading(text, level=1):
    return para(text, style=f"Heading{level}", after=120, before=180)


def cell(text, header=False, fill=None, width=2500):
    fill_xml = f'<w:shd w:fill="{fill}"/>' if fill else ""
    margins = '<w:tcMar><w:top w:w="100" w:type="dxa"/><w:start w:w="120" w:type="dxa"/><w:bottom w:w="100" w:type="dxa"/><w:end w:w="120" w:type="dxa"/></w:tcMar>'
    content = para(text, bold=header, color="FFFFFF" if header else None, size=19 if header else 18, after=0)
    return f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{fill_xml}{margins}</w:tcPr>{content}</w:tc>'


def table(headers, rows, widths=None):
    count = len(headers)
    widths = widths or [10000 // count] * count
    borders = '<w:tblBorders><w:top w:val="single" w:sz="5" w:color="D8E2EC"/><w:left w:val="single" w:sz="5" w:color="D8E2EC"/><w:bottom w:val="single" w:sz="5" w:color="D8E2EC"/><w:right w:val="single" w:sz="5" w:color="D8E2EC"/><w:insideH w:val="single" w:sz="4" w:color="E5EBF1"/><w:insideV w:val="single" w:sz="4" w:color="E5EBF1"/></w:tblBorders>'
    grid = "".join(f'<w:gridCol w:w="{width}"/>' for width in widths)
    output = '<w:tbl><w:tblPr><w:tblW w:w="10000" w:type="dxa"/><w:tblLayout w:type="fixed"/>' + borders + '</w:tblPr><w:tblGrid>' + grid + '</w:tblGrid>'
    output += '<w:tr>' + "".join(cell(h, header=True, fill="123B5D", width=widths[i]) for i, h in enumerate(headers)) + "</w:tr>"
    for row_index, row in enumerate(rows):
        output += '<w:tr>' + "".join(cell(value, fill="F5F8FB" if row_index % 2 == 0 else None, width=widths[i]) for i, value in enumerate(row)) + "</w:tr>"
    return output + "</w:tbl>" + para("", after=60)


def bullet(text):
    return f'<w:p><w:pPr><w:pStyle w:val="ListParagraph"/><w:spacing w:after="60"/></w:pPr>{run("•  ", color="1377B8", bold=True)}{run(text)}</w:p>'


def page_break():
    return '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'


def build_document():
    body = [
        para("AGENTOS · NEXTIO", bold=True, color="1476B8", size=22, after=220),
        para("PROJECT HANDOFF GUIDE", bold=True, color="123B5D", size=42, after=120),
        para("System summary, UI module guide, and end-to-end working flow", color="52677B", size=25, after=260),
        table(["At a glance", "Project shape"], [[
            "A multi-tenant business platform. The current workspace experience is focused on real-estate operations, customer conversations, campaigns, and AI-assisted inquiry handling.",
            "FastAPI server-rendered pages (Jinja), browser JavaScript, PostgreSQL master and tenant databases, and a modular AI Brain with configurable model providers.",
        ]], [5000, 5000]),
        heading("1. Project summary", 1),
        para("AgentOS gives a platform operator a way to create and provision customer workspaces. Inside each workspace, team members manage properties, leads, follow-up work, customer conversations, calls, and AI settings. The AI Brain can answer property questions, search inventory, collect contact details, and create a request for staff follow-up."),
        rich_para([("The core design idea: ", {"bold": True, "color": "123B5D"}), ("resolve the workspace first, then operate only on that workspace's data. The model does not choose the tenant or access the database directly; application services provide scoped context and tools.", {})]),
        heading("2. How the application is organized", 1),
        table(["Layer", "Location", "Responsibility"], [
            ("Application entry", "backend/main.py", "Creates the FastAPI app, mounts static assets and media, and registers platform, tenant, and public website Brain routes."),
            ("Platform admin", "backend/platform/", "Platform login, tenant catalog and lifecycle, database provisioning, platform guides, and audit/job views."),
            ("Tenant workspace", "backend/tenant/", "Tenant authentication, access checks, business routes, and service modules for properties, leads, calls, tasks, campaigns, and more."),
            ("AI Brain", "backend/brain/", "Tenant-specific provider context, AI provider adapters, conversation runtime, memory, business tools, and channel-specific workflows."),
            ("UI", "backend/templates/ and backend/static/", "Jinja HTML pages and reusable shell; JavaScript files fetch APIs and handle forms, tables, and interactions."),
            ("Data", "database/ and PostgreSQL", "Master database stores platform/tenant registry. Each provisioned tenant has its own database for users and workspace records."),
            ("Runtime files", "storage/", "Uploaded property media, imports, voice recordings, and local speech model assets."),
        ], [1900, 3000, 5100]),
        heading("3. Main request flow", 1),
        table(["Step", "What happens"], [
            ("1 · Browser opens a page", "A route in backend/platform/routes.py or backend/tenant/routes.py checks the URL and renders a Jinja template. The tenant sidebar hides modules the user cannot access."),
            ("2 · Page loads data", "The page's JavaScript calls a matching /api/... route and paints results or submits a create/update action."),
            ("3 · Identity and authorization", "Tenant routes resolve the slug, confirm workspace and database readiness, check the session user, and enforce permission codes."),
            ("4 · Service performs work", "A module service validates business rules and queries the selected tenant database via tenant_conn(). Platform operations use master_conn()."),
            ("5 · Response returns", "FastAPI returns JSON for UI updates or a rendered HTML page; static files and uploaded property media are served from mounted paths."),
        ], [2600, 7400]),
        para("Tenant URLs follow /t/{slug}/... . A typical interaction is /t/acme/leads (page) → /t/acme/api/leads (data) → lead_service → that tenant's PostgreSQL database. Public website Brain requests also include the tenant slug and use a per-session token.", color="52677B", italic=True),
        page_break(),
        heading("4. Visual UI walkthrough", 1),
        para("The sketches below are compact wireframes reconstructed from the project's Jinja templates. They show the actual page regions, labels, and controls; live data values are represented as placeholders."),
        table(["Workspace shell", "What the user sees"], [
            ("LEFT SIDEBAR\nAgentOS · Powered by Nextio\n\nMAIN\nDashboard\n\nSALES\nProperties · Leads\nPipeline · Viewings\n\nOUTREACH\nCampaigns\n\nCOMMUNICATION\nConversations · Calls\nVoice Test · Recordings\nTasks\n\nINTELLIGENCE\nAI Brain\n\nADMINISTRATION\nUsers & Access\nRoles & Permissions", "TOP BAR\n☰   Workspace / Current page                         User menu\n\nPAGE CONTENT\nPage title and short description                                  Primary action\n\nSummary cards, filters, forms, and data tables\n\nThe left menu is permission-aware. On a phone, the menu opens with the menu button. The account menu includes theme and sign-out controls."),
        ], [3100, 6900]),
        heading("Dashboard · operational overview", 2),
        table(["SCREEN REGION", "UI SKETCH"], [
            ("Welcome", "BUSINESS OVERVIEW     Welcome back, [First name].                 Workspace online"),
            ("Summary cards", "TOTAL LISTINGS     ACTIVE LEADS     UPCOMING VIEWINGS     CONVERSATIONS     OPEN TASKS     ACTIVE USERS\n       [count]                  [count]                     [count]                   [count]              [count]          [count]"),
            ("Main panels", "QUICK ACTIONS                                      ACCOUNT SUMMARY\nManage inventory · Work leads                     Business · Industry · Location\nReview pipeline · Open AI Brain                    Timezone · Tenant database"),
            ("Lower panels", "WORKSPACE HEALTH                                  WHAT TO CHECK NEXT\nDatabase · Authentication · Access · AI             Leads · Viewings · Tasks · Conversations"),
        ], [2200, 7800]),
        para("The dashboard cards link to their modules, so it acts as a navigation and attention screen as well as a summary.", color="52677B", italic=True),
        heading("Properties and Leads · record management", 2),
        table(["PROPERTIES SCREEN", "LEADS SCREEN"], [[
            "Properties                                              [+ Add property]\n[Total listings] [Active] [Draft] [Sold / Rented]\nSearch reference/title/area     Status     Purpose     Uploader\nUpload date: From [date] to [date]\n\nArea | Location | Purpose | Type | Price | Status | Updated by | Actions\nProperty rows populate here; selecting a row opens record details/editing.",
            "Leads                                                        [+ Add lead]\n[Total active] [New] [Qualified] [Won]\nSearch name/phone/email/area          Stage filter          Refresh\n\nName | Requirements | Budget | Stage | Phone | Agent | Source | Updated\nLead rows populate here; Add/Edit opens a form for contact, preferences, stage, assignment, and consent details. Bulk import opens its separate preview/commit flow.",
        ]], [5000, 5000]),
        heading("AI Brain · test the website conversation", 2),
        table(["SCREEN REGION", "UI SKETCH"], [
            ("Page header", "INBOUND WEBSITE FLOW TEST     AI Brain                    Website · Inbound\nTest persistent memory, natural qualification, grounded inventory, and CRM identity.\n[Export chat] [New conversation]"),
            ("Session strip", "SESSION: Active        OUTCOME: Continue        CRM LEAD: linked / not linked        CHANNEL: Website"),
            ("Conversation", "[AgentOS Assistant · provider/model · Online]\n\nAssistant: Start an inbound Website conversation.\nTry: “I'm looking for an apartment in Marina.”\nVisitor: [message input]                                      [Send]"),
        ], [2300, 7700]),
        heading("Campaigns and Viewings · operational queues", 2),
        table(["CAMPAIGNS", "VIEWINGS"], [[
            "OUTREACH CONTROL CENTER      [+ Create campaign] [+ Create audience]\nTabs: Overview | All Campaigns | Audiences | Outbound Messages | Conversations\nSummary: Total · Active · Scheduled · Pending approval · Completed · Cost\nCampaign table: Name | Channel | Audience | Contacts | Budget/Cost | Schedule | Status\nNote shown in UI: approval does not send a message or place a call.",
            "PROPERTY VIEWINGS                [+ Schedule viewing]\nSummary: Upcoming · Confirmed · Completed · Cancelled\nFilters: Status | Assignment | Upcoming only | Refresh\nTable: Date & time | Lead | Property | Source | Assigned to | Status | Actions\nA Brain request is reviewed from this area, then staff schedule a confirmed visit after agreeing on a time.",
        ]], [5000, 5000]),
        para("These wireframes are explanatory diagrams, not captured browser screenshots. They follow the real template labels and page structure, without using live customer data.", color="8A5C00", italic=True),
        page_break(),
        heading("5. UI modules", 1),
        para("The tenant sidebar is the best quick map of the day-to-day workspace. Visibility is based on role permissions; the backend checks permissions again when the API is called."),
        table(["UI module", "Purpose and typical flow", "Main code"], [
            ("Dashboard", "Workspace overview and summary counts for leads, viewings, and activity.", "tenant_dashboard.html · tenant_dashboard.js · tenant/routes.py"),
            ("Properties", "Create/edit/archive listings and browse property records and details.", "tenant_properties.html · tenant_properties.js · property_service.py"),
            ("Property Import", "Download import template/example, upload a workbook, validate a batch, then commit valid rows.", "tenant_property_import.html · property_import.js · property_import_service.py"),
            ("Leads and Lead Import", "Manage customer records, contact information, stages, consent, and spreadsheet imports. Lead import uses preview/commit steps.", "tenant_leads.html · tenant_leads.js · lead_import.js · lead_service.py"),
            ("Pipeline", "View leads grouped by sales stage and inspect a stage's records.", "tenant_pipeline.html · tenant_pipeline.js · lead_service.py"),
            ("Viewings", "Manage confirmed appointments. Brain-created viewing requests appear as requests for staff review/assignment; a request is not itself a confirmed appointment.", "tenant_viewings.html · tenant_viewings.js · viewing_service.py"),
            ("Campaigns", "Build audiences and campaign drafts, review approval state, prepare outbound items, and review campaign records.", "tenant_campaigns.html · tenant_campaigns.js · campaign_service.py"),
            ("Conversations", "Review customer threads and messages; staff can continue conversations and update their state.", "tenant_conversations.html · tenant_conversations.js · conversation_service.py"),
            ("Inbound / Outbound Calls", "Review call activity and work with inbound/outbound call records and call initiation flows.", "tenant_calls.html · tenant_calls.js · call_service.py"),
            ("Voice Test", "Try a voice-agent session. Local speech mode uses Whisper for speech recognition and Piper for speech synthesis when assets are set up.", "tenant_voice_test.html · tenant_voice_test.js · voice_test_service.py · local_voice.py"),
            ("Recordings & Transcripts", "Inspect call recordings/transcripts and use available redaction controls.", "tenant_call_recordings.html · tenant_call_recordings.js"),
            ("Tasks", "Create, assign, filter, and update staff follow-up tasks.", "tenant_tasks.html · tenant_tasks.js · task_service.py"),
            ("AI Brain", "Configure the tenant AI provider/model, test provider connectivity, and run staff test conversations.", "tenant_brain.html · tenant_brain.js · brain/service.py"),
            ("Users & Access", "Create/manage workspace users and reset passwords, subject to permissions and user limits.", "tenant_users.html · tenant_users.js · access_service.py"),
            ("Roles & Permissions", "Manage role definitions and permission assignments.", "tenant_roles.html · tenant_roles.js · access_service.py"),
        ], [2000, 4900, 3100]),
        heading("Platform operator pages", 2),
        para("The separate /platform area is for platform-level administration rather than tenant sales work. It includes admin login, platform dashboard, tenant search/detail/create/edit/status, tenant database provision action, provisioning jobs, audit records, access controls, owner password reset, and guide draft/publish pages. Its routes use platform admins and master database services."),
        heading("Shared UI shell", 2),
        para("backend/templates/_tenant_sidebar.html builds permission-aware navigation. _tenant_topbar.html shows the current user/workspace menu and account controls. backend/static/js/mobile_sidebar.js handles the mobile navigation. Individual templates load the page-specific JavaScript file from backend/static/js/.") ,
        page_break(),
        heading("6. AI Brain and website inquiry flow", 1),
        table(["Stage", "Working flow"], [
            ("Tenant and provider context", "The route resolves the tenant by URL slug. build_tenant_brain_context() loads that tenant's provider settings and industry module, then ProviderRouter selects Ollama, OpenAI, Anthropic, or Gemini adapter."),
            ("Visitor session", "The website client creates a session for the tenant. The server issues a public token and stores only its hash. The session has its own conversation and customer state."),
            ("Customer entry", "The website flow collects/verifies required customer details and links the visitor to a lead before accepting chat turns."),
            ("Message processing", "The runtime reads conversation memory, identifies business intent, gathers relevant tenant context, and asks the configured model to produce a response/action plan."),
            ("Grounded actions", "When appropriate, application tools search property inventory, retrieve details/media/location, answer supported utility questions, or request lead/viewing follow-up. Database access is done by application services, not by the model."),
            ("Persistence and handoff", "Messages and state are stored in the tenant database. Contact capture can link a lead; a viewing request is surfaced for staff handling. Staff conversations and public website Brain sessions have related but distinct UI/API paths."),
        ], [2500, 7500]),
        heading("AI provider configuration", 2),
        para("Provider adapters share a common interface and normalize failures such as missing keys, unavailable endpoints, rate limits, and invalid output. Ollama is the local option; cloud providers need their own credentials. Keep secrets in configured environment/database secret storage and never copy .env values into a handoff."),
        heading("Voice path", 2),
        para("Voice Test supports text/audio turns. For local speech, audio is decoded and normalized, Whisper produces text, the Brain handles the turn, and Piper can synthesize spoken output. setup_voice.cmd installs/downloads local assets once; the app can then process speech locally on that AgentOS machine."),
        heading("7. Data boundaries", 1),
        table(["Database / storage", "What belongs there"], [
            ("Master PostgreSQL database", "Platform admins, industries/plans, tenant registry, database connection metadata, provision jobs, and platform audit history."),
            ("Tenant PostgreSQL database", "That workspace's users/roles, real-estate records, conversations, campaigns, tasks, Brain sessions/configuration, and other tenant business data."),
            ("Filesystem storage", "Property media and imports, local voice recordings, and model files. /media serves property media; storage is runtime data and may be large."),
        ], [3300, 6700]),
        para("The tenant service decrypts the tenant database credential from the master registry when opening a tenant connection. User passwords are stored as hashes. Website session access uses a token whose hash is persisted.", color="52677B", italic=True),
        page_break(),
        heading("8. Example end-to-end workflow", 1),
        para("A buyer asks the property website whether a two-bedroom unit is available and wants to view it."),
        table(["Moment", "Flow"], [
            ("Visitor asks", "The embedded website client sends a message using its tenant slug and session token."),
            ("Brain responds", "The website route verifies session access, calls the runtime, searches tenant inventory for the requested criteria, and returns a grounded answer."),
            ("Visitor shares details", "Entry/contact capture links the visitor identity to a tenant lead. The Brain can continue using conversational state."),
            ("Visitor requests viewing", "The Brain stores a pending request for staff follow-up. This is a request record, not a scheduled appointment."),
            ("Staff follows up", "A team member checks the viewing request in the Viewings workspace, contacts/assigns the lead, and creates or updates the confirmed viewing when date/time is agreed."),
            ("Team continues", "Follow-up work can be tracked in Tasks, while the customer thread and lead history are available in their respective modules."),
        ], [2400, 7600]),
        heading("9. Setup and run", 1),
        para("The repository provides Windows command scripts. setup.cmd creates/activates .venv, installs requirements, and runs scripts/setup.py to configure PostgreSQL master schema and local environment values. Platform tenant provisioning creates a tenant database and applies tenant schemas/migrations."),
        table(["Action", "Command / address"], [
            ("Initial setup", "setup.cmd (requires PostgreSQL and setup answers). Review local configuration securely; do not share .env."),
            ("Start development server", "run.cmd starts uvicorn backend.main:app with reload on 127.0.0.1:8000."),
            ("Health check", "GET http://127.0.0.1:8000/health"),
            ("Platform console", "http://127.0.0.1:8000/platform"),
            ("Tenant workspace", "http://127.0.0.1:8000/t/{workspace-slug}/"),
            ("Local voice assets", "setup_voice.cmd; requires an online setup once to fetch models."),
        ], [3000, 7000]),
        heading("10. Where to start when changing code", 1),
    ]
    for item in [
        "For a page layout, locate its file in backend/templates/ and shared styles in backend/static/.",
        "For browser interactions, start with the page's matching backend/static/js/ file and trace the URL it calls.",
        "For request validation and authentication, inspect the corresponding route in backend/tenant/routes.py or backend/platform/routes.py.",
        "For business behavior and SQL, inspect the specific backend/tenant/*_service.py module. Keep tenant-scoped reads/writes behind tenant_conn().",
        "For AI behavior, trace the channel handler into backend/brain/agent_runtime.py, then relevant context, memory, provider, and tool modules.",
        "For schema changes, inspect database/master/ and database/tenant_templates/, plus the matching migration/apply scripts under scripts/.",
    ]:
        body.append(bullet(item))
    body.extend([
        heading("11. Practical handoff notes", 1),
        para("This guide describes the code structure and current request flows found in the repository. It is not a deployment runbook: actual enabled features depend on database migrations, provider configuration, credentials, and external services. Check the relevant route/service and recent operational notes before assuming that a UI action dispatches a real-world message or call."),
        para("Key vocabulary", bold=True, color="123B5D", before=140),
        table(["Term", "Meaning"], [
            ("Tenant / workspace", "A customer organization's isolated application and database context."),
            ("Slug", "URL-safe workspace identifier used in /t/{slug}/ routes."),
            ("Service", "Python module that owns business rules and data access for a feature."),
            ("Brain", "The AI conversation runtime plus tenant-specific provider/context and business tools."),
            ("Pending viewing request", "A request generated from an inquiry that requires staff follow-up; not a confirmed viewing."),
        ], [3000, 7000]),
        para("Prepared for team handoff · AgentOS Project Guide · 21 November 2026", color="1476B8", bold=True, size=18, before=180),
    ])

    document_xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>' + "".join(body) + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="850" w:right="800" w:bottom="850" w:left="800" w:header="450" w:footer="450" w:gutter="0"/></w:sectPr></w:body></w:document>'
    styles_xml = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Aptos" w:hAnsi="Aptos"/><w:sz w:val="20"/><w:color w:val="293B4D"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="100" w:line="280" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:rPr><w:rFonts w:ascii="Aptos Display" w:hAnsi="Aptos Display"/><w:b/><w:color w:val="123B5D"/><w:sz w:val="32"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:rPr><w:b/><w:color w:val="1476B8"/><w:sz w:val="24"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="300" w:hanging="200"/></w:pPr></w:style></w:styles>'''
    content_types = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>'
    rels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'
    document_rels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>'
    core = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>AgentOS Project Handoff Guide</dc:title><dc:subject>Project summary, UI modules, and working flow</dc:subject><dc:creator>AgentOS</dc:creator></cp:coreProperties>'
    with ZipFile(OUTPUT, "w", ZIP_DEFLATED) as docx:
        docx.writestr("[Content_Types].xml", content_types)
        docx.writestr("_rels/.rels", rels)
        docx.writestr("word/document.xml", document_xml)
        docx.writestr("word/styles.xml", styles_xml)
        docx.writestr("word/_rels/document.xml.rels", document_rels)
        docx.writestr("docProps/core.xml", core)
    print(OUTPUT)


if __name__ == "__main__":
    build_document()
