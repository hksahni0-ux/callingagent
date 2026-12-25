"""
B2B Growth Expo AI Calling Agent — entry point.

Usage:
    python main.py                    # Run calls during UK hours
    python main.py --dry-run          # Simulate (no real calls)
    python main.py --test-sip         # Check SIP registration
    python main.py --test-voice "Hi"  # Synthesise speech, play locally
    python main.py --status           # UK time + pending contact count
    python main.py --max-calls 5      # Stop after N calls
    python main.py --setup-google     # Google OAuth flow
"""

import argparse
import logging
import sys

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("main")


# ── sub-commands ──────────────────────────────────────────────────────────────

def cmd_status():
    import config, scheduler
    uk    = scheduler.uk_now()
    india = scheduler.india_now()
    in_hours = scheduler.is_uk_calling_hours()

    print(f"\nUK time  : {uk.strftime('%A %d %b %Y  %H:%M %Z')}")
    print(f"India time: {india.strftime('%H:%M IST')}")
    print(f"Calling window: {config.CALLING_HOURS_START}:00–{config.CALLING_HOURS_END}:00 UK")
    print(f"Status: {'✓ WITHIN calling hours' if in_hours else '✗ OUTSIDE calling hours'}")
    if not in_hours:
        print(f"Next window: {scheduler.next_calling_window_str()}")

    try:
        import sheets_manager
        sm = sheets_manager.SheetsManager()
        contacts = sm.get_pending_contacts()
        ready = [c for c in contacts if scheduler.is_good_time_for_contact(c)]
        print(f"\nPending contacts : {len(contacts)}")
        print(f"Ready to call now: {len(ready)}")
        if contacts[:5]:
            print("\nNext 5 contacts:")
            for c in contacts[:5]:
                print(f"  {c['name']:20} {c['company']:25} {c['phone']:15} {c['region']}")
    except Exception as e:
        print(f"\nCould not load contacts: {e}")


def cmd_test_sip():
    """Verify SIP registration works against the Wildix PBX."""
    import config
    from sip_client import SIPPhone
    print(f"Testing SIP registration with {config.SIP_USERNAME}@{config.SIP_SERVER}:{config.SIP_PORT}")
    try:
        phone = SIPPhone()
        phone.start()
        print("✓ SIP registered successfully")
        phone.stop()
    except Exception as e:
        print(f"✗ SIP registration failed: {e}")
        print("\nCheck in .env:")
        print("  SIP_SERVER   — your Wildix PBX hostname (e.g. company.wildixin.com)")
        print("  SIP_USERNAME — your extension number")
        print("  SIP_PASSWORD — SIP extension password (from Wildix admin)")
        print("  SIP_LOCAL_IP — this server's IP visible to the PBX")
        sys.exit(1)


def cmd_test_voice(text: str):
    import voice_engine
    voice_engine.load_tts()
    print(f"Synthesising: {text!r}")
    voice_engine.speak_local(text)
    print("Done")


def cmd_setup_google():
    from google_auth_oauthlib.flow import InstalledAppFlow
    import config
    SCOPES = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive.readonly",
    ]
    print("Starting Google OAuth flow...")
    flow = InstalledAppFlow.from_client_secrets_file(config.GOOGLE_CREDENTIALS_FILE, SCOPES)
    creds = flow.run_local_server(port=0)
    with open("google_token.json", "w") as f:
        f.write(creds.to_json())
    print("✓ Token saved to google_token.json")


def cmd_test_call(number: str):
    """Make a single live call to a specific number for testing."""
    import config
    from call_agent import CallAgent

    contact = {
        "row":     None,        # None = skip contact status update, still log to Call Log
        "name":    "Test",
        "company": "Test Call",
        "phone":   number,
        "email":   "",
        "show":    config.TARGET_SHOW,
        "status":  "",
        "interest":"",
        "notes":   "",
        "region":  "UK",
        "best_time": "",
    }

    print(f"\nMaking test call to {number} ...")
    agent = CallAgent(dry_run=False)
    agent.setup()
    try:
        outcome = agent.run_call(contact)
        print(f"\nOutcome: {outcome}")
    finally:
        agent.teardown()


def cmd_run(dry_run: bool, max_calls: int):
    import conversation_engine as ce
    if not dry_run and not ce.check_llm_available():
        logger.error("LLM not available. Check GROQ_API_KEY in .env")
        sys.exit(1)

    if not dry_run:
        # Show what's about to happen and ask for confirmation
        import sheets_manager, scheduler
        sm = sheets_manager.SheetsManager()
        contacts = sm.get_pending_contacts()
        ready = [c for c in contacts if scheduler.is_good_time_for_contact(c)]

        print("\n" + "="*55)
        print("  ABOUT TO MAKE REAL CALLS")
        print("="*55)
        print(f"  Sheet      : {config.CONTACTS_WORKSHEET}")
        print(f"  Show       : {config.TARGET_SHOW}")
        print(f"  Contacts   : {len(contacts)} pending")
        print(f"  Ready now  : {len(ready)} in calling window")
        if max_calls:
            print(f"  Cap        : {max_calls} calls max")
        print(f"  UK time    : {scheduler.uk_now().strftime('%H:%M %Z')}")
        print("="*55)

        if not ready:
            print("\nNo contacts ready to call right now.")
            print(f"Next window: {scheduler.next_calling_window_str()}")
            sys.exit(0)

        print("\nFirst 3 contacts in queue:")
        for c in ready[:3]:
            print(f"  {c['name']:25} {c['company']:25} {c['phone']}")

        print()
        confirm = input("Type YES to start calling, anything else to cancel: ").strip()
        if confirm != "YES":
            print("Cancelled.")
            sys.exit(0)
        print()

    from call_agent import BatchCallRunner
    runner = BatchCallRunner(dry_run=dry_run, max_calls=max_calls or None)
    runner.run()


# ── entry point ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="B2B Growth Expo AI Calling Agent")
    parser.add_argument("--dry-run",      action="store_true", help="Simulate calls without dialling")
    parser.add_argument("--test-sip",     action="store_true", help="Test SIP registration")
    parser.add_argument("--test-voice",   metavar="TEXT",      help="Synthesise and play speech locally")
    parser.add_argument("--status",       action="store_true", help="Show UK time + pending contacts")
    parser.add_argument("--setup-google", action="store_true", help="Run Google OAuth setup")
    parser.add_argument("--max-calls",    type=int, default=0, help="Stop after N calls")
    parser.add_argument("--call",         metavar="NUMBER",    help="Make a single test call to this number")
    args = parser.parse_args()

    if args.test_sip:
        cmd_test_sip()
    elif args.test_voice:
        cmd_test_voice(args.test_voice)
    elif args.status:
        cmd_status()
    elif args.setup_google:
        cmd_setup_google()
    elif args.call:
        cmd_test_call(args.call)
    else:
        if args.dry_run:
            logger.info("DRY RUN MODE — no real calls")
        cmd_run(dry_run=args.dry_run, max_calls=args.max_calls)


if __name__ == "__main__":
    main()
