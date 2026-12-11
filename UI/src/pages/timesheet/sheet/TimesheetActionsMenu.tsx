import { useState, type ReactNode } from "react";
import { Badge, Box, Button, Divider, ListItemIcon, ListItemText, Menu, MenuItem } from "@mui/material";
import AssignmentOutlinedIcon from "@mui/icons-material/AssignmentOutlined";
import WorkOutlineOutlinedIcon from "@mui/icons-material/WorkOutlineOutlined";
import HelpOutlineOutlinedIcon from "@mui/icons-material/HelpOutlineOutlined";
import ConfirmationNumberOutlinedIcon from "@mui/icons-material/ConfirmationNumberOutlined";
import LockOpenOutlinedIcon from "@mui/icons-material/LockOpenOutlined";
import UpdateOutlinedIcon from "@mui/icons-material/UpdateOutlined";
import SendOutlinedIcon from "@mui/icons-material/SendOutlined";
import DeleteOutlineOutlinedIcon from "@mui/icons-material/DeleteOutlineOutlined";
import KeyboardArrowDownOutlinedIcon from "@mui/icons-material/KeyboardArrowDownOutlined";
import {
  actionMenuItem,
  actionMenuPaper,
  actionMenuSection,
  compactDivider,
  compactHeaderButton,
  headerActionBadge,
} from "@/styles/common";

/** Add Work Kind declaration used across the frontend. */
export type AddWorkKind = "quotation" | "undefined" | "costMaster" | "tickets" | "management";
/** Week Task Kind declaration used across the frontend. */
export type WeekTaskKind = "unlock" | "resubmission" | "extend" | "remove";

interface TimesheetActionsMenuProps {
  selectedCount: number;
  actionsDisabled: boolean;
  unlockDisabled: boolean;
  resubmissionDisabled: boolean;
  previewDisabled: boolean;
  onAddWork: (kind: AddWorkKind) => void;
  onWeekTask: (kind: WeekTaskKind) => void;
  onPreview: () => void;
}

type Tone = Parameters<typeof actionMenuItem>[0];

/** The "Actions" button and menu: add work, week controls and submit. */
export default function TimesheetActionsMenu({
  selectedCount,
  actionsDisabled,
  unlockDisabled,
  resubmissionDisabled,
  previewDisabled,
  onAddWork,
  onWeekTask,
  onPreview,
}: TimesheetActionsMenuProps) {
  const [anchorEl, setAnchorEl] = useState<HTMLElement | null>(null);
  const close = () => setAnchorEl(null);
  // Close the menu first, then act (opening a dialog over an open menu traps focus).
  const run = (action: () => void) => () => {
    close();
    action();
  };

  const item = (
    tone: Tone,
    icon: ReactNode,
    primary: string,
    secondary: string,
    onClick: () => void,
    disabled = false,
  ) => (
    <MenuItem onClick={run(onClick)} disabled={disabled} sx={actionMenuItem(tone)}>
      <ListItemIcon>{icon}</ListItemIcon>
      <ListItemText primary={primary} secondary={secondary} />
    </MenuItem>
  );

  const button = (
    <Button
      variant="contained"
      onClick={(event) => setAnchorEl(event.currentTarget)}
      endIcon={<KeyboardArrowDownOutlinedIcon />}
      sx={compactHeaderButton}
      aria-haspopup="menu"
      aria-expanded={Boolean(anchorEl)}
    >
      Actions
    </Button>
  );

  return (
    <>
      {selectedCount > 0 ? (
        <Badge badgeContent={selectedCount} color="error" sx={headerActionBadge}>
          {button}
        </Badge>
      ) : (
        button
      )}

      <Menu
        id="timesheet-actions-menu"
        anchorEl={anchorEl}
        keepMounted
        open={Boolean(anchorEl)}
        onClose={close}
        slotProps={{ paper: { sx: actionMenuPaper } }}
      >
        <Box sx={actionMenuSection}>Add work</Box>
        {item("primary", <WorkOutlineOutlinedIcon fontSize="small" />, "Assign jobs from ERP",
          "Import approved job records into this week.", () => onAddWork("quotation"), actionsDisabled)}
        {item("info", <HelpOutlineOutlinedIcon fontSize="small" />, "Create undefined job",
          "Add a temporary job if ERP details are missing.", () => onAddWork("undefined"), actionsDisabled)}
        {item("info", <AssignmentOutlinedIcon fontSize="small" />, "Assign management job",
          "Assign tasks from Management Jobs.", () => onAddWork("management"), actionsDisabled)}
        {item("success", <AssignmentOutlinedIcon fontSize="small" />, "Map undefined tasks to a job",
          "Map temporary tasks to cost codes.", () => onAddWork("costMaster"), actionsDisabled)}
        {item("secondary", <ConfirmationNumberOutlinedIcon fontSize="small" />, "Add assigned tickets",
          "Bring ticket work into this week.", () => onAddWork("tickets"), actionsDisabled)}

        <Divider sx={compactDivider} />
        <Box sx={actionMenuSection}>Week controls</Box>
        {item("warning", <LockOpenOutlinedIcon fontSize="small" />, "Request timesheet unlock",
          "Ask for edit access before submission.", () => onWeekTask("unlock"), unlockDisabled)}
        {item("warning", <LockOpenOutlinedIcon fontSize="small" />, "Request resubmission",
          "Ask for approval to edit and resubmit this week.", () => onWeekTask("resubmission"), resubmissionDisabled)}
        {item("info", <UpdateOutlinedIcon fontSize="small" />, "Extend tasks to next week",
          selectedCount
            ? `${selectedCount} selected task(s) will move forward.`
            : "Select tasks in the table first.",
          () => onWeekTask("extend"), selectedCount === 0)}
        {item("error", <DeleteOutlineOutlinedIcon fontSize="small" />, "Remove tasks",
          selectedCount
            ? `${selectedCount} selected task(s) may be removed.`
            : "Select tasks in the table first.",
          () => onWeekTask("remove"), actionsDisabled || selectedCount === 0)}

        <Divider sx={compactDivider} />
        <Box sx={actionMenuSection}>Finalize</Box>
        {item("success", <SendOutlinedIcon fontSize="small" />, "Preview and submit",
          "Check totals and send this week for approval.", onPreview, previewDisabled)}
      </Menu>
    </>
  );
}
