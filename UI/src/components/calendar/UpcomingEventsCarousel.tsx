import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import dayjs, { type Dayjs } from "dayjs";
import { Box, Button, IconButton, Skeleton, Tooltip, Typography } from "@mui/material";
import { useReducedMotion } from "motion/react";
import { relativeDay } from "@/utils/relativeDay";
import ChevronLeftRoundedIcon from "@mui/icons-material/ChevronLeftRounded";
import ChevronRightRoundedIcon from "@mui/icons-material/ChevronRightRounded";
import PlaceOutlinedIcon from "@mui/icons-material/PlaceOutlined";
import PersonOutlineOutlinedIcon from "@mui/icons-material/PersonOutlineOutlined";
import AttachFileOutlinedIcon from "@mui/icons-material/AttachFileOutlined";
import AddOutlinedIcon from "@mui/icons-material/AddOutlined";
import EventAvailableOutlinedIcon from "@mui/icons-material/EventAvailableOutlined";
import {
  upcomingPanelSx,
  upcomingHeaderSx,
  upcomingTitleSx,
  upcomingControlsSx,
  upcomingTrackSx,
  upcomingCardSx,
  upcomingDateTileSx,
  upcomingBodySx,
  upcomingTitleRowSx,
  upcomingWhenChipSx,
  upcomingCardTitleSx,
  upcomingCardDescriptionSx,
  upcomingMetaSx,
  upcomingDotsSx,
  upcomingDotSx,
  upcomingEmptySx,
  upcomingEmptyMessageSx,
  upcomingSkeletonSx,
} from "@/styles/common";

/** The fields of a calendar entry the carousel shows. */
export interface UpcomingEntry {
  id: number;
  title: string;
  description: string;
  entry_type: string;
  status: string;
  location: string;
  created_by_name: string;
  files?: unknown[];
}

interface UpcomingEventsCarouselProps<T extends UpcomingEntry> {
  entries: T[];
  /** The calendar day an entry belongs to. */
  dateOf: (entry: T) => Dayjs;
  /** Accent colour per entry type. */
  colorOf: (entry: T) => string;
  loading?: boolean;
  error?: boolean;
  /** Days after today to include (today is always included). */
  days?: number;
  onOpen: (entry: T) => void;
  onCreate?: () => void;
  onRetry?: () => void;
}

/** Autoplay step: long enough to read a card. */
const AUTOPLAY_MS = 6000;
const capitalize = (value: string) => value.charAt(0).toUpperCase() + value.slice(1);

/**
 * Paging by whole cards. Cards are a fixed share of the track (40% on
 * desktop) so the next one peeks in; a "page" is the number of cards that
 * fit fully, and each page starts on a card edge.
 */
const trackLayout = (track: HTMLElement) => {
  const cards = Array.from(track.children) as HTMLElement[];
  const first = cards[0];
  const max = track.scrollWidth - track.clientWidth;
  if (!first || track.clientWidth === 0 || max <= 2) {
    return { cards, perPage: Math.max(1, cards.length), step: 0, count: 1, max: 0 };
  }
  const step = (cards[1]?.offsetLeft ?? first.offsetLeft + first.offsetWidth) - first.offsetLeft;
  const perPage = Math.max(1, Math.floor((track.clientWidth + 1) / step));
  // The last page may hold fewer cards; it ends at the track's end.
  const count = Math.ceil((cards.length - perPage) / perPage) + 1;
  return { cards, perPage, step, count, max };
};

/** Page count and current page of the track. */
const trackPages = (track: HTMLElement) => {
  const { cards, perPage, step, count, max } = trackLayout(track);
  if (count === 1) return { count: 1, index: 0 };
  if (track.scrollLeft >= max - 2) return { count, index: count - 1 };
  const origin = cards[0].offsetLeft;
  // Half-card tolerance absorbs the track's focus-ring padding and snapping.
  const firstVisible = cards.findIndex(
    (card) => card.offsetLeft - origin >= track.scrollLeft - step / 2,
  );
  return { count, index: Math.min(count - 1, Math.round(Math.max(0, firstVisible) / perPage)) };
};

/** Scroll so the page's first card sits at the start (clamped to the end). */
const scrollToPage = (track: HTMLElement | null, index: number) => {
  if (!track) return;
  const { cards, perPage, max } = trackLayout(track);
  const card = cards[Math.min(cards.length - 1, Math.max(0, index) * perPage)];
  if (!card) return;
  const left = card.offsetLeft - cards[0].offsetLeft;
  track.scrollTo({ left: Math.max(0, Math.min(max, left)) });
};

