import { adminUrl } from "config";

export const paths = {
  // chat
  newChat: "/",
  chat: (id: string): string => `/chat/${id}`,
  chats: "/chats",
  chatsArchived: "/chats/archived",
  // projects
  projects: "/projects",
  project: (id: string, tab?: string): string =>
    `/project/${id}${tab !== undefined ? `/${tab}` : "/overview"}`,
  projectOverview: (id: string): string => `/project/${id}/overview`,
  projectKnowledge: (id: string): string => `/project/${id}/knowledge`,
  projectInstructions: (id: string): string => `/project/${id}/instructions`,
  projectMembers: (id: string): string => `/project/${id}/members`,
  projectSettings: (id: string): string => `/project/${id}/settings`,
  // artifacts
  artifacts: (kind?: string): string =>
    kind === undefined ? "/artifacts" : `/artifacts/${kind}`,
  artifact: (id: string): string => `/artifact/${id}`,
  // assistants
  assistants: (view?: string): string =>
    view === undefined ? "/assistants" : `/assistants/${view}`,
  assistant: (id: string, tab = "overview"): string => `/assistant/${id}/${tab}`,
  assistantOverview: (id: string): string => `/assistant/${id}/overview`,
  assistantSetup: (id: string): string => `/assistant/${id}/setup`,
  assistantKnowledge: (id: string): string => `/assistant/${id}/knowledge`,
  assistantTools: (id: string): string => `/assistant/${id}/tools`,
  assistantTests: (id: string): string => `/assistant/${id}/tests`,
  assistantAccess: (id: string): string => `/assistant/${id}/access`,
  assistantHistory: (id: string): string => `/assistant/${id}/history`,
  // agents
  agents: (view = "gallery"): string => `/agents/${view}`,
  agentNew: "/agents/new",
  agent: (id: string, tab = "overview"): string => `/agent/${id}/${tab}`,
  agentOverview: (id: string): string => `/agent/${id}/overview`,
  agentRuns: (id: string): string => `/agent/${id}/runs`,
  agentSettings: (id: string): string => `/agent/${id}/settings`,
  run: (id: string): string => `/run/${id}`,
  // tasks
  tasks: (view = "todo"): string => `/tasks/${view}`,
  task: (id: string): string => `/task/${id}`,
  startWorkflow: (i: string): string => `/start/${i}`,
  // knowledge
  knowledge: (view?: string): string =>
    view === undefined ? "/knowledge" : `/knowledge/${view}`,
  knowledgeDetail: (id: string, tab = "documents"): string =>
    `/knowledge/${id}/${tab}`,
  knowledgeDocuments: (id: string): string => `/knowledge/${id}/documents`,
  knowledgeReviewTab: (id: string): string => `/knowledge/${id}/review`,
  knowledgeQuality: (id: string): string => `/knowledge/${id}/quality`,
  knowledgeAbout: (id: string): string => `/knowledge/${id}/about`,
  // connectors
  connectors: (cat?: string): string =>
    cat === undefined ? "/connectors" : `/connectors/${cat}`,
  // scheduled
  scheduled: (view = "active"): string => `/scheduled/${view}`,
  // settings
  settings: (section = "profile"): string => `/settings/${section}`,
  // auth
  signIn: "/sign-in",
  signedOut: "/signed-out",
};

export const apiEndpoints = {
  me: "/api/me",
  chats: "/api/chats",
  messages: (chatId: string): string => `/api/chats/${chatId}/messages`,
  stream: (chatId: string): string => `/api/chats/${chatId}/stream`,
  agents: "/api/agents",
  agent: (id: string): string => `/api/agents/${id}`,
  projects: "/api/projects",
  project: (id: string): string => `/api/projects/${id}`,
  artifacts: "/api/artifacts",
  artifact: (id: string): string => `/api/artifacts/${id}`,
  assistants: "/api/assistants",
  assistant: (id: string): string => `/api/assistants/${id}`,
  knowledge: "/api/knowledge",
  knowledgeItem: (id: string): string => `/api/knowledge/${id}`,
  connectors: "/api/connectors",
  connector: (id: string): string => `/api/connectors/${id}`,
  tasks: "/api/tasks",
  task: (id: string): string => `/api/tasks/${id}`,
  scheduled: "/api/scheduled",
  search: "/api/search",
};

export const externalLinks = {
  support: "mailto:support@sujanix.com",
  docs: "https://docs.utinix.example",
  status: "https://status.utinix.example",
  legalTerms: "/legal/terms",
  legalPrivacy: "/legal/privacy",
  helpCenter: "/help",
  signOut: "/sign-out",
  adminConsole: adminUrl,
};
