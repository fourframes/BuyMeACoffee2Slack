import hashlib
import hmac
import json
from workers import Response, WorkerEntrypoint
from js import console, fetch, Object, Headers


def is_valid_signature(raw_body, signature, secret):
    """Check the x-signature-sha256 header: hex HMAC-SHA256 of the raw body"""
    expected = hmac.new(str(secret).encode(), raw_body.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), str(signature or "").encode())


def slack_escape(value):
    """Escape Slack control characters, so values can't add mentions or hidden links"""
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Default(WorkerEntrypoint):
    async def fetch(self, request, env):
        
        if request.method != "POST":
            return Response("Method Not Allowed", status=405)

        secret = getattr(self.env, "SECRET_BMC_WEBHOOK", None)
        if not secret:
            console.error("SECRET_BMC_WEBHOOK is not set, refusing all webhooks")
            return Response("Webhook secret not configured", status=500)

        # The signature covers the raw body, so check it before parsing
        raw_body = await request.text()
        if not is_valid_signature(raw_body, request.headers.get("x-signature-sha256"), secret):
            console.error("Rejected webhook with invalid signature")
            return Response("Unauthorized", status=401)

        try:
            payload = json.loads(raw_body)
        except Exception as e:
            console.error("Failed to parse JSON payload:", str(e))
            return Response("Bad Request", status=400)

        event_type = payload.get("type", "")
        data = {key: slack_escape(value) for key, value in (payload.get("data") or {}).items()}
        console.log(f"Received event type: {event_type}")

        # Compose Slack message based on event type
        slack_message = None

        if event_type == "donation.created":
            name = data.get("supporter_name", "Someone")
            amount = data.get("amount", 0)
            currency = data.get("currency", "USD")
            message = data.get("message", "")
            support_note = data.get("support_note", "")
            slack_message = (
                f"🎉 Neue Spende von *{name}*!\n"
                f"Betrag: {currency} {amount}\n"
                f"Nachricht: {support_note}"
            )

        elif event_type == "recurring_donation.started":
            name = data.get("supporter_name", "Someone")
            amount = data.get("amount", 0)
            currency = data.get("currency", "USD")
            duration = data.get("duration_type", "unknown period")
            support_note = data.get("support_note", "")
            slack_message = (
                f"🔄 Wiederkehrende Spende gestartet von﻿ *{name}*!\n"
                f"Betrag: {currency} {amount} per {duration}\n"
                f"Nachricht: {support_note}"
            )

        elif event_type == "membership.started":
            name = data.get("supporter_name", "Someone")
            membership_level = data.get("membership_level_name", "Unknown")
            amount = data.get("amount", 0)
            currency = data.get("currency", "USD")
            duration = data.get("duration_type", "unknown period")
            support_note = data.get("support_note", "")
            slack_message = (
                f"👥 Mitgliedschaft gestartet von *{name}*!\n"
                f"Level: {membership_level}\n"
                f"Betrag: {currency} {amount} per {duration}\n"
                f"Nachricht: {support_note}"
            )

        else:
            console.log(f"Ignored event type: {event_type}")
            return Response("Ignored event type", status=200)

        # Post message to Slack
        slack_webhook_url = self.env.SECRET_SLACK_WEBHOOK_URL
        headers = Headers.new()
        headers.set("Content-Type", "application/json")
        body = json.dumps({"text": slack_message})

        options = Object.fromEntries([
            ["method", "POST"],
            ["headers", headers],
            ["body", body]
        ])

        slack_response = await fetch(slack_webhook_url, options)

        if slack_response.status != 200:
            error_text = await slack_response.text()
            console.error(f"Slack webhook error: {error_text}")
            return Response("Slack webhook error", status=500)

        return Response("Notification sent", status=200)
