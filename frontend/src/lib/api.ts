const API_BASE = "";
export const API_TIMEOUT_MS = 30000;

// Every mutating request carries this header. The backend rejects unsafe
// methods without it; login is exempt because no session exists yet.
const CSRF_HEADERS = { "X-FERRY-CSRF": "1" } as const;

export interface User {
  id: string;
  email: string;
  display_name: string;
  role: string;
  roles: string[];
  capabilities: string[];
  created_at: string;
  updated_at: string;
  needs_platform_terms_acceptance?: boolean;
  platform_terms_version?: string | null;
}

export interface TermsOfService {
  id: string;
  terms_type: string;
  data_resource_id: string | null;
  version: string;
  title: string;
  content: string;
  published_by_id: string;
  published_at: string;
}

export interface TermsAcceptanceStatus {
  platform: {
    has_terms: boolean;
    version: string | null;
    accepted: boolean;
  };
  dataset_terms: {
    resource_id: string;
    version: string;
    title: string;
    accepted: boolean;
  }[];
}

export interface Project {
  id: string;
  name: string;
  description: string;
  owner_id: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectCounts {
  draft: number;
  awaiting_approval: number;
  ready: number;
  running: number;
  awaiting_review: number;
  released: number;
}

export interface ProjectOverview extends Project {
  counts: ProjectCounts;
}

export interface ProjectCreate {
  name: string;
  description?: string;
}

export interface DataResource {
  id: string;
  identifier: string;
  name: string;
  alias: string;
  description: string;
  provider_type: string;
  endpoint: Record<string, unknown>;
  version: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface AIBundleReview {
  id: string;
  bundle_id: string;
  status: string;
  summary: string | null;
  assessment: string | null;
  assessment_confidence: string | null;
  reviewer_notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface AIOutputSetReview {
  id: string;
  output_set_id: string;
  status: string;
  summary: string | null;
  assessment: string | null;
  assessment_confidence: string | null;
  reviewer_notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface GovernanceStatus {
  prevent_self_moderation: boolean;
}

export interface AnalysisBundle {
  id: string;
  project_id: string;
  created_by_id: string;
  submitted_by_id?: string;
  rejection_reason?: string | null;
  project_name?: string;
  execution_environment_id: string | null;
  name: string;
  status: string;
  build_strategy: string;
  build_status: string;
  build_error: string;
  build_log: string;
  check_status: string;
  check_log: string;
  source_path: string;
  runtime: string;
  display_runtime: string;
  version: string;
  entrypoint: string;
  interpreter: string;
  arguments: string;
  description: string;
  resource_identifiers: string[];
  outputs: string[];
  outputs_declared?: boolean;
  parameters: Record<string, unknown>;
  image_digest?: string;
  resolved_dependencies?: {
    format?: string;
    entries?: string[];
    error?: string;
  };
  requested_disk_mb: number;
  approved_disk_mb: number | null;
  created_at: string;
  updated_at: string;
  ai_review: AIBundleReview | null;
}

export interface AnalysisBundleCreate {
  name: string;
  runtime?: string;
  execution_environment_id: string;
  version: string;
  entrypoint: string;
  interpreter?: string;
  arguments?: string;
  source_path?: string;
  description?: string;
  resource_identifiers?: string[];
  outputs?: string[];
  parameters?: Record<string, unknown>;
  build_strategy?: string;
  requested_disk_mb?: number;
  status?: string;
}

export interface AnalysisBundleUpdate {
  name?: string;
  execution_environment_id?: string;
  version?: string;
  entrypoint?: string;
  interpreter?: string;
  arguments?: string;
  description?: string;
  resource_identifiers?: string[];
  outputs?: string[];
  parameters?: Record<string, unknown>;
  build_strategy?: string;
  requested_disk_mb?: number;
}

export interface ExecutionRequest {
  id: string;
  project_id: string;
  analysis_bundle_id: string;
  name: string;
  timeout_seconds: number;
  parameter_overrides: Record<string, unknown>;
  status: string;
  requested_by_id: string;
  cancelled_by_id?: string | null;
  cancelled_by_display_name?: string | null;
  cancelled_by_email?: string | null;
  cancelled_at?: string | null;
  cancellation_reason?: string | null;
  analysis_name: string;
  runtime: string;
  resource_identifiers: string[];
  parameters: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ExecutionRequestDetail extends ExecutionRequest {
  log: string;
}

export interface ExecutionRequestCreate {
  analysis_bundle_id: string;
  name?: string;
  timeout_seconds?: number;
  parameter_overrides?: Record<string, unknown>;
}

export interface CancelExecutionRequest {
  reason: string;
}

export interface Output {
  id: string;
  output_set_id: string;
  filename: string;
  size: number;
  created_at: string;
}

export interface PolicyFinding {
  rule: string;
  severity: string;
  message: string;
  path?: string | null;
}

export interface ReleasePolicyReport {
  version?: string;
  status?: string;
  findings?: PolicyFinding[];
  checked_files?: number;
  total_bytes?: number;
  evaluated_at?: string;
}

export interface OutputSet {
  id: string;
  execution_request_id: string;
  execution_request_name: string;
  status: string;
  release_package_size: number | null;
  rejection_reason?: string | null;
  policy_report?: ReleasePolicyReport;
  policy_version?: string;
  outputs: Output[];
  file_count: number;
  requested_by_id?: string;
  project_name?: string;
  ai_review?: AIOutputSetReview | null;
  created_at: string;
  updated_at: string;
}

export interface OutputSetListItem {
  id: string;
  execution_request_id: string;
  execution_request_name: string;
  status: string;
  file_count: number;
  release_package_size: number | null;
  rejection_reason?: string | null;
  policy_report?: ReleasePolicyReport;
  policy_version?: string;
  requested_by_id?: string;
  project_name?: string;
  ai_review?: AIOutputSetReview | null;
  created_at: string;
  updated_at: string;
}

export interface DashboardStats {
  projects: number;
  jobs: number;
  outputs: number;
  resources: number;
}

export interface ExecutionEnvironment {
  id: string;
  identifier: string;
  name: string;
  runtime: string;
  description: string;
  status: string;
  image_reference: string;
  display_name: string;
  /** Interpreters this environment can run, derived from its runtime. */
  supported_interpreters: string[];
  created_at: string;
  updated_at: string;
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), API_TIMEOUT_MS);
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      headers: { "Content-Type": "application/json", ...CSRF_HEADERS },
      credentials: "include",
      signal: controller.signal,
      ...options,
    });
    if (res.status === 401
        && !path.includes("/api/auth/login")
        && typeof window !== "undefined"
        && window.location.pathname !== "/login"
    ) {
      window.location.href = "/login";
      throw new Error("Session expired");
    }
    if (res.status === 403
        && typeof window !== "undefined"
        && window.location.pathname !== "/terms"
        && !path.includes("/api/terms/")
    ) {
      const detail = await res.json().then((b) => b.detail).catch(() => "");
      if (detail === "Platform terms not accepted") {
        window.location.href = "/terms";
        throw new Error("Platform terms not accepted");
      }
    }
    if (!res.ok) {
      const detail = await res.json().then((b) => b.detail).catch(() => res.statusText);
      throw new Error(detail);
    }
    return res.json();
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") {
      throw new Error("Request timed out");
    }
    throw e;
  } finally {
    clearTimeout(timeoutId);
  }
}

