import { request, type APIRequestContext, type Download } from "@playwright/test";
import { execSync } from "child_process";
import * as fs from "fs";
import { createZip } from "./zip";
import {
  ensureTermsPublished,
  RESEARCHER_EMAIL,
  RESOURCE_IDENTIFIER,
} from "./setup";

const BASE = process.env.PLAYWRIGHT_BASE_URL || "https://localhost";
const ADMIN_EMAIL = process.env.ADMIN_EMAIL || "admin@ferry.local";
const ADMIN_PASSWORD = process.env.ADMIN_PASSWORD || "admin";
const MODERATOR_PASSWORD = "testpass123";
const MAINTAINER_EMAIL =
  process.env.MAINTAINER_EMAIL || "maintainer@ferry.local";
const MAINTAINER_PASSWORD = process.env.MAINTAINER_PASSWORD || "maintainer";
const RESEARCHER_PASSWORD = process.env.RESEARCHER_PASSWORD || "researcher";

async function createApiContext(
  email: string,
  password: string,
): Promise<APIRequestContext> {
  const ctx = await request.newContext({
    baseURL: BASE,
    ignoreHTTPSErrors: true,
  });
  const resp = await ctx.post("/api/auth/login", { data: { email, password } });
  if (!resp.ok()) throw new Error(`API login failed for ${email}: ${resp.status()}`);
  await ctx.post("/api/terms/platform/accept").catch(() => {});
  return ctx;
}

export async function provisionExecutionTestProject(
  ts: number,
): Promise<{ id: string; name: string; moderatorEmail: string }> {
  await ensureTermsPublished();
  const ctx = await createApiContext(MAINTAINER_EMAIL, MAINTAINER_PASSWORD);
  const name = `EE Test Project ${ts}`;

  const projResp = await ctx.post("/api/projects", {
    data: { name, description: "Execution environment acceptance test" },
  });
  if (!projResp.ok()) throw new Error(`Create project failed: ${await projResp.text()}`);
  const project = await projResp.json();

  const mResp = await ctx.post(`/api/projects/${project.id}/members`, {
    data: { email: RESEARCHER_EMAIL },
  });
  if (!mResp.ok()) throw new Error(`Add researcher failed: ${await mResp.text()}`);

  const resResp = await ctx.get("/api/resources");
  if (resResp.ok()) {
    const resources = await resResp.json();
    const resource = resources.find(
      (r: any) => r.identifier === RESOURCE_IDENTIFIER,
    );
    if (resource) {
      await ctx.post(`/api/terms/resources/${resource.id}/accept`).catch(() => {});
    }
  }

  const attResp = await ctx.post(`/api/projects/${project.id}/resources`, {
    data: { resource_identifiers: [RESOURCE_IDENTIFIER] },
  });
  if (!attResp.ok()) {
    throw new Error(`Attach resource failed: ${await attResp.text()}`);
  }

  await ctx.dispose();

  // Create a moderator user for bundle approval and add to project
  const moderatorEmail = `moderator-ee-${ts}@setup.local`;
  const adminCtx = await createApiContext(ADMIN_EMAIL, ADMIN_PASSWORD);
  const userResp = await adminCtx
    .post("/api/admin/users", {
      data: {
        email: moderatorEmail,
        display_name: "EE Moderator",
        password: MODERATOR_PASSWORD,
        roles: ["moderator"],
      },
    });
  if (!userResp.ok()) throw new Error(`Create moderator failed: ${await userResp.text()}`);
  await adminCtx.dispose();

  const maintCtx2 = await createApiContext(MAINTAINER_EMAIL, MAINTAINER_PASSWORD);
  const memResp = await maintCtx2.post(`/api/projects/${project.id}/members`, {
    data: { email: moderatorEmail },
  });
  if (!memResp.ok()) throw new Error(`Add moderator to project failed: ${await memResp.text()}`);
  await maintCtx2.dispose();

  return { id: project.id, name, moderatorEmail };
}