/**
 * Upcoming calendar entries (today through the next `days` days) as a
 * swipeable, snapping carousel. Autoplays gently, pausing on hover, focus,
 * hidden tabs and reduced motion.
 */
export default function UpcomingEventsCarousel<T extends UpcomingEntry>({
  entries,
  dateOf,
  colorOf,
  loading = false,
  error = false,
  days = 7,
  onOpen,
  onCreate,
  onRetry,
}: UpcomingEventsCarouselProps<T>) {
  const headingId = useId();
  const trackRef = useRef<HTMLDivElement>(null);
  const reducedMotion = Boolean(useReducedMotion());
  const [pageCount, setPageCount] = useState(1);
  const [pageIndex, setPageIndex] = useState(0);
  const [interacting, setInteracting] = useState(false);
  const [tabHidden, setTabHidden] = useState(() => document.hidden);

  const today = dayjs().startOf("day");
  const windowEnd = today.add(days, "day");
  // A handful of entries at most: cheap enough to derive on every render.
  const upcoming = entries
    .map((entry) => ({ entry, date: dateOf(entry) }))
    .filter(
      ({ date }) =>
        date.isValid() && !date.isBefore(today, "day") && !date.isAfter(windowEnd, "day"),
    )
    .sort(
      (a, b) =>
        a.date.valueOf() - b.date.valueOf() || a.entry.title.localeCompare(b.entry.title),
    );

  // Pages are measured from the scroller itself, so the CSS breakpoints
  // decide how many cards fit on a page. The observer's first callback
  // gives the initial measurement.
  useEffect(() => {
    const track = trackRef.current;
    if (!track) return;
    const measure = () => {
      const { count, index } = trackPages(track);
      setPageCount(count);
      setPageIndex(index);
    };
    let frame = 0;
    const onScroll = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(measure);
    };
    track.addEventListener("scroll", onScroll, { passive: true });
    const observer = new ResizeObserver(measure);
    observer.observe(track);
    return () => {
      cancelAnimationFrame(frame);
      track.removeEventListener("scroll", onScroll);
      observer.disconnect();
    };
  }, [upcoming.length, loading]);

  useEffect(() => {
    const onVisibility = () => setTabHidden(document.hidden);
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, []);

  const goTo = (index: number) => scrollToPage(trackRef.current, index);

  // Autoplay stops while the pointer or focus is on the carousel, when the
  // tab is hidden, and for viewers who prefer reduced motion.
  const playing = !reducedMotion && pageCount > 1;
  useEffect(() => {
    if (!playing || interacting || tabHidden) return;
    const timer = window.setInterval(() => {
      scrollToPage(trackRef.current, pageIndex >= pageCount - 1 ? 0 : pageIndex + 1);
    }, AUTOPLAY_MS);
    return () => window.clearInterval(timer);
  }, [playing, interacting, tabHidden, pageIndex, pageCount]);

  const onTrackKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const moves: Record<string, number> = {
      ArrowLeft: pageIndex - 1,
      ArrowRight: pageIndex + 1,
      Home: 0,
      End: pageCount - 1,
    };
    if (!(event.key in moves)) return;
    event.preventDefault();
    goTo(moves[event.key]);
  };

  const showTrack = loading || (!error && upcoming.length > 0);
  const paged = showTrack && !loading && pageCount > 1;

  return (
    <Box
      component="section"
      aria-labelledby={headingId}
      aria-roledescription="carousel"
      sx={upcomingPanelSx}
      onMouseEnter={() => setInteracting(true)}
      onMouseLeave={() => setInteracting(false)}
      onFocus={() => setInteracting(true)}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
          setInteracting(false);
        }
      }}
    >
      <Box sx={upcomingHeaderSx}>
        <Typography id={headingId} component="h2" sx={upcomingTitleSx}>
          Upcoming events
        </Typography>
        {paged && (
          <Box sx={upcomingControlsSx}>
            <Box sx={upcomingDotsSx}>
              {Array.from({ length: pageCount }, (_, index) => (
                <Box
                  key={index}
                  component="button"
                  type="button"
                  aria-label={`Go to page ${index + 1} of ${pageCount}`}
                  aria-current={index === pageIndex ? "true" : undefined}
                  onClick={() => goTo(index)}
                  sx={upcomingDotSx(index === pageIndex)}
                />
              ))}
            </Box>
            <Tooltip title="Previous">
              <span>
                <IconButton
                  size="small"
                  aria-label="Previous upcoming events"
                  disabled={pageIndex === 0}
                  onClick={() => goTo(pageIndex - 1)}
                >
                  <ChevronLeftRoundedIcon />
                </IconButton>
              </span>
            </Tooltip>
            <Tooltip title="Next">
              <span>
                <IconButton
                  size="small"
                  aria-label="Next upcoming events"
                  disabled={pageIndex >= pageCount - 1}
                  onClick={() => goTo(pageIndex + 1)}
                >
                  <ChevronRightRoundedIcon />
                </IconButton>
              </span>
            </Tooltip>
          </Box>
        )}
      </Box>

      {error && !loading && (
        <Box sx={upcomingEmptySx} role="alert">
          <Typography variant="body2">Upcoming events could not be loaded.</Typography>
          {onRetry && (
            <Button size="small" onClick={onRetry}>
              Try again
            </Button>
          )}
        </Box>
      )}

      {!error && !loading && upcoming.length === 0 && (
        <Box sx={upcomingEmptySx}>
          <Box sx={upcomingEmptyMessageSx}>
            <EventAvailableOutlinedIcon fontSize="small" />
            <Typography variant="body2">
              Nothing scheduled for the next {days} days.
            </Typography>
          </Box>
          {onCreate && (
            <Button size="small" startIcon={<AddOutlinedIcon />} onClick={onCreate}>
              New entry
            </Button>
          )}
        </Box>
      )}

      {showTrack && (
        <Box
          ref={trackRef}
          role="group"
          aria-label={`Upcoming events, page ${pageIndex + 1} of ${pageCount}`}
          tabIndex={0}
          onKeyDown={onTrackKeyDown}
          sx={upcomingTrackSx}
        >
          {loading
            ? Array.from({ length: 4 }, (_, index) => (
                <Skeleton key={index} variant="rounded" sx={upcomingSkeletonSx} />
              ))
            : upcoming.map(({ entry, date }, index) => {
                const accent = colorOf(entry);
                const relative = relativeDay(date, today);
                const soon = date.diff(today, "day") <= 1;
                const type = capitalize(entry.entry_type);
                const location = entry.location || "No location specified";
                const organizer = entry.created_by_name || "Organizer unavailable";
                const fileCount = entry.files?.length ?? 0;
                const files = `${fileCount} reference ${fileCount === 1 ? "file" : "files"}`;
                return (
                  <Box
                    key={entry.id}
                    component="button"
                    type="button"
                    aria-roledescription="slide"
                    aria-label={[
                      entry.title,
                      type,
                      // Status is no longer shown; cancelled cards are struck
                      // through, so say so for screen readers too.
                      entry.status === "cancelled" ? "Cancelled" : "",
                      `${relative}, ${date.format("dddd DD MMMM")}`,
                      location,
                      `Organizer ${organizer}`,
                      fileCount ? files : "",
                      `${index + 1} of ${upcoming.length}. Open details`,
                    ]
                      .filter(Boolean)
                      .join(", ")}
                    onClick={() => onOpen(entry)}
                    sx={upcomingCardSx(accent, entry.status === "cancelled")}
                  >
                    <Box component="span" sx={upcomingDateTileSx(accent)} aria-hidden>
                      <span className="month">{date.format("MMM")}</span>
                      <span className="day">
                        {date.format("D")}
                        <span className="weekday">{date.format("ddd")}</span>
                      </span>
                    </Box>
                    <Box component="span" sx={upcomingBodySx} aria-hidden>
                      <Box component="span" sx={upcomingTitleRowSx}>
                        <Typography component="span" className="title" sx={upcomingCardTitleSx}>
                          {entry.title}
                        </Typography>
                        <Box component="span" sx={upcomingWhenChipSx(soon)}>
                          {relative}
                        </Box>
                      </Box>
                      {entry.description && (
                        <Typography component="span" sx={upcomingCardDescriptionSx}>
                          {entry.description}
                        </Typography>
                      )}
                      <Box component="span" sx={upcomingMetaSx(accent)}>
                        <span className="type">{type}</span>
                        {entry.location && (
                          <span className="item">
                            <PlaceOutlinedIcon />
                            <span>{entry.location}</span>
                          </span>
                        )}
                        {entry.created_by_name && (
                          <span className="item">
                            <PersonOutlineOutlinedIcon />
                            <span>{entry.created_by_name}</span>
                          </span>
                        )}
                        {fileCount > 0 && (
                          <span className="item files">
                            <AttachFileOutlinedIcon />
                            <span>{fileCount}</span>
                          </span>
                        )}
                      </Box>
                    </Box>
                  </Box>
                );
              })}
        </Box>
      )}
    </Box>
  );
}
