from django.db import transaction
from rest_framework import serializers
from .models import Ticket, Ticket_Log, Ticket_File, Self_Ticket,Self_Ticket_Log, SelfTicketOccurrence
from core.emailContents import ticketCreateEmailBody
from django.contrib.auth import get_user_model
from datetime import date
from users.models import DepartmentManager
from core.microsoftGraphAPI import send_mail
from core.notification_confirmation import send_action_notification


User = get_user_model()

# File Serializer
class TicketFileSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ticket_File
        fields = ['id', 'file', 'uploaded_at']

# Log Serializer
class TicketLogSerializer(serializers.ModelSerializer):
    changed_by_name = serializers.ReadOnlyField(source='changed_by.first_name')

    class Meta:
        model = Ticket_Log
        fields = ['id', 'status', 'changed_by', 'changed_by_name', 'remarks', 'created_at', 'assigned_to']


# Main Ticket Serializer
class TicketSerializer(serializers.ModelSerializer):
    # Read-only nested data for GET requests
    logs = TicketLogSerializer(many=True, read_only=True)
    files = TicketFileSerializer(many=True, read_only=True)
    creator_name = serializers.SerializerMethodField()
    assigned_to_name = serializers.SerializerMethodField()
    remarks = serializers.CharField(write_only=True,required=False)
    created_at = serializers.DateTimeField(read_only=True, format='%Y-%m-%d')
    updated_at = serializers.DateTimeField(read_only=True, format='%Y-%m-%d')
    act_hours = serializers.FloatField(read_only=True)
    actual_start_date = serializers.DateField(read_only=True)
    actual_end_date = serializers.DateField(read_only=True)
    work_efficiency = serializers.FloatField(read_only=True)
    schedule_efficiency = serializers.FloatField(read_only=True)
    latest_logremarks = serializers.CharField(read_only=True)
    department_name = serializers.CharField(
        source="department.name",
        read_only=True
    )

    # files
    attachments = serializers.ListField(
                                        child=serializers.FileField(),
                                        write_only=True,
                                        required=False
                                        )

    class Meta:
        model = Ticket
        fields = [
            'id', 'number', 'task', 'description', 'creator', 'creator_name', 'department','department_name',
            'assigned_to', 'assigned_to_name', 'is_internal', 'est_hours', 'target_date', 'rating',
            'priority', 'current_status', 'created_at', 'updated_at', 'logs', 'files','attachments',
            'remarks', 'act_hours', 'actual_start_date', 'actual_end_date', 'work_efficiency', 'schedule_efficiency','latest_logremarks'
        ]
        read_only_fields = ['number','creator', 'created_at', 'updated_at']

    def get_creator_name(self, obj):
        if not obj.creator:
            return None
        return obj.creator.get_full_name() or obj.creator.username

    def get_assigned_to_name(self, obj):
        if not obj.assigned_to:
            return None
        return obj.assigned_to.get_full_name() or obj.assigned_to.username

    def validate(self, attrs):
        if attrs.get('current_status') == 'pending' and not attrs.get('remarks', '').strip():
            raise serializers.ValidationError({'remarks': 'A pending reason is required.'})
        request = self.context.get('request')
        user = request.user if request and request.user and request.user.is_authenticated else None
        is_internal = attrs.get(
            'is_internal',
            self.instance.is_internal if self.instance else False,
        )
        assigned_to = attrs.get(
            'assigned_to',
            self.instance.assigned_to if self.instance else None,
        )

        if self.instance is None:
            if not attrs.get('department'):
                raise serializers.ValidationError({'department': 'Department is required.'})
            if not attrs.get('assigned_to'):
                raise serializers.ValidationError({'assigned_to': 'Assigned user is required.'})

        if is_internal:
            if not user:
                raise serializers.ValidationError({'is_internal': 'Authentication is required for internal tickets.'})

        requires_assignment_validation = is_internal and (
            self.instance is None
            or not self.instance.is_internal
            or assigned_to != self.instance.assigned_to
        )

        if requires_assignment_validation:
            is_department_manager = DepartmentManager.objects.filter(manager=user).exists()
            is_lead = bool(getattr(getattr(user, 'profile', None), 'dept_role', False))

            if not (is_department_manager or is_lead):
                raise serializers.ValidationError(
                    {'is_internal': 'Only a department manager or lead can create internal tickets.'}
                )

            if not assigned_to:
                raise serializers.ValidationError({'assigned_to': 'Assigned user is required.'})

            reports_to_user = (
                getattr(getattr(assigned_to, 'profile', None), 'reporting_to_id', None)
                == user.id
            )

            if not reports_to_user:
                raise serializers.ValidationError(
                    {'assigned_to': 'Internal tickets can be assigned only to immediate reportees.'}
                )

        return attrs
    
    def create(self, validated_data):
        """
        Overriding create to ensure a log is generated when a ticket is first made.
        """
        attachments = validated_data.pop("attachments", [])
        ticket = Ticket.objects.create(**validated_data)
        
        # Create initial log
        Ticket_Log.objects.create(
            ticket=ticket,
            status=ticket.current_status,
            changed_by=ticket.creator,
            remarks="Ticket initialized by " + ticket.creator.first_name,
            assigned_to = ticket.assigned_to
        )

        subject = "Ticket Registration - Your ticket with Ticket Id -"+ticket.number
        text_content = "Ticket created"
        content = f"On { date.today().strftime('%d-%m-%Y') } a new ticket with the below data has been created"
        Heading = "New Ticket Created"
        html_content = ticketCreateEmailBody(ticket.assigned_to.first_name,
                                                Heading,
                                                content,
                                                ticket.number,
                                                ticket.creator.first_name,
                                                ticket.task,
                                                ticket.description,
                                                ticket.priority,
                                                ticket.created_at.date().strftime("%d-%m-%Y"),
                                                ticket.target_date.strftime("%d-%m-%Y"),
                                                ticket.est_hours,
                                                ticket.department,
                                                ticket.assigned_to.first_name,
                                                "Ticket is created")
        send_action_notification(
            self.context.get("request"), send_mail, subject, html_content, [ticket.assigned_to.email]
        )

        for attachment in attachments:
            Ticket_File.objects.create(
                ticket=ticket,
                file=attachment,
            )

        return ticket

    def update(self, instance, validated_data):
        attachments = validated_data.pop("attachments", [])
        remarks = validated_data.pop('remarks', None)
        old_status = instance.current_status
        new_status = validated_data.get('current_status', old_status)
        validated_data['current_status'] = new_status
        assigned_to = validated_data.get('assigned_to', instance.assigned_to)
        # Perform the actual update on the Ticket
        instance = super().update(instance, validated_data)


        if old_status != new_status or new_status in ("in progress", "feedback provided"):
            # Logic: If authenticated, use that user. If not (Dev Mode), 
            # use User ID 3 as requested.
            user = self.context['request'].user
            if not user or user.is_anonymous:
                try:
                    user = User.objects.get(id=2) 
                except User.DoesNotExist:
                    user = User.objects.first()

            # Create the log entry
            Ticket_Log.objects.create(
                ticket=instance,
                status=new_status,
                changed_by=user,
                remarks=remarks if remarks else f"Status changed to {new_status}.",
                assigned_to = assigned_to
            )

            assigned_email = getattr(assigned_to, "email", "")
            assigned_name = getattr(assigned_to, "first_name", "")
            Receivermail = ""
            Receivername = ""
            content = ""
            subject = f"Ticket {new_status} - Your ticket with Ticket Id -"+instance.number
            text_content = "Ticket emails"
            Heading = "Ticket Revised"
            today = date.today().strftime('%d-%m-%Y')
           
            if new_status == "rejected":
                content = f"On { today } the ticket with the below data has been rejected with the reason as mentioned below."
                Receivermail = instance.creator.email
                Receivername = instance.creator.first_name
                Heading = "Ticket Rejected"
            elif new_status == "completed":
                content = f"On { today } the ticket with the below data has been completed."
                Receivermail = instance.creator.email
                Receivername = instance.creator.first_name
                Heading = "Ticket Completed"
            elif new_status == "closed":
                content = f"On { today }  the ticket with the below data has been reviewed and closed. Please find the KPI related with this ticket as attached !"
                Receivermail = assigned_email
                Receivername = assigned_name
                Heading = "Ticket Closed"
            elif new_status == "recall requested":
                content = f"On { today } the ticket with the below data has been Requested to be recalled."
                Receivermail = assigned_email
                Receivername = assigned_name
                Heading = "Recall Requested"
            elif new_status == "recall successful":
                content = f"On { today } the ticket with the below data - Recall has been completed."
                Receivermail = instance.creator.email
                Receivername = instance.creator.first_name
                Heading = "Recall Successful"
            elif new_status == "accepted":
                content = f"On { today } the ticket with the below data has been assigned to {assigned_name} with the data as mentioned below."
                Receivermail = instance.creator.email
                Receivername = instance.creator.first_name
                Heading = "Ticket Accepted"
            elif new_status == "assigned":
                content = f"On { today } the ticket with the below data - has been Reassigned and status updated to Reassigned and Open."
                Receivermail = instance.creator.email
                Receivername = instance.creator.first_name
                Heading = "Ticket Assigned"
            elif new_status =="not-satisfied":
                content = f"On { today } the ticket with the details below was marked as Not Satisfied."
                Receivermail = assigned_email
                Receivername = assigned_name
                Heading = "Not Satisfied"
            elif new_status =="cancelled":
                content = f"On { today } the ticket with the details below has been cancelled."
                Receivermail = assigned_email
                Receivername = assigned_name
                Heading = "Ticket Cancelled"
            elif new_status =="in progress":
                content = f"On {today}, the progress of the ticket with the details below has been updated. "
                Receivermail = instance.creator.email
                Receivername = instance.creator.first_name
                Heading = "Ticket In Progress"
            elif new_status =="feedback provided":
                content = f"On {today}, the ticket creator has provided feedback on the ticket. Please review the comments below."
                Receivermail = assigned_email
                Receivername = assigned_name
                Heading = "Ticket Feedback Provided"
            elif new_status == "pending":
                content = f"On {today}, the ticket was marked as pending. Please review the reason below."
                Receivermail = instance.creator.email
                Receivername = instance.creator.first_name
                Heading = "Ticket Pending"
            elif new_status =="revised":
                content = f"On {today}, the assigned person has requested a target date revision. Please review the reason below."
                Receivermail = instance.creator.email
                Receivername = instance.creator.first_name
                Heading = "Target revised Requested"
            else:
                content = f"On {today}, the ticket with the below data has been revised."
                Receivermail = assigned_email
                Receivername = assigned_name

           
            html_content = ticketCreateEmailBody(Receivername,
                                                    Heading,
                                                    content,
                                                    instance.number,
                                                    instance.creator.first_name,
                                                    instance.task,
                                                    instance.description,
                                                    instance.priority,
                                                    instance.created_at.date().strftime("%d-%m-%Y"),
                                                    instance.target_date.strftime("%d-%m-%Y"),
                                                    instance.est_hours,
                                                    instance.department,
                                                    assigned_name,
                                                    remarks)
            send_action_notification(
                self.context.get("request"), send_mail, subject, html_content, [Receivermail]
            )
        else:
            logLatest = Ticket_Log.objects.filter(ticket=instance).order_by('-created_at').first()
            if logLatest:
                logLatest.assigned_to = assigned_to
                logLatest.save(update_fields=['assigned_to'])
        for attachment in attachments:
            Ticket_File.objects.create(ticket=instance, file=attachment)

        return instance

