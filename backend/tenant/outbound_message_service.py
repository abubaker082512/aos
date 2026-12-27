from __future__ import annotations

import json
import re
from typing import Any

from backend.tenant.service import tenant_conn


def _digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _render(body: str, name: str) -> str:
    first_name = str(name or "Customer").strip().split()[0]
    rendered = body.replace("{{first_name}}", first_name)
    unknown = sorted(set(re.findall(r"{{\s*([a-zA-Z0-9_]+)\s*}}", rendered)))
    if unknown:
        raise ValueError("Message contains unsupported template fields: " + ", ".join(unknown))
    return rendered


def prepare_campaign_messages(tenant: dict[str, Any], actor_id: str, campaign_id: str) -> dict[str, Any]:
    with tenant_conn(tenant) as conn:
        campaign = conn.execute("""SELECT id,name,channel,status,content,audience_id,budget_limit,daily_limit
            FROM campaigns WHERE id=%s FOR UPDATE""", (campaign_id,)).fetchone()
        if not campaign:
            raise ValueError("Campaign not found.")
        if campaign["status"] != "APPROVED":
            raise ValueError("Only an approved campaign can be prepared for outbound messages.")
        if campaign["channel"] != "WHATSAPP":
            raise ValueError("Outbound Messages currently supports WhatsApp campaigns only.")
        if not campaign["audience_id"]:
            raise ValueError("Choose an audience with eligible contacts before preparing outbound messages.")
        if campaign["budget_limit"] is None or campaign["daily_limit"] is None:
            raise ValueError("Set a maximum spend and daily recipient limit before preparing messages.")

        rows = conn.execute("""SELECT r.id,r.lead_id,r.contact_id,r.full_name,r.address,r.eligibility,
                l.phone AS lead_phone,l.status AS lead_status,
                mc.consent_given AS lead_consent,mc.consent_at AS lead_consent_at,
                mc.consent_source AS lead_consent_source,mc.revoked_at AS lead_revoked,
                ac.phone AS contact_phone,ac.whatsapp_consent,ac.whatsapp_consent_at,
                ac.consent_source AS contact_consent_source,ac.suppressed AS contact_suppressed
            FROM campaign_recipients r
            LEFT JOIN leads l ON l.id=r.lead_id
            LEFT JOIN lead_marketing_consents mc ON mc.lead_id=l.id AND mc.channel='WHATSAPP'
            LEFT JOIN campaign_audience_contacts ac ON ac.id=r.contact_id
            WHERE r.campaign_id=%s ORDER BY r.created_at,r.id""", (campaign_id,)).fetchall()
        eligible = []
        skipped = 0
        for row in rows:
            phone = row["lead_phone"] if row["lead_id"] else row["contact_phone"] or row["address"]
            permitted = (
                row["lead_status"] == "ACTIVE" and row["lead_consent"] is True
                and row["lead_consent_at"] is not None and bool(row["lead_consent_source"])
                and row["lead_revoked"] is None
            ) if row["lead_id"] else (
                row["whatsapp_consent"] is True and row["whatsapp_consent_at"] is not None
                and bool(row["contact_consent_source"]) and row["contact_suppressed"] is False
            )
            if not phone or not permitted or row["eligibility"] != "ELIGIBLE":
                skipped += 1
                conn.execute("UPDATE campaign_recipients SET eligibility=%s,eligibility_reason=%s WHERE id=%s",
                             ("OPTED_OUT" if (row["lead_revoked"] or row["contact_suppressed"]) else "SKIPPED",
                              "Permission or contact details are no longer eligible at message preparation.", row["id"]))
                continue
            body = _render(campaign["content"], row["full_name"])
            eligible.append((row, str(phone), body))

        if not eligible:
            raise ValueError("No consent-eligible WhatsApp recipients are ready for this campaign.")
        if len(eligible) > int(campaign["daily_limit"]):
            raise ValueError(f"{len(eligible)} eligible recipients exceed the daily limit of {campaign['daily_limit']}. Narrow the audience or raise the approved limit.")
        queued = 0
        for row, address, body in eligible:
            conn.execute("""INSERT INTO campaign_outbound_messages(campaign_id,recipient_id,channel,to_address,body,status)
                VALUES(%s,%s,'WHATSAPP',%s,%s,'READY') ON CONFLICT(campaign_id,recipient_id) DO NOTHING""",
                (campaign_id, row["id"], address, body))
            queued += 1
        conn.execute("""INSERT INTO campaign_events(campaign_id,actor_user_id,event_type,details)
            VALUES(%s,%s,'OUTBOUND_MESSAGES_PREPARED',%s::jsonb)""",
            (campaign_id, actor_id, json.dumps({"queued": queued, "skipped": skipped, "provider_dispatch": "NOT_CONNECTED"})))
        conn.execute("""INSERT INTO tenant_audit_logs(user_id,action,details)
            VALUES(%s,'CAMPAIGN_OUTBOUND_PREPARED',%s::jsonb)""",
            (actor_id, json.dumps({"campaign_id": str(campaign_id), "queued": queued, "skipped": skipped})))
        counts = conn.execute("""SELECT COUNT(*)::int AS total,
            COUNT(*) FILTER(WHERE status='READY')::int AS ready,
            COUNT(*) FILTER(WHERE status='SENT')::int AS sent,
            COUNT(*) FILTER(WHERE status='DELIVERED')::int AS delivered,
            COUNT(*) FILTER(WHERE status='FAILED')::int AS failed,
            COUNT(*) FILTER(WHERE status='REPLIED')::int AS replied
            FROM campaign_outbound_messages WHERE campaign_id=%s""", (campaign_id,)).fetchone()
    return dict(counts) | {"skipped": skipped, "provider_dispatch": "NOT_CONNECTED"}


