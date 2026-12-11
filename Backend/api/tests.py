from datetime import date, datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from projects.models import AssignedTask, Milestone, Project, Task
from tickets.models import Ticket
from users.models import Role, UserProfile
from .models import Submission, TimesheetWeekLog
from .services.timesheet_reminders import (
    send_daily_timesheet_reminders,
    send_weekly_timesheet_submission_reminders,
)
from .views import _sync_timesheet_status

User = get_user_model()


class TimesheetAnalysisHierarchyTests(APITestCase):
    def setUp(self):
        role = Role.objects.create(name='Analysis employee')
        role.permissions.add(Permission.objects.get(
            content_type__app_label='api', codename='view_submission',
        ))
        self.people = {}
        manager = None
        for name in ['murali', 'anoop', 'rajeesh', 'libina']:
            user = User.objects.create_user(username=name)
            UserProfile.objects.create(user=user, reporting_to=manager, role=role)
            self.people[name] = user
            manager = user

        outsider = User.objects.create_user(username='outsider')
        UserProfile.objects.create(user=outsider, role=role)
        self.people['outsider'] = outsider
        project = Project.objects.create(code='hierarchy', quotation_id=902)
        milestone = Milestone.objects.create(project=project, name='Hierarchy')
        task = Task.objects.create(project=project, milestone=milestone, name='Hierarchy task')
        for user in self.people.values():
            assignment = AssignedTask.objects.create(
                assign_to=user,
                assign_by=self.people['libina'],
                project_obj=project,
                milestone_obj=milestone,
                task_obj=task,
            )
            Submission.objects.create(
                assignId=assignment, date=timezone.localdate(), hours=3600,
            )

    def assert_visible_people(self, username, expected_names, query=''):
        self.client.force_authenticate(user=self.people[username])
        response = self.client.get('/api/timesheet-analysis/' + query)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        expected_ids = {self.people[name].pk for name in expected_names}
        self.assertEqual({row['employee_id'] for row in response.data['rows']}, expected_ids)
        self.assertEqual(
            {item['id'] for item in response.data['filter_options']['employees']},
            expected_ids,
        )
        self.assertEqual(
            {item['employee'] for item in response.data['project_employee']}, set(expected_names),
        )
        self.assertEqual(
            {item['employee'] for item in response.data['task_employee']}, set(expected_names),
        )

    def test_each_level_sees_self_and_all_descendants(self):
        for username, expected in [
            ('murali', ['murali', 'anoop', 'rajeesh', 'libina']),
            ('anoop', ['anoop', 'rajeesh', 'libina']),
            ('rajeesh', ['rajeesh', 'libina']),
            ('libina', ['libina']),
        ]:
            with self.subTest(username=username):
                self.assert_visible_people(username, expected)

    def test_staff_account_still_follows_hierarchy(self):
        self.people['rajeesh'].is_staff = True
        self.people['rajeesh'].save(update_fields=['is_staff'])
        self.assert_visible_people('rajeesh', ['rajeesh', 'libina'])

    def test_superuser_sees_everyone(self):
        self.people['libina'].is_superuser = True
        self.people['libina'].save(update_fields=['is_superuser'])
        self.assert_visible_people('libina', self.people)

    def test_hr_and_vp_roles_see_everyone_case_insensitively(self):
        profile = self.people['libina'].profile
        permissions = list(profile.role.permissions.all())
        for name in ['HR', 'vp', ' Hr ', 'VP']:
            with self.subTest(role=name):
                role = Role.objects.create(name=name)
                role.permissions.set(permissions)
                profile.role = role
                profile.save(update_fields=['role'])
                self.assert_visible_people('libina', self.people)

    def test_employee_filter_cannot_reveal_outside_hierarchy(self):
        self.client.force_authenticate(user=self.people['libina'])
        response = self.client.get('/api/timesheet-analysis/', {
            'employee_id': self.people['outsider'].pk,
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['rows'], [])
        self.assertEqual(response.data['project_employee'], [])
        self.assertEqual(response.data['task_employee'], [])
        self.assertEqual(
            [item['id'] for item in response.data['filter_options']['employees']],
            [self.people['libina'].pk],
        )

    def test_filtered_analysis_loads_submissions_once_with_approver(self):
        approver = self.people['anoop']
        Submission.objects.update(approvedBy=approver)
        self.client.force_authenticate(user=self.people['murali'])
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get('/api/timesheet-analysis/', {
                'employee_id': self.people['libina'].pk,
            })
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data['rows']), 1)
        self.assertEqual(response.data['rows'][0]['approver_id'], approver.pk)
        self.assertEqual(response.data['rows'][0]['approver_name'], 'anoop')
        self.assertEqual(len(response.data['filter_options']['employees']), 4)
        submission_queries = [
            item['sql'] for item in queries.captured_queries
            if 'api_submission' in item['sql'].lower()
        ]
        self.assertEqual(len(submission_queries), 1)

    def test_reporting_cycle_terminates(self):
        UserProfile.objects.filter(user=self.people['murali']).update(
            reporting_to=self.people['libina'],
        )
        self.assert_visible_people('murali', ['murali', 'anoop', 'rajeesh', 'libina'])


