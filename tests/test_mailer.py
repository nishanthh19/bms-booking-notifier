import pytest
from unittest.mock import patch, AsyncMock
from app.mailer.mailer import BMSMailer
from app.config import settings


@pytest.mark.asyncio
async def test_mailer_unconfigured_smtp():
    with patch.object(settings, "SMTP_EMAIL", ""), patch.object(settings, "SMTP_APP_PASSWORD", ""):
        mailer = BMSMailer()
        # Should gracefully return False without crashing
        res = await mailer.send_booking_open_notification(
            recipient="test@example.com",
            movie_name="DNK",
            theatre_name="PVR Vega City",
            date="2026-11-20",
            language="Telugu",
            format_name="IMAX 2D",
            matched_shows=[{"time": "10:30 AM", "status": "AVAILABLE", "prices": ["Rs. 250"]}]
        )
        assert res is False


@pytest.mark.asyncio
async def test_mailer_mock_send_success():
    with patch.object(settings, "SMTP_EMAIL", "sender@gmail.com"), \
         patch.object(settings, "SMTP_APP_PASSWORD", "secret123"), \
         patch("aiosmtplib.send", new_callable=AsyncMock) as mock_send:

        mock_send.return_value = ({"test@example.com": (250, "OK")}, "Queued")

        mailer = BMSMailer()
        res = await mailer.send_booking_open_notification(
            recipient="test@example.com",
            movie_name="Avatar 3",
            theatre_name="PVR IMAX",
            date="2026-12-18",
            language="English",
            format_name="IMAX 3D",
            matched_shows=[
                {"time": "09:00 AM", "status": "AVAILABLE", "prices": ["Rs. 600"], "booking_url": "https://bms.com/1"}
            ]
        )
        assert res is True
        assert mock_send.call_count == 1
        msg = mock_send.call_args[0][0]
        assert "Booking OPEN: Avatar 3 (English, IMAX 3D)" in msg["Subject"]
        assert msg["To"] == "test@example.com"


@pytest.mark.asyncio
async def test_mailer_test_email():
    with patch.object(settings, "SMTP_EMAIL", "sender@gmail.com"), \
         patch.object(settings, "SMTP_APP_PASSWORD", "secret123"), \
         patch("aiosmtplib.send", new_callable=AsyncMock) as mock_send:

        mock_send.return_value = ({"test@example.com": (250, "OK")}, "Queued")

        mailer = BMSMailer()
        res = await mailer.send_test_email("verify@example.com")
        assert res is True
        assert mock_send.call_count == 1
        msg = mock_send.call_args[0][0]
        assert "Test Email Successful" in msg["Subject"]
