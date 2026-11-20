import logging

from rest_framework.exceptions import APIException


logger = logging.getLogger(__name__)


class NotificationConfirmationRequired(APIException):
    status_code = 409
    default_detail = {
        'code': 'notification_confirmation_required',
        'detail': 'Email could not be confirmed. This action was not saved.',
    }


def send_action_notification(request, send, subject, html, recipients):
    if request is not None and request.headers.get('X-Skip-Email-Notification') == 'true':
        return

    recipients = sorted({email.strip() for email in recipients if email and email.strip()})
    if not recipients:
        return

    try:
        send(subject, html, recipients)
    except Exception as exc:
        logger.warning('Action email failed (%s).', type(exc).__name__)
        raise NotificationConfirmationRequired() from exc