class TimesheetReminderTests(APITestCase):
    def setUp(self):
        self.employee_role = Role.objects.create(name='Employee')
        self.ceo_role = Role.objects.create(name='CEO')
        self.manager = User.objects.create_user(username='reminder_manager', email='manager@example.com')
        self.missing_user = User.objects.create_user(
            username='missing_user',
            email='missing@example.com',
            first_name='Missing',
        )
        self.filled_user = User.objects.create_user(username='filled_user', email='filled@example.com')
        self.submitted_user = User.objects.create_user(username='submitted_user', email='submitted@example.com')

        joined_at = timezone.make_aware(datetime(2026, 1, 1, 9, 0, 0))
        User.objects.filter(
            id__in=[self.missing_user.id, self.filled_user.id, self.submitted_user.id]
        ).update(date_joined=joined_at)
        UserProfile.objects.create(user=self.missing_user, role=self.employee_role)
        UserProfile.objects.create(user=self.filled_user, role=self.employee_role)
        UserProfile.objects.create(user=self.submitted_user, role=self.employee_role)

        self.project = Project.objects.create(code='reminder-pr1', quotation_id=901, description='Reminder project')
        self.milestone = Milestone.objects.create(project=self.project, name='Reminder milestone')
        self.task = Task.objects.create(project=self.project, name='Reminder task', milestone=self.milestone)
        self.assigned_task = AssignedTask.objects.create(
            assign_by=self.manager,
            assign_to=self.filled_user,
            project_obj=self.project,
            task_obj=self.task,
            milestone_obj=self.milestone,
        )

    @patch('api.services.timesheet_reminders.send_mail')
    def test_daily_reminder_sends_to_users_missing_previous_day_timesheet(self, mock_send_mail):
        Submission.objects.create(
            assignId=self.assigned_task,
            date=date(2026, 9, 8),
            hours=3600,
        )

        reminded_users = send_daily_timesheet_reminders(today=date(2026, 9, 9))

        self.assertEqual([user.email for user in reminded_users], ['missing@example.com', 'submitted@example.com'])
        self.assertEqual(mock_send_mail.call_count, 2)
        self.assertEqual(mock_send_mail.call_args_list[0].args[2], ['missing@example.com'])
        self.assertIn('08-09-2026', mock_send_mail.call_args_list[0].args[0])
        self.assertIn('08-09-2026', mock_send_mail.call_args_list[0].args[1])

    @patch('api.services.timesheet_reminders.send_mail')
    def test_daily_reminder_skips_days_outside_tuesday_to_friday(self, mock_send_mail):
        reminded_users = send_daily_timesheet_reminders(today=date(2026, 9, 14))

        self.assertEqual(reminded_users, [])
        mock_send_mail.assert_not_called()

    @patch('api.services.timesheet_reminders.send_mail')
    def test_weekly_reminder_sends_to_users_without_current_week_submission(self, mock_send_mail):
        TimesheetWeekLog.objects.create(
            uid=self.submitted_user,
            timesheet_status='Submitted',
            submission_status=True,
            weeknumber=37,
            weekyear=2026,
        )

        reminded_users = send_weekly_timesheet_submission_reminders(today=date(2026, 9, 11))

        self.assertEqual([user.email for user in reminded_users], ['filled@example.com', 'missing@example.com'])
        self.assertEqual(mock_send_mail.call_count, 2)
        self.assertIn('Week 37', mock_send_mail.call_args_list[0].args[0])
        self.assertIn('07-09-2026 to 13-09-2026', mock_send_mail.call_args_list[0].args[1])

    @patch('api.services.timesheet_reminders.send_mail')
    def test_reminders_exclude_configured_roles(self, mock_send_mail):
        ceo = User.objects.create_user(username='ceo_user', email='ceo@example.com')
        ceo.date_joined = timezone.make_aware(datetime(2026, 1, 1, 9, 0, 0))
        ceo.save(update_fields=['date_joined'])
        UserProfile.objects.create(user=ceo, role=self.ceo_role)

        with self.settings(TIMESHEET_EXCLUDED_ROLE_NAMES=['CEO']):
            daily_users = send_daily_timesheet_reminders(today=date(2026, 9, 9))
            weekly_users = send_weekly_timesheet_submission_reminders(today=date(2026, 9, 11))

        self.assertNotIn('ceo@example.com', [user.email for user in daily_users])
        self.assertNotIn('ceo@example.com', [user.email for user in weekly_users])


