/** Runtime guard for durable job responses; transport JSON is not trusted. */
import { ApiError } from "./apiClient";
import type { BookletJob, JobResponse, JobListResponse } from "./contracts";
const statuses = new Set(["queued", "running", "retry_wait", "completed", "failed", "cancelled"]);

/** Statuses after which a job no longer changes; polling stops here. */
const TERMINAL_STATUSES: ReadonlySet<string> = new Set(["completed", "failed", "cancelled"]);
/** Statuses of a job still waiting for or doing work. */
const ACTIVE_STATUSES: ReadonlySet<string> = new Set(["queued", "running", "retry_wait"]);

export function isTerminalJob(job: { status: string }): boolean {
  return TERMINAL_STATUSES.has(job.status);
}

export function isActiveJob(job: { status: string }): boolean {
  return ACTIVE_STATUSES.has(job.status);
}
function validateJob(job: BookletJob): void {
  if (!job || typeof job !== "object" || typeof job.job_id !== "string" ||
      !/^[A-Za-z0-9-]{1,64}$/.test(job.job_id) || !statuses.has(job.status) ||
      typeof job.job_type !== "string" || typeof job.stage !== "string" ||
      typeof job.progress_message !== "string" || typeof job.reserved_seconds !== "number" ||
      !Number.isFinite(job.reserved_seconds) || typeof job.can_retry !== "boolean" ||
      (job.safe_error_message !== null && typeof job.safe_error_message !== "string") ||
      (job.error_code !== null && typeof job.error_code !== "string")) {
    throw new ApiError("invalid_response");
  }
  const result = job.result_reference;
  if (result !== null && (typeof result !== "object" ||
      (result.pack_id !== undefined && (!Number.isSafeInteger(result.pack_id) || result.pack_id <= 0)) ||
      (result.asset_ids !== undefined && (!Array.isArray(result.asset_ids) ||
        !result.asset_ids.every(id => Number.isSafeInteger(id) && id > 0))))) {
    throw new ApiError("invalid_response");
  }
  // Ingestion notices are informational: a malformed one is dropped, never fatal.
  if (result && result.skipped_image_pages !== undefined && !validSkipped(result.skipped_image_pages)) {
    delete result.skipped_image_pages;
  }
  if (result && result.source_warnings !== undefined) {
    result.source_warnings = Array.isArray(result.source_warnings)
      ? result.source_warnings.filter((item) => !!item && typeof item === "object" &&
          typeof item.code === "string" && typeof item.message === "string")
      : [];
  }
}
function validSkipped(value: unknown): boolean {
  if (!value || typeof value !== "object") return false;
  const item = value as Record<string, unknown>;
  return (item.unit === "page" || item.unit === "slide") &&
    Number.isSafeInteger(item.count) && (item.count as number) > 0 &&
    typeof item.message === "string" && Array.isArray(item.pages) &&
    item.pages.every((page) => Number.isSafeInteger(page) && (page as number) > 0);
}
export function jobResponse<T extends JobResponse>(response: T): T {
  if (!response || typeof response !== "object") throw new ApiError("invalid_response");
  validateJob(response.job);
  return response;
}
export function jobListResponse(response: JobListResponse): JobListResponse {
  if (!response || !Array.isArray(response.jobs)) throw new ApiError("invalid_response");
  response.jobs.forEach(validateJob);
  return response;
}
