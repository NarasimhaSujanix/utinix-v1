import { createBrowserRouter, Navigate } from "react-router";
import App from "../App";
import MainLayout from "layouts/main-layout/MainLayout";
import PhaseGate from "routes/PhaseGate";
import SignInPage from "pages/SignInPage";
import SignOutPage from "pages/SignOutPage";
import NotFoundPage from "pages/NotFoundPage";
import HomePage from "pages/HomePage";
import ConversationPage from "pages/ConversationPage";
import ChatListPage from "pages/ChatListPage";
import ChatListArchivedPage from "pages/ChatListArchivedPage";
import ProjectsPage from "pages/ProjectsPage";
import ProjectDetailPage from "pages/ProjectDetailPage";
import ArtifactsPage from "pages/ArtifactsPage";
import FilesPage from "pages/FilesPage";
import ArtifactDetailPage from "pages/ArtifactDetailPage";
import AssistantsPage from "pages/AssistantsPage";
import AssistantDetailPage from "pages/AssistantDetailPage";
import {
  AssistantOverviewRoute as AssistantOverview,
  AssistantSetupRoute as AssistantSetup,
  AssistantKnowledgeRoute as AssistantKnowledge,
  AssistantToolsRoute as AssistantTools,
  AssistantTestsRoute as AssistantTests,
  AssistantAccessRoute as AssistantAccess,
  AssistantHistoryRoute as AssistantHistory,
} from "pages/assistant/AssistantRoutes";
import AgentsPage from "pages/AgentsPage";
import AgentNewPage from "pages/AgentNewPage";
import AgentDetailPage from "pages/AgentDetailPage";
import {
  AgentOverviewRoute as AgentOverview,
  AgentRunsRoute as AgentRuns,
  AgentSettingsRoute as AgentSettings,
} from "pages/agent/AgentRoutes";
import RunDetailPage from "pages/RunDetailPage";
import TasksPage from "pages/TasksPage";
import TaskDetailPage from "pages/TaskDetailPage";
import StartWorkflowPage from "pages/StartWorkflowPage";
import KnowledgePage from "pages/KnowledgePage";
import KnowledgeDetailPage from "pages/KnowledgeDetailPage";
import ConnectorsPage from "pages/ConnectorsPage";
import ScheduledPage from "pages/ScheduledPage";
import SettingsPage from "pages/SettingsPage";

export const router = createBrowserRouter([
  {
    path: "/sign-in",
    element: <SignInPage />,
  },
  {
    path: "/signed-out",
    element: <SignOutPage />,
  },
  {
    path: "/",
    element: <App />,
    children: [
      {
        element: <MainLayout />,
        children: [
          { index: true, element: <HomePage /> },
          { path: "chat/:id", element: <ConversationPage /> },
          { path: "chats", element: <ChatListPage /> },
          { path: "chats/archived", element: <ChatListArchivedPage /> },

          // Out-of-phase sections (ADR 0019) exist while the mock API is on, or when VITE_FEATURE_SECTIONS
          // switches them on (ADR 0029); otherwise they redirect home.
          {
            element: <PhaseGate />,
            children: [
            { path: "projects", element: <ProjectsPage /> },
            { path: "project/:id/:tab?", element: <ProjectDetailPage /> },

            { path: "artifacts", element: <ArtifactsPage /> },
            { path: "artifacts/:type", element: <ArtifactsPage /> },
            { path: "artifact/:id", element: <ArtifactDetailPage /> },

            // Utinix Files: VITE_FEATURE_SECTIONS=files here, UTINIX_FILES=1 on the server.
            { path: "files", element: <FilesPage /> },

            { path: "assistants", element: <AssistantsPage /> },
            { path: "assistants/:dept", element: <AssistantsPage /> },
            {
              path: "assistant/:id",
              element: <AssistantDetailPage />,
              children: [
                { index: true, element: <Navigate to="overview" replace /> },
                { path: "overview", element: <AssistantOverview /> },
                { path: "setup", element: <AssistantSetup /> },
                { path: "knowledge", element: <AssistantKnowledge /> },
                { path: "tools", element: <AssistantTools /> },
                { path: "tests", element: <AssistantTests /> },
                { path: "access", element: <AssistantAccess /> },
                { path: "history", element: <AssistantHistory /> },
              ],
            },

            { path: "agents", element: <Navigate to="/agents/gallery" replace /> },
            { path: "agents/new", element: <AgentNewPage /> },
            { path: "agents/:view", element: <AgentsPage /> },
            {
              path: "agent/:id",
              element: <AgentDetailPage />,
              children: [
                { index: true, element: <Navigate to="overview" replace /> },
                { path: "overview", element: <AgentOverview /> },
                { path: "runs", element: <AgentRuns /> },
                { path: "settings", element: <AgentSettings /> },
              ],
            },
            { path: "run/:id", element: <RunDetailPage /> },

            { path: "tasks", element: <Navigate to="/tasks/todo" replace /> },
            { path: "tasks/:view", element: <TasksPage /> },
            { path: "task/:id", element: <TaskDetailPage /> },
            { path: "start/:i", element: <StartWorkflowPage /> },

            { path: "knowledge", element: <KnowledgePage /> },
            { path: "knowledge/review", element: <KnowledgePage /> },
            { path: "knowledge/:id/*", element: <KnowledgeDetailPage /> },

            { path: "connectors", element: <ConnectorsPage /> },
            { path: "connectors/:category", element: <ConnectorsPage /> },

            { path: "scheduled", element: <Navigate to="/scheduled/active" replace /> },
            { path: "scheduled/:view", element: <ScheduledPage /> },
            ],
          },

          { path: "settings", element: <Navigate to="/settings/profile" replace /> },
          { path: "settings/:section", element: <SettingsPage /> },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);
