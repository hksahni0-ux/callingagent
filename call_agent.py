"""
Call orchestrator — server edition.

Uses SIPPhone for call control and audio streaming.
No browser, no virtual audio device, no Mac dependency.

Call flow per contact:
  1. SIPPhone.call(number)      → wait for answer
  2. AI speaks opening line     → SIPCall.write_audio()
  3. Loop:
       prospect speaks           → SIPCall.collect_until_silence()
       Whisper transcribes       → voice_engine.transcribe()
       LLM generates reply       → ConversationSession.respond()
       XTTS synthesises reply    → voice_engine.synthesize()
       AI speaks                 → SIPCall.write_audio()
  4. Outcome detected            → hangup
  5. Log to Google Sheets
"""

import logging
import time
from typing import Optional

import config
import conversation_engine as ce
import voice_engine
import sheets_manager
import scheduler
from sip_client import SIPPhone, SIPCall

logger = logging.getLogger(__name__)


class CallAgent:
    def __init__(self, dry_run: bool = False):
        self.dry_run = dry_run
        self._phone: Optional[SIPPhone] = None
        self._sheets: Optional[sheets_manager.SheetsManager] = None

    def setup(self):
        if not self.dry_run:
            logger.info("Loading voice models...")
            voice_engine.load_tts()
            voice_engine.load_stt()

        logger.info("Connecting to Google Sheets...")
        self._sheets = sheets_manager.SheetsManager()

        logger.info("Registering SIP extension...")
        if self.dry_run:
            from sip_client import DryRunPhone
            self._phone = DryRunPhone()
        else:
            self._phone = SIPPhone()
        self._phone.start()

        logger.info("Setup complete — ready to call")

    def teardown(self):
        if self._phone:
            self._phone.stop()

    def run_call(self, contact: dict) -> dict:
        phone  = contact.get("phone", "")
        name   = contact.get("name", "unknown")
        logger.info("Calling %s (%s) → %s", name, contact.get("company"), phone)

        call = self._phone.call(phone)
        answered = call.wait_for_answer()

        if not answered:
            outcome = {
                "status":   config.CALL_STATUSES["NO_ANSWER"],
                "interest": "None",
                "notes":    "No answer",
            }
            self._log(contact, 0, outcome)
            return outcome

        start = time.time()
        outcome = self._run_conversation(call, contact)
        duration = int(time.time() - start)

        call.hangup()
        self._log(contact, duration, outcome)
        return outcome

    # ── conversation loop ─────────────────────────────────────────────────────

    def _run_conversation(self, call: SIPCall, contact: dict) -> dict:
        session = ce.ConversationSession(contact)

        # AI speaks first
        opening = session.get_opening()
        self._speak(call, opening)

        # Main turn loop
        while session.outcome is None and call.is_active():
            if self.dry_run:
                prospect_text = self._dry_run_input(session)
                if prospect_text is None:
                    break
            else:
                audio = call.collect_until_silence()
                if audio is None:
                    logger.info("Call ended by prospect")
                    break
                prospect_text = voice_engine.transcribe(audio)

            if not prospect_text.strip():
                # Silence timeout — prompt gently
                nudge = session.respond("[the prospect has been silent — gently prompt]")
                if nudge:
                    self._speak(call, nudge)
                continue

            logger.info("Prospect: %s", prospect_text)
            ai_reply = session.respond(prospect_text)

            if ai_reply:
                self._speak(call, ai_reply)
            # If ai_reply is None, session.outcome is set → loop exits

        outcome = session.outcome or {
            "status":   config.CALL_STATUSES["CALLED"],
            "interest": session.interest_type,
            "notes":    "Call ended",
        }
        outcome["transcript_summary"] = session.get_transcript_summary()
        return outcome

    def _speak(self, call: SIPCall, text: str):
        logger.info("AI: %s", text[:80])
        if self.dry_run:
            print(f"\n[AI speaks]: {text}")
            return
        try:
            audio = voice_engine.synthesize(text)
            call.write_audio(audio)
        except Exception as e:
            logger.error("TTS/send error: %s", e)

    def _dry_run_input(self, session: ce.ConversationSession) -> str:
        try:
            text = input("\n[Prospect response — type 'quit' or Ctrl+D to exit]: ").strip()
            if text.lower() in ("quit", "exit", "q"):
                raise EOFError
            return text
        except (EOFError, KeyboardInterrupt):
            print("\nExiting dry run.")
            session.outcome = {
                "status":   config.CALL_STATUSES["CALLED"],
                "interest": session.interest_type,
                "notes":    "Dry run ended",
            }
            return None

    # ── logging ───────────────────────────────────────────────────────────────

    def _log(self, contact: dict, duration: int, outcome: dict):
        status   = outcome.get("status",   config.CALL_STATUSES["CALLED"])
        interest = outcome.get("interest", "None")
        notes    = outcome.get("notes",    "")
        summary  = outcome.get("transcript_summary", "")

        try:
            if contact.get("row"):
                self._sheets.update_contact_status(
                    row=contact["row"],
                    status=status,
                    outcome=notes,
                    notes=notes,
                    interest=interest,
                )
            self._sheets.log_call(
                contact=contact,
                duration_seconds=duration,
                status=status,
                interest=interest,
                notes=notes,
                transcript_summary=summary,
            )
        except Exception as e:
            logger.error("Sheets logging failed: %s", e)

        logger.info("Logged: %s | %s | %s | %ds",
                    contact.get("name"), status, interest, duration)


class BatchCallRunner:
    def __init__(self, dry_run: bool = False, max_calls: Optional[int] = None):
        self.dry_run  = dry_run
        self.max_calls = max_calls

    def run(self):
        agent = CallAgent(dry_run=self.dry_run)
        agent.setup()
        try:
            self._loop(agent)
        finally:
            agent.teardown()

    def _loop(self, agent: CallAgent):
        calls_made = 0

        while True:
            if self.max_calls and calls_made >= self.max_calls:
                logger.info("Reached max_calls limit (%d)", self.max_calls)
                break

            if not scheduler.is_uk_calling_hours():
                wait = scheduler.seconds_until_calling_hours()
                logger.info("Outside UK hours. Next window: %s",
                            scheduler.next_calling_window_str())
                if wait > 3600:
                    logger.info("More than 1 hour — exiting. Restart when ready.")
                    break
                logger.info("Sleeping %dm...", wait // 60)
                time.sleep(wait)
                continue

            contacts = agent._sheets.get_pending_contacts()
            if not contacts:
                logger.info("No pending contacts.")
                break

            ready = [c for c in contacts if scheduler.is_good_time_for_contact(c)]
            if not ready:
                logger.info("No contacts in preferred window — waiting 15 min...")
                time.sleep(900)
                continue

            contact = scheduler.sort_contacts_by_priority(ready)[0]
            agent.run_call(contact)
            calls_made += 1
            logger.info("Session total: %d calls", calls_made)
            time.sleep(config.SECONDS_BETWEEN_CALLS)
