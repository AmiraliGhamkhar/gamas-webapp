/** Runtime guard for durable job responses; transport JSON is not trusted. */
import { ApiError } from "./apiClient";
import type { BookletJob, JobResponse, JobListResponse } from "./contracts";
const statuses = new Set(["queued", "running", "retry_wait", "completed", "failed", "cancelled"]);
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
