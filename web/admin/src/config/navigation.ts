// Console navigation: sections in menu order and their pages.

export interface NavPage {
  key: string;
  icon: string;
  label: string;
  group?: string;
}

export interface NavSection {
  key: string;
  icon: string;
  label: string;
  layer: string;
  pages: NavPage[];
}

/** First path segment of a detail route, mapped to the section that owns it. */
export const detailSection: Record<string, string> = {
  user: "access",
  vendor: "access",
  assistant: "assistants",
  collection: "knowledge",
  agent: "agents",
  agentrun: "agents",
  workflow: "workflows",
  wfrun: "workflows",
};

export const navSections: NavSection[] = [
  {
    key: "overview",
    icon: "act",
    label: "Overview",
    layer: "",
    pages: [],
  },
  {
    key: "assistants",
    icon: "chat",
    label: "Assistants",
    layer: "Converse · Weave",
    pages: [
      {
        key: "library",
        icon: "grid",
        label: "Library",
      },
      {
        key: "staff",
        icon: "users",
        label: "Staff-built",
      },
      {
        key: "owners",
        icon: "pencil",
        label: "Owner changes",
      },
    ],
  },
  {
    key: "knowledge",
    icon: "book",
    label: "Knowledge",
    layer: "Vault · Lens",
    pages: [
      {
        key: "collections",
        icon: "folder",
        label: "Collections",
      },
      {
        key: "sources",
        icon: "plug",
        label: "Sources",
      },
      {
        key: "gaps",
        icon: "search",
        label: "Content gaps",
      },
      {
        key: "retrieval",
        icon: "sliders",
        label: "Search settings",
      },
      {
        key: "sensitive",
        icon: "eye",
        label: "Sensitive content",
      },
      { key: "ingestions", icon: "plus", label: "Add documents" },
      { key: "quality", icon: "check", label: "Read quality" },
      { key: "quarantine", icon: "alert", label: "Quarantine" },
    ],
  },
  {
    key: "guardrails",
    icon: "shield",
    label: "Guardrails",
    layer: "Shield · guardrails and safety",
    pages: [
      {
        key: "overview",
        icon: "act",
        label: "Overview",
      },
      {
        key: "checks",
        icon: "filter",
        label: "Checks",
      },
      {
        key: "pii",
        icon: "eye",
        label: "Personal data",
      },
      {
        key: "topics",
        icon: "type",
        label: "Topic rails",
      },
      {
        key: "decisions",
        icon: "book",
        label: "Decision log",
      },
      {
        key: "policies",
        icon: "file",
        label: "Assistant policies",
      },
      {
        key: "redteam",
        icon: "alert",
        label: "Red-team tests",
      },
      {
        key: "maturity",
        icon: "bar",
        label: "Maturity",
      },
    ],
  },
  {
    key: "agents",
    icon: "bot",
    label: "Agents",
    layer: "Weave · Relay · governed agents",
    pages: [
      {
        key: "overview",
        icon: "act",
        label: "Overview",
      },
      {
        key: "registry",
        icon: "grid",
        label: "Agent registry",
      },
      {
        key: "runs",
        icon: "layers",
        label: "Runs & kill switch",
      },
      {
        key: "approvals",
        icon: "clock",
        label: "Approvals",
      },
      {
        key: "policy",
        icon: "shield",
        label: "Autonomy policy",
      },
      {
        key: "tools",
        icon: "plug",
        label: "Connectors",
      },
      {
        key: "audit",
        icon: "book",
        label: "Agent audit",
      },
    ],
  },
  {
    key: "workflows",
    icon: "flow",
    label: "Workflows",
    layer: "Fixed steps · people approve · AI where allowed",
    pages: [
      {
        key: "overview",
        icon: "act",
        label: "Overview",
      },
      {
        key: "all",
        icon: "grid",
        label: "All workflows",
      },
      {
        key: "templates",
        icon: "book",
        label: "Templates",
      },
      {
        key: "runs",
        icon: "layers",
        label: "Runs",
      },
      {
        key: "tasks",
        icon: "user",
        label: "Tasks with people",
      },
      {
        key: "forms",
        icon: "file",
        label: "Start forms",
      },
    ],
  },
  {
    key: "monitoring",
    icon: "bar",
    label: "Monitoring & audit",
    layer: "Pulse · every answer, cost and risk",
    pages: [
      {
        key: "usage",
        icon: "users",
        label: "Usage & adoption",
      },
      {
        key: "value",
        icon: "sparkle",
        label: "Value report",
      },
      {
        key: "cost",
        icon: "bar",
        label: "Cost by department",
      },
      {
        key: "audit",
        icon: "book",
        label: "Audit log",
      },
      {
        key: "feedback",
        icon: "cmt",
        label: "Staff feedback",
      },
      {
        key: "traces",
        icon: "layers",
        label: "Traces",
      },
      {
        key: "alerts",
        icon: "bell",
        label: "Alerts",
      },
      {
        key: "compliance",
        icon: "shield",
        label: "Compliance evidence",
      },
    ],
  },
  {
    key: "access",
    icon: "users",
    label: "Users & access",
    layer: "Keystone · sign-in and permissions",
    pages: [
      {
        key: "users",
        icon: "users",
        label: "Users",
        group: "People",
      },
      {
        key: "create",
        icon: "plus",
        label: "Create & onboard",
        group: "People",
      },
      {
        key: "lifecycle",
        icon: "retry",
        label: "Joiners, movers, leavers",
        group: "People",
      },
      {
        key: "delegations",
        icon: "arrow",
        label: "Delegations",
        group: "People",
      },
      {
        key: "departments",
        icon: "grid",
        label: "Departments",
        group: "Permissions",
      },
      {
        key: "groups",
        icon: "layers",
        label: "Groups",
        group: "Permissions",
      },
      {
        key: "roles",
        icon: "key",
        label: "Admin roles",
        group: "Permissions",
      },
      {
        key: "features",
        icon: "sliders",
        label: "Feature permissions",
        group: "Permissions",
      },
      {
        key: "templates",
        icon: "grid",
        label: "Access templates",
        group: "Permissions",
      },
      {
        key: "documents",
        icon: "lock",
        label: "Document permissions",
        group: "Permissions",
      },
      {
        key: "tester",
        icon: "search",
        label: "Permission tester",
        group: "Permissions",
      },
      {
        key: "vendors",
        icon: "briefcase",
        label: "Vendors & partners",
        group: "External users",
      },
      {
        key: "consumers",
        icon: "globe",
        label: "Consumer channels",
        group: "External users",
      },
      {
        key: "external",
        icon: "act",
        label: "External activity",
        group: "External users",
      },
      {
        key: "reviews",
        icon: "check",
        label: "Access reviews",
        group: "Oversight",
      },
      {
        key: "requests",
        icon: "mail",
        label: "Requests",
        group: "Oversight",
      },
      {
        key: "sessions",
        icon: "server",
        label: "Sessions & devices",
        group: "Oversight",
      },
      {
        key: "service",
        icon: "plug",
        label: "Service accounts",
        group: "Oversight",
      },
      {
        key: "directory",
        icon: "link",
        label: "Directory & SSO",
        group: "Sign-in",
      },
      {
        key: "signin",
        icon: "shield",
        label: "Sign-in policies",
        group: "Sign-in",
      },
    ],
  },
  {
    key: "integrations",
    icon: "plug",
    label: "Integrations",
    layer: "Relay · connectors and automation",
    pages: [
      {
        key: "installed",
        icon: "plug",
        label: "Connectors",
      },
      {
        key: "tools",
        icon: "sliders",
        label: "All tools",
      },
      {
        key: "catalog",
        icon: "grid",
        label: "Catalog (149)",
      },
      {
        key: "approvals",
        icon: "clock",
        label: "Approval queue",
      },
      {
        key: "channels",
        icon: "chat",
        label: "Channels",
      },
      {
        key: "automation",
        icon: "zap",
        label: "Portal automation",
      },
      {
        key: "custom",
        icon: "code",
        label: "Custom MCP servers",
      },
    ],
  },
  {
    key: "gateway",
    icon: "zap",
    label: "AI gateway",
    layer: "Conduit · one front door for every model",
    pages: [
      {
        key: "overview",
        icon: "act",
        label: "Overview",
      },
      {
        key: "routing",
        icon: "layers",
        label: "Models & routing",
      },
      {
        key: "budgets",
        icon: "bar",
        label: "Budgets",
      },
      {
        key: "keys",
        icon: "key",
        label: "Apps & keys",
      },
      {
        key: "requests",
        icon: "book",
        label: "Request log",
      },
      {
        key: "policies",
        icon: "lock",
        label: "Gateway policies",
      },
    ],
  },
  {
    key: "quality",
    icon: "check",
    label: "Testing & release",
    layer: "Proof · nothing goes live until it passes",
    pages: [
      {
        key: "gates",
        icon: "shield",
        label: "Release gates",
      },
      {
        key: "runs",
        icon: "act",
        label: "Evaluation runs",
      },
      {
        key: "testsets",
        icon: "book",
        label: "Test sets",
      },
      {
        key: "review",
        icon: "cmt",
        label: "Review queue",
      },
      {
        key: "playground",
        icon: "layers",
        label: "Playground",
      },
    ],
  },
  {
    key: "models",
    icon: "cpu",
    label: "Models & GPUs",
    layer: "Cortex · Forge · Foundry",
    pages: [
      {
        key: "catalog",
        icon: "layers",
        label: "Model register",
      },
      {
        key: "origin",
        icon: "globe",
        label: "Origin policy",
      },
      {
        key: "serving",
        icon: "server",
        label: "GPU serving",
      },
      {
        key: "capacity",
        icon: "bar",
        label: "Capacity planner",
      },
      {
        key: "adapters",
        icon: "sparkle",
        label: "Customisation",
      },
    ],
  },
  {
    key: "deployment",
    icon: "server",
    label: "Deployment",
    layer: "Bedrock · your racks or an Indian cloud region",
    pages: [
      {
        key: "environment",
        icon: "server",
        label: "Environment",
      },
      {
        key: "network",
        icon: "lock",
        label: "Network zone",
      },
      {
        key: "updates",
        icon: "dl",
        label: "Updates",
      },
      {
        key: "keys",
        icon: "key",
        label: "Keys & secrets",
      },
      {
        key: "provenance",
        icon: "book",
        label: "Provenance register",
      },
      {
        key: "backup",
        icon: "archive",
        label: "Backup & DR",
      },
    ],
  },
  {
    key: "settings",
    icon: "gear",
    label: "Settings",
    layer: "",
    pages: [
      {
        key: "org",
        icon: "layers",
        label: "Organisation",
      },
      {
        key: "edition",
        icon: "sparkle",
        label: "Edition & support",
      },
      {
        key: "branding",
        icon: "sparkle",
        label: "Branding & banners",
      },
      {
        key: "data",
        icon: "lock",
        label: "Data & privacy",
      },
      {
        key: "notifications",
        icon: "bell",
        label: "Notifications",
      },
      {
        key: "api",
        icon: "code",
        label: "Admin API & webhooks",
      },
    ],
  },
];