export function login(email: string, password: string): Promise<User> {
  return request<User>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export function logout(): Promise<void> {
  return fetch("/api/auth/logout", {
    method: "POST",
    credentials: "include",
    headers: CSRF_HEADERS,
  }).then(() => undefined);
}

export function getCurrentUser(): Promise<User> {
  return request<User>("/api/me");
}

export function getProjects(): Promise<Project[]> {
  return request<Project[]>("/api/projects");
}

export function getProjectsOverview(): Promise<ProjectOverview[]> {
  return request<ProjectOverview[]>("/api/projects/overview");
}

export function getProject(id: string): Promise<Project> {
  return request<Project>(`/api/projects/${id}`);
}

export function getProjectResources(id: string): Promise<DataResource[]> {
  return request<DataResource[]>(`/api/projects/${id}/resources`);
}

export function getProjectBundles(id: string): Promise<AnalysisBundle[]> {
  return request<AnalysisBundle[]>(`/api/projects/${id}/bundles`);
}

export function createProject(data: ProjectCreate): Promise<Project> {
  return request<Project>("/api/projects", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function getAdminResources(): Promise<DataResource[]> {
  return request<DataResource[]>("/api/admin/resources");
}

export async function getAdminResource(id: string): Promise<DataResource> {
  return request<DataResource>(`/api/admin/resources/${id}`);
}

export async function getAdminExecutionEnvironments(): Promise<ExecutionEnvironment[]> {
  return request<ExecutionEnvironment[]>("/api/admin/execution-environments");
}

export async function getAdminBundles(): Promise<AnalysisBundle[]> {
  return request<AnalysisBundle[]>("/api/admin/bundles");
}

export async function getAdminOutputSets(): Promise<OutputSetListItem[]> {
  return request<OutputSetListItem[]>("/api/admin/output-sets");
}

export async function getAdminOutputSet(id: string): Promise<OutputSet> {
  return request<OutputSet>(`/api/admin/output-sets/${id}`);
}

export async function recheckOutputSetPolicy(id: string): Promise<OutputSet> {
  return request<OutputSet>(`/api/admin/output-sets/${id}/recheck`, {
    method: "POST",
  });
}

export async function getAdminExecutionRequests(): Promise<ExecutionRequest[]> {
  return request<ExecutionRequest[]>("/api/admin/execution-requests");
}

export async function getAdminExecutionRequest(id: string): Promise<ExecutionRequestDetail> {
  return request<ExecutionRequestDetail>(`/api/admin/execution-requests/${id}`);
}

export async function cancelAdminExecutionRequest(id: string, reason: string): Promise<ExecutionRequest> {
  return request<ExecutionRequest>(`/api/admin/execution-requests/${id}/cancel`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export async function getAdminOutput(outputId: string): Promise<Output> {
  return request<Output>(`/api/admin/outputs/${outputId}`);
}

export async function getAdminBundleFiles(
  bundleId: string,
): Promise<BundleFileList> {
  return request<BundleFileList>(`/api/admin/bundles/${bundleId}/files`);
}

export async function getAdminBundleFileContent(
  bundleId: string,
  path: string,
): Promise<string> {
  const res = await fetch(
    `/api/admin/bundles/${bundleId}/files/${encodeURIComponent(path)}`,
    { credentials: "include" },
  );
  if (!res.ok) {
    const detail = await res.text().catch(() => res.statusText);
    throw new Error(detail || "Failed to load file");
  }
  return res.text();
}

export async function approveOutputSet(outputSetId: string): Promise<OutputSet> {
  return request<OutputSet>(`/api/admin/output-sets/${outputSetId}/approve`, { method: "POST" });
}

export async function rejectOutputSet(outputSetId: string, reason: string): Promise<OutputSet> {
  return request<OutputSet>(`/api/admin/output-sets/${outputSetId}/reject`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export async function triggerOutputSetAiReview(outputSetId: string): Promise<OutputSet> {
  return request<OutputSet>(
    `/api/admin/output-sets/${outputSetId}/ai-review`,
    { method: "POST" },
  );
}

export async function triggerAdminBundleAiReview(bundleId: string): Promise<AnalysisBundle> {
  return request<AnalysisBundle>(
    `/api/admin/bundles/${bundleId}/ai-review`,
    { method: "POST" },
  );
}

export async function getAdminOutputSetFiles(
  outputSetId: string,
): Promise<{ files: { path: string; size: number }[]; total_size: number }> {
  return request(`/api/admin/output-sets/${outputSetId}/files`);
}

export async function getAdminOutputSetFileContent(
  outputSetId: string,
  path: string,
): Promise<string> {
  const res = await fetch(
    `/api/admin/output-sets/${outputSetId}/files/${encodeURIComponent(path)}`,
    { credentials: "include" },
  );
  if (!res.ok) {
    const detail = await res.text().catch(() => res.statusText);
    throw new Error(detail || "Failed to load output file");
  }
  return res.text();
}

export async function downloadAdminOutputSetZip(outputSetId: string): Promise<void> {
  const response = await fetch(
    `/api/admin/output-sets/${outputSetId}/download`,
    { credentials: "include" },
  );
  if (!response.ok) throw new Error("Download failed");
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `output-set-${outputSetId}.zip`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export async function downloadAdminBundleFile(bundleId: string, path: string): Promise<void> {
  const response = await fetch(
    `/api/admin/bundles/${bundleId}/files/${encodeURIComponent(path)}?download=true`,
    { credentials: "include" },
  );
  if (!response.ok) throw new Error("Download failed");
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = path.split("/").pop() || path;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export async function downloadAdminBundleZip(bundleId: string): Promise<void> {
  const response = await fetch(
    `/api/admin/bundles/${bundleId}/download`,
    { credentials: "include" },
  );
  if (!response.ok) throw new Error("Download failed");
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `bundle-${bundleId}.zip`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export async function getAdminBundle(id: string): Promise<AnalysisBundle> {
  return request<AnalysisBundle>(`/api/admin/bundles/${id}`);
}

export async function createDraftBundle(
  projectId: string,
  name: string,
): Promise<AnalysisBundle> {
  return request<AnalysisBundle>(`/api/projects/${projectId}/bundles`, {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export async function createProjectBundle(
  projectId: string,
  data: AnalysisBundleCreate,
): Promise<AnalysisBundle> {
  return request<AnalysisBundle>(`/api/projects/${projectId}/bundles`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function uploadProjectBundle(
  projectId: string,
  formData: FormData,
): Promise<AnalysisBundle> {
  const res = await fetch(`/api/projects/${projectId}/bundles/upload`, {
    method: "POST",
    body: formData,
    credentials: "include",
    headers: CSRF_HEADERS,
  });
  if (!res.ok) {
    const detail = await res.json().then((b) => b.detail).catch(() => res.statusText);
    throw new Error(`Upload failed: ${detail}`);
  }
  return res.json();
}

export async function attachProjectResources(
  projectId: string,
  resourceIdentifiers: string[],
): Promise<DataResource[]> {
  return request<DataResource[]>(`/api/projects/${projectId}/resources`, {
    method: "POST",
    body: JSON.stringify({ resource_identifiers: resourceIdentifiers }),
  });
}

export async function detachProjectResource(
  projectId: string,
  resourceId: string,
): Promise<void> {
  await fetch(`/api/projects/${projectId}/resources/${resourceId}`, {
    method: "DELETE",
    credentials: "include",
    headers: CSRF_HEADERS,
  });
}

export interface BundleFile {
  path: string;
  size: number;
}

export interface BundleFileList {
  files: BundleFile[];
  total_size: number;
}

export async function getBundleFiles(
  projectId: string,
  bundleId: string,
): Promise<BundleFileList> {
  return request<BundleFileList>(`/api/projects/${projectId}/bundles/${bundleId}/files`);
}

export async function uploadBundleZip(
  projectId: string,
  bundleId: string,
  file: File,
): Promise<void> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`/api/projects/${projectId}/bundles/${bundleId}/files/upload`, {
    method: "POST",
    body: formData,
    credentials: "include",
    headers: CSRF_HEADERS,
  });
  if (!res.ok) {
    const detail = await res.json().then((b) => b.detail).catch(() => "Upload failed");
    throw new Error(detail);
  }
}

export async function importBundleZip(
  projectId: string,
  bundleId: string,
  file: File,
): Promise<void> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`/api/projects/${projectId}/bundles/${bundleId}/files/import`, {
    method: "POST",
    body: formData,
    credentials: "include",
    headers: CSRF_HEADERS,
  });
  if (!res.ok) {
    const detail = await res.json().then((b) => b.detail).catch(() => "Import failed");
    throw new Error(detail);
  }
}

export async function uploadBundleFile(
  projectId: string,
  bundleId: string,
  file: File,
): Promise<void> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`/api/projects/${projectId}/bundles/${bundleId}/files/single`, {
    method: "POST",
    body: formData,
    credentials: "include",
    headers: CSRF_HEADERS,
  });
  if (!res.ok) {
    const detail = await res.json().then((b) => b.detail).catch(() => "Upload failed");
    throw new Error(detail);
  }
}

export async function deleteBundleFile(
  projectId: string,
  bundleId: string,
  path: string,
): Promise<void> {
  await fetch(`/api/projects/${projectId}/bundles/${bundleId}/files/${encodeURIComponent(path)}`, {
    method: "DELETE",
    credentials: "include",
    headers: CSRF_HEADERS,
  });
}

export async function clearBundleFiles(
  projectId: string,
  bundleId: string,
): Promise<void> {
  await fetch(`/api/projects/${projectId}/bundles/${bundleId}/files`, {
    method: "DELETE",
    credentials: "include",
    headers: CSRF_HEADERS,
  });
}

export async function getProjectBundle(
  projectId: string,
  bundleId: string,
): Promise<AnalysisBundle> {
  return request<AnalysisBundle>(`/api/projects/${projectId}/bundles/${bundleId}`);
}

export async function triggerAiReview(
  projectId: string,
  bundleId: string,
): Promise<AnalysisBundle> {
  return request<AnalysisBundle>(
    `/api/projects/${projectId}/bundles/${bundleId}/ai-review`,
    { method: "POST" },
  );
}

export async function updateProjectBundle(
  projectId: string,
  bundleId: string,
  data: AnalysisBundleUpdate,
): Promise<AnalysisBundle> {
  return request<AnalysisBundle>(`/api/projects/${projectId}/bundles/${bundleId}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export async function submitBundle(
  projectId: string,
  bundleId: string,
): Promise<AnalysisBundle> {
  return request<AnalysisBundle>(
    `/api/projects/${projectId}/bundles/${bundleId}/submit`,
    { method: "POST" },
  );
}

export async function approveBundle(
  bundleId: string,
  approvedDiskMb?: number,
): Promise<AnalysisBundle> {
  return request<AnalysisBundle>(
    `/api/admin/bundles/${bundleId}/approve`,
    {
      method: "POST",
      ...(approvedDiskMb ? { data: { approved_disk_mb: approvedDiskMb } } : {}),
    },
  );
}

export async function rejectBundle(
  bundleId: string,
  reason: string,
): Promise<AnalysisBundle> {
  return request<AnalysisBundle>(
    `/api/admin/bundles/${bundleId}/reject`,
    { method: "POST", body: JSON.stringify({ reason }) },
  );
}

export async function supersedeBundle(
  bundleId: string,
): Promise<AnalysisBundle> {
  return request<AnalysisBundle>(
    `/api/admin/bundles/${bundleId}/supersede`,
    { method: "POST" },
  );
}

export async function createExecutionRequest(
  projectId: string,
  data: ExecutionRequestCreate,
): Promise<ExecutionRequest> {
  return request<ExecutionRequest>(
    `/api/projects/${projectId}/execution-requests`,
    {
      method: "POST",
      body: JSON.stringify(data),
    },
  );
}

export async function getProjectExecutionRequests(
  projectId: string,
): Promise<ExecutionRequest[]> {
  return request<ExecutionRequest[]>(
    `/api/projects/${projectId}/execution-requests`,
  );
}

export async function getProjectOutputSets(
  projectId: string,
): Promise<OutputSetListItem[]> {
  return request<OutputSetListItem[]>(
    `/api/projects/${projectId}/output-sets`,
  );
}

export async function getProjectExecutionRequest(
  projectId: string,
  requestId: string,
): Promise<ExecutionRequest> {
  return request<ExecutionRequest>(
    `/api/projects/${projectId}/execution-requests/${requestId}`,
  );
}

export async function getExecutionRequestOutputs(
  projectId: string,
  requestId: string,
): Promise<OutputSet> {
  return request<OutputSet>(
    `/api/projects/${projectId}/execution-requests/${requestId}/outputs`,
  );
}

export function getOutputSetDownloadUrl(
  projectId: string,
  requestId: string,
): string {
  return `/api/projects/${projectId}/execution-requests/${requestId}/outputs/download`;
}

export interface ArtefactList {
  artefacts: string[];
}

export async function getExecutionEnvironments(): Promise<ExecutionEnvironment[]> {
  return request<ExecutionEnvironment[]>("/api/execution-environments");
}

export async function getExecutionEnvironment(identifier: string): Promise<ExecutionEnvironment> {
  return request<ExecutionEnvironment>(`/api/execution-environments/${identifier}`);
}

export async function getEnvironmentArtefacts(identifier: string): Promise<ArtefactList> {
  return request<ArtefactList>(`/api/execution-environments/${identifier}/artefacts`);
}

export function getEnvironmentArtefactUrl(identifier: string, path: string): string {
  return `/api/execution-environments/${identifier}/artefacts/${path}`;
}

export async function getEnvironmentArtefactContent(identifier: string, path: string): Promise<string> {
  const res = await fetch(getEnvironmentArtefactUrl(identifier, path), { credentials: "include" });
  if (!res.ok) throw new Error(`Failed to load artefact: ${path}`);
  return res.text();
}

export async function getDataResources(): Promise<DataResource[]> {
  return request<DataResource[]>("/api/resources");
}

export async function getDataResource(identifier: string): Promise<DataResource> {
  return request<DataResource>(`/api/resources/${identifier}`);
}

export async function getResourceArtefacts(identifier: string): Promise<ArtefactList> {
  return request<ArtefactList>(`/api/resources/${identifier}/artefacts`);
}

export function getResourceArtefactUrl(identifier: string, path: string): string {
  return `/api/resources/${identifier}/artefacts/${path}`;
}

export async function getResourceArtefactContent(identifier: string, path: string): Promise<string> {
  const res = await fetch(getResourceArtefactUrl(identifier, path), { credentials: "include" });
  if (!res.ok) throw new Error(`Failed to load artefact: ${path}`);
  return res.text();
}

export async function getDashboardStats(): Promise<DashboardStats> {
  const [projects, resources] = await Promise.all([
    getProjects(),
    getAdminResources().catch(() => [] as DataResource[]),
  ]);
  return {
    projects: projects.length,
    jobs: 0,
    outputs: 0,
    resources: resources.length,
  };
}

// --- Example Analyses & Templates (Directory Publications) ---

export interface ExampleAnalysis {
  identifier: string;
  name: string;
  description: string;
  execution_environment_identifier: string | null;
  data_resource_identifiers: string[];
  entrypoint: string | null;
  expected_outputs: string[];
}

export interface Template {
  identifier: string;
  name: string;
  description: string;
  execution_environment_identifier: string | null;
}

export async function getExampleAnalyses(params?: {
  environment?: string;
  resource?: string;
}): Promise<ExampleAnalysis[]> {
  const searchParams = new URLSearchParams();
  if (params?.environment) searchParams.set("environment", params.environment);
  if (params?.resource) searchParams.set("resource", params.resource);
  const qs = searchParams.toString();
  return request<ExampleAnalysis[]>(`/api/examples${qs ? `?${qs}` : ""}`);
}

export async function getExampleAnalysis(identifier: string): Promise<ExampleAnalysis> {
  return request<ExampleAnalysis>(`/api/examples/${identifier}`);
}

export async function getExampleAnalysisArtefacts(identifier: string): Promise<ArtefactList> {
  return request<ArtefactList>(`/api/examples/${identifier}/artefacts`);
}

export function getExampleAnalysisArtefactUrl(identifier: string, path: string): string {
  return `/api/examples/${identifier}/artefacts/${path}`;
}

export async function getExampleAnalysisArtefactContent(identifier: string, path: string): Promise<string> {
  const res = await fetch(getExampleAnalysisArtefactUrl(identifier, path), { credentials: "include" });
  if (!res.ok) throw new Error(`Failed to load artefact: ${path}`);
  return res.text();
}

export async function getTemplates(): Promise<Template[]> {
  return request<Template[]>("/api/templates");
}

export async function getTemplate(identifier: string): Promise<Template> {
  return request<Template>(`/api/templates/${identifier}`);
}

export async function getTemplateArtefacts(identifier: string): Promise<ArtefactList> {
  return request<ArtefactList>(`/api/templates/${identifier}/artefacts`);
}

export function getTemplateArtefactUrl(identifier: string, path: string): string {
  return `/api/templates/${identifier}/artefacts/${path}`;
}

export async function getTemplateArtefactContent(identifier: string, path: string): Promise<string> {
  const res = await fetch(getTemplateArtefactUrl(identifier, path), { credentials: "include" });
  if (!res.ok) throw new Error(`Failed to load artefact: ${path}`);
  return res.text();
}

// --- Audit Events ---

export interface AuditEvent {
  id: string;
  event_type: string;
  actor_id: string;
  actor_display_name: string;
  actor_email: string;
  project_id: string | null;
  resource_type: string;
  resource_id: string;
  event_metadata: Record<string, unknown>;
  occurred_at: string;
}

export interface AuditEventList {
  items: AuditEvent[];
  total: number;
  limit: number;
  offset: number;
}

export function getAuditEvents(params?: {
  project_id?: string;
  actor_id?: string;
  resource_type?: string;
  resource_id?: string;
  event_type?: string;
  date_from?: string;
  date_to?: string;
  limit?: number;
  offset?: number;
  order?: "asc" | "desc";
}): Promise<AuditEventList> {
  const searchParams = new URLSearchParams();
  if (params) {
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== null) {
        searchParams.set(key, String(value));
      }
    }
  }
  const qs = searchParams.toString();
  return request<AuditEventList>(`/api/admin/audit-events${qs ? `?${qs}` : ""}`);
}

// --- Identity Management ---

export interface UserCreate {
  email: string;
  display_name: string;
  password: string;
  roles: string[];
}

export interface UserUpdate {
  display_name?: string;
  password?: string;
  roles?: string[];
  advanced_capabilities?: string[];
}

export interface ProjectMember {
  user_id: string;
  email: string;
  display_name: string;
  added_at: string;
}

export async function getUsers(): Promise<User[]> {
  return request<User[]>("/api/admin/users");
}

export async function getUser(id: string): Promise<User> {
  return request<User>(`/api/admin/users/${id}`);
}

export async function createUser(data: UserCreate): Promise<User> {
  return request<User>("/api/admin/users", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateUser(
  userId: string,
  data: UserUpdate,
): Promise<User> {
  return request<User>(`/api/admin/users/${userId}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export async function getProjectMembers(projectId: string): Promise<ProjectMember[]> {
  return request<ProjectMember[]>(`/api/projects/${projectId}/members`);
}

export async function addProjectMember(projectId: string, email: string): Promise<ProjectMember> {
  return request<ProjectMember>(`/api/projects/${projectId}/members`, {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export async function removeProjectMember(projectId: string, userId: string): Promise<void> {
  await fetch(`/api/projects/${projectId}/members/${userId}`, {
    method: "DELETE",
    credentials: "include",
  });
}

// --- Terms of Service ---

export async function getPlatformTermsCurrent(): Promise<TermsOfService> {
  return request<TermsOfService>("/api/terms/platform/current");
}

export async function acceptPlatformTerms(): Promise<{ status: string }> {
  return request<{ status: string }>("/api/terms/platform/accept", { method: "POST" });
}

export async function getResourceTermsCurrent(resourceId: string): Promise<TermsOfService> {
  return request<TermsOfService>(`/api/terms/resources/${resourceId}/current`);
}

export async function acceptResourceTerms(resourceId: string): Promise<{ status: string }> {
  return request<{ status: string }>(`/api/terms/resources/${resourceId}/accept`, { method: "POST" });
}

export async function getTermsStatus(): Promise<TermsAcceptanceStatus> {
  return request<TermsAcceptanceStatus>("/api/terms/status");
}

export async function publishPlatformTerms(data: { version: string; title: string; content: string }): Promise<TermsOfService> {
  return request<TermsOfService>("/api/admin/terms/platform", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function publishResourceTerms(resourceId: string, data: { version: string; title: string; content: string }): Promise<TermsOfService> {
  return request<TermsOfService>(`/api/admin/resources/${resourceId}/terms/publish`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export interface TermsVersionEntry {
  id: string;
  version: string;
  title: string;
  published_at: string | null;
  acceptance_count: number;
}

export interface AdminTermsStatus {
  platform: {
    current: TermsVersionEntry | null;
    history: TermsVersionEntry[];
  };
  resource_terms: {
    resource_id: string;
    resource_name: string;
    current: TermsVersionEntry | null;
    history: TermsVersionEntry[];
  }[];
}

export async function getAdminTermsStatus(): Promise<AdminTermsStatus> {
  return request<AdminTermsStatus>("/api/admin/terms/status");
}

export interface CheckResourceTermsResult {
  resource_identifier: string;
  resource_id?: string;
  has_terms: boolean;
  version?: string;
  title?: string;
  accepted?: boolean;
}

export async function checkResourceTerms(resourceIdentifiers: string[]): Promise<{
  results: CheckResourceTermsResult[];
}> {
  return request(`/api/terms/check?resource_ids=${resourceIdentifiers.join(",")}`);
}

// --- Release policy ----------------------------------------------------------

export interface ReleasePolicyCheck {
  label: string;
  result: "flag" | "block";
  description: string;
}

export interface ReleasePolicySummary {
  version: string;
  checks: ReleasePolicyCheck[];
}

export function getReleasePolicy(): Promise<ReleasePolicySummary> {
  return request<ReleasePolicySummary>("/api/release-policy");
}

export interface PlatformDefaults {
  execution_disk_limit_mb: number;
  max_execution_disk_mb: number;
  max_build_image_mb: number;
  custom_builds_enabled: boolean;
}

export function getPlatformDefaults(): Promise<PlatformDefaults> {
  return request<PlatformDefaults>("/api/platform-defaults");
}

// --- AI Status ----------------------------------------------------------------

export interface AIStatus {
  ready: boolean;
  reason: string | null;
  review_enabled: boolean;
}

export async function getAIStatus(): Promise<AIStatus> {
  return request<AIStatus>("/api/ai/status");
}

// --- Platform Settings (admin) ------------------------------------------------

export interface PlatformSetting {
  key: string;
  value: string;
}

export async function getAdminSettings(): Promise<Record<string, string>> {
  return request<Record<string, string>>("/api/admin/settings");
}

export async function updateAdminSetting(
  key: string,
  value: string,
): Promise<PlatformSetting> {
  return request<PlatformSetting>(`/api/admin/settings/${key}`, {
    method: "PUT",
    body: JSON.stringify({ value }),
  });
}

export async function getGovernanceStatus(): Promise<GovernanceStatus> {
  return request<GovernanceStatus>("/api/admin/governance/status");
}
