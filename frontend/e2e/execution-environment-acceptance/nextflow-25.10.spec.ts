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
  ensureExecutionFailed,
  outputFileNames,
  researcherContext,
} from "../helpers/ee-helpers";

const FIXTURE_DIR = path.resolve(
  __dirname,
  "../../../backend/tests/fixtures/nextflow-mini",
);
const AMD64_FIXTURE_DIR = path.resolve(
  __dirname,
  "../../../backend/tests/fixtures/nextflow-amd64",
);

function fixture(name: string): string {
  return fs.readFileSync(path.join(FIXTURE_DIR, name), "utf-8");
}

function amd64Fixture(name: string): string {
  return fs.readFileSync(path.join(AMD64_FIXTURE_DIR, name), "utf-8");
}

// The acceptance host may be an arm64 VM (Multipass/OrbStack on Apple Silicon)
// or a native amd64 Linux host. The native fixture asserts the architecture
// inside the task so completion itself proves the image ran natively.
const nativeArch = process.arch === "arm64" ? "aarch64" : "x86_64";
const nativeParams = fixture("params/ferry.yml").replace(
  "expected_arch: aarch64",
  `expected_arch: ${nativeArch}`,
);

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
    { name: "params/ferry.yml", content: nativeParams },
  ]);

  // The declared image set is reviewable state, not a file inside the zip.
  const state = await getBundleState(project.id, bundleId);
  expect(state.images).toContain("ubuntu:24.04");

  // The UI must offer only what the environment can run: a workflow environment
  // executes Nextflow, so the interpreter is Nextflow and the entrypoint is a
  // .nf file. (API-only coverage missed both of these gaps once.)
  await login(page, RESEARCHER_EMAIL, "researcher");
  await page.goto(`/projects/${project.id}/analysis/${bundleId}`);
  // The workspace fetches the bundle after mount; asserting before it renders
  // races the request, not the behaviour under test.
  await expect(page.locator("#edit-interpreter")).toHaveValue("nextflow", {
    timeout: 30_000,
  });
  await expect(page.locator("#edit-interpreter")).toContainText("Nextflow");
  await expect(page.locator("#edit-entrypoint")).toContainText("main.nf", {
    timeout: 15000,
  });
  // With exactly one candidate it is selected automatically.
  await expect(page.locator("#edit-entrypoint")).toHaveValue("main.nf");

  // === SUBMIT (researcher) ===
  // Submitting builds the image set and runs the static checks.
  await submitBundleAsResearcher(project.id, bundleId);

  const api = await researcherContext();
  try {
    await pollBuild(project.id, bundleId, api);
  } finally {
    await api.dispose();
  }

  // === APPROVE (moderator) ===
  await approveBundle(bundleId, project.moderatorEmail);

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

test("Nextflow runs an amd64-only task inside Sysbox", async () => {
  test.setTimeout(900_000);
  const TS = Date.now();
  const bundleName = `Nextflow amd64 ${TS}`;

  const project = await provisionExecutionTestProject(TS);
  const { bundleId } = await createExecutionBundle(
    project.id,
    bundleName,
    "nextflow-25.10",
    "main.nf",
    "nextflow",
  );

  await uploadBundleZip(project.id, bundleId, [
    { name: "main.nf", content: amd64Fixture("main.nf") },
    { name: "nextflow.config", content: amd64Fixture("nextflow.config") },
    { name: "ferry.yml", content: amd64Fixture("ferry.yml") },
    { name: "params/ferry.yml", content: amd64Fixture("params/ferry.yml") },
  ]);

  await submitBundleAsResearcher(project.id, bundleId);
  const api = await researcherContext();
  try {
    await pollBuild(project.id, bundleId, api);
  } finally {
    await api.dispose();
  }

  await approveBundle(bundleId, project.moderatorEmail);
  await ensureExecutionCompleted(project.id, bundleId);

  const files = await outputFileNames(
    project.id,
    bundleId,
    project.moderatorEmail,
  );
  expect(files).toContain("arch.txt");
});

