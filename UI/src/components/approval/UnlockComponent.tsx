import { useState } from "react";
import {
  Avatar,
  Box,
  Button,
  Chip,
  Paper,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import LockOpenOutlinedIcon from "@mui/icons-material/LockOpenOutlined";
import CheckCircleOutlinedIcon from "@mui/icons-material/CheckCircleOutlined";
import HighlightOffOutlinedIcon from "@mui/icons-material/HighlightOffOutlined";
import {
  compactFieldSx,
  emptyStateSx,
  tableHeaderBarSx,
  tableTitleSx,
  tableViewTitleGroupSx,
  unlockAvatarSx,
  unlockListSx,
  unlockPanelSx,
  wrapAnywhereSx,
} from "@/styles/common";
import { RADIUS_PX, FONT } from "@/styles/tokens";
import type { timesheetStatusData } from "@/types/dataTypes";
import ConfirmDialog from "@/components/common/ConfirmDialog";

// Reviewers can approve immediately or reject with a required explanation;
// the component also prevents overlapping updates for multiple requests.
interface UnlockComponentProps {
  unlockRequests: timesheetStatusData[];
  handleUnlockStatus: (request: timesheetStatusData, status: "Unlocked" | "Unlock Rejected", comments?: string) => Promise<boolean>;
}

// Provides a stable display name when an unlock request has incomplete user data.
const requestName = (request: timesheetStatusData) => request.first_name?.trim() || "Employee";

// Lists pending timesheet unlock requests and owns the approve/reject dialog state.
export default function UnlockComponent({ unlockRequests, handleUnlockStatus }: UnlockComponentProps) {
  const [rejecting, setRejecting] = useState<timesheetStatusData | null>(null);
  const [comments, setComments] = useState<string>("");
  const [updatingId, setUpdatingId] = useState<number | null>(null);

  // Closes the rejection flow only when no status update is still in progress.
  const closeRejectDialog = () => {
    if (updatingId !== null) return;
    setRejecting(null);
    setComments("");
  };

  // Sends the approval action and keeps the row disabled until the request finishes.
  const acceptRequest = async (request: timesheetStatusData) => {
    setUpdatingId(request.id);
    try {
      await handleUnlockStatus(request, "Unlocked");
    } finally {
      setUpdatingId(null);
    }
  };

  // Sends the required rejection reason, then clears the dialog state on success.
  const rejectRequest = async () => {
    if (!rejecting) return;
    setUpdatingId(rejecting.id);
    try {
      if (await handleUnlockStatus(rejecting, "Unlock Rejected", comments)) {
        setRejecting(null);
        setComments("");
      }
    } finally {
      setUpdatingId(null);
    }
  };

  return (
    <Box
      sx={unlockPanelSx}
    >
      <Box sx={tableHeaderBarSx}>
        <Box sx={tableViewTitleGroupSx}>
          <LockOpenOutlinedIcon color="warning" fontSize="small" />
          <Box>
            <Typography variant="subtitle1" sx={tableTitleSx}>
              Unlock Requests
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Review pending timesheet access requests
            </Typography>
          </Box>
        </Box>
        <Chip label={unlockRequests.length} color="warning" variant="outlined" />
      </Box>

      {unlockRequests.length ? (
        <Stack spacing={1} sx={unlockListSx}>
          {unlockRequests.map((request) => {
            const name = requestName(request);
            const isUpdating = updatingId === request.id;

            return (
              <Paper
                key={request.id}
                variant="outlined"
                sx={(theme) => ({
                  p: 1,
                  borderRadius: RADIUS_PX.md,
                  borderColor: theme.palette.divider,
                  bgcolor: theme.palette.background.default,
                })}
              >
                <Stack spacing={1.1}>
                  <Stack direction="row" spacing={1} alignItems="center">
                    <Avatar sx={unlockAvatarSx}>
                      {name.charAt(0).toUpperCase()}
                    </Avatar>
                    <Box minWidth={0} flex={1}>
                      <Typography noWrap fontWeight={600} fontSize={FONT.sm}>
                        {name}
                      </Typography>
                      {request.resubmission_requested_at && (
                        <Typography variant="caption" color="text.secondary">Resubmission request</Typography>
                      )}
                    </Box>
                  </Stack>

                  <Box>
                    <Typography variant="caption" color="text.secondary" fontWeight={600}>
                      REASON
                    </Typography>
                    <Typography variant="body2" sx={wrapAnywhereSx}>
                      {request.unlock_reason?.trim() || "No reason provided."}
                    </Typography>
                  </Box>

                  <Stack direction="row" spacing={1} justifyContent="flex-end">
                    <Button
                      color="error"
                      variant="outlined"
                      startIcon={<HighlightOffOutlinedIcon />}
                      disabled={isUpdating || updatingId !== null}
                      onClick={() => setRejecting(request)}
                    >
                      Reject
                    </Button>
                    <Button
                      color="success"
                      variant="contained"
                      startIcon={<CheckCircleOutlinedIcon />}
                      disabled={isUpdating || updatingId !== null}
                      onClick={() => void acceptRequest(request)}
                    >
                      {isUpdating ? "Updating..." : "Approve"}
                    </Button>
                  </Stack>
                </Stack>
              </Paper>
            );
          })}
        </Stack>
      ) : (
        <Box sx={emptyStateSx}>
          <Stack spacing={0.5} alignItems="center">
            <LockOpenOutlinedIcon color="disabled" />
            <Typography variant="body2" color="text.secondary">
              No unlock requests pending
            </Typography>
          </Stack>
        </Box>
      )}

      <ConfirmDialog
        open={Boolean(rejecting)}
        onClose={closeRejectDialog}
        onConfirm={() => void rejectRequest()}
        title={rejecting?.resubmission_requested_at ? "Reject resubmission request?" : "Reject unlock request?"}
        description="Provide a clear reason so the employee knows what must be addressed."
        confirmLabel={updatingId !== null ? "Rejecting..." : "Reject"}
        confirmColor="error"
        confirmIcon={<HighlightOffOutlinedIcon />}
        confirmDisabled={!comments.trim() || updatingId !== null}
      >
        <TextField
          autoFocus
          required
          multiline
          rows={4}
          fullWidth
          label="Reason for rejection"
          slotProps={{ htmlInput: { maxLength: 1000 } }}
          value={comments}
          onChange={(event) => setComments(event.target.value)}
          placeholder="Explain why this request cannot be approved."
          sx={compactFieldSx}
        />
      </ConfirmDialog>
    </Box>
  );
}
