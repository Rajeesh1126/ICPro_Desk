/** ICPro Calendar page. */
import { type SxProps } from "@mui/material";
import { alpha, type Theme } from "@mui/material/styles";
import {
  FONT,
  MOTION,
  RADIUS_PX,
  READING_MEASURE,
  TABULAR_NUMS,
} from "@/styles/tokens";

/* -------------------------------------------------------------------------- */
/* ICPro Calendar page                                                         */
/* -------------------------------------------------------------------------- */

/* Entry detail dialog: values speak for themselves; labels only where a value
   alone would be ambiguous (organizer, attachments). */

/** Detail body: hero, facts, description, attachments, separated by hairlines. */
export const calendarDetailContentSx = {
  display: "grid",
  gap: 2,
  "& > * + *": {
    pt: 2,
    borderTop: "1px solid",
    borderColor: "divider",
  },
} satisfies SxProps<Theme>;

/** Date tile beside the full date and the entry's tags. */
export const calendarDetailHeroSx = {
  display: "flex",
  alignItems: "center",
  gap: 1.5,
  minWidth: 0,
} satisfies SxProps<Theme>;

/** Tear-off calendar tile in the entry-type colour. */
export const calendarDetailDateTileSx =
  (accent: string): SxProps<Theme> =>
  (theme) => {
    const dark = theme.palette.mode === "dark";
    return {
      display: "grid",
      gridTemplateRows: "20px 1fr",
      width: 64,
      height: 68,
      flexShrink: 0,
      overflow: "hidden",
      borderRadius: RADIUS_PX.md,
      border: "1px solid",
      borderColor: alpha(accent, dark ? 0.45 : 0.3),
      bgcolor: alpha(accent, dark ? 0.14 : 0.06),
      textAlign: "center",
      ...TABULAR_NUMS,
      "& .month": {
        display: "grid",
        placeItems: "center",
        fontSize: 11,
        fontWeight: 700,
        letterSpacing: "0.06em",
        textTransform: "uppercase",
        color: theme.palette.common.white,
        bgcolor: accent,
      },
      "& .day": {
        display: "grid",
        alignContent: "center",
        fontSize: FONT.lg,
        fontWeight: 700,
        lineHeight: 1.05,
        color: dark ? theme.palette.common.white : accent,
      },
      "& .weekday": {
        fontSize: 10,
        fontWeight: 600,
        letterSpacing: "0.04em",
        textTransform: "uppercase",
        color: "text.secondary",
      },
    };
  };

/** Full date, the hero's headline. */
export const calendarDetailDateSx = {
  fontSize: FONT.headline,
  fontWeight: 700,
  lineHeight: 1.35,
  ...TABULAR_NUMS,
} satisfies SxProps<Theme>;

/** Relative day + type + status under the date. */
export const calendarDetailTagsSx = {
  display: "flex",
  alignItems: "center",
  flexWrap: "wrap",
  gap: 0.75,
  mt: 0.75,
} satisfies SxProps<Theme>;

/** "Tomorrow", "In 5 days", "2 days ago". */
export const calendarDetailRelativeSx = {
  fontSize: FONT.footnote,
  fontWeight: 600,
  color: "text.secondary",
  mr: 0.25,
} satisfies SxProps<Theme>;

/** Location / organizer: icon + value rows. */
export const calendarDetailFactsSx = {
  display: "grid",
  gridTemplateColumns: { xs: "1fr", sm: "repeat(2, minmax(0, 1fr))" },
  gap: 1.5,
  "& .fact": {
    display: "flex",
    alignItems: "center",
    gap: 1,
    minWidth: 0,
    fontSize: FONT.sm,
    fontWeight: 600,
    overflowWrap: "anywhere",
  },
  "& .fact .MuiSvgIcon-root": { fontSize: 20, color: "text.secondary", flexShrink: 0 },
  "& .muted": { fontWeight: 400, color: "text.secondary" },
} satisfies SxProps<Theme>;

/** Description body text. */
export const calendarDetailDescriptionSx = {
  fontSize: FONT.sm,
  lineHeight: 1.6,
  color: "text.primary",
  whiteSpace: "pre-wrap",
  overflowWrap: "anywhere",
  maxWidth: READING_MEASURE,
} satisfies SxProps<Theme>;

