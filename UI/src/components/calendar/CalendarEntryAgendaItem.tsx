import { Box, Typography } from "@mui/material";
import ChevronRightRoundedIcon from "@mui/icons-material/ChevronRightRounded";
import PlaceOutlinedIcon from "@mui/icons-material/PlaceOutlined";
import PersonOutlineOutlinedIcon from "@mui/icons-material/PersonOutlineOutlined";
import AttachFileOutlinedIcon from "@mui/icons-material/AttachFileOutlined";
import Pill from "@/components/common/Pill";
import { statusColor, statusLabel } from "@/components/common/pillValues";
import {
  entryAgendaSx,
  entryAgendaBodySx,
  entryAgendaTitleRowSx,
  entryAgendaMetaSx,
  entryAgendaDescriptionSx,
} from "@/styles/common";

interface CalendarEntryAgendaItemProps {
  title: string;
  description: string;
  /** Entry type, already capitalised ("Event"). */
  type: string;
  accent: string;
  status: string;
  location: string;
  organizer: string;
  fileCount: number;
}

/**
 * Body of one calendar entry in the day panel and "+N more" list. The date is
 * already the panel's heading, so it is not repeated; "Scheduled" is the
 * default and stays quiet, other statuses show as a pill. The surrounding
 * row (TicketCalendar) is the button and carries the accessible name.
 */
export default function CalendarEntryAgendaItem({
  title,
  description,
  type,
  accent,
  status,
  location,
  organizer,
  fileCount,
}: CalendarEntryAgendaItemProps) {
  return (
    <Box component="span" sx={entryAgendaSx(accent, status === "cancelled")} aria-hidden>
      <span className="bar" />
      <Box component="span" sx={entryAgendaBodySx}>
        <Box component="span" sx={entryAgendaTitleRowSx}>
          <span className="title">{title}</span>
          {status !== "scheduled" && (
            <Pill value={statusLabel(status)} color={statusColor(status)} dot />
          )}
        </Box>
        <Box component="span" sx={entryAgendaMetaSx}>
          <span className="type">{type}</span>
          {location && (
            <span className="item">
              <PlaceOutlinedIcon />
              {location}
            </span>
          )}
          {organizer && (
            <span className="item">
              <PersonOutlineOutlinedIcon />
              {organizer}
            </span>
          )}
          {fileCount > 0 && (
            <span className="item">
              <AttachFileOutlinedIcon />
              {fileCount}
            </span>
          )}
        </Box>
        {description && (
          <Typography component="span" sx={entryAgendaDescriptionSx}>
            {description}
          </Typography>
        )}
      </Box>
      <ChevronRightRoundedIcon className="chevron" />
    </Box>
  );
}
