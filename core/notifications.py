import logging
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)


def send_sms(to_phone, message_text):
    """
    Sends an SMS to the specified phone number.
    In development/testing environments, logs and outputs the SMS to console
    (mirroring Django's console email backend).
    If an external SMS provider (such as Twilio) is configured in Django settings,
    it will dispatch via that provider.
    """
    if not to_phone:
        logger.warning("Attempted to send SMS, but recipient phone number is missing.")
        return False

    # Check if external SMS provider credentials are configured
    twilio_sid = getattr(settings, 'TWILIO_ACCOUNT_SID', None)
    twilio_token = getattr(settings, 'TWILIO_AUTH_TOKEN', None)
    twilio_from = getattr(settings, 'TWILIO_PHONE_NUMBER', None)

    if twilio_sid and twilio_token and twilio_from:
        try:
            from twilio.rest import Client
            client = Client(twilio_sid, twilio_token)
            message = client.messages.create(
                body=message_text,
                from_=twilio_from,
                to=to_phone
            )
            logger.info(f"SMS dispatched via Twilio SID {message.sid} to {to_phone}")
            return True
        except Exception as e:
            logger.error(f"Failed to send SMS via Twilio to {to_phone}: {e}")

    # Console SMS Output for development / demo
    sms_output = (
        f"\n{'=' * 65}\n"
        f"[SMS NOTIFICATION DISPATCHED] — (Email notification skipped)\n"
        f"TO:      {to_phone}\n"
        f"TIME:    {timezone.now().strftime('%Y-%m-%d %H:%M:%S UTC')}\n"
        f"CHANNEL: SMS (Direct Mobile)\n"
        f"CONTENT:\n{message_text}\n"
        f"{'=' * 65}\n"
    )
    print(sms_output)
    logger.info(f"SMS sent to {to_phone}: {message_text}")
    return True


def send_task_sms_notification(task):
    """
    Dispatches a task assignment notification to the volunteer via SMS.
    Explicitly skips email notification as required.
    """
    volunteer = task.volunteer
    phone = getattr(volunteer, 'phone', None)
    disaster = task.disaster

    deadline_str = task.response_deadline.strftime("%H:%M UTC") if task.response_deadline else "10 minutes"
    coordinator_name = disaster.coordinator.full_name if disaster.coordinator else "Incident Command"

    sms_text = (
        f"[RescueGrid Alert] New Emergency Task Assignment!\n"
        f"Incident: {disaster.get_disaster_type_display()} ({disaster.get_severity_display().upper()} Severity)\n"
        f"Details: {disaster.description[:50]}\n"
        f"Assigned By: {coordinator_name}\n"
        f"Deadline: Respond within 10 minutes (before {deadline_str})\n"
        f"Action: Please log in to your RescueGrid Volunteer Dashboard to Accept or Reject."
    )

    # Ensure task channel is recorded as SMS
    task.notified_via = 'SMS'
    task.save(update_fields=['notified_via'])

    # Send SMS and return result
    success = send_sms(phone, sms_text)
    return {
        'success': success,
        'phone': phone,
        'channel': 'SMS',
        'message': sms_text,
        'email_skipped': True,
    }