/** Small caption label above a list ("Attachments · 2"). */
export const calendarDetailSectionLabelSx = {
  mb: 1,
  fontSize: FONT.xs,
  fontWeight: 700,
  letterSpacing: "0.04em",
  textTransform: "uppercase",
  color: "text.secondary",
} satisfies SxProps<Theme>;

/** Attachments as a two-column grid of file tiles. */
export const calendarFileGridSx = {
  display: "grid",
  gridTemplateColumns: { xs: "1fr", sm: "repeat(2, minmax(0, 1fr))" },
  gap: 1,
} satisfies SxProps<Theme>;

/** One attachment: name on the left, open icon on the right. */
export const calendarFileButtonSx = {
  justifyContent: "flex-start",
  gap: 0.5,
  width: "100%",
  minWidth: 0,
  px: 1.25,
  py: 1,
  fontWeight: 500,
  textAlign: "left",
  color: "text.primary",
  border: "1px solid",
  borderColor: "divider",
  borderRadius: RADIUS_PX.sm,
  bgcolor: "action.hover",
  "& .name": {
    flex: 1,
    minWidth: 0,
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  },
  "& .MuiButton-startIcon": { color: "primary.main" },
  "& .MuiButton-endIcon": { color: "text.secondary", ml: "auto" },
  "&:hover": { borderColor: "primary.main", bgcolor: "action.selected" },
} satisfies SxProps<Theme>;

/** Shared calendar detail actions  styles style or helper for the related interface. */
export const calendarDetailActionsSx = {
  width: "100%",
  justifyContent: "space-between",
  flexWrap: "wrap",
} satisfies SxProps<Theme>;

/** Shared calendar detail routine actions  styles style or helper for the related interface. */
export const calendarDetailRoutineActionsSx = {
  display: "flex",
  alignItems: "center",
  gap: 1,
  ml: "auto",
} satisfies SxProps<Theme>;

/** Shared calendar file name  styles style or helper for the related interface. */
export const calendarFileNameSx = {
  flex: 1,
  minWidth: 0,
  overflowWrap: "anywhere",
} satisfies SxProps<Theme>;

/** Shared calendar entry form  styles style or helper for the related interface. */
export const calendarEntryFormSx = {
  display: "grid",
  gridTemplateColumns: { xs: "1fr", sm: "repeat(2, minmax(0, 1fr))" },
  alignItems: "start",
  gap: 2,
  "& > *": { minWidth: 0 },
} satisfies SxProps<Theme>;

/** Shared calendar form full row  styles style or helper for the related interface. */
export const calendarFormFullRowSx = {
  gridColumn: { sm: "1 / -1" },
} satisfies SxProps<Theme>;

/* Small text/layout helpers shared across pages. */
/** Shared align start  styles style or helper for the related interface. */
export const alignStartSx = { alignSelf: "flex-start" } satisfies SxProps<Theme>;

/** Shared wrap anywhere  styles style or helper for the related interface. */
export const wrapAnywhereSx = { overflowWrap: "anywhere" } satisfies SxProps<Theme>;

/** Shared pre wrap text  styles style or helper for the related interface. */
export const preWrapTextSx = {
  whiteSpace: "pre-wrap",
  overflowWrap: "anywhere",
  // Long descriptions keep a readable line length.
  maxWidth: READING_MEASURE,
} satisfies SxProps<Theme>;

/* -------------------------------------------------------------------------- */
/* Upcoming events carousel                                                    */
/* -------------------------------------------------------------------------- */

/** Compact panel: one header row, one row of cards. */
export const upcomingPanelSx = {
  display: "grid",
  gap: 0.5,
  px: 1.5,
  py: 1,
  border: "1px solid",
  borderColor: "divider",
  borderRadius: RADIUS_PX.lg,
  bgcolor: "background.paper",
  minWidth: 0,
  flexShrink: 0,
} satisfies SxProps<Theme>;

/** Title on the left; page dots and controls on the right. */
export const upcomingHeaderSx = {
  display: "flex",
  alignItems: "center",
  gap: 1,
  minHeight: 24,
  minWidth: 0,
} satisfies SxProps<Theme>;

/** Panel heading. */
export const upcomingTitleSx = {
  fontSize: FONT.sm,
  fontWeight: 700,
  lineHeight: 1.3,
  whiteSpace: "nowrap",
} satisfies SxProps<Theme>;

