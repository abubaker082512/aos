from __future__ import annotations

from html import escape
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "AgentOS_Campaigns_Module_Guide_Updated.docx"
NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def run(text: str, *, bold=False, color=None, size=None, italic=False):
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
    return f"<w:r>{rpr}<w:t xml:space=\"preserve\">{escape(str(text))}</w:t></w:r>"


def para(text="", *, style=None, bold=False, color=None, size=None, italic=False, after=100, before=0):
    ppr = f'<w:pPr><w:spacing w:before="{before}" w:after="{after}" w:line="280" w:lineRule="auto"/>'
    if style:
        ppr += f'<w:pStyle w:val="{style}"/>'
    ppr += "</w:pPr>"
    content = "" if text == "" else run(text, bold=bold, color=color, size=size, italic=italic)
    return f"<w:p>{ppr}{content}</w:p>"


def rich_para(parts, *, after=100, style=None):
    ppr = f'<w:pPr><w:spacing w:after="{after}" w:line="280" w:lineRule="auto"/>'
    if style:
        ppr += f'<w:pStyle w:val="{style}"/>'
    ppr += "</w:pPr>"
    return f"<w:p>{ppr}{''.join(run(text, **opts) for text, opts in parts)}</w:p>"


def heading(text, level=1):
    return para(text, style=f"Heading{level}", after=120, before=180)


def cell(text, *, header=False, fill=None, width=2500):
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
    output += '<w:tr>' + ''.join(cell(h, header=True, fill="123B5D", width=widths[i]) for i, h in enumerate(headers)) + '</w:tr>'
    for row_index, row in enumerate(rows):
        output += '<w:tr>' + ''.join(cell(value, fill="F5F8FB" if row_index % 2 == 0 else None, width=widths[i]) for i, value in enumerate(row)) + '</w:tr>'
    return output + '</w:tbl>' + para("", after=60)


def bullet(text):
    return f'<w:p><w:pPr><w:pStyle w:val="ListParagraph"/><w:spacing w:after="60"/></w:pPr>{run("•  ", color="1377B8", bold=True)}{run(text)}</w:p>'


def page_break():
    return '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'