export async function createExecutionBundle(
  projectId: string,
  name: string,
  envIdentifier: string,
  entrypoint: string,
  interpreter: string,
): Promise<{ bundleId: string; bundleName: string }> {
  const ctx = await createApiContext(RESEARCHER_EMAIL, RESEARCHER_PASSWORD);

  const resResp = await ctx.get("/api/resources");
  if (resResp.ok()) {
    const resources = await resResp.json();
    const resource = resources.find(
      (r: any) => r.identifier === RESOURCE_IDENTIFIER,
    );
    if (resource) {
      await ctx.post(`/api/terms/resources/${resource.id}/accept`).catch(() => {});
    }
  }

  const createResp = await ctx.post(`/api/projects/${projectId}/bundles`, {
    data: { name },
  });
  if (!createResp.ok()) {
    throw new Error(`Create bundle failed: ${await createResp.text()}`);
  }
  const bundle = await createResp.json();

  const envsResp = await ctx.get("/api/execution-environments");
  const envs = await envsResp.json();
  const env = envs.find((e: any) => e.identifier === envIdentifier);
  if (!env) throw new Error(`Environment ${envIdentifier} not found`);

  const updateResp = await ctx.put(
    `/api/projects/${projectId}/bundles/${bundle.id}`,
    {
      data: {
        execution_environment_id: env.id,
        version: "1.0.0",
        entrypoint,
        interpreter,
        resource_identifiers: [RESOURCE_IDENTIFIER],
      },
    },
  );
  if (!updateResp.ok()) {
    throw new Error(`Update bundle failed: ${await updateResp.text()}`);
  }

  await ctx.dispose();
  return { bundleId: bundle.id, bundleName: name };
}

export async function approveBundle(
  bundleId: string,
  moderatorEmail: string,
): Promise<void> {
  const ctx = await createApiContext(moderatorEmail, MODERATOR_PASSWORD);
  const resp = await ctx.post(`/api/admin/bundles/${bundleId}/approve`);
  if (!resp.ok()) throw new Error(`Approve failed: ${await resp.text()}`);
  await ctx.dispose();
}

export async function pollBuild(
  projectId: string,
  bundleId: string,
  api: APIRequestContext,
): Promise<void> {
  const deadline = Date.now() + 300_000;
  let observed = "no response";

  while (Date.now() < deadline) {
    const resp = await api.get(
      `/api/projects/${projectId}/bundles/${bundleId}`,
    );
    if (resp.ok()) {
      const bundle = await resp.json();
      observed =
        `build=${bundle.build_status} check=${bundle.check_status}` +
        (bundle.build_error ? ` build_error=${bundle.build_error}` : "") +
        (bundle.check_log ? ` check_log=${bundle.check_log.slice(0, 300)}` : "");
      // A bundle is reviewable only once it has built *and* passed its checks.
      if (
        bundle.build_status === "environment_ready" &&
        bundle.check_status === "passed"
      ) {
        return;
      }
      if (bundle.build_status === "environment_build_failed") {
        throw new Error(
          `Build failed: ${bundle.build_error || "unknown error"}`,
        );
      }
      if (bundle.check_status === "failed") {
        throw new Error(`Checks failed: ${bundle.check_log || "unknown error"}`);
      }
    }
    await new Promise((r) => setTimeout(r, 5000));
  }
  // Report what the bundle was doing when the deadline passed. A build that is
  // still pending (check=pending) is a slow or stuck worker; a failed check is a
  // real result. Without this the message cannot tell the two apart.
  throw new Error(`Build did not complete within 300s (last seen: ${observed})`);
}