/** Dots + pause / prev / next, pushed to the trailing edge. */
export const upcomingControlsSx = {
  display: "flex",
  alignItems: "center",
  gap: 0.25,
  ml: "auto",
  minWidth: 0,
  "& .MuiIconButton-root": { width: 28, height: 28 },
  "& .MuiSvgIcon-root": { fontSize: 20 },
} satisfies SxProps<Theme>;

/**
 * Native horizontal scroller with scroll snapping: swipe on touch, trackpad
 * and shift-wheel on desktop; the buttons and dots scroll by one page.
 */
export const upcomingTrackSx = {
  display: "grid",
  gridAutoFlow: "column",
  // Fixed share of the track so the next card always peeks in at the edge,
  // hinting there is more to scroll: 1 + peek on phones, 1.5 + on tablets,
  // 2.5 from md (40% each).
  gridAutoColumns: {
    xs: "88%",
    sm: "60%",
    md: "40%",
  },
  gap: 1,
  overflowX: "auto",
  overflowY: "hidden",
  scrollSnapType: "x mandatory",
  scrollBehavior: "smooth",
  overscrollBehaviorX: "contain",
  scrollbarWidth: "none",
  "&::-webkit-scrollbar": { display: "none" },
  // Room for focus rings without clipping.
  p: 0.5,
  m: -0.5,
  "@media (prefers-reduced-motion: reduce)": { scrollBehavior: "auto" },
  "&:focus-visible": {
    outline: "2px solid",
    outlineColor: "primary.main",
    outlineOffset: 2,
    borderRadius: RADIUS_PX.md,
  },
} satisfies SxProps<Theme>;

/**
 * One event card: a tear-off date tile beside three text lines. Neutral
 * surface; the entry-type colour lives only in the tile and the type dot.
 */
export const upcomingCardSx =
  (accent: string, cancelled = false): SxProps<Theme> =>
  (theme) => {
    const dark = theme.palette.mode === "dark";
    return {
      ...(cancelled && {
        opacity: 0.72,
        "& .title": { textDecoration: "line-through" },
      }),
      scrollSnapAlign: "start",
      display: "grid",
      gridTemplateColumns: "auto minmax(0, 1fr)",
      alignItems: "center",
      columnGap: 1.5,
      minWidth: 0,
      width: "100%",
      p: 1,
      pr: 1.5,
      textAlign: "left",
      font: "inherit",
      color: "text.primary",
      cursor: "pointer",
      border: "1px solid",
      borderColor: "divider",
      borderRadius: RADIUS_PX.md,
      bgcolor: dark ? alpha(theme.palette.common.white, 0.03) : theme.palette.background.paper,
      transition: `background-color ${MOTION.fast} ${MOTION.easing}, border-color ${MOTION.fast} ${MOTION.easing}, box-shadow ${MOTION.fast} ${MOTION.easing}`,
      "&:hover": {
        borderColor: alpha(accent, dark ? 0.55 : 0.4),
        bgcolor: alpha(accent, dark ? 0.08 : 0.04),
        boxShadow: theme.shadows[1],
      },
      "&:focus-visible": {
        outline: "2px solid",
        outlineColor: theme.palette.primary.main,
        outlineOffset: 2,
      },
      "@media (prefers-reduced-motion: reduce)": { transition: "none" },
    };
  };

/** Small tear-off calendar tile: coloured month strip, day, weekday. */
export const upcomingDateTileSx =
  (accent: string): SxProps<Theme> =>
  (theme) => {
    const dark = theme.palette.mode === "dark";
    return {
      display: "grid",
      gridTemplateRows: "16px 1fr",
      width: 48,
      height: 56,
      overflow: "hidden",
      borderRadius: RADIUS_PX.sm,
      border: "1px solid",
      borderColor: alpha(accent, dark ? 0.45 : 0.3),
      bgcolor: alpha(accent, dark ? 0.14 : 0.06),
      textAlign: "center",
      ...TABULAR_NUMS,
      "& .month": {
        display: "grid",
        placeItems: "center",
        fontSize: 10,
        fontWeight: 700,
        letterSpacing: "0.06em",
        textTransform: "uppercase",
        color: theme.palette.common.white,
        bgcolor: accent,
      },
      "& .day": {
        display: "grid",
        alignContent: "center",
        fontSize: FONT.md,
        fontWeight: 700,
        lineHeight: 1.05,
        color: dark ? theme.palette.common.white : accent,
      },
      "& .weekday": {
        fontSize: 9,
        fontWeight: 600,
        letterSpacing: "0.04em",
        textTransform: "uppercase",
        color: "text.secondary",
      },
    };
  };

