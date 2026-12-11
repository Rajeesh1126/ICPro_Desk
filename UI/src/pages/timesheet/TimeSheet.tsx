import * as React from "react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Box, Tab, Tabs } from "@mui/material";
import AssignmentIcon from "@mui/icons-material/Assignment";
import AssignmentOutlinedIcon from "@mui/icons-material/AssignmentOutlined";
import FactCheckIcon from "@mui/icons-material/FactCheck";
import FactCheckOutlinedIcon from "@mui/icons-material/FactCheckOutlined";
import dayjs, { Dayjs } from "dayjs";
import isoWeek from "dayjs/plugin/isoWeek";
import api from "@/api/axios";
import { apiQueryKey, useApiQuery } from "@/api/useApiQuery";
import { queryClient } from "@/api/queryClient";
import { showNotification } from "@/api/notificationService";
import TimeSheetPreviewModal, { type TimeSheetDay } from "@/components/timesheet/TimeSheetPreviewModal";
import {
  pageFill,
  tabPanelContent,
  tabs,
  tabsContainer,
  timesheetHeaderWeekSx,
  flexFillHeightSx,
} from "@/styles/common";
import Approval from "@/pages/timesheet/Approval";
import Submission, {
  type BudgetOwnerValidation,
  type DailyHoursValidation,
  type TimesheetSubmitEntry,
} from "@/pages/timesheet/Submission";
import type { WeeklyTimesheetLog } from "@/pages/timesheet/submission/timesheetMath";
import {
  getPreviewBlocker,
  getSubmitBlocker,
  getTimesheetActionState,
  LOCKED_ACTION_MESSAGE,
} from "@/pages/timesheet/sheet/timesheetStatus";
import { useUnsavedNavigationGuard } from "@/pages/timesheet/sheet/useUnsavedNavigationGuard";
import WeekSelector from "@/pages/timesheet/sheet/WeekSelector";
import TimesheetActionsMenu, { type AddWorkKind, type WeekTaskKind } from "@/pages/timesheet/sheet/TimesheetActionsMenu";
import AddWorkDialogs from "@/pages/timesheet/sheet/AddWorkDialogs";
import WeekTaskDialogs from "@/pages/timesheet/sheet/WeekTaskDialogs";
import { getStoredPermissions } from "@/utils/permissions";
import PageHeader from "@/components/common/PageHeader";
import { TabContent } from "@/animations/MotionPrimitives";

dayjs.extend(isoWeek);

function TabPanel({ children, value, index }: { children?: React.ReactNode; index: number; value: number }) {
  return (
    <div
      role="tabpanel"
      hidden={value !== index}
      id={`timesheet-tabpanel-${index}`}
      aria-labelledby={`timesheet-tab-${index}`}
      style={{ height: value === index ? "100%" : undefined, minHeight: 0 }}
    >
      {value === index && <TabContent sx={tabPanelContent}>{children}</TabContent>}
    </div>
  );
}

const showLocked = (message = LOCKED_ACTION_MESSAGE) =>
  showNotification({ type: "warning", message });

const CURRENT_WEEK_LOG = "/timesheet-week-logs/current/";

/**
 * Time Sheet page: week selection, tabs (Submission / Approval), the Actions
 * menu and submit. Grid, dialogs and rules live in ./submission and ./sheet.
 */
