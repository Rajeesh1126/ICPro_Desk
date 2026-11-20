/**
 * Recovery for "stale build" errors after a deploy.
 *
 * File names in a production build are content-hashed. A tab opened before a
 * deploy still asks for the old names (e.g. `HomePage-CxrMjh_z.js`); the
 * server no longer has them and answers with index.html, so the browser
 * reports "Failed to fetch dynamically imported module" / a MIME-type error.
 * Reloading picks up the new index.html and its new file names.
 */

const RELOAD_KEY = "staleBuildReloadAt";
/** One automatic reload per window, so a real outage cannot cause a reload loop. */
const RELOAD_COOLDOWN_MS = 60_000;

const CHUNK_ERROR_PATTERN =
  /Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed|Unable to preload CSS|module script/i;

/** True for the browser errors a missing (renamed) build file produces. */
export function isStaleBuildError(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error ?? "");
  return CHUNK_ERROR_PATTERN.test(message);
}

/**
 * Reloads the page to load the current build. Returns false (and does
 * nothing) when it already reloaded within the cooldown, so the caller can
 * fall back to showing the error instead.
 */
export function reloadForNewBuild(): boolean {
  if (reloading) return true;
  try {
    const last = Number(sessionStorage.getItem(RELOAD_KEY));
    if (last && Date.now() - last < RELOAD_COOLDOWN_MS) return false;
    sessionStorage.setItem(RELOAD_KEY, String(Date.now()));
  } catch {
    // Storage unavailable: reload anyway; the browser's own cache limits loops.
  }
  reloading = true;
  window.location.reload();
  return true;
}

let reloading = false;

/**
 * Vite fires this when a dynamic import or its preloaded files fail. The
 * error is not cancelled: callers (lazyPages) see it, find the reload
 * already under way, and wait instead of rendering an error.
 */
export function installStaleBuildRecovery() {
  window.addEventListener("vite:preloadError", () => {
    reloadForNewBuild();
  });
}