def list_outbound_messages(tenant: dict[str, Any], campaign_id: str | None = None) -> list[dict[str, Any]]:
    with tenant_conn(tenant) as conn:
        if campaign_id:
            return list(conn.execute("""SELECT m.id,m.campaign_id,c.name AS campaign_name,m.recipient_id,
                r.full_name,m.channel,m.to_address,m.body,m.status,m.provider_message_id,m.failure_code,
                m.sent_at,m.delivered_at,m.replied_at,m.created_at,m.updated_at
                FROM campaign_outbound_messages m JOIN campaigns c ON c.id=m.campaign_id
                JOIN campaign_recipients r ON r.id=m.recipient_id WHERE m.campaign_id=%s
                ORDER BY m.created_at DESC""", (campaign_id,)).fetchall())
        return list(conn.execute("""SELECT m.id,m.campaign_id,c.name AS campaign_name,m.recipient_id,
            r.full_name,m.channel,m.to_address,m.body,m.status,m.provider_message_id,m.failure_code,
            m.sent_at,m.delivered_at,m.replied_at,m.created_at,m.updated_at
            FROM campaign_outbound_messages m JOIN campaigns c ON c.id=m.campaign_id
            JOIN campaign_recipients r ON r.id=m.recipient_id
            ORDER BY m.created_at DESC LIMIT 500""").fetchall())


def register_provider_submission(tenant: dict[str, Any], actor_id: str, message_id: str,
                                 provider_message_id: str, provider_status: str = "sent") -> dict[str, Any]:
    sid = str(provider_message_id or "").strip()[:180]
    if not sid:
        raise ValueError("Provider message ID is required.")
    status_map = {"queued": "SENDING", "accepted": "SENDING", "sending": "SENDING",
                  "sent": "SENT", "delivered": "DELIVERED", "failed": "FAILED", "undelivered": "FAILED"}
    status = status_map.get(str(provider_status or "").lower())
    if not status:
        raise ValueError("Unsupported provider message status.")
    with tenant_conn(tenant) as conn:
        row = conn.execute("""UPDATE campaign_outbound_messages m SET provider_message_id=%s,status=%s,
            sent_at=CASE WHEN %s IN ('SENT','DELIVERED') THEN COALESCE(sent_at,NOW()) ELSE sent_at END,
            delivered_at=CASE WHEN %s='DELIVERED' THEN NOW() ELSE delivered_at END,updated_at=NOW()
            FROM campaigns c WHERE m.id=%s AND m.campaign_id=c.id AND c.status='APPROVED' AND m.status='READY'
            RETURNING m.id,m.campaign_id,m.recipient_id,m.status,m.provider_message_id""",
            (sid, status, status, status, message_id)).fetchone()
        if not row:
            raise ValueError("Outbound message is not READY or its campaign is not approved.")
        conn.execute("""INSERT INTO campaign_events(campaign_id,recipient_id,actor_user_id,event_type,details)
            VALUES(%s,%s,%s,%s,%s::jsonb)""",
            (row["campaign_id"], row["recipient_id"], actor_id, f"OUTBOUND_{status}",
             json.dumps({"provider_message_id": sid, "status": status})))
    return dict(row)


def update_provider_status(tenant: dict[str, Any], provider_message_id: str,
                           provider_status: str, failure_code: str | None = None) -> bool:
    status_map = {"accepted": "SENDING", "queued": "SENDING", "sending": "SENDING",
                  "sent": "SENT", "delivered": "DELIVERED", "failed": "FAILED",
                  "undelivered": "FAILED"}
    status = status_map.get(str(provider_status or "").lower())
    if not status or not provider_message_id:
        return False
    with tenant_conn(tenant) as conn:
        row = conn.execute("""UPDATE campaign_outbound_messages SET status=%s,
            failure_code=%s,sent_at=CASE WHEN %s IN ('SENT','DELIVERED') THEN COALESCE(sent_at,NOW()) ELSE sent_at END,
            delivered_at=CASE WHEN %s='DELIVERED' THEN NOW() ELSE delivered_at END,updated_at=NOW()
            WHERE provider_message_id=%s RETURNING id,campaign_id,recipient_id""",
            (status, str(failure_code or "")[:80] or None, status, status, provider_message_id)).fetchone()
        if not row:
            return False
        if status in {"SENT", "DELIVERED", "FAILED"}:
            conn.execute("""INSERT INTO campaign_events(campaign_id,recipient_id,event_type,details)
                VALUES(%s,%s,%s,%s::jsonb)""", (row["campaign_id"], row["recipient_id"],
                f"OUTBOUND_{status}", json.dumps({"provider_message_id": provider_message_id,
                                                   "failure_code": failure_code})))
    return True


