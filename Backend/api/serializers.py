from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from django.contrib.auth import get_user_model
from datetime import timedelta

from projects.models import AssignedTask, Project, Task
from tickets.models import Ticket
from .models import Submission, TimesheetWeekLog

User = get_user_model()
ASSIGNER_REVIEW_REQUIRED = 'Only the task assigner can rate, accept or reject this task.'


def _saturday_of_month_occurrence(date):
    return ((date.day - 1) // 7) + 1


def _estimated_week_seconds(week_start):
    for index in range(7):
        current_date = week_start + timedelta(days=index)

        if (
            current_date.weekday() == 5 and
            _saturday_of_month_occurrence(current_date) in {2, 4}
        ):
            return 1 * 3600 #2nd and 4th Saturday of the month is 9 hours

    return 1 * 3600 # 1st, 3rd, 5th Saturday of the month is 9 hours and 6 days of 9 hours


class SubmissionSerializer(serializers.ModelSerializer):
    assignId = serializers.PrimaryKeyRelatedField(queryset=AssignedTask.objects.all())
    approvedBy = serializers.SlugRelatedField(slug_field='username', queryset=User.objects.filter(is_active=True), allow_null=True)

    class Meta:
        model = Submission
        fields = [
            'id', 'assignId', 'date', 'hours', 'rate', 'status', 'rejection_reason',
            'approvedBy', 'approved_status', 'created_at', 'updated_at',
        ]


class TimesheetDraftEntrySerializer(serializers.Serializer):
    assignId = serializers.PrimaryKeyRelatedField(queryset=AssignedTask.objects.all())
    date = serializers.DateField()
    hours = serializers.IntegerField(min_value=0)
    rate = serializers.IntegerField(min_value=0, required=False, default=0)


class TimesheetDraftSerializer(serializers.Serializer):
    entries = TimesheetDraftEntrySerializer(many=True, allow_empty=True)

    def validate_entries(self, entries):
        request = self.context['request']
        daily_totals = {}

        for entry in entries:
            if entry['assignId'].assign_to_id != request.user.id:
                raise serializers.ValidationError(
                    f"Assigned task {entry['assignId'].id} is not assigned to the current user."
                )

            if entry['rate'] and entry['assignId'].assign_by_id != request.user.pk:
                raise PermissionDenied(ASSIGNER_REVIEW_REQUIRED)

            if entry['hours'] > 0 and not entry['assignId'].assign_by_id:
                raise serializers.ValidationError(
                    f"Budget owner is required for assigned task {entry['assignId'].id}."
                )

            daily_totals[entry['date']] = daily_totals.get(entry['date'], 0) + entry['hours']

        exceeded_days = [
            date.strftime('%Y-%m-%d')
            for date, total_seconds in daily_totals.items()
            if total_seconds > 14 * 3600
        ]
        if exceeded_days:
            raise serializers.ValidationError(
                f"Daily total cannot exceed 14 hours for: {', '.join(exceeded_days)}."
            )

        return entries


class TimesheetSubmitSerializer(TimesheetDraftSerializer):
    week_start = serializers.DateField()
    comments = serializers.CharField(
        max_length=1000,
        required=False,
        allow_blank=True,
        allow_null=True,
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        week = attrs['week_start'].isocalendar()[:2]
        if any(entry['date'].isocalendar()[:2] != week for entry in attrs['entries']):
            raise serializers.ValidationError({'entries': 'Every entry must be in the selected timesheet week.'})
        total_seconds = sum(entry['hours'] for entry in attrs.get('entries', []))
        estimated_seconds = _estimated_week_seconds(attrs['week_start'])

        if total_seconds < estimated_seconds:
            raise serializers.ValidationError({
                'entries': (
                    'Entered hours must be at least estimated hours before submitting. '
                    f'Estimated: {estimated_seconds / 3600:.0f}, Entered: {total_seconds / 3600:.2f}.'
                )
            })

        return attrs


class TimesheetUnlockRequestSerializer(serializers.Serializer):
    week_start = serializers.DateField()
    unlock_reason = serializers.CharField(max_length=1000)


class TimesheetResubmissionDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=['approve', 'reject'])
    requested_at = serializers.DateTimeField()
    comments = serializers.CharField(max_length=1000, required=False, allow_blank=True)

    def validate(self, attrs):
        if attrs['decision'] == 'reject' and not attrs.get('comments'):
            raise serializers.ValidationError({'comments': 'Enter a reason for rejection.'})
        return attrs


class TimesheetAssignTicketsSerializer(serializers.Serializer):
    ticket_ids = serializers.ListField(
        child=serializers.PrimaryKeyRelatedField(queryset=Ticket.objects.all()),
        allow_empty=False,
    )
    week_start = serializers.DateField(required=False)

    def validate_ticket_ids(self, tickets):
        for ticket in tickets:
            if ticket.current_status in {'open', 'closed'}:
                raise serializers.ValidationError(
                    f"Ticket {ticket.number} cannot be assigned from status {ticket.current_status}."
                )

        return tickets


class TimesheetAssignProjectSerializer(serializers.Serializer):
    project_id = serializers.PrimaryKeyRelatedField(queryset=Project.objects.all())
    week_start = serializers.DateField(required=False)


MANAGEMENT_PROJECT_CODE = 'ICP/GM/001'


class TimesheetAssignManagementTasksSerializer(serializers.Serializer):
    task_ids = serializers.ListField(
        child=serializers.PrimaryKeyRelatedField(
            queryset=Task.objects.filter(project__code__iexact=MANAGEMENT_PROJECT_CODE)
            .select_related('project', 'milestone'),
        ),
        allow_empty=False,
    )
    week_start = serializers.DateField()

    def validate_task_ids(self, tasks):
        if any(task.milestone_id and task.milestone.project_id != task.project_id for task in tasks):
            raise serializers.ValidationError('Task milestones must belong to the management project.')
        return list({task.id: task for task in tasks}.values())

    def validate_week_start(self, value):
        if value.weekday() != 0:
            raise serializers.ValidationError('Week start must be a Monday.')
        return value

    def validate(self, attrs):
        year, week, _ = attrs['week_start'].isocalendar()
        log = TimesheetWeekLog.objects.filter(
            uid=self.context['request'].user, weekyear=year, weeknumber=week,
        ).first()
        if log:
            state = (log.timesheet_status or '').lower()
            if state in {'submitted', 'accepted', 'requested'} or (
                state != 'rejected' and log.submission_status
            ):
                raise serializers.ValidationError({'week_start': 'This timesheet week is locked.'})
        return attrs


class TimesheetExtendTasksSerializer(serializers.Serializer):
    assigned_task_ids = serializers.ListField(
        child=serializers.PrimaryKeyRelatedField(queryset=AssignedTask.objects.all()),
        allow_empty=False,
    )
    end_date = serializers.DateField()

    def validate_assigned_task_ids(self, assigned_tasks):
        request = self.context['request']

        for assigned_task in assigned_tasks:
            if assigned_task.assign_to_id != request.user.id:
                raise serializers.ValidationError(
                    f"Assigned task {assigned_task.id} is not assigned to the current user."
                )

        return assigned_tasks


class TimesheetRemoveTasksSerializer(serializers.Serializer):
    assigned_task_ids = serializers.ListField(
        child=serializers.PrimaryKeyRelatedField(queryset=AssignedTask.objects.all()),
        allow_empty=False,
    )
    week_start = serializers.DateField()

    def validate_assigned_task_ids(self, assigned_tasks):
        request = self.context['request']

        for assigned_task in assigned_tasks:
            if assigned_task.assign_to_id != request.user.id:
                raise serializers.ValidationError(
                    f"Assigned task {assigned_task.id} is not assigned to the current user."
                )

        return assigned_tasks


class ApprovalActionSerializer(serializers.Serializer):
    weekStart = serializers.DateField()
    employeeId = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())
    assignId = serializers.PrimaryKeyRelatedField(queryset=AssignedTask.objects.all())
    action = serializers.ChoiceField(choices=['Accepted', 'Rejected'])
    rating = serializers.IntegerField(required=False, min_value=0, max_value=5, default=0)
    comments = serializers.CharField(
        max_length=1000,
        required=False,
        allow_blank=True,
        allow_null=True,
    )


# (querysets provided above)
class TimesheetWeekLogSerializer(serializers.ModelSerializer):
    uid = serializers.SlugRelatedField(slug_field='username', queryset=User.objects.all())
    first_name = serializers.SerializerMethodField()
    timesheet_status = serializers.ChoiceField(choices=TimesheetWeekLog.STATUS_CHOICES)

    class Meta:
        model = TimesheetWeekLog
        fields = [
            'id', 'uid', 'first_name', 'timesheet_status', 'weeknumber', 'submission_status', 'action_status',
            'weekyear', 'created_date', 'unlock_reason',  'updated_date', 'comments',
            'resubmission_requested_at',
        ]
        read_only_fields = ['resubmission_requested_at']

    def get_first_name(self, obj):
        return obj.uid.get_full_name() or obj.uid.username
