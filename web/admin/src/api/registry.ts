// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Every admin endpoint, for the mock server and the API catalogue.
import type { EndpointMeta } from "./endpoint";
import * as access from "./endpoints/access";
import * as agents from "./endpoints/agents";
import * as assistants from "./endpoints/assistants";
import * as connectors from "./endpoints/connectors";
import * as deployment from "./endpoints/deployment";
import * as gateway from "./endpoints/gateway";
import * as guardrails from "./endpoints/guardrails";
import * as integrations from "./endpoints/integrations";
import * as knowledge from "./endpoints/knowledge";
import * as models from "./endpoints/models";
import * as monitoring from "./endpoints/monitoring";
import * as overview from "./endpoints/overview";
import * as quality from "./endpoints/quality";
import * as settings from "./endpoints/settings";
import * as workflows from "./endpoints/workflows";

export const endpoints: EndpointMeta[] = [
  ...Object.values(access),
  ...Object.values(agents),
  ...Object.values(assistants),
  ...Object.values(connectors),
  ...Object.values(deployment),
  ...Object.values(gateway),
  ...Object.values(guardrails),
  ...Object.values(integrations),
  ...Object.values(knowledge),
  ...Object.values(models),
  ...Object.values(monitoring),
  ...Object.values(overview),
  ...Object.values(quality),
  ...Object.values(settings),
  ...Object.values(workflows),
];