def receive_customer_reply(tenant: dict[str, Any], *, provider: str, provider_message_id: str,
                           from_address: str, to_address: str, body: str) -> dict[str, Any]:
    if not provider_message_id or not body.strip():
        raise ValueError("Provider message ID and reply text are required.")
    incoming = _digits(from_address)
    if len(incoming) < 7:
        raise ValueError("Customer phone number is invalid.")
    from_display = from_address.removeprefix("whatsapp:").strip()
    to_display = to_address.removeprefix("whatsapp:").strip()
    with tenant_conn(tenant) as conn:
        prior = conn.execute("SELECT conversation_id FROM campaign_inbound_webhook_events WHERE provider_message_id=%s",
                             (provider_message_id,)).fetchone()
        if prior:
            return {"duplicate": True, "conversation_id": prior["conversation_id"]}
        sent = conn.execute("""SELECT m.campaign_id,m.recipient_id,r.lead_id,r.full_name
            FROM campaign_outbound_messages m JOIN campaign_recipients r ON r.id=m.recipient_id
            WHERE m.channel='WHATSAPP' AND m.status IN ('SENT','DELIVERED','REPLIED')
              AND regexp_replace(m.to_address,'[^0-9]','','g')=%s
            ORDER BY m.sent_at DESC NULLS LAST,m.created_at DESC LIMIT 1""", (incoming,)).fetchone()
        if sent:
            conversation = conn.execute("SELECT id FROM conversations WHERE campaign_recipient_id=%s",
                                        (sent["recipient_id"],)).fetchone()
        else:
            conversation = conn.execute("SELECT id FROM conversations WHERE channel='WHATSAPP' AND campaign_id IS NULL AND regexp_replace(COALESCE(customer_phone,''),'[^0-9]','','g')=%s ORDER BY updated_at DESC LIMIT 1",
                                        (incoming,)).fetchone()
        if conversation:
            conversation_id = conversation["id"]
        else:
            conversation = conn.execute("""INSERT INTO conversations(customer_name,customer_phone,channel,status,
                campaign_id,campaign_recipient_id,created_by,last_message_at,created_at,updated_at)
                VALUES(%s,%s,'WHATSAPP','OPEN',%s,%s,NULL,NOW(),NOW(),NOW()) RETURNING id""",
                (sent["full_name"] if sent else from_display, from_display,
                 sent["campaign_id"] if sent else None, sent["recipient_id"] if sent else None)).fetchone()
            conversation_id = conversation["id"]
        conn.execute("""INSERT INTO conversation_messages(conversation_id,sender_type,sender_name,message_text)
            VALUES(%s,'CUSTOMER',%s,%s)""", (conversation_id, from_display, body.strip()[:20000]))
        conn.execute("UPDATE conversations SET last_message_at=NOW(),updated_at=NOW(),status='OPEN' WHERE id=%s",
                     (conversation_id,))
        if sent:
            conn.execute("UPDATE campaign_outbound_messages SET status='REPLIED',replied_at=NOW(),updated_at=NOW() WHERE recipient_id=%s AND campaign_id=%s",
                         (sent["recipient_id"], sent["campaign_id"]))
            conn.execute("UPDATE campaign_recipients SET outcome='REPLIED' WHERE id=%s", (sent["recipient_id"],))
            conn.execute("""INSERT INTO campaign_events(campaign_id,recipient_id,event_type,details)
                VALUES(%s,%s,'CUSTOMER_REPLY_RECEIVED',%s::jsonb)""",
                (sent["campaign_id"], sent["recipient_id"], json.dumps({"conversation_id": str(conversation_id),
                 "provider_message_id": provider_message_id})))
        conn.execute("""INSERT INTO campaign_inbound_webhook_events(provider,provider_message_id,campaign_id,
            recipient_id,conversation_id,event_type) VALUES(%s,%s,%s,%s,%s,'CUSTOMER_REPLY')""",
            (provider, provider_message_id, sent["campaign_id"] if sent else None,
             sent["recipient_id"] if sent else None, conversation_id))
    return {"duplicate": False, "conversation_id": conversation_id,
            "campaign_id": sent["campaign_id"] if sent else None}
