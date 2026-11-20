/**
 * Page a user lands on after signing in when no return path applies: ICPro
 * Calendar ("/Home") for users who may view it, otherwise Budget Summary,
 * so nobody lands on a 403 right after signing in.
 */
export const defaultLandingPath = () =>
  getStoredPermissions().has("view_calendarentry") ? "/Home" : "/Home/BudgetSummary";

/** Permissions saved from the login response for UI access checks. */
export const getStoredPermissions = () => {
  try {
    const permissions = JSON.parse(localStorage.getItem("permissions") ?? "[]");
    return new Set(
      Array.isArray(permissions)
        ? permissions.filter(
            (permission): permission is string =>
              typeof permission === "string",
          )
        : [],
    );
  } catch {
    return new Set<string>();
  }
};
