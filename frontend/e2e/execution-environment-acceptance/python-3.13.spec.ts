// Python 3.13 Execution Environment Acceptance
//
// Verifies the published python-3.13 execution environment honours its
// execution contract:
//   - the build installs declared pip dependencies
//   - build produces a runnable execution image
//   - governed execution succeeds (network disabled)
//   - expected outputs are produced
//
// This is NOT a persona test. Institutional workflows (project provisioning,
// bundle creation, submission, approval, output release) are handled by
// helpers and are not under test here.

import { test, expect } from "@playwright/test";
import { createZip } from "../helpers/zip";
import { login } from "../helpers/auth";
import { RESEARCHER_EMAIL } from "../helpers/setup";
import {
  provisionExecutionTestProject,
  createExecutionBundle,
  approveBundle,
  pollBuild,
  approveAndReleaseOutputSetForBundle,
  researcherContext,
  submitBundleAsResearcher,
  uploadBundleZip,
  verifyArchiveContents,
} from "../helpers/ee-helpers";

test("Python 3.13 execution environment acceptance", async ({ page }) => {
  test.setTimeout(600_000);
  const TS = Date.now();
  const bundleName = `Python EE ${TS}`;

  const ANALYSIS_CODE = `\
import requests
import json
v = requests.__version__
with open("/output/version.json", "w") as f:
    json.dump({"requests_version": v}, f)
print(f"requests {v}")
`;

  // === SETUP (API) ===
  const project = await provisionExecutionTestProject(TS);
  const { bundleId } = await createExecutionBundle(
    project.id,
    bundleName,
    "python-3.13",
    "run.py",
    "python",
  );

  // === UPLOAD (UI) ===
  await login(page, RESEARCHER_EMAIL, "researcher");
  await page.getByRole("link", { name: "Projects", exact: true }).click();
  await page.getByText(project.name).click();
  await page.getByRole("link", { name: "Analysis" }).click();
  await page.getByText(bundleName).click();
  await page.waitForURL(/\/projects\/[^/]+\/analysis\/[^/]+$/);

  const zipBuffer = createZip([
    { name: "run.py", content: ANALYSIS_CODE },
    { name: "requirements.txt", content: "requests>=2.31" },
  ]);
  await page.getByRole("button", { name: "Upload ZIP" }).click();
  await page.locator('input[type="file"]').setInputFiles({
    name: "bundle.zip",
    mimeType: "application/zip",
    buffer: zipBuffer,
  });
  // The upload is asynchronous; submitting before it lands builds an empty bundle.
  await expect(page.getByText("run.py").first()).toBeVisible({
    timeout: 30_000,
  });

  // === SUBMIT, BUILD AND CHECK ===
  // Submitting builds the environment and runs the static checks; approval is
  // only possible once both have succeeded.
  const submitResp = await page.request.post(
    `/api/projects/${project.id}/bundles/${bundleId}/submit`,
  );
  expect(submitResp.ok()).toBeTruthy();
  await pollBuild(project.id, bundleId, page.request);

  // === APPROVE (API) ===
  await approveBundle(bundleId, project.moderatorEmail);

  // === EXECUTION (UI: trigger, wait) ===
  await page.goto(`/projects/${project.id}/analysis/${bundleId}`);
  await page.waitForURL(/\/projects\/[^/]+\/analysis\/[^/]+$/);
  await page.getByRole("button", { name: "Run Analysis" }).click();
  await expect(
    page.locator("tr").filter({ hasText: bundleName }).getByText("completed"),
  ).toBeVisible({ timeout: 180_000 });

  // === OUTPUT RELEASE (API: admin context, no session conflict) ===
  await approveAndReleaseOutputSetForBundle(bundleId, project.id);

  // === DOWNLOAD (UI) ===
  await page.goto(`/projects/${project.id}`);
  await page.getByRole("link", { name: "Outputs" }).click();

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "Download All" }).click(),
  ]);
  await verifyArchiveContents(download, ["version.json"]);

  // === OPTIONAL DEPENDENCY FILE ===
  // A bundle without requirements.txt builds against the runtime's pinned
  // packages. The file used to be mandatory, which forced users to zip an empty
  // one because single-file uploads rejected zero-byte files.
  const noDepsName = `Python EE no-deps ${TS}`;
  const noDeps = await createExecutionBundle(
    project.id,
    noDepsName,
    "python-3.13",
    "run.py",
    "python",
  );
  await uploadBundleZip(project.id, noDeps.bundleId, [
    { name: "run.py", content: 'print("no extra dependencies")\n' },
  ]);
  await submitBundleAsResearcher(project.id, noDeps.bundleId);
  const noDepsApi = await researcherContext();
  try {
    await pollBuild(project.id, noDeps.bundleId, noDepsApi);
  } finally {
    await noDepsApi.dispose();
  }
});
