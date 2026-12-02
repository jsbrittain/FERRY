// Entrypoint and interpreter presentation.
//
// Which interpreters an environment supports comes from the API
// (`ExecutionEnvironment.supported_interpreters`), derived from its runtime.
// The mapping from an interpreter to the files it can run is intrinsic, so it
// lives here.

export interface InterpreterInfo {
  label: string;
  /** Lowercase file extensions this interpreter can execute. */
  extensions: string[];
  /** Human-readable extension list for hints. */
  hint: string;
}

const INTERPRETERS: Record<string, InterpreterInfo> = {
  python: { label: "Python", extensions: ["py"], hint: ".py" },
  shell: { label: "Shell", extensions: ["sh"], hint: ".sh" },
  r: { label: "R", extensions: ["r"], hint: ".R" },
  nextflow: { label: "Nextflow", extensions: ["nf"], hint: ".nf" },
};

export function interpreterLabel(value: string): string {
  return INTERPRETERS[value]?.label ?? value;
}

export function interpreterExtensions(value: string): string[] {
  return INTERPRETERS[value]?.extensions ?? ["py", "r", "sh"];
}

export function entrypointHint(value: string): string {
  return INTERPRETERS[value]?.hint ?? ".py, .R, or .sh";
}
