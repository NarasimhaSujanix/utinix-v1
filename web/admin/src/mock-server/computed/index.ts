// Every computed mock endpoint, by endpoint id. handlers.ts answers these before any JSON mock.
import { access } from "./access";
import { accessPeople } from "./accessPeople";
import { accessPerms } from "./accessPerms";
import type { Computed } from "./types";
import { users } from "./users";
import { external } from "./external";
import { assistants } from "./assistants";
import { quality } from "./quality";
import { agentHandlers } from "./agents";
import { workflowHandlers } from "./workflows";
import { knowledgeHandlers } from "./knowledge";
import { guardrailHandlers } from "./guardrails";
import { gatewayHandlers } from "./gateway";
import { modelHandlers } from "./models";
import { monitoringHandlers } from "./monitoring";
import { deploymentHandlers } from "./deployment";
import { settingsHandlers } from "./settings";
import { integrationHandlers } from "./integrations";
import { connectorHandlers } from "./connectors";

export const computed: Record<string, Computed> = { ...access, ...accessPerms, ...accessPeople, ...users, ...external, ...assistants, ...quality, ...agentHandlers, ...workflowHandlers, ...knowledgeHandlers, ...guardrailHandlers, ...gatewayHandlers, ...modelHandlers, ...monitoringHandlers, ...deploymentHandlers, ...settingsHandlers, ...integrationHandlers, ...connectorHandlers };
export { Problem, type Ctx } from "./types";
