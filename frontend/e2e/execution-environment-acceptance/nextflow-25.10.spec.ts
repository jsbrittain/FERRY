// Nextflow workflow execution acceptance
//
// Proves the workflow execution class end to end with a trivial pipeline:
//   - the bundle declares its container images in ferry.yml
//   - those images are visible on the bundle before approval
//   - the build preloads them into the execution environment's runtime
//   - execution runs inside Sysbox with no network
//   - Nextflow spawns nested task containers and outputs are harvested
//
// Institutional workflow (project provisioning, approval) is handled by
// helpers and is not under test here.

import { test, expect } from "@playwright/test";
import * as fs from "fs";
import * as path from "path";
import { login } from "../helpers/auth";
import { RESEARCHER_EMAIL } from "../helpers/setup";
import {
  provisionExecutionTestProject,
  createExecutionBundle,
  approveBundle,
  pollBuild,
  uploadBundleZip,
  getBundleState,
  submitBundleAsResearcher,
  ensureExecutionCompleted,
  outputFileNames,
  researcherContext,
} from "../helpers/ee-helpers";

const FIXTURE_DIR = path.resolve(
  __dirname,
  "../../../backend/tests/fixtures/nextflow-mini",
);

function fixture(name: string): string {
  return fs.readFileSync(path.join(FIXTURE_DIR, name), "utf-8");
}

test("Nextflow workflow execution acceptance", async ({ page }) => {
  test.setTimeout(900_000);
  const TS = Date.now();
  const bundleName = `Nextflow Workflow ${TS}`;

  // === SETUP (API) ===
  const project = await provisionExecutionTestProject(TS);
  const { bundleId } = await createExecutionBundle(
    project.id,
    bundleName,
    "nextflow-25.10",
    "main.nf",
    "nextflow",
  );

  await uploadBundleZip(project.id, bundleId, [
    { name: "main.nf", content: fixture("main.nf") },
    { name: "nextflow.config", content: fixture("nextflow.config") },
    { name: "ferry.yml", content: fixture("ferry.yml") },
    { name: "params/ferry.yml", content: fixture("params/ferry.yml") },
  ]);

  // The declared image set is reviewable state, not a file inside the zip.
  const state = await getBundleState(project.id, bundleId);
  expect(state.images).toContain("ubuntu:24.04");

  // The UI must offer only what the environment can run: a workflow environment
  // executes Nextflow, so the interpreter is Nextflow and the entrypoint is a
  // .nf file. (API-only coverage missed both of these gaps once.)
  await login(page, RESEARCHER_EMAIL, "researcher");
  await page.goto(`/projects/${project.id}/analysis/${bundleId}`);
  await expect(page.locator("#edit-interpreter")).toHaveValue("nextflow");
  await expect(page.locator("#edit-interpreter")).toContainText("Nextflow");
  await expect(page.locator("#edit-entrypoint")).toContainText("main.nf", {
    timeout: 15000,
  });
  // With exactly one candidate it is selected automatically.
  await expect(page.locator("#edit-entrypoint")).toHaveValue("main.nf");

  // === SUBMIT (researcher) & APPROVE (moderator) ===
  await submitBundleAsResearcher(project.id, bundleId);
  await approveBundle(bundleId, project.moderatorEmail);

  // === BUILD ===
  // The build pulls the declared image inside a Sysbox container and commits
  // the result. A failure here is a failure: the installation advertises this
  // execution class, and the builder reports SYSBOX_RUNTIME_UNAVAILABLE with
  // install instructions if the runtime is missing.
  const api = await researcherContext();
  try {
    await pollBuild(project.id, bundleId, api);
  } finally {
    await api.dispose();
  }

  // === EXECUTION ===
  await ensureExecutionCompleted(project.id, bundleId);

  // === OUTPUTS ===
  const files = await outputFileNames(
    project.id,
    bundleId,
    project.moderatorEmail,
  );
  expect(files).toContain("alpha.txt");
  expect(files).toContain("beta.txt");
});
