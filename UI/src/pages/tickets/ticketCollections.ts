import type { TicketCollections, TicketData, TicketLog } from "@/types/dataTypes";

const inactiveStatuses = ["rejected", "closed", "recall successful"];

/** Board columns and the statuses each groups; anything else is list-only. */
export const TICKET_BOARD_GROUPS = [
  { title: "Open", accentStatus: "open", statuses: ["open", "revised", "reopened"] },
  {
    title: "In progress",
    accentStatus: "assigned",
    statuses: ["assigned", "not-satisfied", "accepted", "in progress", "recall requested","feedback provided"],
  },
  { title: "Completed", accentStatus: "completed", statuses: ["completed"] },
] as const;

/** Whether a ticket has a board column (others only show in the list). */
export const isBoardTicket = (ticket: Pick<TicketData, "current_status">) =>
  TICKET_BOARD_GROUPS.some((group) =>
    (group.statuses as readonly string[]).includes(ticket.current_status),
  );

/**
 * Splits one cached `/tickets/` response into every tab's dataset, so
 * switching tabs never triggers another request.
 */
export function buildTicketCollections(
  data: unknown,
  userId: number | null,
): TicketCollections {
  const source = (Array.isArray(data) ? data : []) as TicketData[];
  const all = source.map((ticket) => {
    const latestAcceptedLog: TicketLog | null =
      ticket.current_status === "assigned"
        ? (ticket.logs?.find((log) => log.status.includes("open")) ?? null)
        : null;
    return {
      ...ticket,
      assigned_to_name: ticket.assigned_to_name || "Unassigned",
      creator_name: ticket.creator_name || "Unassigned",
      display_status: ticket.current_status,
      latestAcceptedLog,
    };
  });
  const mine = (ticket: TicketData) =>
    ticket.assigned_to === userId || ticket.creator === userId;

  return {
    all: all.filter(mine),
    overview: all.filter((ticket) => !inactiveStatuses.includes(ticket.current_status)),
    assigned: all.filter(
      (ticket) =>
        (!inactiveStatuses.includes(ticket.current_status) &&
          ticket.assigned_to === userId) ||
        ticket.latestAcceptedLog?.assigned_to === userId,
    ),
    created: all.filter(
      (ticket) =>
        ticket.creator === userId &&
        !inactiveStatuses.includes(ticket.current_status),
    ),
    closed: all.filter(
      (ticket) => mine(ticket) && ticket.display_status === "closed",
    ),
    rejected: all.filter(
      (ticket) => ticket.current_status === "rejected" && mine(ticket),
    ),
    recalled: all.filter(
      (ticket) => ticket.current_status === "recall successful" && mine(ticket),
    ),
  };
}