export async function approveAndReleaseOutputSetForBundle(
  bundleId: string,
  projectId: string,
): Promise<void> {
  const moderatorEmail = `release-moderator-${Date.now()}@setup.local`;
  const moderatorPassword = "testpass123";
  const adminCtx = await createApiContext(ADMIN_EMAIL, ADMIN_PASSWORD);
  const userResp = await adminCtx.post("/api/admin/users", {
    data: {
      email: moderatorEmail,
      display_name: "Release Moderator",
      password: moderatorPassword,
      roles: ["moderator"],
    },
  });
  if (!userResp.ok()) throw new Error(`Create release moderator failed: ${await userResp.text()}`);
  await adminCtx.dispose();

  const maintCtx2 = await createApiContext(MAINTAINER_EMAIL, MAINTAINER_PASSWORD);
  const memResp = await maintCtx2.post(`/api/projects/${projectId}/members`, {
    data: { email: moderatorEmail },
  });
  if (!memResp.ok()) throw new Error(`Add release moderator to project failed: ${await memResp.text()}`);
  await maintCtx2.dispose();

  // Step 1: Find the execution request and approve output set (moderator)
  const modCtx = await createApiContext(moderatorEmail, moderatorPassword);
  const execDeadline = Date.now() + 60_000;
  let execRequestId: string | null = null;

  while (Date.now() < execDeadline) {
    const resp = await modCtx.get(`/api/projects/${projectId}/execution-requests`);
    if (resp.ok()) {
      const requests = await resp.json();
      const match = requests.find(
        (r: any) => r.analysis_bundle_id === bundleId,
      );
      if (match && match.status === "completed") {
        execRequestId = match.id;
        break;
      }
    }
    await new Promise((r) => setTimeout(r, 2000));
  }

  if (!execRequestId) throw new Error("Completed execution request not found within 60s");

  // Step 2: Wait for and approve the output set (moderator)
  const outDeadline = Date.now() + 60_000;
  let outputSetId: string | null = null;

  while (Date.now() < outDeadline) {
    const resp = await modCtx.get(
      `/api/admin/execution-requests/${execRequestId}/outputs`,
    );
    if (resp.ok()) {
      const outputSet = await resp.json();
      if (outputSet && outputSet.id) {
        outputSetId = outputSet.id;
        break;
      }
    }
    await new Promise((r) => setTimeout(r, 2000));
  }

  if (!outputSetId) throw new Error("Output set not created within 60s");

  const aprResp = await modCtx.post(
    `/api/admin/output-sets/${outputSetId}/approve`,
  );
  if (!aprResp.ok()) {
    throw new Error(`Approve output set failed: ${await aprResp.text()}`);
  }

  // Step 3: Release the output set (same moderator — now has output.release)
  const relResp = await modCtx.post(
    `/api/admin/output-sets/${outputSetId}/release`,
  );
  await modCtx.dispose();
  if (!relResp.ok()) {
    throw new Error(`Release output set failed: ${await relResp.text()}`);
  }
}

export async function verifyArchiveContents(
  download: Download,
  expectedFiles: string[],
): Promise<void> {
  const filename = download.suggestedFilename();
  if (!/\.zip$/i.test(filename)) {
    throw new Error(`Expected .zip download, got: ${filename}`);
  }
  const downloadPath = await download.path();
  if (!downloadPath) throw new Error("Download path is null");
  const stats = fs.statSync(downloadPath);
  if (stats.size === 0) throw new Error("Downloaded archive is empty");
  const listing = execSync(`unzip -l "${downloadPath}"`, {
    encoding: "utf-8",
  });
  for (const file of expectedFiles) {
    if (!listing.includes(file)) {
      throw new Error(`Expected file "${file}" not found in archive`);
    }
  }
}

// --- Workflow execution class (Nextflow) -----------------------------------

export interface BundleFile {
  name: string;
  content: string;
}

/** Import a zip of bundle files as the researcher who owns the project. */
export async function uploadBundleZip(
  projectId: string,
  bundleId: string,
  files: BundleFile[],
): Promise<void> {
  const ctx = await createApiContext(RESEARCHER_EMAIL, RESEARCHER_PASSWORD);
  try {
    const resp = await ctx.post(
      `/api/projects/${projectId}/bundles/${bundleId}/files/import`,
      {
        multipart: {
          file: {
            name: "bundle.zip",
            mimeType: "application/zip",
            buffer: createZip(files),
          },
        },
      },
    );
    if (!resp.ok()) {
      throw new Error(`Upload bundle files failed: ${await resp.text()}`);
    }
  } finally {
    await ctx.dispose();
  }
}

export async function getBundleState(
  projectId: string,
  bundleId: string,
): Promise<any> {
  const ctx = await createApiContext(RESEARCHER_EMAIL, RESEARCHER_PASSWORD);
  try {
    const resp = await ctx.get(`/api/projects/${projectId}/bundles/${bundleId}`);
    if (!resp.ok()) throw new Error(`Get bundle failed: ${await resp.text()}`);
    return await resp.json();
  } finally {
    await ctx.dispose();
  }
}

export async function submitBundleAsResearcher(
  projectId: string,
  bundleId: string,
): Promise<void> {
  const ctx = await createApiContext(RESEARCHER_EMAIL, RESEARCHER_PASSWORD);
  try {
    const resp = await ctx.post(
      `/api/projects/${projectId}/bundles/${bundleId}/submit`,
    );
    if (!resp.ok()) throw new Error(`Submit failed: ${await resp.text()}`);
  } finally {
    await ctx.dispose();
  }
}

type ExecutionOutcome = "completed" | "failed";

