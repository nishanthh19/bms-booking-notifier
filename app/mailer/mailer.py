import asyncio
import logging
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import List, Dict, Any, Optional
import aiosmtplib
from app.config import settings

logger = logging.getLogger("bms_mailer")

try:
    from zoneinfo import ZoneInfo
    IST = ZoneInfo("Asia/Kolkata")
except Exception:
    from datetime import timezone as dt_timezone, timedelta as dt_timedelta
    IST = dt_timezone(dt_timedelta(hours=5, minutes=30), name="IST")


class BMSMailer:
    def __init__(self):
        pass

    async def _send_email_with_retry(self, msg: MIMEMultipart, recipient: str) -> bool:
        """Sends an email with 3 attempts and exponential backoff."""
        if not settings.is_smtp_configured:
            logger.warning("SMTP not configured. Skipping email delivery.")
            return False

        for attempt in range(1, 4):
            try:
                logger.info(f"Connecting to SMTP {settings.SMTP_HOST}:{settings.SMTP_PORT} (Attempt {attempt}/3)...")
                await aiosmtplib.send(
                    msg,
                    hostname=settings.SMTP_HOST,
                    port=settings.SMTP_PORT,
                    username=settings.SMTP_EMAIL,
                    password=settings.SMTP_APP_PASSWORD,
                    start_tls=True,
                    timeout=20
                )
                logger.info(f"Email successfully delivered to {recipient}!")
                return True
            except Exception as e:
                logger.error(f"SMTP send attempt {attempt} failed for {recipient}: {e}")
                if attempt < 3:
                    await asyncio.sleep(2 ** attempt)

        return False

    async def send_booking_open_notification(
        self,
        recipient: str,
        movie_name: str,
        theatre_name: str,
        date: str,
        language: str,
        format_name: str,
        matched_shows: List[Dict[str, Any]],
        direct_link: Optional[str] = None
    ) -> bool:
        """Sends rich notification when booking opens."""
        if not settings.is_smtp_configured:
            logger.warning("SMTP not configured. Skipping notification email delivery.")
            return False
        now_ist = datetime.now(timezone.utc).astimezone(IST).strftime("%d %b %Y, %I:%M:%S %p IST")
        subject = f"🎬 Booking OPEN: {movie_name} ({language}, {format_name}) at {theatre_name} on {date}"

        booking_link = direct_link or "https://in.bookmyshow.com"

        # Construct shows text
        shows_text_lines = []
        shows_html_rows = []
        for s in matched_shows:
            time_str = s.get("time", "")
            status_str = s.get("status", "AVAILABLE")
            prices_str = ", ".join(s.get("prices", [])) or "Standard"
            s_url = s.get("booking_url", booking_link)

            shows_text_lines.append(f"• {time_str} ({status_str}) - {prices_str}")
            shows_html_rows.append(f"""
                <tr>
                    <td style="padding: 10px 12px; border-bottom: 1px solid #e2e8f0; font-weight: 600; color: #1e293b;">{time_str}</td>
                    <td style="padding: 10px 12px; border-bottom: 1px solid #e2e8f0; color: #059669; font-weight: 600;">{status_str}</td>
                    <td style="padding: 10px 12px; border-bottom: 1px solid #e2e8f0; color: #475569;">{prices_str}</td>
                    <td style="padding: 10px 12px; border-bottom: 1px solid #e2e8f0;">
                        <a href="{s_url}" style="background-color: #e11d48; color: #ffffff; padding: 6px 12px; border-radius: 6px; text-decoration: none; font-size: 13px; font-weight: 600; display: inline-block;">Book Now</a>
                    </td>
                </tr>
            """)

        shows_text = "\n".join(shows_text_lines) if shows_text_lines else "Showtimes are now available!"
        shows_table_html = "".join(shows_html_rows) if shows_html_rows else "<tr><td colspan='4' style='padding: 12px;'>Shows listed!</td></tr>"

        plain_text = f"""
Booking is now OPEN for {movie_name}!

Details:
• Movie: {movie_name}
• Language: {language}
• Format: {format_name}
• Theatre: {theatre_name}
• Date: {date}
• Detected at: {now_ist}

Available Shows:
{shows_text}

Book your tickets directly on BookMyShow:
{booking_link}

---
Sent automatically by your self-hosted BMS Notifier.
        """.strip()

        html_content = f"""
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f8fafc; margin: 0; padding: 24px; color: #1e293b; }}
  .container {{ max-width: 620px; margin: 0 auto; background: #ffffff; border-radius: 12px; border: 1px solid #e2e8f0; overflow: hidden; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05); }}
  .header {{ background: linear-gradient(135deg, #e11d48 0%, #be123c 100%); color: #ffffff; padding: 28px 24px; text-align: center; }}
  .header h1 {{ margin: 0 0 6px 0; font-size: 24px; font-weight: 800; }}
  .header p {{ margin: 0; font-size: 14px; opacity: 0.9; }}
  .content {{ padding: 24px; }}
  .badge-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 24px; background: #f1f5f9; padding: 16px; border-radius: 8px; }}
  .badge-item {{ font-size: 13px; }}
  .badge-item strong {{ display: block; color: #64748b; font-size: 11px; text-transform: uppercase; margin-bottom: 2px; }}
  .table-box {{ width: 100%; border-collapse: collapse; margin-top: 16px; font-size: 14px; }}
  .table-box th {{ background: #f8fafc; padding: 10px 12px; text-align: left; font-size: 12px; color: #64748b; border-bottom: 2px solid #e2e8f0; text-transform: uppercase; }}
  .cta-container {{ text-align: center; margin-top: 30px; margin-bottom: 10px; }}
  .cta-btn {{ background: #e11d48; color: #ffffff !important; padding: 14px 32px; border-radius: 8px; font-size: 16px; font-weight: 700; text-decoration: none; display: inline-block; box-shadow: 0 4px 12px rgba(225, 29, 72, 0.3); }}
  .footer {{ padding: 16px 24px; background: #f8fafc; border-top: 1px solid #e2e8f0; font-size: 12px; color: #94a3b8; text-align: center; }}
</style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>🎟️ Booking is OPEN!</h1>
      <p>{movie_name} is now bookable at {theatre_name}</p>
    </div>
    <div class="content">
      <div class="badge-grid">
        <div class="badge-item"><strong>Movie</strong>{movie_name}</div>
        <div class="badge-item"><strong>Date</strong>{date}</div>
        <div class="badge-item"><strong>Language & Format</strong>{language} • {format_name}</div>
        <div class="badge-item"><strong>Theatre</strong>{theatre_name}</div>
      </div>

      <h3 style="margin: 0 0 10px 0; font-size: 16px; color: #0f172a;">Available Shows</h3>
      <table class="table-box">
        <thead>
          <tr>
            <th>Time</th>
            <th>Status</th>
            <th>Price</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {shows_table_html}
        </tbody>
      </table>

      <div class="cta-container">
        <a href="{booking_link}" class="cta-btn">Open BookMyShow & Book Now 🍿</a>
      </div>
    </div>
    <div class="footer">
      Detected at: {now_ist} • Self-hosted BookMyShow Notifier
    </div>
  </div>
</body>
</html>
        """.strip()

        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"{settings.MAIL_FROM_NAME} <{settings.SMTP_EMAIL}>"
        msg["To"] = recipient

        msg.attach(MIMEText(plain_text, "plain", "utf-8"))
        msg.attach(MIMEText(html_content, "html", "utf-8"))

        return await self._send_email_with_retry(msg, recipient)

    async def send_test_email(self, recipient: str) -> bool:
        """Sends a verification test email."""
        now_ist = datetime.now(timezone.utc).astimezone(IST).strftime("%d %b %Y, %I:%M:%S %p IST")
        subject = "🧪 BMS Notifier: Test Email Successful"
        body = f"""
Hello,

Your SMTP email configuration in BMS Notifier is working properly!

• Server: {settings.SMTP_HOST}:{settings.SMTP_PORT}
• Sender: {settings.SMTP_EMAIL}
• Recipient: {recipient}
• Timestamp: {now_ist}

You are all set to receive immediate booking-open alerts.
        """.strip()

        msg = MIMEMultipart()
        msg["Subject"] = subject
        msg["From"] = f"{settings.MAIL_FROM_NAME} <{settings.SMTP_EMAIL}>"
        msg["To"] = recipient
        msg.attach(MIMEText(body, "plain", "utf-8"))

        return await self._send_email_with_retry(msg, recipient)

    async def send_scraper_alert(self, recipient: str, error_msg: str, failures: int) -> bool:
        """Alerts the user when BMS scraping has encountered persistent blocks."""
        now_ist = datetime.now(timezone.utc).astimezone(IST).strftime("%d %b %Y, %I:%M:%S %p IST")
        subject = "⚠️ Alert: BookMyShow Scraper Experiencing Issues"
        body = f"""
Alert from BMS Notifier:

The background scraper has experienced {failures} consecutive failed attempts to poll BookMyShow.
Notifications may be delayed while the session recovers.

• Latest Error: {error_msg}
• Detected at: {now_ist}

The engine will automatically refresh the browser session and retry.
        """.strip()

        msg = MIMEMultipart()
        msg["Subject"] = subject
        msg["From"] = f"{settings.MAIL_FROM_NAME} <{settings.SMTP_EMAIL}>"
        msg["To"] = recipient
        msg.attach(MIMEText(body, "plain", "utf-8"))

        return await self._send_email_with_retry(msg, recipient)


mailer = BMSMailer()
