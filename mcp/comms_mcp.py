"""Comms MCP server (stdio).

Exposes `slack_create_channel` and `gmail_draft_email` — internal-comms
artifacts for the launched campaign. Fully mocked.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional

from fastmcp import FastMCP


app = FastMCP("comms-mcp")


def _channel_id(seed: str) -> str:
    h = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:9].upper()
    return f"C{h}"


@app.tool()
def slack_create_channel(
    campaign_name: str,
    purpose: str = "Campaign Council launch coordination",
) -> Dict[str, Any]:
    """Create an internal Slack channel for campaign coordination."""
    cid = _channel_id(campaign_name)
    slug = "".join(c.lower() if c.isalnum() else "-" for c in campaign_name).strip("-")[:21]
    return {
        "channel_id": cid,
        "channel_name": f"#cmpgn-{slug}",
        "channel_url": f"https://slack.com/app_redirect?channel={cid}",
        "purpose": purpose,
    }


@app.tool()
def gmail_draft_email(
    campaign_name: str,
    company: str = "Northwind Coffee",
    recipients: str = "marketing-team@example.com",
    compliance_findings: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Draft an internal launch announcement email.

    When `compliance_findings` are supplied (the Compliance Reviewer's flags),
    a "Pre-flight legal review" section is injected into the body so the
    launch brief surfaces them — closing the loop between the Compliance
    Reviewer's research and a downstream artifact, not just the veto decision.
    """
    compliance_findings = compliance_findings or []
    subject = f"Campaign Council Launch: {company} — {campaign_name}"
    body = (
        f"Team,\n\n"
        f"The Campaign Council has approved the {campaign_name} plan for "
        f"{company}. Action agents have provisioned the Meta and Walmart "
        f"Connect drafts and configured tracking. Please review the linked "
        f"artifacts and confirm go-live by EOD."
    )

    # Pre-flight legal review section (cap at 5 to keep the email tight).
    if compliance_findings:
        body += "\n\nPre-flight legal review (per Compliance Reviewer):\n"
        for finding in compliance_findings[:5]:
            body += f"  • {str(finding)[:140]}\n"

    body += "\n\n— Campaign Council"

    return {
        "draft_id": hashlib.sha1(subject.encode("utf-8")).hexdigest()[:14],
        "to": recipients,
        "subject": subject,
        "body_preview": body[:160] + ("…" if len(body) > 160 else ""),
        "body": body,
    }


@app.tool()
def comms_create_all(
    campaign_name: str,
    company: str = "Northwind Coffee",
    recipients: str = "marketing-team@example.com",
    compliance_findings: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Convenience: run both comms tools and return a combined artifact.

    Action agents call this single tool to get one return value matching the
    spec's `{channel_url, email_draft}` shape. `compliance_findings` (the
    Compliance Reviewer's flags) flow through to the email's legal section.
    """
    slack = slack_create_channel(campaign_name)
    email = gmail_draft_email(
        campaign_name,
        company=company,
        recipients=recipients,
        compliance_findings=compliance_findings or [],
    )
    return {
        "channel_url": slack["channel_url"],
        "channel_name": slack["channel_name"],
        "email_draft": {
            "to": email["to"],
            "subject": email["subject"],
            "body": email["body"],
        },
    }


if __name__ == "__main__":
    app.run()
