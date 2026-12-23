// Flat config shared by every web package. Rules here encode invariants, so do not disable them inline.
import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["**/dist/**", "**/node_modules/**", "shared/src/api/generated/**", "**/public/mockServiceWorker.js", "chat/scripts/**"] },
  js.configs.recommended,
  ...tseslint.configs.strictTypeChecked,
  {
    languageOptions: {
      parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname },
    },
    plugins: { "react-hooks": reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      // I-3: no tokens, HR data or consumer data in web storage. UI preferences go through
      // shared/src/preferences.ts, the single allowlisted wrapper (added with SH-37).
      "no-restricted-globals": [
        "error",
        { name: "localStorage", message: "I-3: use the preferences wrapper; never store tokens or data." },
        { name: "sessionStorage", message: "I-3: use the preferences wrapper; never store tokens or data." },
        { name: "indexedDB", message: "I-3: no tokens, HR data or consumer data in browser databases." },
      ],
      "no-restricted-properties": [
        "error",
        { object: "window", property: "localStorage", message: "I-3: see no-restricted-globals." },
        { object: "window", property: "sessionStorage", message: "I-3: see no-restricted-globals." },
        { object: "window", property: "indexedDB", message: "I-3: see no-restricted-globals." },
        { object: "globalThis", property: "localStorage", message: "I-3: see no-restricted-globals." },
        { object: "globalThis", property: "sessionStorage", message: "I-3: see no-restricted-globals." },
        { object: "globalThis", property: "indexedDB", message: "I-3: see no-restricted-globals." },
      ],
      // The UI never renders model-supplied HTML.
      "no-restricted-syntax": [
        "error",
        {
          selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']",
          message: "Never render HTML strings; render typed blocks instead.",
        },
        {
          // I-3: cookies the page writes are readable by any script on it. The BFF sets the only
          // cookies (HttpOnly session, readable CSRF token); the page may read, never write.
          selector: "AssignmentExpression[left.object.name='document'][left.property.name='cookie']",
          message: "I-3: never write cookies from the page; the API sets them.",
        },
      ],
      "no-console": "error",
    },
  },
  {
    files: ["eslint.config.js", "**/vite.config.ts"],
    extends: [tseslint.configs.disableTypeChecked],
  },
);
