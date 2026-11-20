from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Prefetch, Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.permissions import RoleBasedPermission
from projects.models import AssignedTask, Milestone, Project, Task
from tickets.models import Ticket
from .models import Submission, TimesheetWeekLog
from .serializers import (
    ApprovalActionSerializer,
    SubmissionSerializer,
    TimesheetDraftSerializer,
    TimesheetAssignProjectSerializer,
    MANAGEMENT_PROJECT_CODE,
    TimesheetAssignManagementTasksSerializer,
    TimesheetAssignTicketsSerializer,
    TimesheetExtendTasksSerializer,
    TimesheetRemoveTasksSerializer,
    TimesheetSubmitSerializer,
    TimesheetWeekLogSerializer,
    TimesheetUnlockRequestSerializer,
)
from .services.timesheet_notifications import (
    send_timesheet_rejection_notification,
    send_timesheet_submission_notification,
    send_unlock_decision_notification,
    send_unlock_request_notification,
)

User = get_user_model()


def _excluded_timesheet_role_names():
    return [
        role.strip()
        for role in getattr(settings, 'TIMESHEET_EXCLUDED_ROLE_NAMES', [])
        if role and role.strip()
    ]


def _exclude_timesheet_roles(queryset, user_field=''):
    role_names = _excluded_timesheet_role_names()
    if not role_names:
        return queryset

    lookup_prefix = f'{user_field}__' if user_field else ''
    return queryset.exclude(**{f'{lookup_prefix}profile__role__name__in': role_names})


def _can_view_all_timesheet_logs(user):
    if not user or not user.is_authenticated:
        return False

    if user.is_staff or user.is_superuser:
        return True

    role = getattr(getattr(user, 'profile', None), 'role', None)
    if not role:
        return False

    return role.permissions.filter(codename='access_all_timesheet_logs').exists()


def _display_name(user):
    if not user:
        return ''

    full_name = user.get_full_name()
    return full_name or user.username


def _reporting_hierarchy_user_ids(user):
    visible_ids = {user.pk}
    manager_ids = visible_ids.copy()
    while manager_ids:
        reportee_ids = set(
            User.objects.filter(profile__reporting_to_id__in=manager_ids)
            .values_list('pk', flat=True)
        ) - visible_ids
        visible_ids.update(reportee_ids)
        manager_ids = reportee_ids
    return visible_ids


def _seconds_to_time_value(seconds):
    total_seconds = int(seconds or 0)
    if total_seconds <= 0:
        return ''

    hours = total_seconds // 3600
    minutes = round((total_seconds % 3600) / 60)
    return f'{hours}.{minutes:02d}'


def _seconds_to_decimal_hours(seconds):
    return round((int(seconds or 0) / 3600), 2)


def _week_bounds_from_request(request):
    week_start = parse_date(
        request.query_params.get('weekStart', '')
        or request.query_params.get('week_start', '')
    )
    if not week_start:
        return None, None

    return week_start, week_start + timedelta(days=6)


def _week_status(week_start):
    today = week_start.__class__.today()
    due_date = week_start + timedelta(days=6)

    if today <= due_date:
        return f'Due by {due_date.strftime("%Y-%m-%d")}'

    return 'Pending'


def _is_submission_on_time(week_start):
    current_week_start = timezone.localdate() - timedelta(days=timezone.localdate().weekday())
    return week_start >= current_week_start


def _is_approval_on_time(timesheet_status):
    if not timesheet_status:
        return False

    approval_due_date = timesheet_status.created_date.date() + timedelta(days=6)
    return timezone.localdate() <= approval_due_date


def _parse_int_list(value):
    if not value:
        return []

    result = []
    for item in str(value).split(','):
        item = item.strip()
        if not item:
            continue

        try:
            result.append(int(item))
        except ValueError:
            continue

    return result


def _iso_weeks_in_year(year):
    return date(year, 12, 28).isocalendar()[1]


def _week_start_from_iso(year, week_number):
    return date.fromisocalendar(year, week_number, 1)


def _last_four_iso_weeks():
    today = timezone.localdate()
    week_start = today - timedelta(days=today.weekday())
    weeks = []

    for index in range(4):
        current_week_start = week_start - timedelta(weeks=index)
        iso_year, iso_week, _ = current_week_start.isocalendar()
        weeks.append((iso_year, iso_week))

    return weeks


def _submission_timing(timesheet_status, week_start, user=None):
    week_end = week_start + timedelta(days=6)
    joined_date = user.date_joined.date() if user and user.date_joined else None
    if joined_date and joined_date > week_end:
        return 'Not Applicable'

    due_date = week_start + timedelta(days=6)

    if not timesheet_status:
        return 'Not Submitted'

    submitted_statuses = {'Submitted', 'Accepted', 'Rejected'}
    if (
        not timesheet_status.submission_status and
        timesheet_status.timesheet_status in submitted_statuses
    ):
        return 'Delayed'

    if not timesheet_status.submission_status:
        return 'Not Submitted'

    submitted_date = timesheet_status.created_date.date()
    return 'OnTime' if submitted_date <= due_date else 'Delayed'


def _submission_status_label(timesheet_status,week_start):
    if not timesheet_status:
        return _week_status(week_start)
        
    return 'OnTime' if timesheet_status and timesheet_status.submission_status else 'Delayed'


def _action_status_label(timesheet_status, overview, week_start):
    if not timesheet_status:
        return 'N/A'

    if overview == 'Submitted':
         return  _week_status(week_start + timedelta(days=6))

    return 'OnTime' if timesheet_status and timesheet_status.action_status else 'Delayed'


def _sync_timesheet_status(user, week_start):
    week_end = week_start + timedelta(days=6)
    iso_year, iso_week, _ = week_start.isocalendar()

    timesheet_status = TimesheetWeekLog.objects.filter(
        uid=user,
        weeknumber=iso_week,
        weekyear=iso_year,
    ).first()

    submissions = Submission.objects.filter(
        assignId__assign_to=user,
        date__range=(week_start, week_end),
        hours__gt=0,
    )

    if not timesheet_status:
        return False

    has_submissions = submissions.exists()
    has_pending = submissions.exclude(status__in=['Accepted', 'Rejected']).exists()
    has_rejected = submissions.filter(status='Rejected').exists()
    all_accepted = has_submissions and not has_pending and not has_rejected

    action_completed = has_submissions and not has_pending
    timesheet_status.action_status = action_completed and _is_approval_on_time(timesheet_status)
    if has_rejected:
        timesheet_status.timesheet_status = 'Rejected'
    elif all_accepted:
        timesheet_status.timesheet_status = 'Accepted'
    elif has_submissions:
        timesheet_status.timesheet_status = 'Submitted'

    timesheet_status.save(update_fields=['action_status', 'timesheet_status', 'updated_date'])
    return timesheet_status.action_status