function TimeSheet() {
  const permissions = getStoredPermissions();
  const [tabIndex, setTabIndex] = useState<number>(0);
  const [selectedWeek, setSelectedWeek] = useState<Dayjs>(dayjs());
  const [refreshKey, setRefreshKey] = useState<number>(0);
  const refresh = () => setRefreshKey((current) => current + 1);

  // ---- Week ---------------------------------------------------------------------
  const weekStart = selectedWeek.startOf("isoWeek");
  const weekEnd = weekStart.add(6, "day");
  const weekStartKey = weekStart.format("YYYY-MM-DD");
  const weekNumber = weekStart.isoWeek();

  // Week status is cached per week and refreshed after any successful save,
  // submit or unlock request (see invalidateAfterMutation).
  const weeklyStatusParams = { week_start: weekStartKey };
  const weeklyStatusQuery = useApiQuery<Partial<WeeklyTimesheetLog>>(CURRENT_WEEK_LOG, weeklyStatusParams, {
    refetchInterval: (query) => query.state.data?.resubmission_requested_at ? 30_000 : false,
  });
  const updateWeekStatus = (status: WeeklyTimesheetLog) => {
    const key = apiQueryKey(CURRENT_WEEK_LOG, weeklyStatusParams);
    void queryClient.cancelQueries({ queryKey: key, exact: true });
    queryClient.setQueryData(key, status);
  };
  const weeklyStatus = useMemo<WeeklyTimesheetLog>(
    () => ({
      timesheet_status: weeklyStatusQuery.data?.timesheet_status || "Not Submitted",
      submission_status: Boolean(weeklyStatusQuery.data?.submission_status),
      resubmission_requested_at: weeklyStatusQuery.data?.resubmission_requested_at,
    }),
    [weeklyStatusQuery.data],
  );
  const weeklyStatusLoading = weeklyStatusQuery.isPending || !weeklyStatusQuery.data;
  const { actionsDisabled, previewSubmitDisabled, unlockRequestDisabled, resubmissionRequestDisabled } = getTimesheetActionState(
    weeklyStatus,
    weeklyStatusLoading,
  );

  // ---- State reported by the Submission tab --------------------------------------
  const [previewDays, setPreviewDays] = useState<TimeSheetDay[]>([]);
  const [submitEntries, setSubmitEntries] = useState<TimesheetSubmitEntry[]>([]);
  const [budgetOwnerValidation, setBudgetOwnerValidation] = useState<BudgetOwnerValidation>({
    missingCount: 0,
    missingTaskNames: [],
  });
  const [dailyHoursValidation, setDailyHoursValidation] = useState<DailyHoursValidation>({
    exceededDays: [],
    missingRequiredDays: [],
  });
  const [hasUnsavedHourChanges, setHasUnsavedHourChanges] = useState<boolean>(false);
  const [selectedAssignedTaskIds, setSelectedAssignedTaskIds] = useState<number[]>([]);

  const toggleAssignedTaskSelection = useCallback((assignedTaskId: number, checked: boolean) => {
    setSelectedAssignedTaskIds((current) =>
      checked
        ? current.includes(assignedTaskId)
          ? current
          : [...current, assignedTaskId]
        : current.filter((id) => id !== assignedTaskId),
    );
  }, []);

  // A new week starts with nothing selected.
  useEffect(() => {
    setSelectedAssignedTaskIds([]);
  }, [weekStartKey]);

  // ---- Leaving with unsaved hours -------------------------------------------------
  const guard = useUnsavedNavigationGuard(hasUnsavedHourChanges, () => setHasUnsavedHourChanges(false));
  const previousWeek = () => guard.requestNavigation(() => setSelectedWeek((week) => week.subtract(1, "week")));
  const nextWeek = () => guard.requestNavigation(() => setSelectedWeek((week) => week.add(1, "week")));

  // ---- Dialogs ----------------------------------------------------------------------
  const [addWork, setAddWork] = useState<AddWorkKind | null>(null);
  const [weekTask, setWeekTask] = useState<WeekTaskKind | null>(null);
  const [previewOpen, setPreviewOpen] = useState<boolean>(false);
  const [submitting, setSubmitting] = useState<boolean>(false);

  const openAddWork = (kind: AddWorkKind) => (actionsDisabled ? showLocked() : setAddWork(kind));
  const openWeekTask = (kind: WeekTaskKind) => {
    if (kind === "remove" && actionsDisabled) return showLocked();
    if (kind === "unlock" && unlockRequestDisabled) {
      return showLocked("Unlock request is not available for this timesheet status.");
    }
    if (kind === "resubmission" && resubmissionRequestDisabled) {
      return showLocked("Resubmission requests are unavailable for this week.");
    }
    setWeekTask(kind);
  };

  const openPreview = () => {
    if (previewSubmitDisabled) {
      return showLocked("This timesheet cannot be previewed or submitted again.");
    }
    const blocker = getPreviewBlocker(dailyHoursValidation);
    if (blocker) {
      return showNotification({ type: "error", message: blocker });
    }
    setPreviewOpen(true);
  };

  const submitTimeSheet = async (comments: string) => {
    if (previewSubmitDisabled) {
      showLocked("This timesheet cannot be submitted again.");
      setPreviewOpen(false);
      return;
    }
    const blocker = getSubmitBlocker({
      daily: dailyHoursValidation,
      budgetOwner: budgetOwnerValidation,
    });
    if (blocker) {
      showNotification({ type: "error", message: blocker });
      return;
    }

    setSubmitting(true);
    try {
      const response = await api.post<{ timesheet_status: WeeklyTimesheetLog }>("/timesheet-entries/submit/", {
        week_start: weekStartKey,
        comments,
        entries: submitEntries,
      });
      updateWeekStatus(response.data.timesheet_status);
      showNotification({ type: "success", message: "Time sheet submitted successfully." });
      setPreviewOpen(false);
      refresh();
    } catch {
      // The shared request error dialog explains the failure.
    } finally {
      setSubmitting(false);
    }
  };

  // ---- Tabs ---------------------------------------------------------------------------
  const tabConfig = [
    {
      permission: "view_submission",
      label: "Submission",
      component: (
        <Submission
          weekStart={weekStartKey}
          refreshKey={refreshKey}
          selectedAssignedTaskIds={selectedAssignedTaskIds}
          onAssignedTaskSelectionChange={toggleAssignedTaskSelection}
          onPreviewDaysChange={setPreviewDays}
          onSubmitEntriesChange={setSubmitEntries}
          onBudgetOwnerValidationChange={setBudgetOwnerValidation}
          onDailyHoursValidationChange={setDailyHoursValidation}
          onUnsavedHourChangesChange={setHasUnsavedHourChanges}
          weeklyStatus={weeklyStatus}
          weeklyStatusLoading={weeklyStatusLoading}
          onSubmit={openPreview}
          submitDisabled={previewSubmitDisabled}
        />
      ),
    },
    {
      // permission: "view_approval",
      label: "Approval",
      component: <Approval weekStart={weekStartKey} onPreviousWeek={previousWeek} />,
    },
  ];
  // Approval is available to every user who can open this page. Submission is
  // the only tab controlled by a dedicated permission.
  const availableTabs = tabConfig.filter(
    (tab) => tab.permission !== "view_submission" || permissions.has("view_submission"),
  );
  const selectedTab = availableTabs[tabIndex];
  const isSubmissionTab = selectedTab?.label === "Submission";

  useEffect(() => {
    if (availableTabs.length && tabIndex >= availableTabs.length) setTabIndex(0);
  }, [availableTabs.length, tabIndex]);

  return (
    <Box sx={pageFill}>
      <PageHeader
        title="Timesheet"
        subtitle="Submit and approve timesheets for your team."
        actions={[
          isSubmissionTab && {
            key: "actions",
            priority: "high",
            node: (
              <TimesheetActionsMenu
                selectedCount={selectedAssignedTaskIds.length}
                actionsDisabled={actionsDisabled}
                unlockDisabled={unlockRequestDisabled}
                resubmissionDisabled={resubmissionRequestDisabled}
                previewDisabled={previewSubmitDisabled}
                onAddWork={openAddWork}
                onWeekTask={openWeekTask}
                onPreview={openPreview}
              />
            ),
          },
          // Week picker last and always full size, so it keeps its place
          // when Actions is hidden on the Approval tab; its own row on phones.
          {
            key: "week",
            priority: "high",
            mobile: "row",
            node: (
              <Box sx={timesheetHeaderWeekSx}>
                <WeekSelector
                  weekNumber={weekNumber}
                  weekStart={weekStart.toDate()}
                  weekEnd={weekEnd.toDate()}
                  compact={false}
                  onPrevious={previousWeek}
                  onNext={nextWeek}
                />
              </Box>
            ),
          },
        ]}
      />

      {isSubmissionTab && weeklyStatus.resubmission_requested_at && (
        <Alert severity="info">Resubmission request pending</Alert>
      )}

      <Box sx={tabsContainer}>
        {availableTabs.length > 1 && (
          <Tabs
            value={tabIndex}
            onChange={(_event, next: number) => guard.requestNavigation(() => setTabIndex(next))}
            variant="scrollable"
            scrollButtons="auto"
            allowScrollButtonsMobile
            sx={tabs}
          >
            {availableTabs.map((tab, index) => (
              <Tab
                key={tab.label}
                icon={tab.permission === "view_submission"
                  ? tabIndex === index ? <AssignmentIcon /> : <AssignmentOutlinedIcon />
                  : tabIndex === index ? <FactCheckIcon /> : <FactCheckOutlinedIcon />}
                iconPosition="start"
                label={tab.label}
                id={`timesheet-tab-${index}`}
                aria-controls={`timesheet-tabpanel-${index}`}
              />
            ))}
          </Tabs>
        )}
      </Box>

      <Box sx={flexFillHeightSx}>
        {availableTabs.map((tab, index) => (
          <TabPanel key={tab.label} value={tabIndex} index={index}>
            {tab.component}
          </TabPanel>
        ))}
      </Box>

      {guard.dialog}

      <AddWorkDialogs
        open={addWork}
        onClose={() => setAddWork(null)}
        weekStartKey={weekStartKey}
        actionsDisabled={actionsDisabled}
        onLocked={showLocked}
        onChanged={refresh}
      />
      <WeekTaskDialogs
        open={weekTask}
        onClose={() => setWeekTask(null)}
        selectedTaskIds={selectedAssignedTaskIds}
        weekStartKey={weekStartKey}
        weekNumber={weekNumber}
        weekStart={weekStart.toDate()}
        weekEnd={weekEnd.toDate()}
        nextWeekEnd={weekEnd.add(1, "week").toDate()}
        actionsDisabled={actionsDisabled}
        unlockDisabled={unlockRequestDisabled}
        resubmissionDisabled={resubmissionRequestDisabled}
        onLocked={showLocked}
        onTasksChanged={() => {
          setSelectedAssignedTaskIds([]);
          refresh();
        }}
        onRequestSubmitted={updateWeekStatus}
      />
      <TimeSheetPreviewModal
        open={previewOpen}
        onClose={() => setPreviewOpen(false)}
        days={previewDays}
        submitting={submitting}
        onSubmit={(data) => void submitTimeSheet(data.comments)}
      />
    </Box>
  );
}

export default TimeSheet;