class TimesheetApprovalAccessTests(APITestCase):
    detail_url = '/api/approval-detail-data/'
    overview_url = '/api/approvals/'
    week = '2026-08-03'

    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(username='reporting_manager')
        cls.assigner = User.objects.create_user(username='budget_owner', first_name='Asha', last_name='Rao')
        cls.outsider = User.objects.create_user(username='other_reviewer')
        cls.employee = User.objects.create_user(username='direct_report')
        cls.other_report = User.objects.create_user(username='other_report')
        for employee in (cls.employee, cls.other_report):
            UserProfile.objects.create(user=employee, reporting_to=cls.manager)

        project = Project.objects.create(code='PR-1')
        cls.manager_task = AssignedTask.objects.create(
            assign_by=cls.manager, assign_to=cls.employee, project_obj=project,
        )
        cls.cross_assigned_task = AssignedTask.objects.create(
            assign_by=cls.assigner, assign_to=cls.employee, project_obj=project,
        )
        cls.other_report_task = AssignedTask.objects.create(
            assign_by=cls.assigner, assign_to=cls.other_report, project_obj=project,
        )
        for task, day, hours in (
            (cls.manager_task, 3, 3600),
            (cls.manager_task, 4, 7200),
            (cls.cross_assigned_task, 3, 10800),
            (cls.cross_assigned_task, 9, 3600),
            (cls.cross_assigned_task, 10, 7200),
            (cls.cross_assigned_task, 5, 0),
            (cls.other_report_task, 3, 14400),
        ):
            Submission.objects.create(assignId=task, date=date(2026, 8, day), hours=hours, status='Submitted')

        cls.week_log = TimesheetWeekLog.objects.create(
            uid=cls.employee, weekyear=2026, weeknumber=32,
            timesheet_status='Submitted', comments='For my reviewers',
        )

    def get_detail(self, employee=None, week=None):
        return self.client.get(self.detail_url, {
            'employeeId': (employee or self.employee).pk, 'weekStart': week or self.week,
        })

    def review(self, task, action='Accepted', employee=None, week=None, rating=4):
        return self.client.patch(self.detail_url, {
            'employeeId': (employee or self.employee).pk,
            'weekStart': week or self.week,
            'assignId': task.pk,
            'action': action,
            'rating': rating,
            'comments': 'Please check the hours.' if action == 'Rejected' else '',
        }, format='json')

    def test_manager_overview_and_details_include_all_direct_report_assignments(self):
        self.client.force_authenticate(user=self.manager)
        overview = self.client.get(self.overview_url, {'weekStart': self.week})
        self.assertEqual(overview.status_code, status.HTTP_200_OK, overview.data)
        self.assertEqual({row['id']: row['hours'] for row in overview.data}, {
            self.employee.pk: 7, self.other_report.pk: 4,
        })

        with CaptureQueriesContext(connection) as queries:
            detail = self.get_detail()
        self.assertEqual(detail.status_code, status.HTTP_200_OK, detail.data)
        self.assertCountEqual([row['id'] for row in detail.data['rows']], [
            self.manager_task.pk, self.cross_assigned_task.pk,
        ])
        row = next(row for row in detail.data['rows'] if row['id'] == self.cross_assigned_task.pk)
        self.assertEqual(row['assigned_by_id'], self.assigner.pk)
        self.assertEqual(row['assigned_by_name'], 'Asha Rao')
        self.assertEqual(row['budgetOwner'], 'Asha Rao')
        self.assertEqual(row['hours'], ['3.00', '', '', '', '', '', '1.00'])
        self.assertEqual(detail.data['comments'], self.week_log.comments)
        with CaptureQueriesContext(connection) as other_queries:
            other_detail = self.get_detail(self.other_report)
        self.assertEqual(len(queries), len(other_queries))
        self.assertEqual([row['id'] for row in other_detail.data['rows']], [
            self.other_report_task.pk,
        ])
        self.assertEqual(self.get_detail(week='2026-08-17').data['rows'], [])
        self.assertEqual(self.review(self.manager_task).status_code, status.HTTP_200_OK)

    def test_assigner_keeps_access_to_own_rows_and_cannot_review_other_rows(self):
        self.client.force_authenticate(user=self.assigner)
        detail = self.get_detail()
        self.assertEqual(detail.status_code, status.HTTP_200_OK, detail.data)
        self.assertEqual([row['id'] for row in detail.data['rows']], [self.cross_assigned_task.pk])
        self.assertEqual(self.get_detail(week='2026-08-17').data['rows'], [])
        self.assertEqual(self.review(self.manager_task).status_code, status.HTTP_403_FORBIDDEN)

        entries = Submission.objects.filter(assignId=self.cross_assigned_task, date=date(2026, 8, 3))
        entries.update(status='Draft')
        self.assertEqual(self.review(self.cross_assigned_task).status_code, status.HTTP_200_OK)
        self.assertTrue(entries.filter(status='Accepted', approvedBy=self.assigner).exists())

    def test_unrelated_reviewer_and_mismatched_employee_are_denied(self):
        self.client.force_authenticate(user=self.outsider)
        response = self.get_detail()
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertNotIn('rows', response.data)
        self.assertNotIn('comments', response.data)
        self.assertEqual(self.client.get(self.overview_url, {'weekStart': self.week}).data, [])
        self.assertEqual(self.review(self.cross_assigned_task, rating=0).status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.manager)
        self.assertEqual(
            self.review(self.cross_assigned_task, employee=self.other_report).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertFalse(Submission.objects.filter(approved_status=True).exists())

    @patch('api.views.send_timesheet_rejection_notification')
    def test_manager_can_see_existing_decisions_but_cannot_review_third_party_assignment(self, notify):
        assignment_entries = Submission.objects.filter(assignId=self.cross_assigned_task)
        prior_decision = assignment_entries.get(date=date(2026, 8, 3))
        prior_decision.status = 'Accepted'
        prior_decision.approved_status = True
        prior_decision.approvedBy = self.assigner
        prior_decision.rate = 5
        prior_decision.save()
        self.client.force_authenticate(user=self.manager)
        row = next(row for row in self.get_detail().data['rows'] if row['id'] == self.cross_assigned_task.pk)
        self.assertEqual((row['status'], row['rating'], row['approvedStatus']), ('Accepted', 5, True))
        for action in ('Accepted', 'Rejected'):
            with self.subTest(action=action):
                self.assertEqual(self.review(self.cross_assigned_task, action).status_code, status.HTTP_403_FORBIDDEN)

        prior_decision.refresh_from_db()
        self.assertEqual((prior_decision.approvedBy, prior_decision.rate), (self.assigner, 5))
        self.assertEqual(assignment_entries.filter(status='Submitted').count(), 3)
        self.week_log.refresh_from_db()
        self.assertEqual(self.week_log.timesheet_status, 'Submitted')
        notify.assert_not_called()

    @patch('api.views.send_timesheet_rejection_notification')
    def test_assigner_can_reject_after_review_resumes(self, notify):
        self.client.force_authenticate(user=self.assigner)
        self.week_log.resubmission_requested_at = timezone.now()
        self.week_log.save(update_fields=['resubmission_requested_at'])

        self.assertTrue(self.get_detail().data['review_paused'])
        self.assertEqual(self.review(self.cross_assigned_task, 'Rejected').status_code, status.HTTP_409_CONFLICT)
        notify.assert_not_called()
        self.week_log.resubmission_requested_at = None
        self.week_log.save(update_fields=['resubmission_requested_at'])

        response = self.review(self.cross_assigned_task, 'Rejected')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(Submission.objects.filter(
            assignId=self.cross_assigned_task, status='Rejected', approvedBy=self.assigner,
            approved_status=False, rejection_reason='Please check the hours.',
        ).count(), 2)
        self.week_log.refresh_from_db()
        self.assertEqual(self.week_log.timesheet_status, 'Rejected')
        notify.assert_called_once()

    def test_manager_can_see_unassigned_task_but_cannot_review_it(self):
        task = AssignedTask.objects.create(assign_to=self.employee)
        Submission.objects.create(assignId=task, date=date(2026, 8, 3), hours=3600, status='Submitted')
        self.client.force_authenticate(user=self.manager)
        row = next(row for row in self.get_detail().data['rows'] if row['id'] == task.pk)
        self.assertIsNone(row['assigned_by_id'])
        self.assertEqual(row['assigned_by_name'], '')
        self.assertEqual(self.review(task).status_code, status.HTTP_403_FORBIDDEN)

    def test_raw_submission_endpoint_requires_assigner_for_review_fields(self):
        self.manager.is_staff = True
        self.client.force_authenticate(user=self.manager)
        entry = Submission.objects.get(assignId=self.cross_assigned_task, date=date(2026, 8, 10))
        url = f'/api/submissions/{entry.pk}/'
        for fields in ({'rate': 4}, {'status': 'Accepted'}, {'status': 'Rejected'}, {
            'approved_status': True, 'approvedBy': self.manager.username, 'rejection_reason': 'Reason',
        }):
            with self.subTest(fields=fields):
                self.assertEqual(self.client.patch(url, fields, format='json').status_code, status.HTTP_403_FORBIDDEN)
        create = {'assignId': self.cross_assigned_task.pk, 'date': '2026-08-11', 'hours': 3600, 'approvedBy': None}
        self.assertEqual(self.client.post('/api/submissions/', {**create, 'rate': 4}, format='json').status_code,
                         status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.patch(url, {'hours': 3600}, format='json').status_code, status.HTTP_200_OK)

        self.assigner.is_staff = True
        self.client.force_authenticate(user=self.assigner)
        result = self.client.patch(url, {'rate': 4}, format='json')
        self.assertEqual(result.status_code, status.HTTP_200_OK, result.data)
        result = self.client.patch(url, {'assignId': self.manager_task.pk, 'date': '2026-08-10'}, format='json')
        self.assertEqual(result.status_code, status.HTTP_403_FORBIDDEN, result.data)
        entry.refresh_from_db()
        self.assertEqual((entry.assignId, entry.hours, entry.rate, entry.status), (
            self.cross_assigned_task, 3600, 4, 'Submitted',
        ))

    def test_draft_and_submit_reject_non_assigner_rating(self):
        self.employee.is_staff = True
        self.client.force_authenticate(user=self.employee)
        payload = {'week_start': '2026-08-10', 'entries': [
            {'assignId': self.cross_assigned_task.pk, 'date': '2026-08-10', 'hours': 3600, 'rate': 4},
        ]}
        for action in ('save-draft', 'submit'):
            with self.subTest(action=action):
                result = self.client.post(f'/api/timesheet-entries/{action}/', payload, format='json')
                self.assertEqual(result.status_code, status.HTTP_403_FORBIDDEN, result.data)
        payload['entries'][0]['rate'] = 0
        result = self.client.post('/api/timesheet-entries/save-draft/', payload, format='json')
        self.assertEqual(result.status_code, status.HTTP_200_OK, result.data)


class TimesheetEntryAPITests(APITestCase):
    def setUp(self):
        mail_patch = patch('api.services.timesheet_notifications.send_mail')
        self.send_mail = mail_patch.start()
        self.addCleanup(mail_patch.stop)
        self.user = User.objects.create_user(username='timesheet_user', email='timesheet@example.com', password='Pass123!')
        self.manager = User.objects.create_user(username='manager_user', email='manager@example.com', password='Pass123!')
        self.client.force_authenticate(user=self.user)

        self.project = Project.objects.create(code='pr1', quotation_id=1, description='Q-001')
        self.milestone = Milestone.objects.create(project=self.project, name='mile1')
        self.task = Task.objects.create(project=self.project, name='task1', milestone=self.milestone)
        self.assigned_task = AssignedTask.objects.create(
            assign_by=self.manager,
            assign_to=self.user,
            project_obj=self.project,
            task_obj=self.task,
            milestone_obj=self.milestone,
        )
        Submission.objects.create(assignId=self.assigned_task, date=date(2026, 8, 3), hours=14400)
        Submission.objects.create(assignId=self.assigned_task, date=date(2026, 8, 4), hours=18000)

    def test_timesheet_entries_endpoint_returns_nested_project_data(self):
        response = self.client.get('/api/timesheet-entries/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]['code'], 'pr1')
        self.assertEqual(response.data[0]['milestones'][0]['name'], 'mile1')
        self.assertEqual(response.data[0]['milestones'][0]['assigned_tasks'][0]['assign_id'], self.assigned_task.id)
        self.assertEqual(response.data[0]['milestones'][0]['assigned_tasks'][0]['name'], 'task1')
        self.assertEqual(response.data[0]['milestones'][0]['assigned_tasks'][0]['entries']['2026-08-03'], '4.00')
        self.assertEqual(response.data[0]['milestones'][0]['assigned_tasks'][0]['entries']['2026-08-04'], '5.00')

    def test_timesheet_entries_endpoint_always_includes_others_project(self):
        other_user = User.objects.create_user(username='other_user', email='other@example.com', password='Pass123!')
        self.client.force_authenticate(user=other_user)

        others_project = Project.objects.create(code='Others', description='Non project activities')
        others_milestone = Milestone.objects.create(project=others_project, name='General')
        Task.objects.create(project=others_project, name='Leave', milestone=others_milestone)

        response = self.client.get('/api/timesheet-entries/?week_start=2026-08-03')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]['code'], 'Others')
        self.assertEqual(response.data[0]['milestones'][0]['assigned_tasks'][0]['name'], 'Leave')
        self.assertTrue(
            AssignedTask.objects.filter(
                assign_to=other_user,
                project_obj=others_project,
                task_obj__name='Leave',
            ).exists()
        )

    def test_email_failure_rolls_back_submission_and_confirm_skips_email(self):
        self.send_mail.side_effect = TimeoutError
        url = '/api/timesheet-entries/submit/'
        payload = {
            'week_start': '2026-08-03',
            'entries': [
                {'assignId': self.assigned_task.id, 'date': '2026-08-03', 'hours': 28800},
                {'assignId': self.assigned_task.id, 'date': '2026-08-04', 'hours': 28800},
                {'assignId': self.assigned_task.id, 'date': '2026-08-05', 'hours': 28800},
                {'assignId': self.assigned_task.id, 'date': '2026-08-06', 'hours': 28800},
                {'assignId': self.assigned_task.id, 'date': '2026-08-07', 'hours': 28800},
            ],
        }

        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT, response.data)
        self.assertFalse(TimesheetWeekLog.objects.filter(uid=self.user).exists())
        self.assertEqual(Submission.objects.get(assignId=self.assigned_task, date=date(2026, 8, 3)).hours, 14400)

        response = self.client.post(
            url, payload, format='json', HTTP_X_SKIP_EMAIL_NOTIFICATION='true'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertTrue(TimesheetWeekLog.objects.filter(uid=self.user, timesheet_status='Submitted').exists())
        self.send_mail.assert_called_once()

    def test_email_failure_rolls_back_unlock_request_and_confirm_skips_email(self):
        UserProfile.objects.update_or_create(user=self.user, defaults={'reporting_to': self.manager})
        self.send_mail.side_effect = TimeoutError
        url = '/api/timesheet-week-logs/request-unlock/'
        payload = {'week_start': '2026-08-03', 'unlock_reason': 'Missed Friday entry'}

        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT, response.data)
        self.assertFalse(TimesheetWeekLog.objects.filter(uid=self.user).exists())

        response = self.client.post(
            url, payload, format='json', HTTP_X_SKIP_EMAIL_NOTIFICATION='true'
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertTrue(TimesheetWeekLog.objects.filter(uid=self.user, timesheet_status='Requested').exists())
        self.send_mail.assert_called_once()

    def test_email_failure_rolls_back_unlock_decision_and_confirm_skips_email(self):
        week_log = TimesheetWeekLog.objects.create(
            uid=self.user, weekyear=2026, weeknumber=32, timesheet_status='Requested',
        )
        self.client.force_authenticate(user=self.manager)
        self.send_mail.side_effect = TimeoutError
        url = f'/api/timesheet-week-logs/{week_log.pk}/'
        payload = {'timesheet_status': 'Unlocked'}

        response = self.client.patch(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT, response.data)
        week_log.refresh_from_db()
        self.assertEqual(week_log.timesheet_status, 'Requested')

        response = self.client.patch(
            url, payload, format='json', HTTP_X_SKIP_EMAIL_NOTIFICATION='true'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        week_log.refresh_from_db()
        self.assertEqual(week_log.timesheet_status, 'Unlocked')
        self.send_mail.assert_called_once()

    def test_email_failure_rolls_back_rejection_and_confirm_skips_email(self):
        self.client.force_authenticate(user=self.manager)
        self.send_mail.side_effect = TimeoutError
        url = '/api/approval-detail-data/'
        payload = {
            'weekStart': '2026-08-03',
            'employeeId': self.user.pk,
            'assignId': self.assigned_task.pk,
            'action': 'Rejected',
            'rating': 1,
            'comments': 'Please correct the hours.',
        }

        response = self.client.patch(url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT, response.data)
        submissions = Submission.objects.filter(assignId=self.assigned_task)
        self.assertFalse(submissions.filter(status='Rejected').exists())

        response = self.client.patch(
            url, payload, format='json', HTTP_X_SKIP_EMAIL_NOTIFICATION='true'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(submissions.filter(status='Rejected').count(), 2)
        self.send_mail.assert_called_once()

    def test_submit_endpoint_saves_entries_and_weekly_status(self):
        response = self.client.post(
            '/api/timesheet-entries/submit/',
            {
                'week_start': '2026-08-03',
                'comments': 'Ready for approval',
                'entries': [
                    {
                        'assignId': self.assigned_task.id,
                        'date': '2026-08-03',
                        'hours': 28800,
                    },
                    {
                        'assignId': self.assigned_task.id,
                        'date': '2026-08-05',
                        'hours': 25200,
                    },
                    {
                        'assignId': self.assigned_task.id,
                        'date': '2026-08-06',
                        'hours': 46800,
                    },
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            Submission.objects.filter(
                assignId=self.assigned_task,
                date=date(2026, 8, 3),
                hours=28800,
                status='Submitted',
                approvedBy=self.manager,
            ).exists()
        )
        self.assertTrue(
            TimesheetWeekLog.objects.filter(
                uid=self.user,
                timesheet_status='Submitted',
                weeknumber=32,
                weekyear=2026,
                comments='Ready for approval',
                submission_status=True,
            ).exists()
        )

    def test_resubmit_preserves_only_unchanged_accepted_entries(self):
        second_task = Task.objects.create(
            project=self.project,
            name='task2',
            milestone=self.milestone,
        )
        third_task = Task.objects.create(
            project=self.project,
            name='task3',
            milestone=self.milestone,
        )
        fourth_task = Task.objects.create(
            project=self.project,
            name='task4',
            milestone=self.milestone,
        )
        second_assigned_task = AssignedTask.objects.create(
            assign_by=self.manager,
            assign_to=self.user,
            project_obj=self.project,
            task_obj=second_task,
            milestone_obj=self.milestone,
        )
        third_assigned_task = AssignedTask.objects.create(
            assign_by=self.manager,
            assign_to=self.user,
            project_obj=self.project,
            task_obj=third_task,
            milestone_obj=self.milestone,
        )
        fourth_assigned_task = AssignedTask.objects.create(
            assign_by=self.manager,
            assign_to=self.user,
            project_obj=self.project,
            task_obj=fourth_task,
            milestone_obj=self.milestone,
        )

        Submission.objects.filter(assignId=self.assigned_task).delete()
        accepted_unchanged = Submission.objects.create(
            assignId=self.assigned_task,
            date=date(2026, 8, 3),
            hours=48600,
            rate=5,
            status='Accepted',
            approvedBy=self.manager,
            approved_status=True,
        )
        accepted_changed = Submission.objects.create(
            assignId=second_assigned_task,
            date=date(2026, 8, 4),
            hours=36000,
            rate=4,
            status='Accepted',
            approvedBy=self.manager,
            approved_status=True,
        )
        rejected_entry = Submission.objects.create(
            assignId=third_assigned_task,
            date=date(2026, 8, 5),
            hours=48600,
            rate=0,
            status='Rejected',
            approvedBy=self.manager,
            approved_status=False,
            rejection_reason='Need correction',
        )

        response = self.client.post(
            '/api/timesheet-entries/submit/',
            {
                'week_start': '2026-08-03',
                'entries': [
                    {
                        'assignId': self.assigned_task.id,
                        'date': '2026-08-03',
                        'hours': 48600,
                    },
                    {
                        'assignId': second_assigned_task.id,
                        'date': '2026-08-04',
                        'hours': 46800,
                    },
                    {
                        'assignId': third_assigned_task.id,
                        'date': '2026-08-05',
                        'hours': 48600,
                    },
                    {
                        'assignId': fourth_assigned_task.id,
                        'date': '2026-08-06',
                        'hours': 50400,
                    },
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        accepted_unchanged.refresh_from_db()
        accepted_changed.refresh_from_db()
        rejected_entry.refresh_from_db()
        new_entry = Submission.objects.get(
            assignId=fourth_assigned_task,
            date=date(2026, 8, 6),
        )

        self.assertEqual(accepted_unchanged.status, 'Accepted')
        self.assertTrue(accepted_unchanged.approved_status)
        self.assertEqual(accepted_unchanged.rate, 5)

        self.assertEqual(accepted_changed.status, 'Submitted')
        self.assertFalse(accepted_changed.approved_status)
        self.assertEqual(accepted_changed.hours, 46800)

        self.assertEqual(rejected_entry.status, 'Submitted')
        self.assertIsNone(rejected_entry.rejection_reason)

        self.assertEqual(new_entry.status, 'Submitted')
        self.assertFalse(new_entry.approved_status)
        timesheet_status = TimesheetWeekLog.objects.get(
            uid=self.user,
            weeknumber=32,
            weekyear=2026,
        )
        self.assertEqual(timesheet_status.timesheet_status, 'Submitted')
        self.assertFalse(timesheet_status.action_status)

    def test_sync_timesheet_status_uses_submission_status_precedence(self):
        TimesheetWeekLog.objects.create(
            uid=self.user,
            timesheet_status='Submitted',
            weeknumber=32,
            weekyear=2026,
            submission_status=True,
        )
        Submission.objects.filter(assignId=self.assigned_task).delete()
        Submission.objects.create(
            assignId=self.assigned_task,
            date=date(2026, 8, 3),
            hours=28800,
            status='Accepted',
            approved_status=True,
        )
        Submission.objects.create(
            assignId=self.assigned_task,
            date=date(2026, 8, 4),
            hours=18000,
            status='Rejected',
            approved_status=False,
        )

        _sync_timesheet_status(self.user, date(2026, 8, 3))
        timesheet_status = TimesheetWeekLog.objects.get(uid=self.user, weeknumber=32, weekyear=2026)
        self.assertEqual(timesheet_status.timesheet_status, 'Rejected')

        Submission.objects.filter(status='Rejected').update(
            status='Submitted',
            approved_status=False,
        )
        _sync_timesheet_status(self.user, date(2026, 8, 3))
        timesheet_status.refresh_from_db()
        self.assertEqual(timesheet_status.timesheet_status, 'Submitted')

        Submission.objects.all().update(
            status='Accepted',
            approved_status=True,
        )
        _sync_timesheet_status(self.user, date(2026, 8, 3))
        timesheet_status.refresh_from_db()
        self.assertEqual(timesheet_status.timesheet_status, 'Accepted')

    def test_submit_endpoint_rejects_daily_total_above_fourteen_hours(self):
        second_task = Task.objects.create(
            project=self.project,
            name='task2',
            milestone=self.milestone,
        )
        second_assigned_task = AssignedTask.objects.create(
            assign_by=self.manager,
            assign_to=self.user,
            project_obj=self.project,
            task_obj=second_task,
            milestone_obj=self.milestone,
        )

        response = self.client.post(
            '/api/timesheet-entries/submit/',
            {
                'week_start': '2026-08-03',
                'entries': [
                    {
                        'assignId': self.assigned_task.id,
                        'date': '2026-08-05',
                        'hours': 50400,
                    },
                    {
                        'assignId': second_assigned_task.id,
                        'date': '2026-08-05',
                        'hours': 25260,
                    },
                    {
                        'assignId': self.assigned_task.id,
                        'date': '2026-08-06',
                        'hours': 50400,
                    },
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            Submission.objects.filter(
                assignId=second_assigned_task,
                date=date(2026, 8, 5),
            ).exists()
        )

    def test_submit_endpoint_rejects_week_total_below_estimated_hours(self):
        response = self.client.post(
            '/api/timesheet-entries/submit/',
            {
                'week_start': '2026-08-03',
                'entries': [
                    {
                        'assignId': self.assigned_task.id,
                        'date': '2026-08-05',
                        'hours': 1800,
                    },
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            Submission.objects.filter(assignId=self.assigned_task, date=date(2026, 8, 5)).exists()
        )

    def test_save_draft_accepts_seconds_for_minutes(self):
        response = self.client.post(
            '/api/timesheet-entries/save-draft/',
            {
                'entries': [
                    {
                        'assignId': self.assigned_task.id,
                        'date': '2026-08-05',
                        'hours': 1800,
                    },
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            Submission.objects.filter(
                assignId=self.assigned_task,
                date=date(2026, 8, 5),
                hours=1800,
                status='Draft',
            ).exists()
        )

    def test_save_draft_requires_budget_owner_for_positive_hours(self):
        self.assigned_task.assign_by = None
        self.assigned_task.save(update_fields=['assign_by'])

        response = self.client.post(
            '/api/timesheet-entries/save-draft/',
            {
                'entries': [
                    {
                        'assignId': self.assigned_task.id,
                        'date': '2026-08-03',
                        'hours': 8,
                    },
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('Budget owner is required', str(response.data))

    def test_current_timesheet_status_endpoint_returns_week_status(self):
        TimesheetWeekLog.objects.create(
            uid=self.user,
            timesheet_status='Submitted',
            weeknumber=32,
            weekyear=2026,
            submission_status=True,
            comments='Already submitted',
        )

        response = self.client.get('/api/timesheet-week-logs/current/?week_start=2026-08-03')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['timesheet_status'], 'Submitted')
        self.assertEqual(response.data['weeknumber'], 32)
        self.assertEqual(response.data['weekyear'], 2026)
        self.assertEqual(response.data['comments'], 'Already submitted')

    def test_timesheet_status_logs_returns_employee_week_data(self):
        TimesheetWeekLog.objects.create(
            uid=self.user,
            timesheet_status='Submitted',
            weeknumber=32,
            weekyear=2026,
            submission_status=True,
        )

        response = self.client.get(
            f'/api/timesheet-week-logs/logs/?employee_id={self.user.id}&week=32&year=2026'
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['week_columns'][0]['key'], '2026-W32')
        self.assertEqual(len(response.data['results']), 1)

        employee_row = response.data['results'][0]
        week_data = employee_row['weeks']['2026-W32']

        self.assertEqual(employee_row['employee_id'], self.user.id)
        self.assertEqual(week_data['weeknumber'], 32)
        self.assertEqual(week_data['weekyear'], 2026)
        self.assertEqual(week_data['timesheet_status'], 'Submitted')
        self.assertEqual(week_data['submission_timing'], 'OnTime')
        self.assertEqual(week_data['total_hours'], 9.0)

    def test_timesheet_status_logs_includes_not_submitted_weeks(self):
        response = self.client.get(
            f'/api/timesheet-week-logs/logs/?employee_id={self.user.id}&week=33&year=2026'
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data['results']), 1)

        week_data = response.data['results'][0]['weeks']['2026-W33']
        self.assertEqual(week_data['timesheet_status'], 'Not Submitted')
        self.assertEqual(week_data['submission_timing'], 'Not Submitted')
        self.assertFalse(week_data['submission_status'])
        self.assertIsNone(week_data['submitted_at'])

    def test_timesheet_status_logs_exclude_configured_roles(self):
        ceo_role = Role.objects.create(name='CEO')
        UserProfile.objects.create(user=self.user, role=ceo_role)

        with self.settings(TIMESHEET_EXCLUDED_ROLE_NAMES=['CEO']):
            response = self.client.get(
                f'/api/timesheet-week-logs/logs/?employee_id={self.user.id}&week=33&year=2026'
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['results'], [])

    def test_timesheet_status_logs_marks_unlocked_or_requested_as_not_submitted(self):
        for status_label in ['Unlocked', 'Requested']:
            with self.subTest(status_label=status_label):
                TimesheetWeekLog.objects.filter(uid=self.user, weeknumber=33, weekyear=2026).delete()
                TimesheetWeekLog.objects.create(
                    uid=self.user,
                    timesheet_status=status_label,
                    weeknumber=33,
                    weekyear=2026,
                    submission_status=False,
                )

                response = self.client.get(
                    f'/api/timesheet-week-logs/logs/?employee_id={self.user.id}&week=33&year=2026'
                )

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                week_data = response.data['results'][0]['weeks']['2026-W33']
                self.assertEqual(week_data['timesheet_status'], status_label)
                self.assertEqual(week_data['submission_timing'], 'Not Submitted')
                self.assertFalse(week_data['submission_status'])

    def test_timesheet_status_logs_marks_unsubmitted_final_status_as_delayed(self):
        TimesheetWeekLog.objects.create(
            uid=self.user,
            timesheet_status='Submitted',
            weeknumber=33,
            weekyear=2026,
            submission_status=False,
        )

        response = self.client.get(
            f'/api/timesheet-week-logs/logs/?employee_id={self.user.id}&week=33&year=2026'
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        week_data = response.data['results'][0]['weeks']['2026-W33']
        self.assertEqual(week_data['timesheet_status'], 'Submitted')
        self.assertEqual(week_data['submission_timing'], 'Delayed')
        self.assertFalse(week_data['submission_status'])

    def test_timesheet_status_logs_marks_pre_joining_weeks_as_not_applicable(self):
        self.user.date_joined = timezone.make_aware(datetime(2026, 8, 20, 9, 0))
        self.user.save(update_fields=['date_joined'])

        response = self.client.get(
            f'/api/timesheet-week-logs/logs/?employee_id={self.user.id}&week=33&year=2026'
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        week_data = response.data['results'][0]['weeks']['2026-W33']
        self.assertEqual(week_data['timesheet_status'], 'Not Applicable')
        self.assertEqual(week_data['submission_timing'], 'Not Applicable')
        self.assertFalse(week_data['submission_status'])
        self.assertIsNone(week_data['submitted_at'])

    def test_timesheet_status_logs_defaults_to_last_four_weeks(self):
        response = self.client.get(f'/api/timesheet-week-logs/logs/?employee_id={self.user.id}')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertLessEqual(len(response.data['week_columns']), 4)
        self.assertEqual(len(response.data['results']), 1)

    def test_timesheet_reviewer_logs_marks_not_submitted_as_not_applicable(self):
        response = self.client.get(
            f'/api/timesheet-week-logs/reviewer-logs/?employee_id={self.user.id}&week=33&year=2026'
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        week_data = response.data['results'][0]['weeks']['2026-W33']
        self.assertEqual(week_data['review_status'], 'N/A')
        self.assertFalse(week_data['submitted'])
        self.assertEqual(week_data['approvers'], [])

    def test_timesheet_reviewer_logs_returns_partial_approver_details(self):
        second_manager = User.objects.create_user(
            username='second_manager',
            email='second-manager@example.com',
            password='Pass123!',
        )
        second_task = Task.objects.create(
            project=self.project,
            name='task2',
            milestone=self.milestone,
        )
        second_assigned_task = AssignedTask.objects.create(
            assign_by=second_manager,
            assign_to=self.user,
            project_obj=self.project,
            task_obj=second_task,
            milestone_obj=self.milestone,
        )
        TimesheetWeekLog.objects.create(
            uid=self.user,
            timesheet_status='Submitted',
            weeknumber=32,
            weekyear=2026,
            submission_status=True,
        )
        Submission.objects.create(
            assignId=self.assigned_task,
            date=date(2026, 8, 5),
            hours=28800,
            status='Accepted',
        )
        Submission.objects.create(
            assignId=second_assigned_task,
            date=date(2026, 8, 5),
            hours=28800,
            status='Submitted',
        )

        response = self.client.get(
            f'/api/timesheet-week-logs/reviewer-logs/?employee_id={self.user.id}&week=32&year=2026'
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        week_data = response.data['results'][0]['weeks']['2026-W32']
        self.assertEqual(week_data['review_status'], 'Partially Approved')
        self.assertEqual(week_data['total_approvers'], 2)
        self.assertEqual(week_data['completed_approvers'], 1)
        self.assertEqual(week_data['pending_approvers'], 1)
        self.assertEqual(
            {approver['status'] for approver in week_data['approvers']},
            {'Accepted', 'Pending'},
        )

    def test_timesheet_reviewer_logs_marks_all_accepted_as_ontime(self):
        TimesheetWeekLog.objects.create(
            uid=self.user,
            timesheet_status='Submitted',
            weeknumber=32,
            weekyear=2026,
            submission_status=True,
        )
        Submission.objects.create(
            assignId=self.assigned_task,
            date=date(2026, 8, 5),
            hours=28800,
            status='Accepted',
        )

        response = self.client.get(
            f'/api/timesheet-week-logs/reviewer-logs/?employee_id={self.user.id}&week=32&year=2026'
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        week_data = response.data['results'][0]['weeks']['2026-W32']
        self.assertEqual(week_data['review_status'], 'OnTime')
        self.assertEqual(week_data['completed_approvers'], 1)
        self.assertEqual(week_data['pending_approvers'], 0)

    def test_request_unlock_creates_weekly_requested_status(self):
        response = self.client.post(
            '/api/timesheet-week-logs/request-unlock/',
            {
                'week_start': '2026-08-03',
                'unlock_reason': 'Missed Friday entry',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            TimesheetWeekLog.objects.filter(
                uid=self.user,
                timesheet_status='Requested',
                weeknumber=32,
                weekyear=2026,
                unlock_reason='Missed Friday entry',
            ).exists()
        )

    def test_request_unlock_rejects_submitted_week(self):
        TimesheetWeekLog.objects.create(
            uid=self.user,
            timesheet_status='Submitted',
            weeknumber=32,
            weekyear=2026,
            submission_status=True,
        )

        response = self.client.post(
            '/api/timesheet-week-logs/request-unlock/',
            {
                'week_start': '2026-08-03',
                'unlock_reason': 'Need update',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_submitted_week_requires_resubmission_approval_to_edit_and_submit(self):
        UserProfile.objects.update_or_create(user=self.user, defaults={'reporting_to': self.manager})
        week_log = TimesheetWeekLog.objects.create(
            uid=self.user, weekyear=2026, weeknumber=32, timesheet_status='Submitted',
        )
        TimesheetWeekLog.objects.create(
            uid=self.user, weekyear=2026, weeknumber=33, timesheet_status='Submitted',
        )
        entries = [
            {'assignId': self.assigned_task.id, 'date': f'2026-08-0{day}', 'hours': 28800}
            for day in range(3, 8)
        ]
        submit = {'week_start': '2026-08-03', 'entries': entries}
        draft_url = '/api/timesheet-entries/save-draft/'
        submit_url = '/api/timesheet-entries/submit/'
        current_url = '/api/timesheet-week-logs/current/?week_start=2026-08-03'
        request_url = '/api/timesheet-week-logs/request-resubmission/'
        decision_url = f'/api/timesheet-week-logs/{week_log.pk}/decide-resubmission/'

        response = self.client.post(submit_url, submit, format='json')
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT, response.data)
        response = self.client.post(request_url, {'week_start': '2026-08-03', 'unlock_reason': '  Correct Monday  '})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        request_data = response.data['timesheet_status']
        self.assertEqual(request_data['unlock_reason'], 'Correct Monday')
        self.assertEqual(request_data['timesheet_status'], 'Submitted')
        requested_at = request_data['resubmission_requested_at']
        self.assertEqual(self.client.get(current_url).data['resubmission_requested_at'], requested_at)

        for url, payload in [(draft_url, {'entries': entries}), (submit_url, submit)]:
            response = self.client.post(url, payload, format='json')
            self.assertEqual(response.status_code, status.HTTP_409_CONFLICT, response.data)
        self.assertEqual(Submission.objects.get(assignId=self.assigned_task, date=date(2026, 8, 3)).hours, 14400)
        decision = {'decision': 'approve', 'requested_at': requested_at}
        self.assertEqual(self.client.patch(decision_url, decision).status_code, status.HTTP_404_NOT_FOUND)

        self.client.force_authenticate(user=self.manager)
        queue_url = '/api/timesheet-week-logs/?pending_unlocks=true&weekStart=2026-08-03'
        self.assertEqual([row['id'] for row in self.client.get(queue_url).data], [week_log.pk])
        review_url = '/api/approval-detail-data/'
        self.assertTrue(self.client.get(review_url, {
            'weekStart': '2026-08-03', 'employeeId': self.user.pk,
        }).data['review_paused'])
        review = {
            'weekStart': '2026-08-03', 'employeeId': self.user.pk, 'assignId': self.assigned_task.pk,
            'action': 'Accepted', 'rating': 5,
        }
        self.assertEqual(self.client.patch(review_url, review).status_code, status.HTTP_409_CONFLICT)
        response = self.client.patch(f'/api/timesheet-week-logs/{week_log.pk}/', {'timesheet_status': 'Unlocked'})
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        response = self.client.patch(decision_url, decision)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data['timesheet_status'], 'Unlocked')
        self.assertFalse(self.client.get(queue_url).data)
        self.assertEqual(self.client.patch(decision_url, decision).status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(self.client.patch(review_url, review).status_code, status.HTTP_409_CONFLICT)

        self.client.force_authenticate(user=self.user)
        self.assertIsNone(self.client.get(current_url).data['resubmission_requested_at'])
        adjacent = {'entries': [dict(entries[0], date='2026-08-10')]}
        self.assertEqual(self.client.post(draft_url, adjacent, format='json').status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(self.client.post(draft_url, {'entries': entries}, format='json').status_code, status.HTTP_200_OK)
        response = self.client.post(submit_url, submit, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data['timesheet_status']['timesheet_status'], 'Submitted')
        self.assertEqual(self.client.post(submit_url, submit, format='json').status_code, status.HTTP_409_CONFLICT)

    def test_rejected_resubmission_preserves_accepted_status_and_allows_new_request(self):
        admin = User.objects.create_user(username='resubmission_admin')
        UserProfile.objects.update_or_create(user=admin, defaults={
            'role': Role.objects.create(name='SuperAdmin'),
        })
        week_log = TimesheetWeekLog.objects.create(
            uid=self.user, weekyear=2026, weeknumber=32, timesheet_status='Accepted',
            comments='Original submission', action_status=True, submission_status=True,
        )
        request_url = '/api/timesheet-week-logs/request-resubmission/'
        decision_url = f'/api/timesheet-week-logs/{week_log.pk}/decide-resubmission/'
        request_data = {'week_start': '2026-08-03', 'unlock_reason': 'Change an accepted entry'}
        self.assertEqual(self.client.post(request_url, {
            **request_data, 'week_start': '2026-08-10',
        }).status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(self.client.post(request_url, {
            **request_data, 'unlock_reason': '   ',
        }).status_code, status.HTTP_400_BAD_REQUEST)
        response = self.client.post(request_url, request_data)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        requested_at = response.data['timesheet_status']['resubmission_requested_at']
        self.assertEqual(self.client.post(request_url, request_data).status_code, status.HTTP_409_CONFLICT)

        # The entry's budget owner is not the employee's reporting manager.
        self.client.force_authenticate(user=self.manager)
        reject = {'decision': 'reject', 'requested_at': requested_at, 'comments': 'Please confirm the change.'}
        self.assertEqual(self.client.patch(decision_url, reject).status_code, status.HTTP_404_NOT_FOUND)
        self.assertFalse(self.client.get('/api/timesheet-week-logs/?pending_unlocks=true').data)
        self.client.force_authenticate(user=admin)
        self.assertEqual(self.client.patch(decision_url, {
            **reject, 'comments': '',
        }).status_code, status.HTTP_400_BAD_REQUEST)
        response = self.client.patch(decision_url, reject)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        week_log.refresh_from_db()
        self.assertEqual(week_log.timesheet_status, 'Accepted')
        self.assertTrue(week_log.action_status)
        self.assertTrue(week_log.submission_status)
        self.assertEqual(week_log.comments, 'Original submission')
        self.assertIsNone(week_log.resubmission_requested_at)

        self.client.force_authenticate(user=self.user)
        response = self.client.post(request_url, request_data)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.client.force_authenticate(user=admin)
        self.assertEqual(self.client.patch(decision_url, reject).status_code, status.HTTP_409_CONFLICT)
        response = self.client.patch(decision_url, {
            'decision': 'approve', 'requested_at': response.data['timesheet_status']['resubmission_requested_at'],
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def test_resubmission_email_failure_keeps_previous_state_until_confirmed(self):
        UserProfile.objects.update_or_create(user=self.user, defaults={'reporting_to': self.manager})
        week_log = TimesheetWeekLog.objects.create(
            uid=self.user, weekyear=2026, weeknumber=32, timesheet_status='Accepted',
        )
        self.send_mail.side_effect = TimeoutError
        request_url = '/api/timesheet-week-logs/request-resubmission/'
        payload = {'week_start': '2026-08-03', 'unlock_reason': 'Correct hours'}
        response = self.client.post(request_url, payload)
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT, response.data)
        self.assertEqual(response.data['code'], 'notification_confirmation_required')
        week_log.refresh_from_db()
        self.assertIsNone(week_log.resubmission_requested_at)

        response = self.client.post(request_url, payload, HTTP_X_SKIP_EMAIL_NOTIFICATION='true')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        decision = {
            'decision': 'approve', 'requested_at': response.data['timesheet_status']['resubmission_requested_at'],
        }
        decision_url = f'/api/timesheet-week-logs/{week_log.pk}/decide-resubmission/'
        self.client.force_authenticate(user=self.manager)
        response = self.client.patch(decision_url, decision)
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT, response.data)
        self.assertEqual(response.data['code'], 'notification_confirmation_required')
        week_log.refresh_from_db()
        self.assertEqual(week_log.timesheet_status, 'Accepted')
        self.assertIsNotNone(week_log.resubmission_requested_at)
        response = self.client.patch(decision_url, decision, HTTP_X_SKIP_EMAIL_NOTIFICATION='true')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data['timesheet_status'], 'Unlocked')

    def test_ticket_options_excludes_open_and_closed_tickets(self):
        department = Group.objects.create(name='Support')
        Ticket.objects.create(
            creator=self.user,
            assigned_to=self.user,
            task='Accepted ticket task',
            description='Accepted ticket description',
            department=department,
            current_status='accepted',
        )
        Ticket.objects.create(
            creator=self.user,
            assigned_to=self.user,
            task='Open ticket task',
            description='Open ticket description',
            department=department,
            current_status='open',
        )
        Ticket.objects.create(
            creator=self.user,
            assigned_to=self.user,
            task='Closed ticket task',
            description='Closed ticket description',
            department=department,
            current_status='closed',
        )

        response = self.client.get('/api/timesheet-entries/ticket-options/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]['task'], 'Accepted ticket task')

    def test_assign_tickets_creates_project_and_user_assignment_without_task(self):
        department = Group.objects.create(name='Support')
        ticket = Ticket.objects.create(
            creator=self.user,
            assigned_to=self.user,
            task='Ticket implementation',
            description='Ticket details',
            department=department,
            current_status='accepted',
        )

        response = self.client.post(
            '/api/timesheet-entries/assign-tickets/',
            {'ticket_ids': [ticket.id]},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        project = Project.objects.get(code=ticket.number)
        self.assertEqual(project.description, 'Ticket implementation')
        self.assertTrue(
            AssignedTask.objects.filter(
                assign_to=self.user,
                project_obj=project,
                task_obj__isnull=True,
                milestone_obj__isnull=True,
            ).exists()
        )

        entries_response = self.client.get('/api/timesheet-entries/?week_start=2026-08-03')
        ticket_project = next(
            project_data for project_data in entries_response.data if project_data['code'] == ticket.number
        )
        self.assertEqual(ticket_project['milestones'][0]['name'], 'General')
        self.assertEqual(ticket_project['milestones'][0]['assigned_tasks'][0]['name'], 'Ticket implementation')

    def test_approval_action_allows_others_project_without_rating(self):
        others_project = Project.objects.create(code='Others', description='Non project activities')
        others_milestone = Milestone.objects.create(project=others_project, name='General')
        others_task = Task.objects.create(project=others_project, name='Leave', milestone=others_milestone)
        others_assigned_task = AssignedTask.objects.create(
            assign_by=self.manager,
            assign_to=self.user,
            project_obj=others_project,
            task_obj=others_task,
            milestone_obj=others_milestone,
        )
        Submission.objects.create(
            assignId=others_assigned_task,
            date=date(2026, 8, 3),
            hours=28800,
            status='Submitted',
        )
        self.client.force_authenticate(user=self.manager)

        response = self.client.patch(
            '/api/approval-detail-data/',
            {
                'weekStart': '2026-08-03',
                'employeeId': self.user.id,
                'assignId': others_assigned_task.id,
                'action': 'Rejected',
                'rating': 0,
                'comments': 'Leave is not approved for this week.',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            Submission.objects.filter(
                assignId=others_assigned_task,
                status='Rejected',
                rate=0,
                rejection_reason='Leave is not approved for this week.',
            ).exists()
        )
