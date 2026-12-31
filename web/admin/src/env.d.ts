/** Whether Mock Service Worker answers the admin API. Set once in vite.config.ts. */
declare const __API_MOCKS__: boolean;
declare const __GATEWAY_LIVE__: boolean;
/** VITE_GUARDRAILS_LIVE=1 with mocks on: the Personal data and Topic rails pages read the real API. */
declare const __GUARDRAILS_LIVE__: boolean;
/** VITE_FEATURE_SIGN_IN_LAYOUT=1: sign-in screens with the picture (docs/flags.md). */
declare const __SIGN_IN_LAYOUT__: boolean;
