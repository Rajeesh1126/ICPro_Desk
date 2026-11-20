import { loggedUser } from "@/utils/currentUser";
import { useCallback, useMemo, useState } from "react";
import dayjs, { type Dayjs } from "dayjs";
import {
  Alert,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  IconButton,
  MenuItem,
  Stack,
  TextField,
  Tooltip,
  Typography,
} from "@mui/material";
import AddOutlinedIcon from "@mui/icons-material/AddOutlined";
import EditOutlinedIcon from "@mui/icons-material/EditOutlined";
import DeleteOutlinedIcon from "@mui/icons-material/DeleteOutlined";
import RefreshOutlinedIcon from "@mui/icons-material/RefreshOutlined";
import SaveOutlinedIcon from "@mui/icons-material/SaveOutlined";
import AttachFileOutlinedIcon from "@mui/icons-material/AttachFileOutlined";
import CloseOutlinedIcon from "@mui/icons-material/CloseOutlined";
import PlaceOutlinedIcon from "@mui/icons-material/PlaceOutlined";
import PersonOutlineOutlinedIcon from "@mui/icons-material/PersonOutlineOutlined";
import InsertDriveFileOutlinedIcon from "@mui/icons-material/InsertDriveFileOutlined";
import OpenInNewOutlinedIcon from "@mui/icons-material/OpenInNewOutlined";
import { relativeDay } from "@/utils/relativeDay";
import { DOCUMENT_UPLOAD_RULES } from "@/components/common/FileUploadField";
import api from "@/api/axios";
import { asArray, useApiQuery } from "@/api/useApiQuery";
import { showNotification } from "@/api/notificationService";
import { getStoredPermissions } from "@/utils/permissions";
import {
  TicketCalendar,
  type CalendarItem,
} from "@/components/common/TicketPageParts";
import DialogHeader, { RequiredFieldsNote } from "@/components/common/DialogHeader";
import ConfirmDialog from "@/components/common/ConfirmDialog";
import { useDiscardGuard } from "@/components/common/useDiscardGuard";
import Pill from "@/components/common/Pill";
import { statusColor, statusLabel } from "@/components/common/pillValues";
import {
  page,
  contentPanel,
  pageContent,
  calendarDetailContentSx,
  calendarDetailHeroSx,
  calendarDetailDateTileSx,
  calendarDetailDateSx,
  calendarDetailTagsSx,
  calendarDetailRelativeSx,
  calendarDetailFactsSx,
  calendarDetailDescriptionSx,
  calendarDetailSectionLabelSx,
  calendarFileGridSx,
  visuallyHiddenSx,
  calendarDetailActionsSx,
  calendarDetailRoutineActionsSx,
  calendarFileButtonSx,
  calendarEntryFormSx,
  calendarFormFullRowSx,
  calendarFileNameSx,
  alignStartSx,
  minWidthZero,
} from "@/styles/common";
import { dateFieldSx } from "@/styles/filters";
import { CALENDAR_ENTRY_COLORS } from "@/styles/tokens";
import PageHeader from "@/components/common/PageHeader";
import UpcomingEventsCarousel from "@/components/calendar/UpcomingEventsCarousel";
import CalendarEntryAgendaItem from "@/components/calendar/CalendarEntryAgendaItem";
import { StaggerContainer } from "@/animations/MotionPrimitives";
import { AnimatePresence } from "motion/react";
import { CollapseItem } from "@/animations/MotionPrimitives";
import { fileKey } from "@/animations/fileKey";

type Attachment = { id: number; name: string; file: string };
type EntryType = "event" | "celebration" | "holiday" | "others";
type Entry = {
  id: number;
  title: string;
  description: string;
  entry_type: EntryType;
  status: "scheduled" | "completed" | "cancelled";
  start_at: string;
  end_at: string;
  all_day: boolean;
  /** Calendar date, date only (YYYY-MM-DD). Entries are shown on this day. */
  event_date: string | null;
  location: string;
  participants: number[];
  created_by: number | null;
  created_by_name: string;
  files: Attachment[];
};
type Form = Omit<
  Entry,
  | "id"
  | "created_by"
  | "created_by_name"
  | "files"
  | "status"
  | "all_day"
  | "participants"
  | "start_at"
  | "end_at"
  | "event_date"
