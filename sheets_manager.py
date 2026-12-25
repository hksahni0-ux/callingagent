"""Google Sheets read/write — mapped to the speakers-2 sheet structure."""

import datetime
import logging
from typing import Optional

import gspread
from google.oauth2.service_account import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

import config

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]


def _get_client() -> gspread.Client:
    try:
        creds = Credentials.from_service_account_file(
            config.GOOGLE_CREDENTIALS_FILE, scopes=SCOPES
        )
    except Exception:
        flow = InstalledAppFlow.from_client_secrets_file(
            config.GOOGLE_CREDENTIALS_FILE, SCOPES
        )
        creds = flow.run_local_server(port=0)
    return gspread.authorize(creds)


class SheetsManager:
    def __init__(self):
        self._client = _get_client()
        self._sheet = self._client.open_by_key(config.GOOGLE_SHEET_ID)
        self._contacts_ws = self._sheet.worksheet(config.CONTACTS_WORKSHEET)
        self._ensure_log_worksheet()

    def _ensure_log_worksheet(self):
        try:
            self._log_ws = self._sheet.worksheet(config.LOG_WORKSHEET)
        except gspread.WorksheetNotFound:
            self._log_ws = self._sheet.add_worksheet(
                title=config.LOG_WORKSHEET, rows=1000, cols=10
            )
            self._log_ws.append_row([
                "Timestamp", "Name", "Company", "Phone", "Show",
                "Duration (s)", "Status", "Interest", "Notes", "Transcript Summary"
            ])

    def get_pending_contacts(self) -> list[dict]:
        """
        Return contacts from speakers-2 where:
        - Show = TARGET_SHOW (Birmingham Business Growth Expo)
        - Status is not DNC / Interested / Not Interested
        """
        rows = self._contacts_ws.get_all_values()
        if len(rows) < 2:
            return []

        contacts = []
        for i, row in enumerate(rows[1:], start=2):
            # Pad row to avoid index errors
            row = row + [""] * (30 - len(row))

            show    = row[config.COL["show"]].strip()
            status  = row[config.COL["status"]].strip().lower()
            phone   = row[config.COL["phone"]].strip()

            # Filter by show
            if config.TARGET_SHOW.lower() not in show.lower():
                continue

            # Skip if no phone number
            if not phone:
                continue

            # Only call blank status or "followup initiated"
            if status not in ("", "followup initiated"):
                continue

            first = row[config.COL["first_name"]].strip()
            last  = row[config.COL["last_name"]].strip()
            name  = f"{first} {last}".strip() or "Unknown"

            contacts.append({
                "row":     i,
                "name":    name,
                "company": row[config.COL["company"]].strip(),
                "phone":   _normalise_phone(phone),
                "email":   row[config.COL["email"]].strip(),
                "show":    show,
                "status":  row[config.COL["status"]].strip(),
                "interest":row[config.COL["interest"]].strip(),
                "notes":   row[config.COL["notes"]].strip(),
                # No region column — default UK hours apply to all
                "region":  "UK",
                "best_time": "",
            })

        return contacts

    def update_contact_status(
        self,
        row: int,
        status: str,
        outcome: str = "",
        notes: str = "",
        interest: str = "",
    ):
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

        # Update Status column (L)
        col_status  = chr(ord("A") + config.COL["status"])
        col_notes   = chr(ord("A") + config.COL["notes"])
        col_attempt = chr(ord("A") + config.COL["call_attempt"])

        self._contacts_ws.update_acell(f"{col_status}{row}",  status)
        # Append to Comments rather than overwrite (preserves existing notes)
        existing = ""
        try:
            existing = self._contacts_ws.acell(f"{col_notes}{row}").value or ""
        except Exception:
            pass
        new_comment = f"[{now}] {notes}" if notes else ""
        combined = f"{existing}\n{new_comment}".strip() if existing else new_comment
        self._contacts_ws.update_acell(f"{col_notes}{row}", combined)

        # Increment call attempt counter
        try:
            current = self._contacts_ws.acell(f"{col_attempt}{row}").value
            count = int(current) + 1 if current and current.isdigit() else 1
            self._contacts_ws.update_acell(f"{col_attempt}{row}", str(count))
        except Exception:
            pass

        # Update Interested In column (T) if we have it
        if interest and interest != "None":
            col_interest = chr(ord("A") + config.COL["interest"])
            self._contacts_ws.update_acell(f"{col_interest}{row}", interest)

        logger.info("Updated row %d → %s", row, status)

    def log_call(
        self,
        contact: dict,
        duration_seconds: int,
        status: str,
        interest: str = "",
        notes: str = "",
        transcript_summary: str = "",
    ):
        h, rem = divmod(duration_seconds, 3600)
        m, s   = divmod(rem, 60)
        self._log_ws.append_row([
            datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            contact.get("name", ""),
            contact.get("company", ""),
            contact.get("phone", ""),
            contact.get("show", ""),
            f"{h:02}:{m:02}:{s:02}",
            status,
            interest,
            notes,
            transcript_summary,
        ])


def _normalise_phone(phone: str) -> str:
    """Ensure UK numbers have +44 prefix for international dialling from India."""
    phone = phone.strip().replace(" ", "").replace("-", "")
    if phone.startswith("07"):
        return "+44" + phone[1:]
    if phone.startswith("44") and not phone.startswith("+"):
        return "+" + phone
    return phone
