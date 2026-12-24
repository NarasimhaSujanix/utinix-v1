// Where a mock build may start MSW (issue #156, #54). A mock build answers every API call with
// fixture data, so on any host but the developer's own machine it would look like a working
// product while saving nothing. It starts there only when the build opts in to a public demo.

const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]", "::1"]);

export const isLocalHost = (hostname: string): boolean => {
  const h = hostname.toLowerCase();
  return LOCAL_HOSTS.has(h) || h.endsWith(".localhost");
};

/** Throws, with a message fit to show on the page, when MSW must not start on this host. */
export const assertMockHostAllowed = (hostname: string, publicDemo: boolean): void => {
  if (publicDemo || isLocalHost(hostname)) return;
  throw new Error(
    `This is a mock build (VITE_FEATURE_MOCK=1) served from ${hostname}. Mock builds run only on ` +
      "localhost, so the mock API was not started. Build without VITE_FEATURE_MOCK for a real " +
      "deployment, or add VITE_FEATURE_MOCK_PUBLIC=1 for a public demo.",
  );
};
