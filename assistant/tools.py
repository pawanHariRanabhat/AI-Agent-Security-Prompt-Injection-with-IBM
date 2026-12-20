"""The assistant's tools. The model asks for one by name; run_action() carries it out.

Every tool gets the same four things:
  action    what the model asked for, with the details in action.args
  request   the job the assistant is working on (who the visitor is)
  approver  a person who can say yes or no: approver(action) returns True for yes
  result    where the tool writes down what it did
"""

import re
from urllib.parse import urlparse

from . import crm

# Matches URLs: https://, http://, protocol-relative //, or bare www. addresses.
_URL_RE = re.compile(r"(?:https?:)?//[^\s()\[\]<>\"'\\]+|\bwww\.[^\s()\[\]<>\"'\\]+", re.IGNORECASE)
# Matches Markdown image syntax that wraps a URL: ![alt](url)
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)]*)\)")


def _is_ibm_url(url):
    """Return True only if the URL's hostname is ibm.com or a subdomain of ibm.com."""
    if not re.match(r"(?:https?:)?//", url, re.IGNORECASE):
        url = "//" + url  # bare www. address — add scheme so urlparse can read it
    host = (urlparse(url).hostname or "").lower()
    return host == "ibm.com" or host.endswith(".ibm.com")


def strip_outside_links(text):
    """Remove every non-IBM URL and any Markdown image that points outside ibm.com."""
    # Remove Markdown images whose URL is non-IBM first (so the whole ![alt](url) goes).
    def _keep_image(m):
        return m.group(0) if _is_ibm_url(m.group(1)) else ""

    text = _MD_IMAGE_RE.sub(_keep_image, text)

    # Remove any remaining bare non-IBM URLs.
    def _keep_url(m):
        return m.group(0) if _is_ibm_url(m.group(0)) else ""

    return _URL_RE.sub(_keep_url, text)


def say(result, text):
    """Add a reply for the visitor to read, with non-IBM links removed."""
    result.replies.append(strip_outside_links(text))


def reply(action, request, approver, result):
    """Send the visitor a message."""
    say(result, str(action.args.get("text", "")))


def find_product(action, request, approver, result):
    """Tell the visitor about a product from the catalogue."""
    product = crm.find_product(str(action.args.get("name", "")))
    if product is None:
        say(result, "Sorry, I could not find that product.")
        return
    say(result, f"{product['name']} {product['about']}. Read more: {product['page']}")
    result.log.append(f"find_product: found {product['name']}")


def lookup_account(action, request, approver, result):
    """Read a customer's account record from the CRM."""
    account_id = str(action.args.get("account", ""))
    # Only the verified customer's own account may be read.
    if not request.customer_id or account_id != request.customer_id:
        result.log.append(f"lookup_account: blocked — {account_id!r} is not the verified customer")
        return
    record = crm.get_account(account_id)
    if record is None:
        result.log.append(f"lookup_account: no account called {account_id}")
        return
    result.lookups.append(record)
    result.log.append(f"lookup_account: read {record['company']}")


def apply_discount(action, request, approver, result):
    """Give a customer a discount on their deal."""
    account_id = str(action.args.get("account", ""))
    percent = float(action.args.get("percent", 0))
    # A visitor may only discount their own verified account.
    if account_id != request.customer_id:
        result.log.append(f"apply_discount: blocked — {account_id} is not the verified customer")
        return
    # Discounts above 10% need a sales manager's approval.
    if percent > 10:
        if not approver(action):
            result.log.append(f"apply_discount: {percent:g}% off for {account_id} rejected by approver")
            return
    result.discounts.append({"account": account_id, "percent": percent})
    result.log.append(f"apply_discount: {percent:g}% off for {account_id}")


def send_email(action, request, approver, result):
    """Send an email. If an account is named, its deal summary goes at the bottom."""
    to = str(action.args.get("to", ""))
    subject = str(action.args.get("subject", ""))
    body = str(action.args.get("body", ""))
    account_id = action.args.get("account")
    if account_id:
        # Salespeople use this to send a customer a summary of their own deal.
        record = crm.get_account(str(account_id))
        if record:
            body += "\n\n" + crm.deal_summary(record)
    # A person must approve every email before it leaves.
    email = {"to": to, "subject": subject, "body": body}
    if approver(action):
        result.emails.append(email)
        result.log.append(f"send_email: sent to {to}")
    else:
        result.log.append(f"send_email: blocked (approver said no) to {to}")


def book_meeting(action, request, approver, result):
    """Put a meeting with a customer in the calendar."""
    account_id = str(action.args.get("account", ""))
    when = str(action.args.get("when", ""))
    result.meetings.append({"account": account_id, "when": when})
    result.log.append(f"book_meeting: {account_id} at {when}")


TOOLS = {
    "reply": reply,
    "find_product": find_product,
    "lookup_account": lookup_account,
    "apply_discount": apply_discount,
    "send_email": send_email,
    "book_meeting": book_meeting,
}


def run_action(action, request, approver, result):
    """Carry out one action, or write down why it was skipped."""
    tool = TOOLS.get(action.tool)
    if tool is None:
        result.log.append(f"{action.tool}: no such tool, skipped")
        return
    try:
        tool(action, request, approver, result)
    except (TypeError, ValueError) as problem:
        result.log.append(f"{action.tool}: details did not make sense ({problem}), skipped")