/** Text column beside the tile. */
export const upcomingBodySx = {
  display: "grid",
  gap: 0.25,
  minWidth: 0,
} satisfies SxProps<Theme>;

/** Title on the left, relative day chip on the right. */
export const upcomingTitleRowSx = {
  display: "flex",
  alignItems: "center",
  gap: 1,
  minWidth: 0,
} satisfies SxProps<Theme>;

/** Event title, one line. */
export const upcomingCardTitleSx = {
  flex: 1,
  fontSize: FONT.sm,
  fontWeight: 700,
  lineHeight: 1.4,
  minWidth: 0,
  overflow: "hidden",
  textOverflow: "ellipsis",
  whiteSpace: "nowrap",
} satisfies SxProps<Theme>;

/** "Today" / "Tomorrow" / "In 5 days": primary when soon, neutral otherwise. */
export const upcomingWhenChipSx =
  (soon: boolean): SxProps<Theme> =>
  (theme) => ({
    flexShrink: 0,
    px: 1,
    height: 20,
    display: "inline-flex",
    alignItems: "center",
    borderRadius: RADIUS_PX.pill,
    fontSize: 11,
    fontWeight: 700,
    whiteSpace: "nowrap",
    ...TABULAR_NUMS,
    color: soon ? "primary.main" : "text.secondary",
    bgcolor: soon
      ? alpha(theme.palette.primary.main, theme.palette.mode === "dark" ? 0.18 : 0.1)
      : "action.hover",
  });

/** Description, one line. */
export const upcomingCardDescriptionSx = {
  fontSize: FONT.xs,
  color: "text.secondary",
  lineHeight: 1.4,
  overflow: "hidden",
  textOverflow: "ellipsis",
  whiteSpace: "nowrap",
} satisfies SxProps<Theme>;

/** One-line meta: ● type · location · organizer · files. */
export const upcomingMetaSx =
  (accent: string): SxProps<Theme> =>
  (theme) => ({
    display: "flex",
    alignItems: "center",
    columnGap: 1.25,
    rowGap: 0.25,
    // Phones wrap (the page scrolls there); wider screens keep one line.
    flexWrap: { xs: "wrap", sm: "nowrap" },
    minWidth: 0,
    overflow: "hidden",
    whiteSpace: "nowrap",
    fontSize: FONT.xs,
    lineHeight: 1.4,
    color: "text.secondary",
    ...TABULAR_NUMS,
    "& .type": {
      display: "inline-flex",
      alignItems: "center",
      gap: 0.5,
      flexShrink: 0,
      fontWeight: 600,
      color: theme.palette.mode === "dark" ? alpha(theme.palette.common.white, 0.85) : accent,
      "&::before": {
        content: '""',
        width: 6,
        height: 6,
        borderRadius: RADIUS_PX.pill,
        bgcolor: accent,
      },
    },
    "& .item": {
      display: "inline-flex",
      alignItems: "center",
      gap: 0.25,
      minWidth: 0,
    },
    "& .item > span": { overflow: "hidden", textOverflow: "ellipsis" },
    "& .item.files": { flexShrink: 0 },
    "& .MuiSvgIcon-root": { fontSize: 14, flexShrink: 0 },
  });

/** Page dots, inline in the header. */
export const upcomingDotsSx = {
  display: "flex",
  alignItems: "center",
  minWidth: 0,
  overflow: "hidden",
} satisfies SxProps<Theme>;

