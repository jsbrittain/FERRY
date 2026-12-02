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

test("Nextflow workflow execution acceptance", async () => {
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

  // === SUBMIT (researcher) & APPROVE (moderator) ===
  await submitBundleAsResearcher(project.id, bundleId);
  await approveBundle(bundleId, project.moderatorEmail);

  // === BUILD ===
  // The build pulls the declared image inside a Sysbox container and commits
  // the result; without Sysbox it cannot run, so skip rather than fail.
  const api = await researcherContext();
  try {
    await pollBuild(project.id, bundleId, api);
  } catch (error) {
    const message = String(error);
    if (message.includes("SYSBOX_RUNTIME_UNAVAILABLE")) {
      // Printed so the skip reason is visible in CI logs, not just the report.
      console.log(`Skipping: the Sysbox runtime is not available. ${message}`);
      test.skip(true, "workflow execution requires Sysbox");
    }
    // Any other build failure is a real failure and must not be masked.
    throw error;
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