class SubmissionViewSet(viewsets.ModelViewSet):
    queryset = Submission.objects.all()
    serializer_class = SubmissionSerializer
    permission_classes = [RoleBasedPermission]


class TimesheetAnalysisViewSet(viewsets.ViewSet):
    permission_classes = [RoleBasedPermission]
    queryset = Submission.objects.all()

    def list(self, request):
        today = timezone.localdate()
        start_date = parse_date(request.query_params.get('start_date', ''))
        end_date = parse_date(request.query_params.get('end_date', ''))
        employee_id = request.query_params.get('employee_id')
        project_id = request.query_params.get('project_id')
        task_id = request.query_params.get('task_id')

        if not start_date:
            start_date = today - timedelta(days=30)
        if not end_date:
            end_date = today

        if start_date > end_date:
            return Response(
                {'detail': 'start_date must be before or equal to end_date.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        base_submissions = (
            Submission.objects
            .filter(date__range=(start_date, end_date), hours__gt=0)
            .select_related(
                'approvedBy',
                'assignId',
                'assignId__assign_to',
                'assignId__assign_by',
                'assignId__project_obj',
                'assignId__task_obj',
            )
            .order_by('-date', 'assignId__assign_to__first_name')
        )

        role = getattr(getattr(request.user, 'profile', None), 'role', None)
        role_name = (getattr(role, 'name', '') or '').strip()
        print(f"User: {request.user.username}, Role: {role_name}")
        if not request.user.is_superuser and role_name not in {'Human Resource', 'Manager'}:
            base_submissions = base_submissions.filter(
                assignId__assign_to_id__in=_reporting_hierarchy_user_ids(request.user)
            )

        # Reuse these joined records for options and results. Filtering a queryset
        # after evaluating it would issue a second query for the same date range.
        filter_options_source = list(base_submissions)

        rows = []
        project_employee_totals = {}
        task_employee_totals = {}
        employees = {}
        projects = {}
        tasks = {}

        for submission in filter_options_source:
            assigned_task = submission.assignId
            employee = assigned_task.assign_to
            project = assigned_task.project_obj
            task = assigned_task.task_obj

            if employee:
                employees[employee.id] = _display_name(employee)
            if project:
                projects[project.id] = project.code or f'Project {project.id}'
            if task:
                tasks[task.id] = task.name or f'Task {task.id}'

        for submission in filter_options_source:
            assigned_task = submission.assignId
            if employee_id and str(assigned_task.assign_to_id) != employee_id:
                continue
            if project_id and str(assigned_task.project_obj_id) != project_id:
                continue
            if task_id and str(assigned_task.task_obj_id) != task_id:
                continue
            employee = assigned_task.assign_to
            approver = submission.approvedBy or assigned_task.assign_by
            project = assigned_task.project_obj
            task = assigned_task.task_obj

            employee_name = _display_name(employee)
            project_name = project.code if project and project.code else 'Unassigned Project'
            description = project.description if project and project.description else ''
            task_name = task.name if task else 'Unassigned Task'
            hours = _seconds_to_decimal_hours(submission.hours)

            rows.append({
                'id': submission.id,
                'date': submission.date.strftime('%Y-%m-%d'),
                'employee_id': employee.id if employee else None,
                'employee_name': employee_name,
                'project_id': project.id if project else None,
                'project': project_name,
                'description': description,
                'task_id': task.id if task else None,
                'task': task_name,
                'hours': hours,
                'status': submission.status or 'Draft',
                'rate': submission.rate,
                'approver_id': approver.id if approver else None,
                'approver_name': _display_name(approver),
            })

            project_key = (project_name, employee_name)
            task_key = (task_name, employee_name)
            project_employee_totals[project_key] = project_employee_totals.get(project_key, 0) + hours
            task_employee_totals[task_key] = task_employee_totals.get(task_key, 0) + hours

        return Response(
            {
                'filters': {
                    'start_date': start_date.strftime('%Y-%m-%d'),
                    'end_date': end_date.strftime('%Y-%m-%d'),
                    'employee_id': employee_id or '',
                    'project_id': project_id or '',
                    'task_id': task_id or '',
                },
                'filter_options': {
                    'employees': [
                        {'id': item_id, 'name': name}
                        for item_id, name in sorted(employees.items(), key=lambda item: item[1])
                    ],
                    'projects': [
                        {'id': item_id, 'name': name}
                        for item_id, name in sorted(projects.items(), key=lambda item: item[1])
                    ],
                    'tasks': [
                        {'id': item_id, 'name': name}
                        for item_id, name in sorted(tasks.items(), key=lambda item: item[1])
                    ],
                },
                'rows': rows,
                'project_employee': [
                    {
                        'project': project,
                        'employee': employee,
                        'hours': round(hours, 2),
                        'description': description,
                    }
                    for (project, employee), hours in project_employee_totals.items()
                ],
                'task_employee': [
                    {
                        'task': task,
                        'employee': employee,
                        'hours': round(hours, 2),
                    }
                    for (task, employee), hours in task_employee_totals.items()
                ],
            },
            status=status.HTTP_200_OK,
        )


class TimesheetWeekLogViewSet(viewsets.ModelViewSet):
    queryset = TimesheetWeekLog.objects.all()
    serializer_class = TimesheetWeekLogSerializer
    permission_classes = [RoleBasedPermission]

    def get_permissions(self):
        if self.action in {'list', 'retrieve', 'partial_update', 'current', 'request_unlock', 'logs'}:
            return [IsAuthenticated()]

        return super().get_permissions()

    def get_queryset(self):
        queryset = TimesheetWeekLog.objects.select_related('uid', 'uid__profile', 'uid__profile__reporting_to')
        queryset = _exclude_timesheet_roles(queryset, 'uid')
        user = self.request.user

        if not user or not user.is_authenticated:
            return TimesheetWeekLog.objects.none()

        if not _can_view_all_timesheet_logs(user):
            queryset = queryset.filter(
                Q(uid__profile__reporting_to=user)
                | Q(uid__tasks__assign_by=user)
            ).distinct()

        week_start = parse_date(
            self.request.query_params.get('weekStart', '')
            or self.request.query_params.get('week_start', '')
        )
        if week_start:
            iso_year, iso_week, _ = week_start.isocalendar()
            queryset = queryset.filter(weeknumber=iso_week, weekyear=iso_year)

        requested_status = (
            self.request.query_params.get('timesheet_week_log')
            or self.request.query_params.get('timesheetweeklog')
            or self.request.query_params.get('timesheetstatus')
            or self.request.query_params.get('timesheet_status')
        )
        if requested_status:
            queryset = queryset.filter(timesheet_status=requested_status)

        return queryset.order_by('-updated_date')

    @transaction.atomic
    def partial_update(self, request, *args, **kwargs):
        instance = self.get_object()
        requested_status = request.data.get('timesheet_status')

        if requested_status in {'Unlocked', 'Unlock Rejected'}:
            serializer = self.get_serializer(
                instance,
                data={
                    'timesheet_status': requested_status,
                    'comments': request.data.get('comments', instance.comments),
                },
                partial=True,
            )
            serializer.is_valid(raise_exception=True)
            timesheet_status = serializer.save(submission_status=False, action_status=False)
            send_unlock_decision_notification(request, timesheet_status, action_by=request.user)
            return Response(serializer.data, status=status.HTTP_200_OK)

        return super().partial_update(request, *args, **kwargs)

    @action(detail=False, methods=['get'], url_path='current')
    def current(self, request):
        week_start = parse_date(request.query_params.get('week_start', ''))
        if not week_start:
            return Response(
                {'detail': 'week_start query parameter is required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        iso_year, iso_week, _ = week_start.isocalendar()
        timesheet_status = TimesheetWeekLog.objects.filter(
            uid=request.user,
            weeknumber=iso_week,
            weekyear=iso_year,
        ).first()

        if not timesheet_status:
            return Response(
                {
                    'timesheet_status': 'Not Submitted',
                    'weeknumber': iso_week,
                    'weekyear': iso_year,
                    'submission_status': False,
                    'comments': None,
                },
                status=status.HTTP_200_OK,
            )

        return Response(
            TimesheetWeekLogSerializer(timesheet_status).data,
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=['get'], url_path='logs')
    def logs(self, request):
        requested_year = request.query_params.get('year') or request.query_params.get('weekyear')
        week_filter = (
            request.query_params.get('weeks')
            or request.query_params.get('week')
            or request.query_params.get('weeknumber')
        )

        try:
            year = int(requested_year) if requested_year else timezone.localdate().isocalendar()[0]
        except (TypeError, ValueError):
            return Response(
                {'detail': 'year must be a valid number.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if week_filter:
            max_week = _iso_weeks_in_year(year)
            year_week_pairs = [
                (year, week)
                for week in sorted(
                    {week for week in _parse_int_list(week_filter) if 1 <= week <= max_week},
                )
            ]
        elif requested_year:
            max_week = _iso_weeks_in_year(year)
            year_week_pairs = [(year, week) for week in range(1, max_week + 1)]
        else:
            year_week_pairs = _last_four_iso_weeks()

        year_week_pairs = sorted(year_week_pairs)

        if not year_week_pairs:
            return Response(
                {'detail': 'No valid weeks found for the selected filters.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        years = sorted({week_year for week_year, _week in year_week_pairs})
        weeks_by_year = {
            week_year: sorted(week for item_year, week in year_week_pairs if item_year == week_year)
            for week_year in years
        }
        week_query = Q()
        for week_year, week_numbers in weeks_by_year.items():
            week_query |= Q(weekyear=week_year, weeknumber__in=week_numbers)

        submission_week_query = Q()
        for week_year, week_numbers in weeks_by_year.items():
            submission_week_query |= Q(date__iso_year=week_year, date__week__in=week_numbers)

        employee_ids = _parse_int_list(
            request.query_params.get('employees')
            or request.query_params.get('employee_ids')
            or request.query_params.get('employee_id')
        )

        users = User.objects.filter(is_active=True).exclude(is_superuser=True).select_related('profile', 'profile__reporting_to')
        users = _exclude_timesheet_roles(users)
        if not _can_view_all_timesheet_logs(request.user):
            users = users.filter(
                Q(profile__reporting_to=request.user)
                | Q(tasks__assign_by=request.user)
                | Q(id=request.user.id)
            ).distinct()

        if employee_ids:
            users = users.filter(id__in=employee_ids)

        users = users.order_by('first_name', 'username')

        statuses = {
            (item.uid_id, item.weekyear, item.weeknumber): item
            for item in TimesheetWeekLog.objects.filter(
                uid__in=users,
                weekyear__in=years,
            )
            .filter(week_query)
        }

        submission_hours = {
            (item['assignId__assign_to_id'], item['date__iso_year'], item['date__week']): item['total_hours'] or 0
            for item in Submission.objects.filter(
                assignId__assign_to__in=users,
                hours__gt=0,
            )
            .filter(submission_week_query)
            .values('assignId__assign_to_id', 'date__iso_year', 'date__week')
            .annotate(total_hours=Sum('hours'))
        }

        week_columns = []
        for week_year, week_number in year_week_pairs:
            week_start = _week_start_from_iso(week_year, week_number)
            week_end = week_start + timedelta(days=6)
            week_columns.append({
                'key': f'{week_year}-W{week_number:02d}',
                'weeknumber': week_number,
                'weekyear': week_year,
                'label': f'W{week_number}',
                'week_start': week_start.strftime('%Y-%m-%d'),
                'week_end': week_end.strftime('%Y-%m-%d'),
            })

        employee_rows = []
        for user in users:
            reporting_to = getattr(getattr(user, 'profile', None), 'reporting_to', None)
            week_data = {}

            for week_year, week_number in year_week_pairs:
                week_start = _week_start_from_iso(week_year, week_number)
                week_end = week_start + timedelta(days=6)
                timesheet_status = statuses.get((user.id, week_year, week_number))
                timing = _submission_timing(timesheet_status, week_start, user)
                total_seconds = submission_hours.get((user.id, week_year, week_number), 0)
                week_key = f'{week_year}-W{week_number:02d}'
                is_not_applicable = timing == 'Not Applicable'

                week_data[week_key] = {
                    'weeknumber': week_number,
                    'weekyear': week_year,
                    'week_start': week_start.strftime('%Y-%m-%d'),
                    'week_end': week_end.strftime('%Y-%m-%d'),
                    'timesheet_status': (
                        timesheet_status.timesheet_status
                        if timesheet_status
                        else 'Not Applicable' if is_not_applicable else 'Not Submitted'
                    ),
                    'submission_status': bool(timesheet_status.submission_status) if timesheet_status else False,
                    'submission_timing': timing,
                    'submitted_at': (
                        timesheet_status.created_date.isoformat()
                        if timesheet_status and timesheet_status.submission_status
                        else None
                    ),
                    'total_hours': _seconds_to_decimal_hours(total_seconds),
                    'comments': timesheet_status.comments if timesheet_status else None,
                }

            employee_rows.append({
                'employee_id': user.id,
                'employee_name': _display_name(user),
                'reporting_to': _display_name(reporting_to),
                'weeks': week_data,
            })

        return Response(
            {
                'week_columns': week_columns,
                'results': employee_rows,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=['get'], url_path='reviewer-logs')
    def reviewer_logs(self, request):
        requested_year = request.query_params.get('year') or request.query_params.get('weekyear')
        week_filter = (
            request.query_params.get('weeks')
            or request.query_params.get('week')
            or request.query_params.get('weeknumber')
        )

        try:
            year = int(requested_year) if requested_year else timezone.localdate().isocalendar()[0]
        except (TypeError, ValueError):
            return Response(
                {'detail': 'year must be a valid number.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if week_filter:
            max_week = _iso_weeks_in_year(year)
            year_week_pairs = [
                (year, week)
                for week in sorted(
                    {week for week in _parse_int_list(week_filter) if 1 <= week <= max_week},
                )
            ]
        elif requested_year:
            max_week = _iso_weeks_in_year(year)
            year_week_pairs = [(year, week) for week in range(1, max_week + 1)]
        else:
            year_week_pairs = _last_four_iso_weeks()

        year_week_pairs = sorted(year_week_pairs)

        if not year_week_pairs:
            return Response(
                {'detail': 'No valid weeks found for the selected filters.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        years = sorted({week_year for week_year, _week in year_week_pairs})
        weeks_by_year = {
            week_year: sorted(week for item_year, week in year_week_pairs if item_year == week_year)
            for week_year in years
        }
        week_query = Q()
        submission_week_query = Q()
        for week_year, week_numbers in weeks_by_year.items():
            week_query |= Q(weekyear=week_year, weeknumber__in=week_numbers)
            submission_week_query |= Q(date__iso_year=week_year, date__week__in=week_numbers)

        employee_ids = _parse_int_list(
            request.query_params.get('employees')
            or request.query_params.get('employee_ids')
            or request.query_params.get('employee_id')
        )

        users = User.objects.filter(is_active=True).select_related('profile', 'profile__reporting_to')
        users = _exclude_timesheet_roles(users)
        if not _can_view_all_timesheet_logs(request.user):
            users = users.filter(
                Q(profile__reporting_to=request.user)
                | Q(tasks__assign_by=request.user)
                | Q(id=request.user.id)
            ).distinct()

        if employee_ids:
            users = users.filter(id__in=employee_ids)

        users = users.order_by('first_name', 'username')

        statuses = {
            (item.uid_id, item.weekyear, item.weeknumber): item
            for item in TimesheetWeekLog.objects.filter(
                uid__in=users,
                weekyear__in=years,
            ).filter(week_query)
        }

        submissions = (
            Submission.objects
            .filter(
                assignId__assign_to__in=users,
                hours__gt=0,
            )
            .filter(submission_week_query)
            .select_related(
                'assignId',
                'assignId__assign_to',
                'assignId__assign_by',
            )
            .order_by('assignId__assign_to_id', 'date', 'assignId__assign_by_id')
        )

        submissions_by_employee_week = {}
        for submission in submissions:
            iso_year, iso_week, _ = submission.date.isocalendar()
            key = (submission.assignId.assign_to_id, iso_year, iso_week)
            submissions_by_employee_week.setdefault(key, []).append(submission)

        week_columns = []
        for week_year, week_number in year_week_pairs:
            week_start = _week_start_from_iso(week_year, week_number)
            week_end = week_start + timedelta(days=6)
            week_columns.append({
                'key': f'{week_year}-W{week_number:02d}',
                'weeknumber': week_number,
                'weekyear': week_year,
                'label': f'W{week_number}',
                'week_start': week_start.strftime('%Y-%m-%d'),
                'week_end': week_end.strftime('%Y-%m-%d'),
            })

        employee_rows = []
        submitted_statuses = {'Submitted', 'Accepted', 'Rejected'}
        reviewed_statuses = {'Accepted', 'Rejected'}

        for user in users:
            reporting_to = getattr(getattr(user, 'profile', None), 'reporting_to', None)
            week_data = {}

            for week_year, week_number in year_week_pairs:
                week_start = _week_start_from_iso(week_year, week_number)
                week_end = week_start + timedelta(days=6)
                week_key = f'{week_year}-W{week_number:02d}'
                timesheet_status = statuses.get((user.id, week_year, week_number))
                is_submitted = bool(
                    timesheet_status and (
                        timesheet_status.submission_status or
                        timesheet_status.timesheet_status in submitted_statuses
                    )
                )
                week_submissions = submissions_by_employee_week.get((user.id, week_year, week_number), [])

                if not is_submitted:
                    week_data[week_key] = {
                        'weeknumber': week_number,
                        'weekyear': week_year,
                        'week_start': week_start.strftime('%Y-%m-%d'),
                        'week_end': week_end.strftime('%Y-%m-%d'),
                        'review_status': 'N/A',
                        'review_summary': 'Not applicable',
                        'submitted': False,
                        'total_approvers': 0,
                        'completed_approvers': 0,
                        'pending_approvers': 0,
                        'approvers': [],
                    }
                    continue

                approver_map = {}
                for submission in week_submissions:
                    approver = submission.assignId.assign_by
                    approver_id = approver.id if approver else None
                    approver_data = approver_map.setdefault(
                        approver_id,
                        {
                            'approver_id': approver_id,
                            'approver_name': _display_name(approver) if approver else 'Unassigned',
                            'accepted_count': 0,
                            'rejected_count': 0,
                            'pending_count': 0,
                            'status': 'Pending',
                        },
                    )

                    if submission.status == 'Accepted':
                        approver_data['accepted_count'] += 1
                    elif submission.status == 'Rejected':
                        approver_data['rejected_count'] += 1
                    else:
                        approver_data['pending_count'] += 1

                approvers = []
                for approver_data in approver_map.values():
                    if approver_data['pending_count'] > 0:
                        approver_data['status'] = 'Pending'
                    elif approver_data['rejected_count'] > 0 and approver_data['accepted_count'] > 0:
                        approver_data['status'] = 'Mixed'
                    elif approver_data['rejected_count'] > 0:
                        approver_data['status'] = 'Rejected'
                    elif approver_data['accepted_count'] > 0:
                        approver_data['status'] = 'Accepted'

                    approvers.append(approver_data)

                total_approvers = len(approvers)
                completed_approvers = sum(
                    1 for approver in approvers if approver['status'] in {'Accepted', 'Rejected', 'Mixed'}
                )
                pending_approvers = total_approvers - completed_approvers
                reviewed_any = any(submission.status in reviewed_statuses for submission in week_submissions)

                approval_delayed = timesheet_status and not _is_approval_on_time(timesheet_status)

                if pending_approvers > 0 and approval_delayed:
                    review_status = 'Delayed'
                elif not reviewed_any:
                    review_status = 'No Action'
                elif pending_approvers > 0:
                    review_status = 'Partially Approved'
                elif any(approver['status'] in {'Rejected', 'Mixed'} for approver in approvers):
                    review_status = 'Rejected'
                else:
                    review_status = 'OnTime'

                week_data[week_key] = {
                    'weeknumber': week_number,
                    'weekyear': week_year,
                    'week_start': week_start.strftime('%Y-%m-%d'),
                    'week_end': week_end.strftime('%Y-%m-%d'),
                    'review_status': review_status,
                    'review_summary': review_status,
                    'submitted': True,
                    'total_approvers': total_approvers,
                    'completed_approvers': completed_approvers,
                    'pending_approvers': pending_approvers,
                    'approvers': approvers,
                }

            employee_rows.append({
                'employee_id': user.id,
                'employee_name': _display_name(user),
                'reporting_to': _display_name(reporting_to),
                'weeks': week_data,
            })

        return Response(
            {
                'week_columns': week_columns,
                'results': employee_rows,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=['post'], url_path='request-unlock')
    @transaction.atomic
    def request_unlock(self, request):
        serializer = TimesheetUnlockRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        week_start = serializer.validated_data['week_start']
        iso_year, iso_week, _ = week_start.isocalendar()

        existing_status = TimesheetWeekLog.objects.filter(
            uid=request.user,
            weeknumber=iso_week,
            weekyear=iso_year,
        ).first()

        if existing_status and existing_status.timesheet_status in {'Submitted', 'Accepted'}:
            return Response(
                {
                    'detail': 'Submitted or accepted time sheets cannot request unlock.',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        timesheet_status, _ = TimesheetWeekLog.objects.update_or_create(
            uid=request.user,
            weeknumber=iso_week,
            weekyear=iso_year,
            defaults={
                'timesheet_status': 'Requested',
                'unlock_reason': serializer.validated_data['unlock_reason'],
                'submission_status': False,
            },
        )
        send_unlock_request_notification(
            request,
            request.user,
            week_start,
            serializer.validated_data['unlock_reason'],
        )

        return Response(
            {
                'message': 'Unlock request submitted successfully.',
                'timesheet_status': TimesheetWeekLogSerializer(timesheet_status).data,
            },
            status=status.HTTP_201_CREATED,
        )


class TimesheetApprovalViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]
    queryset = Submission.objects.all()

    def list(self, request):
        week_start, week_end = _week_bounds_from_request(request)
        if not week_start:
            return Response(
                {'detail': 'weekStart query parameter is required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        iso_year, iso_week, _ = week_start.isocalendar()
        submissions = (
            Submission.objects
            .filter(
                assignId__assign_by=request.user,
                date__range=(week_start, week_end),
                hours__gt=0,
            )
            .exclude(assignId__assign_to__profile__role__name__in=_excluded_timesheet_role_names())
            .select_related(
                'assignId',
                'assignId__assign_to',
                'assignId__assign_to__profile',
                'assignId__assign_to__profile__reporting_to',
            )
            .order_by('assignId__assign_to__first_name', 'assignId__assign_to__username')
        )

        employees = {}
        for submission in submissions:
            employee = submission.assignId.assign_to
            if not employee:
                continue

            employee_data = employees.setdefault(
                employee.id,
                {
                    'id': employee.id,
                    'name': _display_name(employee),
                    'reporting_to': _display_name(
                        getattr(getattr(employee, 'profile', None), 'reporting_to', None)
                    ),
                    'hours': 0,
                    'statuses': [],
                },
            )
            employee_data['hours'] += _seconds_to_decimal_hours(submission.hours)
            employee_data['statuses'].append(submission.status or 'Submitted')

        timesheet_week_logs = {
            item.uid_id: item
            for item in TimesheetWeekLog.objects.filter(
                uid_id__in=employees.keys(),
                weeknumber=iso_week,
                weekyear=iso_year,
            )
        }

        payload = []
        for employee_id, employee_data in employees.items():
            statuses = employee_data.pop('statuses')
            timesheet_status = timesheet_week_logs.get(employee_id)
            
            if timesheet_status:
                overview = timesheet_status.timesheet_status
            else:
                overview = 'Not Submitted'

            submission_status = _submission_status_label(timesheet_status, week_start)
            action_status = _action_status_label(timesheet_status, overview, week_start)

            payload.append({
                **employee_data,
                'overview': overview,
                'submission_status': submission_status, 
                'action_status': action_status,
                'approval_status': action_status,
            })

        return Response(payload, status=status.HTTP_200_OK)


class ApprovalDetailDataViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]
    queryset = Submission.objects.all()

    def list(self, request):
        week_start, week_end = _week_bounds_from_request(request)
        employee_id = request.query_params.get('employeeId') or request.query_params.get('employee_id')
        if not week_start or not employee_id:
            return Response(
                {'detail': 'weekStart and employeeId query parameters are required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            employee_id = int(employee_id)
        except (TypeError, ValueError):
            return Response(
                {'detail': 'employeeId must be a valid user id.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        assigned_tasks = (
            AssignedTask.objects
            .filter(
                assign_by=request.user,
                assign_to_id=employee_id,
                submission__date__range=(week_start, week_end),
                submission__hours__gt=0,
            )
            .select_related('project_obj', 'task_obj', 'milestone_obj', 'assign_by')
            .prefetch_related(
                Prefetch(
                    'submission_set',
                    queryset=Submission.objects.filter(
                        date__range=(week_start, week_end),
                        hours__gt=0,
                    ).order_by('date'),
                )
            )
            .distinct()
            .order_by('project_obj__code', 'milestone_obj__name', 'task_obj__name', 'id')
        )

        days = [week_start + timedelta(days=index) for index in range(7)]
        rows = []
        for assigned_task in assigned_tasks:
            submissions_by_date = {
                submission.date: submission
                for submission in assigned_task.submission_set.all()
            }
            submissions = list(submissions_by_date.values())
            first_submission = submissions[0] if submissions else None
            project = assigned_task.project_obj
            task = assigned_task.task_obj

            rows.append({
                'id': assigned_task.id,
                'projectId': project.id if project else None,
                'project': project.code if project and project.code else str(project or ''),
                'description': project.description if project else '',
                'task': task.name if task else (project.description if project else ''),
                'budgetOwner': _display_name(assigned_task.assign_by),
                'hours': [
                    _seconds_to_time_value(submissions_by_date[day].hours) if day in submissions_by_date else ''
                    for day in days
                ],
                'rating': first_submission.rate if first_submission else '',
                'status': first_submission.status if first_submission and first_submission.status else 'Pending',
                'approvedStatus': bool(first_submission.approved_status) if first_submission else False,
                'rejectionReason': first_submission.rejection_reason if first_submission else None,
            })

        iso_year, iso_week, _ = week_start.isocalendar()
        timesheet_status = TimesheetWeekLog.objects.filter(
            uid_id=employee_id,
            weeknumber=iso_week,
            weekyear=iso_year,
        ).first()

        return Response(
            {
                'rows': rows,
                'comments': timesheet_status.comments if timesheet_status else '',
                'action_status': timesheet_status.action_status if timesheet_status else False,
                'is_action_completed': timesheet_status.action_status if timesheet_status else False,
            },
            status=status.HTTP_200_OK,
        )

    def partial_update(self, request):
        serializer = ApprovalActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        week_start = serializer.validated_data['weekStart']
        week_end = week_start + timedelta(days=6)
        employee = serializer.validated_data['employeeId']
        assigned_task = serializer.validated_data['assignId']
        action_value = serializer.validated_data['action']
        rating = serializer.validated_data['rating']
        comments = serializer.validated_data.get('comments') or None

        if assigned_task.assign_by_id != request.user.id or assigned_task.assign_to_id != employee.id:
            return Response(
                {'detail': 'You can review only time sheet rows assigned to you as budget owner.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        submissions = Submission.objects.filter(
            assignId=assigned_task,
            date__range=(week_start, week_end),
            hours__gt=0,
        )

        if not submissions.exists():
            return Response(
                {'detail': 'No submitted hours found for this assigned task and week.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        with transaction.atomic():
            submissions.update(
                rate=rating,
                status=action_value,
                approvedBy=request.user,
                approved_status=action_value == 'Accepted',
                rejection_reason=comments if action_value == 'Rejected' else None,
            )
            action_status = _sync_timesheet_status(employee, week_start)
            if action_value == 'Rejected':
                send_timesheet_rejection_notification(
                    request,
                    employee,
                    request.user,
                    assigned_task,
                    week_start,
                    comments,
                )

        return Response(
            {
                'message': 'Approval updated successfully.',
                'assignId': assigned_task.id,
                'action': action_value,
                'rating': rating,
                'action_status': action_status,
                'is_action_completed': action_status,
            },
            status=status.HTTP_200_OK,
        )


class TimesheetEntryViewSet(viewsets.ViewSet):
    permission_classes = [RoleBasedPermission]

    def _default_budget_owner(self, user):
        return getattr(getattr(user, 'profile', None), 'reporting_to', None)

    def _ensure_other_activity_assignments(self, user):
        others_project = Project.objects.filter(code__iexact='Others').first()
        if not others_project:
            return

        default_budget_owner = self._default_budget_owner(user)
        other_tasks = list(Task.objects.filter(project=others_project).select_related('milestone'))
        if not other_tasks:
            return

        existing_assignments = list(
            AssignedTask.objects.filter(
                assign_to=user,
                project_obj=others_project,
                task_obj__in=other_tasks,
            )
        )
        existing_task_ids = {assignment.task_obj_id for assignment in existing_assignments}

        assignments_to_update = []
        tasks_by_id = {task.id: task for task in other_tasks}
        for assignment in existing_assignments:
            update_fields = []
            expected_task = tasks_by_id.get(assignment.task_obj_id)

            if assignment.start_date is not None:
                assignment.start_date = None
                update_fields.append('start_date')

            if assignment.end_date is not None:
                assignment.end_date = None
                update_fields.append('end_date')

            if not assignment.assign_by and default_budget_owner:
                assignment.assign_by = default_budget_owner
                update_fields.append('assign_by')

            if expected_task and assignment.milestone_obj_id != expected_task.milestone_id:
                assignment.milestone_obj = expected_task.milestone
                update_fields.append('milestone_obj')

            if update_fields:
                assignments_to_update.append(assignment)

        if assignments_to_update:
            AssignedTask.objects.bulk_update(
                assignments_to_update,
                ['start_date', 'end_date', 'assign_by', 'milestone_obj'],
            )

        missing_assignments = [
            AssignedTask(
                assign_to=user,
                assign_by=default_budget_owner,
                project_obj=others_project,
                task_obj=task,
                milestone_obj=task.milestone,
                start_date=None,
                end_date=None,
            )
            for task in other_tasks
            if task.id not in existing_task_ids
        ]

        if missing_assignments:
            AssignedTask.objects.bulk_create(missing_assignments)

    def _assigned_task_payload(self, assigned_task, week_start, week_end):
        entries = {}
        submissions = getattr(assigned_task, 'week_submissions', None)
        if submissions is None:
            submissions = Submission.objects.filter(assignId=assigned_task)
            if week_start and week_end:
                submissions = submissions.filter(date__range=(week_start, week_end))
            submissions = submissions.order_by('date')

        for submission in submissions:
            entries[submission.date.strftime('%Y-%m-%d')] = _seconds_to_time_value(submission.hours)

        return {
            'assign_id': assigned_task.id,
            'assign_by': assigned_task.assign_by.username if assigned_task.assign_by else None,
            'name': (
                assigned_task.task_obj.name
                if assigned_task.task_obj
                else assigned_task.project_obj.description
                if assigned_task.project_obj
                else None
            ),
            'entries': entries,
        }

    def _assignment_dates(self, serializer):
        week_start = serializer.validated_data.get('week_start')
        if not week_start:
            return None, None

        return week_start, week_start + timedelta(days=6)

    def _ensure_assignment_covers_week(self, assigned_task, week_start, week_end):
        if not week_start or not week_end:
            return

        update_fields = []
        if assigned_task.start_date is None or assigned_task.start_date > week_start:
            assigned_task.start_date = week_start
            update_fields.append('start_date')

        if assigned_task.end_date is None or assigned_task.end_date < week_end:
            assigned_task.end_date = week_end
            update_fields.append('end_date')

        if update_fields:
            assigned_task.save(update_fields=update_fields)

    def _save_entries(self, entries, entry_status, preserve_accepted_unchanged=False):
        saved_entries = []
        deleted_entries = []

        for entry in entries:
            if entry['hours'] == 0:
                deleted_count, _ = Submission.objects.filter(
                    assignId=entry['assignId'],
                    date=entry['date'],
                ).delete()

                if deleted_count:
                    deleted_entries.append({
                        'assignId': entry['assignId'].id,
                        'date': entry['date'].strftime('%Y-%m-%d'),
                    })

                continue

            existing_submission = Submission.objects.filter(
                assignId=entry['assignId'],
                date=entry['date'],
            ).first()

            keep_accepted_status = (
                preserve_accepted_unchanged
                and existing_submission
                and existing_submission.status == 'Accepted'
                and existing_submission.hours == entry['hours']
            )

            if keep_accepted_status:
                submission = existing_submission
            else:
                submission, _ = Submission.objects.update_or_create(
                    assignId=entry['assignId'],
                    date=entry['date'],
                    defaults={
                        'hours': entry['hours'],
                        'rate': entry.get('rate', 0),
                        'status': entry_status,
                        'approvedBy': entry['assignId'].assign_by,
                        'approved_status': False,
                        'rejection_reason': None,
                    },
                )
            saved_entries.append({
                'id': submission.id,
                'assignId': submission.assignId_id,
                'date': submission.date.strftime('%Y-%m-%d'),
                'hours': _seconds_to_time_value(submission.hours),
                'rate': submission.rate,
                'status': submission.status,
            })

        return saved_entries, deleted_entries

    @action(detail=False, methods=['get'], url_path='entries')
    def entries(self, request):
        week_start = parse_date(request.query_params.get('week_start', ''))
        week_end = None
        if week_start:
            week_end = week_start + timedelta(days=6)

        self._ensure_other_activity_assignments(request.user)

        assigned_task_filters = Q(assign_to=request.user)
        if week_start and week_end:
            assigned_task_filters &= (
                Q(end_date__isnull=True) | Q(end_date__gte=week_start)
            ) & (
                Q(start_date__isnull=True) | Q(start_date__lte=week_end)
            )

        submission_queryset = Submission.objects.all().order_by('date')
        if week_start and week_end:
            submission_queryset = submission_queryset.filter(date__range=(week_start, week_end))

        assigned_tasks = AssignedTask.objects.filter(
            assigned_task_filters,
        ).select_related(
            'assign_by',
            'task_obj',
            'milestone_obj',
            'project_obj',
        ).prefetch_related(
            Prefetch('submission_set', queryset=submission_queryset, to_attr='week_submissions'),
        ).order_by('id')

        assigned_tasks = list(assigned_tasks)
        assigned_tasks_by_project_milestone = {}
        for assigned_task in assigned_tasks:
            key = (assigned_task.project_obj_id, assigned_task.milestone_obj_id)
            assigned_tasks_by_project_milestone.setdefault(key, []).append(assigned_task)

        projects = Project.objects.filter(
            assigned_tasks__in=assigned_tasks,
        ).distinct().prefetch_related(
            'milestones',
        ).order_by('id')

        projects = sorted(projects, key=lambda project: (project.code or '').lower() == 'others')

        project_payload = []
        for project in projects:
            milestones_payload = []
            for milestone in project.milestones.all():
                milestone_assigned_tasks = assigned_tasks_by_project_milestone.get(
                    (project.id, milestone.id),
                    [],
                )
                if not milestone_assigned_tasks:
                    continue

                assigned_tasks_payload = []
                for assigned_task in milestone_assigned_tasks:
                    assigned_tasks_payload.append(
                        self._assigned_task_payload(assigned_task, week_start, week_end)
                    )

                milestones_payload.append({
                    'id': milestone.id,
                    'name': milestone.name,
                    'assigned_tasks': assigned_tasks_payload,
                })

            ungrouped_assigned_tasks = assigned_tasks_by_project_milestone.get(
                (project.id, None),
                [],
            )
            if ungrouped_assigned_tasks:
                milestones_payload.append({
                    'id': -project.id,
                    'name': 'General',
                    'assigned_tasks': [
                        self._assigned_task_payload(assigned_task, week_start, week_end)
                        for assigned_task in ungrouped_assigned_tasks
                    ],
                })

            project_payload.append({
                'id': project.id,
                'code': project.code,
                'description':project.description,
                'quotation_id': project.quotation_id,
                'milestones': milestones_payload,
            })

        return Response(project_payload, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='ticket-options')
    def ticket_options(self, request):
        tickets = (
            Ticket.objects
            # .filter(assigned_to=request.user)
            .filter(current_status__in=['accepted','revised', 'in progress','feedback provided', 'date revision', 'pending'])
            .order_by('-created_at')
        )

        return Response(
            [
                {
                    'id': ticket.id,
                    'number': ticket.number,
                    'task': ticket.task,
                    'current_status': ticket.current_status,
                    'priority': ticket.priority,
                    'target_date': ticket.target_date,
                }
                for ticket in tickets
            ],
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=['post'], url_path='assign-tickets')
    def assign_tickets(self, request):
        serializer = TimesheetAssignTicketsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        created_assignments = []
        default_budget_owner = self._default_budget_owner(request.user)
        week_start, week_end = self._assignment_dates(serializer)
        with transaction.atomic():
            for ticket in serializer.validated_data['ticket_ids']:
                project, _ = Project.objects.get_or_create(
                    code=ticket.number,
                    defaults={
                        'description': ticket.task,
                        'customer': ticket.creator.get_full_name() or ticket.creator.username,
                    },
                )
                if project.description != ticket.task:
                    project.description = ticket.task
                    project.save(update_fields=['description'])

                assigned_task, _ = AssignedTask.objects.get_or_create(
                    project_obj=project,
                    assign_to=request.user,
                    task_obj=None,
                    milestone_obj=None,
                    defaults={
                        'assign_by': default_budget_owner,
                        'start_date': week_start,
                        'end_date': week_end,
                    },
                )
                self._ensure_assignment_covers_week(assigned_task, week_start, week_end)
                created_assignments.append(assigned_task.id)

        return Response(
            {
                'message': 'Tickets assigned to timesheet successfully.',
                'assigned_task_ids': created_assignments,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=['get'], url_path='management-task-options')
    def management_task_options(self, request):
        project = Project.objects.filter(code__iexact=MANAGEMENT_PROJECT_CODE).first()
        if not project:
            return Response(
                {'detail': f'Management project {MANAGEMENT_PROJECT_CODE} was not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        tasks = project.tasks.select_related('milestone').order_by('milestone__name', 'name', 'id')
        return Response({
            'project': {'id': project.id, 'code': project.code, 'description': project.description},
            'tasks': [
                {'id': task.id, 'name': task.name, 'description': task.description,
                 'milestone_id': task.milestone_id,
                 'milestone_name': task.milestone.name if task.milestone else 'General'}
                for task in tasks
                if not task.milestone_id or task.milestone.project_id == project.id
            ],
        })

    @action(detail=False, methods=['post'], url_path='assign-management-tasks')
    def assign_management_tasks(self, request):
        serializer = TimesheetAssignManagementTasksSerializer(
            data=request.data, context={'request': request},
        )
        serializer.is_valid(raise_exception=True)
        week_start, week_end = self._assignment_dates(serializer)
        assigned_ids = []
        with transaction.atomic():
            # Serialize assignment requests from this user to avoid duplicate rows on double submit.
            User.objects.select_for_update().get(pk=request.user.pk)
            for task in serializer.validated_data['task_ids']:
                assignment, _ = AssignedTask.objects.get_or_create(
                    assign_to=request.user, project_obj=task.project, task_obj=task,
                    milestone_obj=task.milestone,
                    defaults={'assign_by': self._default_budget_owner(request.user),
                              'start_date': week_start, 'end_date': week_end},
                )
                self._ensure_assignment_covers_week(assignment, week_start, week_end)
                assigned_ids.append(assignment.id)
        return Response({'message': 'Management tasks assigned successfully.',
                         'assigned_task_ids': assigned_ids}, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='assign-project')
    def assign_project(self, request):
        serializer = TimesheetAssignProjectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        default_budget_owner = self._default_budget_owner(request.user)
        week_start, week_end = self._assignment_dates(serializer)
        assigned_task, _ = AssignedTask.objects.get_or_create(
            project_obj=serializer.validated_data['project_id'],
            assign_to=request.user,
            task_obj=None,
            milestone_obj=None,
            defaults={
                'assign_by': default_budget_owner,
                'start_date': week_start,
                'end_date': week_end,
            },
        )
        self._ensure_assignment_covers_week(assigned_task, week_start, week_end)

        return Response(
            {
                'message': 'Project assigned to timesheet successfully.',
                'assigned_task_id': assigned_task.id,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=['post'], url_path='save-draft')
    def save_draft(self, request):
        serializer = TimesheetDraftSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        saved_entries, deleted_entries = self._save_entries(
            serializer.validated_data['entries'],
            'Draft',
        )

        return Response(
            {
                'message': 'Draft saved successfully.',
                'entries': saved_entries,
                'deleted_entries': deleted_entries,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=['post'], url_path='submit')
    def submit(self, request):
        serializer = TimesheetSubmitSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        week_start = serializer.validated_data['week_start']
        week_number = week_start.isocalendar()[1]
        week_year = week_start.isocalendar()[0]
        comments = serializer.validated_data.get('comments') or None
        submission_status = _is_submission_on_time(week_start)

        with transaction.atomic():
            saved_entries, deleted_entries = self._save_entries(
                serializer.validated_data['entries'],
                'Submitted',
                preserve_accepted_unchanged=True,
            )

            timesheet_status, _ = TimesheetWeekLog.objects.update_or_create(
                uid=request.user,
                weeknumber=week_number,
                weekyear=week_year,
                defaults={
                    'timesheet_status': 'Submitted',
                    'submission_status': submission_status,
                    'action_status': False,
                    'comments': comments,
                },
            )
            _sync_timesheet_status(request.user, week_start)
            timesheet_status.refresh_from_db()
            send_timesheet_submission_notification(
                request,
                request.user,
                week_start,
                saved_entries,
            )

        return Response(
            {
                'message': 'Time sheet submitted successfully.',
                'entries': saved_entries,
                'deleted_entries': deleted_entries,
                'timesheet_status': TimesheetWeekLogSerializer(timesheet_status).data,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=['post'], url_path='extend-tasks')
    def extend_tasks(self, request):
        serializer = TimesheetExtendTasksSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        assigned_tasks = serializer.validated_data['assigned_task_ids']
        end_date = serializer.validated_data['end_date']

        updated_count = AssignedTask.objects.filter(
            id__in=[assigned_task.id for assigned_task in assigned_tasks],
            assign_to=request.user,
        ).update(end_date=end_date)

        return Response(
            {
                'message': 'Assigned tasks extended successfully.',
                'updated_count': updated_count,
                'end_date': end_date.strftime('%Y-%m-%d'),
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=['post'], url_path='remove-tasks')
    def remove_tasks(self, request):
        serializer = TimesheetRemoveTasksSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        assigned_tasks = serializer.validated_data['assigned_task_ids']
        week_start = serializer.validated_data['week_start']
        week_end = week_start + timedelta(days=6)
        previous_week_end = week_start - timedelta(days=1)

        removed_task_ids = []
        shortened_task_ids = []
        blocked_task_ids = []

        for assigned_task in assigned_tasks:
            submissions = Submission.objects.filter(assignId=assigned_task)

            if submissions.filter(date__range=(week_start, week_end)).exists():
                blocked_task_ids.append(assigned_task.id)
                continue

            if submissions.exists():
                assigned_task.end_date = previous_week_end
                assigned_task.save(update_fields=['end_date'])
                shortened_task_ids.append(assigned_task.id)
                continue

            assigned_task_id = assigned_task.id
            assigned_task.delete()
            removed_task_ids.append(assigned_task_id)

        return Response(
            {
                'message': 'Selected tasks removed where possible.',
                'removed_task_ids': removed_task_ids,
                'shortened_task_ids': shortened_task_ids,
                'blocked_task_ids': blocked_task_ids,
                'end_date': previous_week_end.strftime('%Y-%m-%d'),
            },
            status=status.HTTP_200_OK,
        )