test("Nextflow rejects a platform directive that contradicts the images", async () => {
  test.setTimeout(600_000);
  const TS = Date.now();
  const bundleName = `Nextflow Platform Conflict ${TS}`;

  // The pipeline asks for linux/arm64 while the only declared image is
  // amd64-only, so the build preloads linux/amd64. Left unchecked, the task
  // would ask the inner daemon for an arm64 variant that is not present and
  // fail during execution with a container error that explains nothing.
  //
  // This is host-independent: an amd64-only image resolves to linux/amd64 on
  // both arm64 and amd64 guests, so the contradiction always exists.
  const mainNf = `nextflow.enable.dsl=2

process conflict {
    container 'amd64/debian:bookworm-slim'
    script:
    """
    uname -m
    """
}

workflow {
    conflict()
}
`;
  const config = `process {
    container = 'amd64/debian:bookworm-slim'
    containerPlatform = 'linux/arm64'
    memory = '128.MB'
}

docker {
    enabled = true
}

executor {
    cpus = 2
}
`;

  const project = await provisionExecutionTestProject(TS);
  const { bundleId } = await createExecutionBundle(
    project.id,
    bundleName,
    "nextflow-25.10",
    "main.nf",
    "nextflow",
  );

  await uploadBundleZip(project.id, bundleId, [
    { name: "main.nf", content: mainNf },
    { name: "nextflow.config", content: config },
    { name: "ferry.yml", content: "images:\n  - amd64/debian:bookworm-slim\n" },
    { name: "params/ferry.yml", content: "outdir: /output\n" },
  ]);

  await submitBundleAsResearcher(project.id, bundleId);
  const api = await researcherContext();
  try {
    await expect(pollBuild(project.id, bundleId, api)).rejects.toThrow(
      /container platform of linux\/arm64/i,
    );
  } finally {
    await api.dispose();
  }
});

test("Nextflow task cannot exceed the job disk quota", async () => {
  test.setTimeout(600_000);
  const TS = Date.now();
  const bundleName = `Nextflow Disk Quota ${TS}`;

  // A job's writable state is confined to quota-backed mounts: the outer
  // container's root filesystem is read-only, and each task container's rootfs
  // lives in the inner daemon's data root (also quota-backed). A task that
  // writes more than the quota must fail rather than consume the filesystem
  // PostgreSQL lives on.
  //
  // The default quota is well below the 3 GiB this task allocates. fallocate is
  // used instead of dd: a multi-gigabyte write charges page cache to the task's
  // memory cgroup, so the task is OOM-killed before the disk quota is reached.
  // fallocate reserves extents without dirtying cache, so the quota is the only
  // limit it can hit.
  const mainNf = `nextflow.enable.dsl=2

process hog {
    container 'ubuntu:24.04'
    script:
    """
    fallocate -l 3072M hog.bin
    """
}

workflow {
    hog()
}
`;
  const config = `process {
    container = 'ubuntu:24.04'
    memory = '128.MB'
}

docker {
    enabled = true
}

executor {
    cpus = 2
}
`;

  const project = await provisionExecutionTestProject(TS);
  const { bundleId } = await createExecutionBundle(
    project.id,
    bundleName,
    "nextflow-25.10",
    "main.nf",
    "nextflow",
  );

  await uploadBundleZip(project.id, bundleId, [
    { name: "main.nf", content: mainNf },
    { name: "nextflow.config", content: config },
    { name: "ferry.yml", content: "images:\n  - ubuntu:24.04\n" },
    { name: "params/ferry.yml", content: "outdir: /output\n" },
  ]);

  await submitBundleAsResearcher(project.id, bundleId);
  const api = await researcherContext();
  try {
    await pollBuild(project.id, bundleId, api);
  } finally {
    await api.dispose();
  }

  await approveBundle(bundleId, project.moderatorEmail);
  const log = await ensureExecutionFailed(project.id, bundleId);
  expect(log).toMatch(/no space left on device/i);
});

test("Nextflow rejects a task memory request above the job budget", async () => {
  test.setTimeout(600_000);
  const TS = Date.now();
  const bundleName = `Nextflow Memory Overrequest ${TS}`;

  const project = await provisionExecutionTestProject(TS);
  const { bundleId } = await createExecutionBundle(
    project.id,
    bundleName,
    "nextflow-25.10",
    "main.nf",
    "nextflow",
  );

  // Ask for twice the job's default 4 GB memory budget. Nextflow should
  // reject the task before launching it, rather than allowing the container
  // to exceed the cgroup.
  const overBudgetConfig =
    fixture("nextflow.config").replace("memory = '256.MB'", "memory = '8.GB'") +
    "\nlog { file = '/dev/stderr' }\n";
  expect(overBudgetConfig).toContain("memory = '8.GB'");

  await uploadBundleZip(project.id, bundleId, [
    { name: "main.nf", content: fixture("main.nf") },
    { name: "nextflow.config", content: overBudgetConfig },
    { name: "ferry.yml", content: fixture("ferry.yml") },
    { name: "params/ferry.yml", content: nativeParams },
  ]);

  await submitBundleAsResearcher(project.id, bundleId);

  const api = await researcherContext();
  try {
    await pollBuild(project.id, bundleId, api);
  } finally {
    await api.dispose();
  }

  await approveBundle(bundleId, project.moderatorEmail);
  const log = await ensureExecutionFailed(project.id, bundleId);
  expect(log).toMatch(
    /exceeds available memory|not enough memory|insufficient/i,
  );
});