def build_document():
    body = []
    body.append(para("AGENTOS · NEXTIO", bold=True, color="1476B8", size=22, after=220))
    body.append(para("CAMPAIGNS MODULE", bold=True, color="123B5D", size=44, after=120))
    body.append(para("A plain-language guide to what it does and how a campaign moves through the system", color="52677B", size=25, after=300))
    body.append(table(["Purpose", "Current state"], [[
        "Help a team plan, review and coordinate WhatsApp or AI calling outreach to an audience.",
        "Campaign planning, audience eligibility, draft/approval records and sample data are implemented. Live message/call dispatch is not connected yet.",
    ]], [5000, 5000]))
    body.append(heading("What is a campaign?", 1))
    body.append(para("A campaign is an organized outreach effort with a goal, a channel, a target audience, message content or a call script, a schedule and usage limits. It gives a team one place to prepare and review outreach before it is sent."))
    body.append(rich_para([("Think of it as a campaign control desk: ", {"bold": True, "color": "123B5D"}), ("it organizes who may be contacted, what they receive, who approves it and how results should be monitored.", {})]))
    body.append(heading("What Campaigns owns", 2))
    body.append(para("Campaigns coordinates outreach. It is designed to use AgentOS’s existing Leads, Outbound Messages, Outbound Calls, Conversations, AI agent, Tasks and call-recording modules for the work those modules already own. The campaign module should not create a second CRM or messaging engine."))
    body.append(heading("The flow at a glance", 1))
    body.append(table(["1 · Leads / Audience", "2 · Campaign Draft", "3 · Approval", "4 · Outbound Messages", "5 · Customer Replies", "6 · Conversations"], [[
        "Build a segment from Leads or import a CSV",
        "Choose channel, content, timing and limits",
        "Authorized reviewer approves the draft",
        "Prepare eligible WhatsApp messages in the outbox",
        "Provider sends the approved message; customer replies",
        "Reply appears in the customer conversation thread",
    ]], [1666, 1667, 1667, 1667, 1666, 1667]))
    body.append(para("Important: Audience creation, approval, outbound queue preparation and customer conversation handling are implemented. Preparing a message creates a READY queue item; it does not send it. A connected WhatsApp provider sender must dispatch it and report its provider message ID/status. Signed Twilio reply webhooks can then record incoming customer replies in Conversations.", color="8A5C00", bold=True, after=80))

    body.append(page_break())
    body.append(heading("Campaign flow, step by step", 1))
    body.append(table(["Step", "What the user does", "What AgentOS does"], [
        ("1. Build an audience", "Create a dynamic audience from existing Leads by filtering stage, purpose, area, property type, bedroom count, assigned agent or search; CSV import remains available.", "Saves lead filters in the tenant database without copying CRM lead records. The matching lead set is refreshed when a campaign draft is created."),
        ("2. Record permission", "Preview channel permission evidence and, with Leads manage access, record or revoke permission using its evidence source and time.", "Contacts without channel-specific consent evidence or a phone number are skipped. Revoked permissions and calling DNC entries are marked opted out."),
        ("3. Create a draft", "Enter campaign name, objective, WhatsApp or AI-call channel, audience, optional assigned workspace user, content/script, optional schedule/time zone, spend cap and daily cap.", "Saves a DRAFT record and a recipient eligibility snapshot. The user assignment is not yet connected to AI Agent Management. It does not send a message or place a call."),
        ("4. Submit for approval", "Campaign manager submits a ready draft.", "Requires an audience, at least one eligible recipient, a maximum spend and a daily recipient limit. Missing items block submission."),
        ("5. Approve", "A user with campaign approval permission reviews the request.", "Changes PENDING APPROVAL to APPROVED and records the approver and status transition in the audit history."),
        ("6. Prepare outbound messages", "For an approved WhatsApp campaign, choose Prepare outbound.", "Rechecks eligibility and consent, renders supported fields such as {{first_name}}, and creates READY outbox rows. This step does not send messages; a connected provider sender is still required."),
        ("7. Receive customer replies", "The customer replies to the WhatsApp message.", "A valid signed Twilio inbound webhook records the reply and matches it to a sent campaign message when provider message IDs and sender status are registered."),
        ("8. Review the conversation", "Open Conversations to review the customer reply and continue the follow-up.", "WhatsApp replies appear as customer messages in the existing conversation thread."),
    ], [1550, 3900, 4550]))
    body.append(heading("The approval gate", 2))
    body.append(para("The approval step is a control point. A campaign is not ready for review until it has a usable audience, consent-eligible recipients and explicit spend and daily limits. Approval records authorization for a future executor; it does not itself start outreach."))
    body.append(heading("Status meanings", 2))
    body.append(table(["Status", "Meaning in the current module"], [
        ("DRAFT", "Being prepared; can be submitted when required checks pass."),
        ("PENDING APPROVAL", "Submitted and waiting for an authorized reviewer."),
        ("APPROVED", "Approval recorded. No sending/calling is triggered; approved WhatsApp recipients can be prepared in the outbox."),
        ("READY", "Outbound message is prepared and waiting for a connected provider sender; it has not been sent."),
        ("SCHEDULED / RUNNING / PAUSED", "Included in the planned lifecycle. A scheduler and executor are not connected, so users cannot launch a real campaign into these states through the current UI."),
        ("COMPLETED / CANCELLED / FAILED", "Outcome states for a future execution lifecycle. Stop/cancel is available for eligible approved campaigns; real execution outcomes are not yet generated."),
    ], [2300, 7700]))

    body.append(page_break())
    body.append(heading("The eight Campaigns sections", 1))
    body.append(table(["Section", "What it is for", "Current state"], [
        ("Overview", "Campaign totals, active/scheduled/completed counts and costs.", "Live campaign counts and stored actual cost are shown. The separate example snapshot is labeled sample data."),
        ("All Campaigns / Outbound Messages", "Review campaigns, prepare approved WhatsApp messages and inspect the outbound queue.", "Saved campaigns and READY outbox items are shown. Queue preparation does not dispatch messages; the provider sender remains to be connected."),
        ("Create Campaign", "Prepare the objective, channel, audience, content, schedule, assigned user and limits.", "Draft form works. Assignment currently selects a workspace user, not an AI agent. It is a single form, not yet a full multi-step wizard or test-send screen."),
        ("Audiences", "Create dynamic segments from existing Leads, including bedroom count, preview matches, check permission, and import CSV contacts when needed.", "Saved Lead filters, live preview, channel-specific permission checks, consent evidence recording/revocation and CSV import work. Advanced segmentation remains future work."),
        ("Templates & Scripts", "Reuse reviewed WhatsApp content and AI-call scripts.", "Sample text is shown. Template storage, versioning and channel approval workflow are not implemented."),
        ("Automations", "Configure follow-ups, retries, handoff and stop rules.", "Example rules are shown but not enabled as automation logic."),
        ("Analytics & Reports", "Measure delivery, calls, outcomes, conversions and costs; export reports.", "Illustrative metrics are labeled. Live channel metrics, attribution and exports are not connected."),
        ("Settings & Compliance", "Set roles, approval policy, contact windows, opt-outs and usage limits.", "Role permissions, approval checks, audited Lead consent evidence and spend/daily-limit fields are in place. The limits are required at submission but not yet enforced as runtime hard stops; full compliance settings and contact-window enforcement are future work."),
    ], [2300, 3500, 4200]))
    body.append(heading("Who can do what?", 2))
    body.append(table(["Permission", "Typical role access", "Action"], [
        ("campaigns.view", "Owner, Manager, Agent and Viewer", "View campaigns, audiences and summaries."),
        ("campaigns.manage", "Owner and Manager", "Create/import, submit, stop eligible campaigns."),
        ("campaigns.approve", "Owner and Manager", "Approve campaigns awaiting review."),
    ], [2500, 3000, 4500]))
    body.append(para("The backend enforces permissions as well as the interface. Each tenant’s campaign tables and records stay in that tenant’s database.", italic=True, color="52677B"))

    body.append(page_break())
    body.append(heading("Example walkthrough", 1))
    body.append(para("Suppose a real-estate team wants to follow up with people who asked about a new listing. This is an example of the intended workflow, not an instruction to contact anyone."))
    body.append(table(["Moment", "Example"], [
        ("Goal", "Invite interested buyers to request a viewing."),
        ("Audience", "A CSV called “Dubai Buyer Enquiries” with fictional example contacts."),
        ("Channel and content", "WhatsApp message: “Hi {{first_name}}, thanks for your interest in {{property_name}}. Would you like to arrange a viewing?”"),
        ("Permission check", "Only contacts with documented WhatsApp consent, a consent date and source, a phone number, and no suppression can be eligible."),
        ("Limits", "For example, a $25 maximum campaign spend and 10 recipients per day."),
        ("Approval", "A manager reviews the audience, message and limits, then approves the campaign."),
        ("After approval", "Select Prepare outbound. Eligible fictional recipients produce READY queue items; no message is sent until a WhatsApp provider sender is connected."),
        ("Customer reply", "A signed Twilio inbound reply webhook adds the customer's message to Conversations. The conversation view does not currently display campaign context."),
    ], [2400, 7600]))
    body.append(heading("Why the DEMO records do not affect live results", 2))
    body.append(para("The Apex workspace has three DEMO campaign drafts and two DEMO audiences so the list is not empty. They are tagged in the interface, excluded from live dashboard metrics, and use fictional example.invalid addresses. Their contacts have no consent evidence and are ineligible. All sample campaigns remain DRAFT; none has sent a message or made a call."))
    body.append(heading("What is needed to finish live campaigns?", 2))
    for item in [
        "Connect a provider sender to dispatch READY WhatsApp outbox items and register provider message IDs and delivery statuses.",
        "Connect AI-call campaign execution to the existing outbound-call and agent services.",
        "Add a secure launch/scheduler worker with rate, concurrency, daily and spend enforcement.",
        "Connect delivery callbacks and complete opt-out handling, call outcomes and reporting; signed inbound WhatsApp replies are recorded in Conversations.",
        "Add test-send/preview, permitted contact windows, approval policies and downloadable reports.",
    ]:
        body.append(bullet(item))
    body.append(heading("Short glossary", 2))
    body.append(table(["Term", "Plain meaning"], [
        ("Audience", "The set of contacts considered for a campaign."),
        ("Eligibility", "A backend decision about whether a contact may be included for that channel."),
        ("Suppression / opt-out", "A contact must not be contacted; retries must remain blocked."),
        ("Campaign executor", "The service that actually sends a message or places a call."),
        ("Recipient history", "The per-contact record of eligibility, attempts and eventual outcomes."),
    ], [2800, 7200]))
    body.append(para("Prepared for AgentOS Campaigns · Current implementation guide", color="1476B8", bold=True, size=18, before=200))

    document_xml = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>''' + "".join(body) + '''<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="850" w:right="900" w:bottom="850" w:left="900" w:header="450" w:footer="450" w:gutter="0"/></w:sectPr></w:body></w:document>'''

    styles_xml = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Aptos" w:hAnsi="Aptos" w:eastAsia="Aptos"/><w:sz w:val="20"/><w:color w:val="293B4D"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="100" w:line="280" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:rPr><w:rFonts w:ascii="Aptos Display" w:hAnsi="Aptos Display"/><w:b/><w:color w:val="123B5D"/><w:sz w:val="32"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:rPr><w:b/><w:color w:val="1476B8"/><w:sz w:val="24"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:rPr><w:b/><w:color w:val="1476B8"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="300" w:hanging="200"/></w:pPr></w:style>
</w:styles>'''

    content_types = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>'''
    rels = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'''
    document_rels = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>'''
    core = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title>AgentOS Campaigns Module Guide</dc:title><dc:subject>Campaigns flow and implementation status</dc:subject><dc:creator>AgentOS</dc:creator></cp:coreProperties>'''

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