async function waitForExecutionOutcome(
  projectId: string,
  bundleId: string,
  expected: ExecutionOutcome,
  timeoutMs: number,
): Promise<{ id: string; log: string }> {
  const ctx = await createApiContext(RESEARCHER_EMAIL, RESEARCHER_PASSWORD);
  try {
    let requestId: string | null = null;
    const settle = Date.now() + 20_000;
    while (Date.now() < settle && !requestId) {
      const resp = await ctx.get(`/api/projects/${projectId}/execution-requests`);
      if (resp.ok()) {
        const list = await resp.json();
        const match = list.find((r: any) => r.analysis_bundle_id === bundleId);
        if (match) requestId = match.id;
      }
      if (!requestId) await new Promise((r) => setTimeout(r, 2000));
    }

    if (!requestId) {
      const created = await ctx.post(
        `/api/projects/${projectId}/execution-requests`,
        { data: { analysis_bundle_id: bundleId } },
      );
      if (!created.ok()) {
        throw new Error(`Execution request failed: ${await created.text()}`);
      }
      requestId = (await created.json()).id;
    }

    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const resp = await ctx.get(`/api/projects/${projectId}/execution-requests`);
      if (resp.ok()) {
        const list = await resp.json();
        const match = list.find((r: any) => r.id === requestId);
        if (match?.status === expected) {
          return { id: requestId as string, log: match.log || "" };
        }
        if (
          match?.status === "completed" ||
          match?.status === "failed" ||
          match?.status === "cancelled"
        ) {
          throw new Error(
            `Execution ${match.status}: ${match.log || "no log"}`,
          );
        }
      }
      await new Promise((r) => setTimeout(r, 3000));
    }
    throw new Error(`Execution did not reach ${expected} within the timeout`);
  } finally {
    await ctx.dispose();
  }
}

/**
 * Ensure an execution exists for the bundle and wait for it to complete.
 * Approval may already have auto-created one; only create another if not.
 */
export async function ensureExecutionCompleted(
  projectId: string,
  bundleId: string,
  timeoutMs = 300_000,
): Promise<string> {
  const outcome = await waitForExecutionOutcome(
    projectId,
    bundleId,
    "completed",
    timeoutMs,
  );
  return outcome.id;
}

/**
 * Ensure an execution exists for the bundle and wait for it to fail.
 * Returns the execution log so the caller can assert the failure reason.
 * Project-facing execution responses omit the log; the admin detail exposes
 * it, so read it with the administrator account.
 */
export async function ensureExecutionFailed(
  projectId: string,
  bundleId: string,
  timeoutMs = 300_000,
): Promise<string> {
  const outcome = await waitForExecutionOutcome(
    projectId,
    bundleId,
    "failed",
    timeoutMs,
  );

  const ctx = await createApiContext(ADMIN_EMAIL, ADMIN_PASSWORD);
  try {
    const resp = await ctx.get(`/api/admin/execution-requests/${outcome.id}`);
    if (!resp.ok()) {
      throw new Error(`Fetch execution log failed: ${await resp.text()}`);
    }
    return (await resp.json()).log || "";
  } finally {
    await ctx.dispose();
  }
}

/** Output filenames for the bundle's completed execution, as a moderator. */
export async function outputFileNames(
  projectId: string,
  bundleId: string,
  moderatorEmail: string,
): Promise<string[]> {
  const ctx = await createApiContext(moderatorEmail, MODERATOR_PASSWORD);
  try {
    let requestId: string | null = null;
    const deadline = Date.now() + 60_000;
    while (Date.now() < deadline && !requestId) {
      const resp = await ctx.get(`/api/projects/${projectId}/execution-requests`);
      if (resp.ok()) {
        const list = await resp.json();
        const match = list.find(
          (r: any) =>
            r.analysis_bundle_id === bundleId && r.status === "completed",
        );
        if (match) requestId = match.id;
      }
      if (!requestId) await new Promise((r) => setTimeout(r, 2000));
    }
    if (!requestId) throw new Error("No completed execution request found");

    const resp = await ctx.get(
      `/api/admin/execution-requests/${requestId}/outputs`,
    );
    if (!resp.ok()) {
      throw new Error(`Fetch output set failed: ${await resp.text()}`);
    }
    const outputSet = await resp.json();
    return (outputSet.outputs ?? []).map((o: any) => o.filename);
  } finally {
    await ctx.dispose();
  }
}

/** API context authenticated as the researcher persona. */
export async function researcherContext(): Promise<APIRequestContext> {
  return createApiContext(RESEARCHER_EMAIL, RESEARCHER_PASSWORD);
}
