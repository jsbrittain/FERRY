import nextCoreWebVitals from "eslint-config-next/core-web-vitals";

const config = [
  ...nextCoreWebVitals,
  {
    // Build output and generated declaration files are not lint targets.
    ignores: [".next/**", "node_modules/**", "next-env.d.ts"],
  },
  {
    // Data loading here is effect-based: components fetch on mount and set
    // state from the response. This rule is new in Next 16's defaults and flags
    // that pattern at every page; rewriting it is an architectural change
    // rather than a lint fix, so it reports as a warning until that happens.
    rules: {
      "react-hooks/set-state-in-effect": "warn",
    },
  },
];

export default config;
