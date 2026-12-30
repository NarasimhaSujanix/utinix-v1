import { afterEach, describe, expect, it, vi } from "vitest";
import type { Me, MeFlags } from "services/api/types";

const auth = vi.hoisted(() => ({ me: null as Me | null }));
vi.mock("providers/AuthProvider", () => ({ useAuth: () => ({ me: auth.me }) }));

const meWith = (flags: Partial<MeFlags>): Me => ({
  user: { id: "u1", name: "Test User" },
  workspaces: [],
  flags: { groups: [], roles: [], app: "workspace", level: "mfa", permissions: [], withheld_roles: [], ...flags },
});

const render = async (adminUrl?: string): Promise<string> => {
  vi.resetModules();
  if (adminUrl !== undefined) vi.stubEnv("VITE_ADMIN_URL", adminUrl);
  // Import the renderer and MenuList after the reset too, so they share one React and MUI with it.
  const { renderToStaticMarkup } = await import("react-dom/server");
  const { default: MenuList } = await import("@mui/material/MenuList");
  const { default: AdminConsoleMenuItem } = await import("./AdminConsoleMenuItem");
  const html = renderToStaticMarkup(
    <MenuList>
      <AdminConsoleMenuItem label="Admin console" icon="material-symbols:shield-outline-rounded" />
    </MenuList>,
  );
  return html.includes("<a") ? html : "";
};

afterEach(() => {
  vi.unstubAllEnvs();
  auth.me = null;
});

describe("AdminConsoleMenuItem", () => {
  it("is hidden from someone with no admin role", async () => {
    auth.me = meWith({ roles: ["staff"] });
    expect(await render()).toBe("");
  });

  it("is hidden before /me has loaded", async () => {
    expect(await render()).toBe("");
  });

  it("links to VITE_ADMIN_URL in the same tab for an admin", async () => {
    auth.me = meWith({ roles: ["auditor"] });
    const html = await render("https://192.168.0.127:5444");
    expect(html).toContain('href="https://192.168.0.127:5444"');
    expect(html).toContain("Admin console");
    expect(html).not.toContain("target=");
  });

  it("shows for an admin role withheld until the console's stronger sign-in", async () => {
    auth.me = meWith({ withheld_roles: ["platform_admin"] });
    expect(await render()).toContain('href="/admin"');
  });
});
