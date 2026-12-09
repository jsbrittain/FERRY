// Mixed native/emulated workflow acceptance
//
// Proves that image platform resolution is per image, not per pipeline:
//   - a multi-arch image resolves to the host-native variant;
//   - an amd64-only image resolves to linux/amd64 via emulation on an arm64
//     guest, in the same job and the same Nextflow run.
//
// Two independent layers are asserted:
//   - runtime: each task checks its own `uname -m` and fails the job if the
//     container it received was the wrong architecture;
//   - policy: `execution_metadata.json` in the release package records the
//     resolved platform per image and the emulated platform set.
//
// The policy assertion is the one that matters here. A pipeline-wide platform
// decision could still produce correct-looking outputs while resolving one of
// the two images incorrectly; only the recorded resolution proves otherwise.
//
// Institutional workflow (project provisioning, approval) is handled by helpers
// and is not under test here.

import { test, expect } from "@playwright/test";
import * as fs from "fs";
import * as path from "path";
import { execSync } from "child_process";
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
  approveAndReleaseOutputSetForBundle,
  researcherContext,
} from "../helpers/ee-helpers";

const FIXTURE_DIR = path.resolve(
  __dirname,
  "../../../backend/tests/fixtures/nextflow-mixed",
);

function fixture(name: string): string {
  return fs.readFileSync(path.join(FIXTURE_DIR, name), "utf-8");
}

// The acceptance host is an arm64 VM (Multipass/OrbStack on Apple Silicon) or a
// native amd64 Linux host. On arm64 the two images take different paths; on
// amd64 both are native, so the emulation assertion inverts rather than being
// skipped.
const HOST_IS_ARM = process.arch === "arm64";
const NATIVE_ARCH = HOST_IS_ARM ? "aarch64" : "x86_64";
const NATIVE_PLATFORM = HOST_IS_ARM ? "linux/arm64" : "linux/amd64";

const nativeParams = fixture("params/ferry.yml").replace(
  "expected_native_arch: aarch64",
  `expected_native_arch: ${NATIVE_ARCH}`,
);

/** Resolved platform for an image reference, tolerating registry prefixing. */
function platformFor(metadata: any, ref: string): string | undefined {
  const platforms: Record<string, string> = metadata.image_platforms ?? {};
  if (ref in platforms) return platforms[ref];
  const key = Object.keys(platforms).find((candidate) =>
    candidate.endsWith(ref),
  );
  return key ? platforms[key] : undefined;
}

test("Nextflow resolves mixed native and emulated images per image", async ({
  page,
}) => {
  test.setTimeout(900_000);
  const TS = Date.now();
  const bundleName = `Nextflow Mixed ${TS}`;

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
    { name: "params/ferry.yml", content: nativeParams },
  ]);

  // Both images are reviewable state on the bundle before anything runs.
  const state = await getBundleState(project.id, bundleId);
  expect(state.images).toEqual(
    expect.arrayContaining(["ubuntu:24.04", "amd64/debian:bookworm-slim"]),
  );

  // === SUBMIT AND BUILD ===
  await submitBundleAsResearcher(project.id, bundleId);
  const api = await researcherContext();
  try {
    await pollBuild(project.id, bundleId, api);
  } finally {
    await api.dispose();
  }

  // === APPROVE AND EXECUTE ===
  await approveBundle(bundleId, project.moderatorEmail);
  await ensureExecutionCompleted(project.id, bundleId);

  const files = await outputFileNames(
    project.id,
    bundleId,
    project.moderatorEmail,
  );
  expect(files).toEqual(
    expect.arrayContaining(["native.txt", "emulated.txt"]),
  );

  // === RELEASE AND INSPECT THE RESOLVED PLATFORMS ===
  await approveAndReleaseOutputSetForBundle(bundleId, project.id);

  await login(page, RESEARCHER_EMAIL, "researcher");
  await page.goto(`/projects/${project.id}`);
  await page.getByRole("link", { name: "Outputs" }).click();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "Download All" }).click(),
  ]);
  const downloadPath = await download.path();
  if (!downloadPath) throw new Error("download path is null");

  const metadata = JSON.parse(
    execSync(`unzip -p "${downloadPath}" execution_metadata.json`, {
      encoding: "utf-8",
    }),
  );

  // The multi-arch image took the native variant.
  expect(platformFor(metadata, "ubuntu:24.04")).toBe(NATIVE_PLATFORM);
  // The amd64-only image took linux/amd64 even though the guest is arm64.
  expect(platformFor(metadata, "amd64/debian:bookworm-slim")).toBe(
    "linux/amd64",
  );

  if (HOST_IS_ARM) {
    expect(metadata.emulated_platforms).toEqual(["linux/amd64"]);
  } else {
    expect(metadata.emulated_platforms ?? []).toEqual([]);
  }
});