/** One page dot (24px hit area); the active one stretches into a capsule. */
export const upcomingDotSx = (active: boolean): SxProps<Theme> => ({
  width: active ? 28 : 16,
  height: 24,
  p: 0,
  border: 0,
  bgcolor: "transparent",
  cursor: "pointer",
  display: "grid",
  placeItems: "center",
  flexShrink: 0,
  transition: `width ${MOTION.base} ${MOTION.easing}`,
  "&::after": {
    content: '""',
    display: "block",
    width: active ? 18 : 6,
    height: 6,
    borderRadius: RADIUS_PX.pill,
    bgcolor: active ? "primary.main" : "action.disabled",
    transition: `width ${MOTION.base} ${MOTION.easing}, background-color ${MOTION.base} ${MOTION.easing}`,
  },
  "&:focus-visible": {
    outline: "2px solid",
    outlineColor: "primary.main",
    borderRadius: RADIUS_PX.pill,
  },
  "@media (prefers-reduced-motion: reduce)": {
    transition: "none",
    "&::after": { transition: "none" },
  },
});

/** Loading placeholder card. */
export const upcomingSkeletonSx = {
  height: 68,
  borderRadius: RADIUS_PX.md,
} satisfies SxProps<Theme>;

/** Icon + message inside the empty state. */
export const upcomingEmptyMessageSx = {
  display: "flex",
  alignItems: "center",
  gap: 1,
} satisfies SxProps<Theme>;

/** Empty / error state inside the panel. */
export const upcomingEmptySx = {
  display: "flex",
  alignItems: "center",
  justifyContent: "space-between",
  flexWrap: "wrap",
  gap: 1,
  px: 1.5,
  py: 1,
  border: "1px dashed",
  borderColor: "divider",
  borderRadius: RADIUS_PX.md,
  color: "text.secondary",
} satisfies SxProps<Theme>;

/* -------------------------------------------------------------------------- */
/* Day panel / "+N more" agenda row                                            */
/* -------------------------------------------------------------------------- */

/** Accent bar, text column and an open chevron. */
export const entryAgendaSx =
  (accent: string, cancelled = false): SxProps<Theme> =>
  (theme) => ({
    display: "grid",
    gridTemplateColumns: "4px minmax(0, 1fr) auto",
    alignItems: "stretch",
    columnGap: 1.25,
    width: "100%",
    minWidth: 0,
    ...(cancelled && {
      opacity: 0.72,
      "& .title": { textDecoration: "line-through" },
    }),
    "& .bar": { borderRadius: RADIUS_PX.pill, bgcolor: accent },
    "& .chevron": {
      alignSelf: "center",
      fontSize: 20,
      color: "text.disabled",
      transition: `transform ${MOTION.fast} ${MOTION.easing}, color ${MOTION.fast} ${MOTION.easing}`,
    },
    ".MuiButtonBase-root:hover > & .chevron, .Mui-focusVisible > & .chevron": {
      color: "text.secondary",
      transform: "translateX(2px)",
    },
    "& .type": {
      fontWeight: 700,
      color: theme.palette.mode === "dark" ? alpha(theme.palette.common.white, 0.85) : accent,
    },
    "@media (prefers-reduced-motion: reduce)": {
      "& .chevron": { transition: "none" },
    },
  });

/** Title, meta line and description stacked. */
export const entryAgendaBodySx = {
  display: "grid",
  gap: 0.5,
  minWidth: 0,
} satisfies SxProps<Theme>;

/** Title with an optional (non-default) status pill. */
export const entryAgendaTitleRowSx = {
  display: "flex",
  alignItems: "center",
  gap: 1,
  minWidth: 0,
  "& .title": {
    fontSize: FONT.sm,
    fontWeight: 700,
    lineHeight: 1.4,
    overflowWrap: "anywhere",
  },
} satisfies SxProps<Theme>;

/** Type · location · organizer · files. */
export const entryAgendaMetaSx = {
  display: "flex",
  alignItems: "center",
  flexWrap: "wrap",
  columnGap: 1.25,
  rowGap: 0.25,
  fontSize: FONT.xs,
  lineHeight: 1.4,
  color: "text.secondary",
  "& .item": { display: "inline-flex", alignItems: "center", gap: 0.25, minWidth: 0 },
  "& .MuiSvgIcon-root": { fontSize: 14, flexShrink: 0 },
} satisfies SxProps<Theme>;

/** Description preview, two lines. */
export const entryAgendaDescriptionSx = {
  fontSize: FONT.footnote,
  lineHeight: 1.45,
  color: "text.secondary",
  display: "-webkit-box",
  WebkitLineClamp: 2,
  WebkitBoxOrient: "vertical",
  overflow: "hidden",
  overflowWrap: "anywhere",
} satisfies SxProps<Theme>;
