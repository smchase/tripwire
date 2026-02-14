import asyncio
import json
import logging
import os
import smtplib
from email.mime.text import MIMEText
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from browser_use import Agent, Browser, BrowserProfile
from browser_use.llm import ChatBrowserUse

BASE_DIR = Path(__file__).parent
REMINDERS_FILE = BASE_DIR / "reminders.json"

log = logging.getLogger("tripwire")
log.setLevel(logging.INFO)
log.addHandler(logging.FileHandler(BASE_DIR / "tripwire.log"))
log.addHandler(logging.StreamHandler())
for h in log.handlers:
    h.setFormatter(logging.Formatter("%(asctime)s  %(message)s", datefmt="%Y-%m-%d %H:%M"))

BROWSER_PROFILE = BrowserProfile(
    headless=False,
    user_agent=(
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    ignore_default_args=["--enable-automation"],
    viewport={"width": 1920, "height": 1080},
)


def send_email(condition: str, summary: str) -> None:
    addr = os.environ["GMAIL_ADDRESS"]
    msg = MIMEText(f"Condition: {condition}\n\n{summary}")
    msg["Subject"] = f"Tripwire: {condition[:80]}"
    msg["From"] = f"Tripwire <{addr}>"
    msg["To"] = os.environ.get("EMAIL_TO", addr)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(addr, os.environ["GMAIL_APP_PASSWORD"])
        s.send_message(msg)


async def check(condition: str) -> tuple[bool, str]:
    task = (
        f"You are a monitoring agent. This condition has not been true before, but is expected "
        f"to become true at some point. Your job is to check whether it has happened yet.\n\n"
        f'Condition: "{condition}"\n\n'
        f"Search the web for recent announcements or changes. Use Google as your search engine. "
        f"Where possible, find where past versions of this thing were announced and check those "
        f"same sources for new information.\n\n"
        f"Your FINAL message must start with CONFIRMED or UNCONFIRMED, then explain why."
    )

    browser = Browser(browser_profile=BROWSER_PROFILE)
    agent = Agent(task=task, llm=ChatBrowserUse(model="bu-2-0"), browser=browser, max_steps=100)

    try:
        result = await agent.run()
        text = result.final_result() or ""
    except Exception as e:
        text = f"ERROR: {e}"
    finally:
        await browser.stop()

    confirmed = text.strip().upper().startswith("CONFIRMED")
    log.info("  %s — %s", "CONFIRMED" if confirmed else "UNCONFIRMED", text[:200])
    return confirmed, text


async def main() -> None:
    reminders = json.loads(REMINDERS_FILE.read_text())
    active = [r for r in reminders if r.get("active")]

    if not active:
        log.info("No active reminders.")
        return

    log.info("Checking %d reminder(s)...", len(active))

    for r in active:
        log.info("  → %s", r["condition"])
        confirmed, summary = await check(r["condition"])
        if confirmed:
            log.info("  TRIGGERED — sending email")
            try:
                send_email(r["condition"], summary)
                r["active"] = False
            except Exception as e:
                log.error("  Email failed: %s", e)

    REMINDERS_FILE.write_text(json.dumps(reminders, indent=2) + "\n")
    log.info("Done.")


if __name__ == "__main__":
    asyncio.run(main())
