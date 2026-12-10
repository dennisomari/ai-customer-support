import base64
from email.message import EmailMessage
from typing import Any

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from app.config import settings

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
PROCESSED_LABEL = "ai-processed"
ESCALATED_LABEL = "needs-human"


class Gmail:
    def __init__(self) -> None:
        client_id, client_secret, refresh_token = settings.require_google_credentials()
        credentials = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=client_id,
            client_secret=client_secret,
            scopes=SCOPES,
        )
        self.service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        self.users = self.service.users()
        profile = self.users.getProfile(userId="me").execute()
        self.address = profile["emailAddress"]
        self.label_ids = self._ensure_labels()

    def _ensure_labels(self) -> dict[str, str]:
        response = self.users.labels().list(userId="me").execute()
        ids = {label["name"]: label["id"] for label in response.get("labels", [])}
        for name in (PROCESSED_LABEL, ESCALATED_LABEL):
            if name not in ids:
                label = self.users.labels().create(userId="me", body={"name": name}).execute()
                ids[name] = label["id"]
        return ids

    def list_new_message_ids(self, max_results: int = 10) -> list[str]:
        response = (
            self.users.messages()
            .list(
                userId="me",
                q=f"in:inbox -label:{PROCESSED_LABEL}",
                maxResults=max_results,
            )
            .execute()
        )
        return [message["id"] for message in response.get("messages", [])]

    def get_message(self, message_id: str) -> dict[str, Any]:
        return self.users.messages().get(userId="me", id=message_id, format="full").execute()

    def get_thread(self, thread_id: str) -> dict[str, Any]:
        return self.users.threads().get(userId="me", id=thread_id, format="full").execute()

    def add_label(self, message_id: str, name: str) -> None:
        try:
            label_id = self.label_ids[name]
        except KeyError as error:
            raise ValueError(f"Unknown Gmail label: {name}") from error
        self.users.messages().modify(
            userId="me", id=message_id, body={"addLabelIds": [label_id]}
        ).execute()

    def is_escalated(self, thread: dict[str, Any]) -> bool:
        label_id = self.label_ids[ESCALATED_LABEL]
        return any(label_id in item.get("labelIds", []) for item in thread.get("messages", []))

    def send_reply(self, message: dict[str, Any], body: str) -> dict[str, Any]:
        headers = get_headers(message)
        message_id = headers.get("message-id")
        sender = headers.get("reply-to") or headers.get("from")
        if not message_id or not sender:
            raise ValueError("Cannot reply: incoming email is missing From or Message-ID.")

        subject = headers.get("subject", "")
        reply = EmailMessage()
        reply["To"] = sender
        reply["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
        reply["In-Reply-To"] = message_id
        references = f"{headers.get('references', '')} {message_id}".strip()
        reply["References"] = references
        reply.set_content(body)
        raw = base64.urlsafe_b64encode(reply.as_bytes()).decode("ascii")
        return (
            self.users.messages()
            .send(userId="me", body={"raw": raw, "threadId": message["threadId"]})
            .execute()
        )


def get_headers(message: dict[str, Any]) -> dict[str, str]:
    headers = message.get("payload", {}).get("headers", [])
    return {header["name"].lower(): header["value"] for header in headers}


def get_body(message: dict[str, Any]) -> str:
    def find_text(part: dict[str, Any]) -> str:
        data = part.get("body", {}).get("data")
        if part.get("mimeType") == "text/plain" and data:
            padded = data + "=" * (-len(data) % 4)
            decoded = base64.urlsafe_b64decode(padded)
            return decoded.decode("utf-8", errors="replace")
        for child in part.get("parts", []):
            text = find_text(child)
            if text:
                return text
        return ""

    payload = message.get("payload", {})
    return find_text(payload) or message.get("snippet", "")


def has_attachments(message: dict[str, Any]) -> bool:
    def walk(part: dict[str, Any]) -> bool:
        return bool(part.get("filename")) or any(walk(child) for child in part.get("parts", []))

    return walk(message.get("payload", {}))


def strip_quoted(text: str) -> str:
    lines = []
    for line in text.splitlines():
        if line.startswith("On ") and line.rstrip().endswith("wrote:"):
            break
        if not line.startswith(">"):
            lines.append(line)
    return "\n".join(lines).strip()


def format_thread(thread: dict[str, Any], own_address: str) -> str:
    messages = thread.get("messages", [])
    if not messages:
        return ""
    first_headers = get_headers(messages[0])
    parts = [f"Subject: {first_headers.get('subject', '')}"]
    for item in messages:
        sender = get_headers(item).get("from", "")
        role = (
            "Harbor & Pine support" if own_address.casefold() in sender.casefold() else "Customer"
        )
        parts.append(f"{role} ({sender}):\n{strip_quoted(get_body(item))}")
    return "\n\n".join(parts)
