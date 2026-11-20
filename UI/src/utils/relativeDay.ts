import type { Dayjs } from "dayjs";

/** "Today", "Tomorrow", "In 5 days", "Yesterday", "3 days ago" relative to `today`. */
export const relativeDay = (date: Dayjs, today: Dayjs) => {
  const diff = date.startOf("day").diff(today.startOf("day"), "day");
  if (diff === 0) return "Today";
  if (diff === 1) return "Tomorrow";
  if (diff === -1) return "Yesterday";
  return diff > 0 ? `In ${diff} days` : `${-diff} days ago`;
};