> & { event_date: string };
type Item = CalendarItem & { entry: Entry };
const endpoint = "/calendar/entries/";
const UPCOMING_DAYS = 7;
const ENTRY_TYPE_COLORS: Record<EntryType, string> = CALENDAR_ENTRY_COLORS;
const label = (value: string) => value.charAt(0).toUpperCase() + value.slice(1);
/** The day an entry belongs on: its calendar date, else an older entry's start day. */
const entryDate = (entry: Entry) =>
  entry.event_date
    ? dayjs(entry.event_date)
    : dayjs(entry.start_at).startOf("day");
const initialForm = (eventDate = dayjs().format("YYYY-MM-DD")): Form => ({
  title: "",
  description: "",
  entry_type: "event",
  event_date: eventDate,
  location: "",
});
const formsMatch = (left: Form, right: Form) =>
  left.title === right.title &&
  left.description === right.description &&
  left.entry_type === right.entry_type &&
  left.event_date === right.event_date &&
  left.location === right.location;
export default function ICProCalendar() {
  const userId = useMemo(() => loggedUser(), []);
  const permissions = getStoredPermissions();
  const canAddCalendarEntry = permissions.has("add_calendarentry");
  const canChangeCalendarEntry = permissions.has("change_calendarentry");
  const canDeleteCalendarEntry = permissions.has("delete_calendarentry");
  const [month, setMonth] = useState<Dayjs>(() => dayjs().startOf("month"));
  const monthChanged = useCallback((year: number, monthIndex: number) => {
    setMonth((previous) =>
      previous.year() === year && previous.month() === monthIndex
        ? previous
        : dayjs(new Date(year, monthIndex, 1)),
    );
  }, []);
  const [selected, setSelected] = useState<Entry | null>(null);
  const [editorOpen, setEditorOpen] = useState<boolean>(false);
  const [editing, setEditing] = useState<Entry | null>(null);
  const [form, setForm] = useState<Form>(initialForm);
  const [initialEditorForm, setInitialEditorForm] = useState<Form>(initialForm);
  const [saving, setSaving] = useState<boolean>(false);
  const [uploads, setUploads] = useState<File[]>([]);
  const [removedFiles, setRemovedFiles] = useState<number[]>([]);
  const [error, setError] = useState<string>("");
  const [deleting, setDeleting] = useState<boolean>(false);
  // Include adjoining grid days while keeping multi-day expansion bounded.
  const rangeStart = useMemo(() => month.subtract(7, "day"), [month]);
  const rangeEnd = useMemo(() => month.add(1, "month").add(14, "day"), [month]);
  const query = useApiQuery<Entry[]>(endpoint, {
    start: rangeStart.toISOString(),
    end: rangeEnd.toISOString(),
  });
  // Upcoming window (today + next 7 days) is fetched on its own so it stays
  // put while the month grid is browsed.
  const upcomingStart = useMemo(() => dayjs().startOf("day"), []);
  const upcomingQuery = useApiQuery<Entry[]>(endpoint, {
    start: upcomingStart.toISOString(),
    end: upcomingStart.add(UPCOMING_DAYS + 1, "day").toISOString(),
  });
  const upcomingEntries = useMemo(
    () => asArray<Entry>(upcomingQuery.data),
    [upcomingQuery.data],
  );
  const refetchAll = () => {
    void query.refetch();
    void upcomingQuery.refetch();
  };
  const items = useMemo(() => {
    const result: Item[] = [];
    // One item per entry, on its target date.
    for (const entry of asArray<Entry>(query.data)) {
      const date = entryDate(entry);
      if (!date.isValid()) continue;
      result.push({
        id: entry.id,
        number: label(entry.entry_type),
        task: entry.title,
        target_date: date.format("YYYY-MM-DD"),
        current_status: label(entry.status),
        calendar_color: ENTRY_TYPE_COLORS[entry.entry_type],
        entry,
      });
    }
    return result;
  }, [query.data]);
  const closeEditor = () => {
    if (!saving) setEditorOpen(false);
  };
  const editorDirty =
    !formsMatch(form, initialEditorForm) ||
    uploads.length > 0 ||
    removedFiles.length > 0;
  const discard = useDiscardGuard(editorOpen, closeEditor, editorDirty);
  const update = <K extends keyof Form>(key: K, value: Form[K]) => {
    setForm((previous) => ({ ...previous, [key]: value }));
  };
  const openEditor = (entry?: Entry, targetDate?: string) => {
    const nextForm = entry
      ? {
        title: entry.title,
        description: entry.description,
        entry_type: entry.entry_type,
        location: entry.location,
        event_date: entryDate(entry).format("YYYY-MM-DD"),
      }
      : initialForm(targetDate);
    setUploads([]);
    setRemovedFiles([]);
    setEditing(entry ?? null);
    setForm(nextForm);
    setInitialEditorForm(nextForm);
    setError("");
    setSelected(null);
    setEditorOpen(true);
  };
  const save = async () => {
    const eventDate = dayjs(form.event_date);
    if (!form.title.trim() || !form.event_date || !eventDate.isValid()) {
      setError("Enter a title and a calendar date.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const payload = {
        title: form.title.trim(),
        description: form.description,
        entry_type: form.entry_type,
        status: editing?.status ?? "scheduled",
        // Date only; no time is stored for the target date.
        event_date: eventDate.format("YYYY-MM-DD"),
        // Start/end are no longer entered. They are sent as the all-day span
        // of the target date so range filters keep working.
        start_at: eventDate.startOf("day").toISOString(),
        end_at: eventDate.add(1, "day").startOf("day").toISOString(),
        all_day: true,
        location: form.location,
        participants: [],
        remove_attachment_ids: removedFiles,
      };
      let body: typeof payload | FormData = payload;
      if (uploads.length) {
        body = new FormData();
        body.append("payload", JSON.stringify(payload));
        uploads.forEach((file) =>
          (body as FormData).append("attachments", file),
        );
      }
      const config = uploads.length
        ? { headers: { "Content-Type": "multipart/form-data" } }
        : undefined;
      if (editing) await api.patch(`${endpoint}${editing.id}/`, body, config);
      else await api.post(endpoint, body, config);
      setEditorOpen(false);
      showNotification({
        type: "success",
        message: editing
          ? "Calendar entry updated."
          : "Calendar entry created.",
      });
      refetchAll();
    } catch {
      setError(
        "The entry could not be saved. Please check the details and try again.",
      );
    } finally {
      setSaving(false);
    }
  };
  const remove = async () => {
    if (!selected) return;
    setSaving(true);
    try {
      await api.delete(`${endpoint}${selected.id}/`);
      setDeleting(false);
      setSelected(null);
      showNotification({ type: "success", message: "Calendar entry deleted." });
      refetchAll();
    } catch {
      showNotification({
        type: "error",
        message: "The entry could not be deleted.",
      });
    } finally {
      setSaving(false);
    }
  };
  return (
    <Box sx={page}>
      <StaggerContainer sx={pageContent}>
        <PageHeader
          title="ICPro Calendar"
          subtitle="Plan and review events, celebrations, holidays, and other important dates."
          actions={[
            {
              key: "refresh",
              priority: "medium",
              node: (
                <Tooltip title="Refresh calendar">
                  <span>
                    <IconButton
                      aria-label="Refresh calendar"
                      disabled={query.isFetching}
                      onClick={refetchAll}
                    >
                      <RefreshOutlinedIcon />
                    </IconButton>
                  </span>
                </Tooltip>
              ),
              menuItems: [
                {
                  key: "refresh",
                  label: "Refresh calendar",
                  icon: <RefreshOutlinedIcon fontSize="small" />,
                  onClick: refetchAll,
                  disabled: query.isFetching,
                },
              ],
            },
            canAddCalendarEntry && {
              key: "new",
              priority: "high",
              node: (
                <Button
                  variant="contained"
                  startIcon={<AddOutlinedIcon />}
                  onClick={() => openEditor()}
                >
                  New Calendar Entry
                </Button>
              ),
              mobileNode: (
                <Button
                  variant="contained"
                  startIcon={<AddOutlinedIcon />}
                  onClick={() => openEditor()}
                >
                  New Entry
                </Button>
              ),
            },
          ]}
        />

        <UpcomingEventsCarousel
          entries={upcomingEntries}
          dateOf={entryDate}
          colorOf={(entry) => ENTRY_TYPE_COLORS[entry.entry_type]}
          days={UPCOMING_DAYS}
          loading={upcomingQuery.isPending}
          error={upcomingQuery.isError}
          onOpen={setSelected}
          onCreate={canAddCalendarEntry ? () => openEditor() : undefined}
          onRetry={() => void upcomingQuery.refetch()}
        />

        <Box sx={contentPanel}>
          <TicketCalendar
            fitHeight
            tickets={items}
            loading={query.isPending}
            error={query.isError}
            noun="entry"
            dateVerb="scheduled"
            dateLabel="calendar date"
            showPriority={false}
            itemLabelOf={(item) => label(item.entry.entry_type)}
            agendaContentOf={(item) => (
              <CalendarEntryAgendaItem
                title={item.entry.title}
                description={item.entry.description}
                type={label(item.entry.entry_type)}
                accent={ENTRY_TYPE_COLORS[item.entry.entry_type]}
                status={item.entry.status}
                location={item.entry.location}
                organizer={item.entry.created_by_name}
                fileCount={item.entry.files?.length ?? 0}
              />
            )}
            onMonthChange={monthChanged}
            onOpen={(item) => setSelected(item.entry)}
            onCreate={
              canAddCalendarEntry
                ? (targetDate) => openEditor(undefined, targetDate)
                : undefined
            }
            isOverdue={() => false}
          />
        </Box>

      </StaggerContainer>

      <Dialog
        open={selected !== null && !deleting}
        onClose={() => setSelected(null)}
        fullWidth
        maxWidth="sm"
        aria-labelledby="calendar-detail-title"
      >
        <DialogHeader
          id="calendar-detail-title"
          title={selected?.title}
          onClose={() => setSelected(null)}
        />
        {selected && (() => {
          const date = entryDate(selected);
          const accent = ENTRY_TYPE_COLORS[selected.entry_type];
          const files = selected.files ?? [];
          const hasFacts = Boolean(selected.location || selected.created_by_name);
          return (
            <DialogContent>
              <Box sx={calendarDetailContentSx}>
                {/* When and what: the date needs no label; tags say the rest. */}
                <Box sx={calendarDetailHeroSx}>
                  <Box sx={calendarDetailDateTileSx(accent)} aria-hidden>
                    <span className="month">{date.format("MMM")}</span>
                    <span className="day">
                      {date.format("D")}
                      <span className="weekday">{date.format("ddd")}</span>
                    </span>
                  </Box>
                  <Box sx={minWidthZero}>
                    <Typography sx={calendarDetailDateSx}>
                      {date.format("dddd, D MMMM YYYY")}
                    </Typography>
                    <Box sx={calendarDetailTagsSx}>
                      <Typography component="span" sx={calendarDetailRelativeSx}>
                        {relativeDay(date, dayjs())}
                      </Typography>
                      <Pill value={label(selected.entry_type)} color={accent} />
                      <Pill
                        value={statusLabel(selected.status)}
                        color={statusColor(selected.status)}
                        dot
                      />
                    </Box>
                  </Box>
                </Box>

                {hasFacts && (
                  <Box sx={calendarDetailFactsSx}>
                    {selected.location && (
                      <Box className="fact">
                        <PlaceOutlinedIcon aria-hidden />
                        <span>
                          <Box component="span" sx={visuallyHiddenSx}>Location: </Box>
                          {selected.location}
                        </span>
                      </Box>
                    )}
                    {selected.created_by_name && (
                      <Box className="fact">
                        <PersonOutlineOutlinedIcon aria-hidden />
                        <span>
                          <span className="muted">Organized by </span>
                          {selected.created_by_name}
                        </span>
                      </Box>
                    )}
                  </Box>
                )}

                {selected.description && (
                  <Typography sx={calendarDetailDescriptionSx}>
                    {selected.description}
                  </Typography>
                )}

                {files.length > 0 && (
                  <Box>
                    <Typography component="h3" sx={calendarDetailSectionLabelSx}>
                      Attachments · {files.length}
                    </Typography>
                    <Box sx={calendarFileGridSx}>
                      {files.map((file) => (
                        <Button
                          key={file.id}
                          component="a"
                          href={file.file}
                          target="_blank"
                          rel="noopener noreferrer"
                          title={file.name}
                          aria-label={`Open ${file.name} in a new tab`}
                          startIcon={<InsertDriveFileOutlinedIcon />}
                          endIcon={<OpenInNewOutlinedIcon />}
                          sx={calendarFileButtonSx}
                        >
                          <span className="name">{file.name}</span>
                        </Button>
                      ))}
                    </Box>
                  </Box>
                )}
              </Box>
            </DialogContent>
          );
        })()}
        {(canChangeCalendarEntry || canDeleteCalendarEntry) && selected?.created_by === userId && (
          <DialogActions sx={calendarDetailActionsSx}>
            <Box sx={calendarDetailRoutineActionsSx}>
              {canChangeCalendarEntry && (
                <Button
                  variant="contained"
                  startIcon={<EditOutlinedIcon />}
                  onClick={() => selected && openEditor(selected)}
                >
                  Edit
                </Button>
              )}
              {canDeleteCalendarEntry && (
                <Button
                  variant="outlined"
                  color="error"
                  startIcon={<DeleteOutlinedIcon />}
                  onClick={() => setDeleting(true)}
                >
                  Delete
                </Button>
              )}
            </Box>
          </DialogActions>
        )}
      </Dialog>


      <Dialog
        open={editorOpen}
        onClose={saving ? undefined : discard.requestClose}
        fullWidth
        maxWidth="sm"
        aria-labelledby="calendar-editor-title"
      >
        <DialogHeader
          id="calendar-editor-title"
          title={editing ? "Edit Calendar Entry" : "New Calendar Entry"}
          subtitle={
            editing
              ? `Update the details for this ${editing.entry_type}.`
              : "Add a title, choose a type, and set the calendar date."
          }
          onClose={discard.requestClose}
          closeDisabled={saving}
        />
        <DialogContent>
          <Box
            component="form"
            id="calendar-entry-form"
            sx={calendarEntryFormSx}
            onSubmit={(event) => {
              event.preventDefault();
              void save();
            }}
          >
            {error && (
              <Alert severity="error" sx={calendarFormFullRowSx}>
                {error}
              </Alert>
            )}
            <TextField
              required
              autoFocus
              label="Title"
              value={form.title}
              onChange={(e) => update("title", e.target.value)}
              slotProps={{ htmlInput: { maxLength: 200 } }}
            />
            <TextField
              select
              fullWidth
              label="Type"
              value={form.entry_type}
              onChange={(e) =>
                update("entry_type", e.target.value as Form["entry_type"])
              }
            >
              {["event", "celebration", "holiday", "others"].map((v) => (
                <MenuItem key={v} value={v}>
                  {label(v)}
                </MenuItem>
              ))}
            </TextField>
            <TextField
              sx={calendarFormFullRowSx}
              multiline
              minRows={3}
              label="Description"
              value={form.description}
              onChange={(e) => update("description", e.target.value)}
            />
            <TextField
              label="Location"
              value={form.location}
              onChange={(e) => update("location", e.target.value)}
              slotProps={{ htmlInput: { maxLength: 255 } }}
            />
            <TextField
              required
              type="date"
              label="Calendar date"
              value={form.event_date}
              onChange={(e) => update("event_date", e.target.value)}
              slotProps={{ inputLabel: { shrink: true } }}
              sx={dateFieldSx}
            />
            <Stack spacing={1} sx={calendarFormFullRowSx}>
              <Typography variant="subtitle2">Reference files</Typography>
              <Button
                component="label"
                variant="outlined"
                startIcon={<AttachFileOutlinedIcon />}
                disabled={saving}
                sx={alignStartSx}
              >
                Attach files
                <input
                  type="file"
                  hidden
                  multiple
                  accept={DOCUMENT_UPLOAD_RULES.accept}
                  onChange={(event) => {
                    const files = Array.from(event.target.files ?? []);
                    event.target.value = "";
                    if (!files.length) return;
                    if (
                      files.some(
                        (file) =>
                          file.size >
                          DOCUMENT_UPLOAD_RULES.maxSizeMb * 1024 * 1024,
                      )
                    ) {
                      setError("Each reference file must be 25 MB or smaller.");
                      return;
                    }
                    const allowed = DOCUMENT_UPLOAD_RULES.accept.split(",");
                    if (
                      files.some(
                        (file) =>
                          !allowed.includes(
                            `.${file.name.split(".").pop()?.toLowerCase()}`,
                          ),
                      )
                    ) {
                      setError(
                        "Choose a supported document, image, or ZIP file.",
                      );
                      return;
                    }
                    if (
                      (editing?.files?.length ?? 0) -
                      removedFiles.length +
                      uploads.length +
                      files.length >
                      10
                    ) {
                      setError("An entry can have at most 10 reference files.");
                      return;
                    }
                    setError("");
                    setUploads((previous) => [...previous, ...files]);
                  }}
                />
              </Button>
              <Typography variant="caption" color="text.secondary">
                {DOCUMENT_UPLOAD_RULES.acceptLabel}. Up to 10 files, 25 MB each.
              </Typography>
              {/* Attachments open in when added and fold away when removed. */}
              <AnimatePresence initial={false}>
              {(editing?.files ?? [])
                .filter((file) => !removedFiles.includes(file.id))
                .map((file) => (
                  <CollapseItem key={file.id}>
                  <Stack
                    direction="row"
                    alignItems="center"
                    spacing={1}
                  >
                    <Typography
                      variant="body2"
                      sx={calendarFileNameSx}
                    >
                      {file.name}
                    </Typography>
                    <Tooltip title="Remove attachment">
                      <IconButton
                        aria-label={`Remove ${file.name}`}
                        disabled={saving}
                        onClick={() => {
                          setRemovedFiles((previous) => [...previous, file.id]);
                        }}
                      >
                        <CloseOutlinedIcon />
                      </IconButton>
                    </Tooltip>
                  </Stack>
                  </CollapseItem>
                ))}
              {uploads.map((file, index) => (
                <CollapseItem key={fileKey(file)}>
                <Stack
                  direction="row"
                  alignItems="center"
                  spacing={1}
                >
                  <Typography
                    variant="body2"
                    sx={calendarFileNameSx}
                  >
                    {file.name}
                  </Typography>
                  <Tooltip title="Remove selected file">
                    <IconButton
                      aria-label={`Remove ${file.name}`}
                      disabled={saving}
                      onClick={() => {
                        setUploads((previous) =>
                          previous.filter((_, i) => i !== index),
                        );
                      }}
                    >
                      <CloseOutlinedIcon />
                    </IconButton>
                  </Tooltip>
                </Stack>
                </CollapseItem>
              ))}
              </AnimatePresence>
            </Stack>
          </Box>
        </DialogContent>
        <DialogActions>
          <RequiredFieldsNote />
          <Button
            type="submit"
            form="calendar-entry-form"
            variant="contained"
            startIcon={editing ? <SaveOutlinedIcon /> : <AddOutlinedIcon />}
            disabled={saving}
          >
            {saving
              ? "Saving..."
              : editing
                ? "Save changes"
                : "Create entry"}
          </Button>
        </DialogActions>
      </Dialog>

      {discard.dialog}

      <ConfirmDialog
        open={deleting}
        title="Delete calendar entry?"
        description={selected?.title}
        confirmLabel={saving ? "Deleting..." : "Delete"}
        confirmColor="error"
        confirmDisabled={saving}
        onClose={() => {
          if (!saving) setDeleting(false);
        }}
        onConfirm={remove}
      />

    </Box>
  );
}