class TicketSummarySerializer(serializers.Serializer):
    total = serializers.IntegerField()
    open = serializers.IntegerField()
    accepted = serializers.IntegerField()
    completed = serializers.IntegerField()

# self log serializer
class SelfTicketLogSerializer(serializers.ModelSerializer):
    creator_name = serializers.ReadOnlyField(source='creator.first_name')

    class Meta:
        model = Self_Ticket_Log
        fields = ['id', 'self_ticket', 'comments', 'creator', 'created_at', 'creator_name']

class SelfTicketOccurrenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = SelfTicketOccurrence
        fields = ['id', 'scheduled_date', 'current_status', 'completed_at', 'alarm']
        read_only_fields = fields


class SelfTicketOccurrenceStatusSerializer(serializers.Serializer):
    occurrence_id = serializers.IntegerField(min_value=1)
    current_status = serializers.ChoiceField(choices=['closed', 'cancelled'])


# self ticket serializer
class SelfTicketSerializer(serializers.ModelSerializer):
    repeat_weekdays = serializers.ListField(
        child=serializers.IntegerField(min_value=0, max_value=6),
        allow_null=True, allow_empty=False, required=False,
    )
    repeat_day_of_month = serializers.IntegerField(min_value=1, max_value=31, allow_null=True, required=False)
    occurrences = SelfTicketOccurrenceSerializer(many=True, read_only=True)
    team = serializers.ReadOnlyField()
    team_name = serializers.ReadOnlyField()
    creator_name = serializers.ReadOnlyField()

    reporting_to = serializers.CharField(
        source='creator.profile.reporting_to',
        read_only=True
    )

    logs = SelfTicketLogSerializer(
        source='selfLogs',
        many=True,
        read_only=True
    )

    comments = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True
    )

    class Meta:
        model = Self_Ticket
        fields = '__all__'
        read_only_fields = [
            'number',
            'creator',
            'created_at',
            'updated_at',
            'reporting_to', 'last_reminded_for'
        ]

    def validate(self, attrs):
        def value(key, default=None):
            return attrs.get(key, getattr(self.instance, key, default))
        request = self.context.get('request')
        schedule_fields = {'schedule_type', 'start_date', 'target_date', 'repeat_frequency', 'repeat_interval', 'repeat_until', 'is_active', 'reminder_mode', 'reminder_days_before', 'repeat_weekdays', 'monthly_day_mode', 'repeat_day_of_month'}
        if self.instance and request and self.instance.creator_id != request.user.pk:
            if any(key in attrs and attrs[key] != getattr(self.instance, key) for key in schedule_fields):
                raise serializers.ValidationError({'detail': 'Only the owner can change the task schedule.'})
        if attrs.get('repeat_weekdays') is not None:
            attrs['repeat_weekdays'] = sorted(set(attrs['repeat_weekdays']))
        kind = value('schedule_type', 'static')
        target = value('target_date', date.today())
        if kind == 'period':
            start = value('start_date')
            if not start or start > target:
                raise serializers.ValidationError({'start_date': 'Start date is required and must be on or before the target date.'})
        if value('repeat_interval', 1) < 1 or value('repeat_interval', 1) > 100:
            raise serializers.ValidationError({'repeat_interval': 'Choose an interval from 1 to 100.'})
        if kind == 'recurring':
            until = value('repeat_until')
            if until and until < target:
                raise serializers.ValidationError({'repeat_until': 'End of recurrence must be on or after the first due date.'})
            if target.year < 2000:
                raise serializers.ValidationError({'target_date': 'Recurring schedules must start in 2000 or later.'})
            if value('current_status', 'open') in {'closed', 'cancelled'}:
                raise serializers.ValidationError({'current_status': 'Complete individual occurrences, or pause the recurring schedule.'})
        if self.instance and self.instance.occurrences.exists() and kind != 'recurring':
            raise serializers.ValidationError({'schedule_type': 'A recurring task with occurrences cannot change type. Pause it and create a new task.'})
        if value('reminder_days_before') is not None and not 1 <= value('reminder_days_before') <= 365:
            raise serializers.ValidationError({'reminder_days_before': 'Use 1 to 365 days before the due date, or leave empty to disable.'})
        return attrs

    def create(self, validated_data):
        from .services.self_ticket_schedule import ensure_occurrences
        validated_data.pop('comments', None)
        validated_data.setdefault('reminder_mode', 'before_due')
        with transaction.atomic():
            instance = super().create(validated_data)
            ensure_occurrences(instance)
        return instance

    @transaction.atomic
    def update(self, instance, validated_data):
        from .services.self_ticket_schedule import SCHEDULE_FIELDS, ensure_occurrences
        schedule_changed = any(key in validated_data and validated_data[key] != getattr(instance, key) for key in SCHEDULE_FIELDS)
        comments = validated_data.pop('comments', None)

        if validated_data.get('current_status', instance.current_status) in {'closed', 'cancelled'}:
            validated_data['alarm'] = False

        instance = super().update(instance, validated_data)
        ensure_occurrences(instance, reset_future=schedule_changed)
        instance._prefetched_objects_cache = {}

        if comments:
            Self_Ticket_Log.objects.create(
                self_ticket=instance,
                comments=comments,
                creator=self.context['request'].user
            )

        return instance
