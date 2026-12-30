import type { Me } from "services/api/types";

// Roles that may use the admin console (web/admin). The chat is a workspace session, so an admin
// role can sit in withheld_roles until the console's stronger sign-in brings it into force
// (ADR 0011, AD-SH-01); holding the role either way shows the link. The console checks again.
export const ADMIN_CONSOLE_ROLES: readonly string[] = ["platform_admin", "knowledge_owner", "auditor"];

export const canOpenAdminConsole = (me: Me | null): boolean => {
  const flags = me?.flags;
  if (flags === undefined) return false;
  return [...flags.roles, ...flags.withheld_roles].some((r) => ADMIN_CONSOLE_ROLES.includes(r));
};
