// Python 3.14 Execution Environment Acceptance
//
// Verifies the published python-3.14 execution environment honours its
// execution contract:
//   - validation installs declared pip dependencies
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
  verifyArchiveContents,
} from "../helpers/ee-helpers";

test("Python 3.14 execution environment acceptance", async ({ page }) => {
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
    "python-3.14",
    "run.py",
    "python",
  );

  // === VALIDATION (UI: upload, trigger, wait) ===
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
});
