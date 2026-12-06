/**
 * The single typed gateway to the Gamas backend.
 *
 * Requests are same-origin and cookie-authenticated (`services/apiClient`);
 * every request and response type mirrors `API_CONTRACT.md`. The server is the
 * only authority on who the user is, what they own and what anything costs —
 * nothing in this file derives a balance, a price, a reward or a ranking.
 */
import { ApiError, apiClient } from "./apiClient";
import { jobResponse, jobListResponse } from "./jobContract";
import type {
  AcceptedResponse,
  CreateBookletRequest, JobResponse, JobAdmissionResponse, JobListResponse,
  AdminModerateResponse,
  AdminPendingResponse,
  Article,
  AuthSessionResponse,
  BlogPage,
  CreatePaymentOrderResponse,
  CreditsResponse,
  ExploreAnswerResult,
  ExploreEngagementResponse,
  ExploreFeedPage,
  MeResponse,
  OkResponse,
  PackCreateRequest,
  PackDeleteResponse,
  PackDetailResponse,
  PackListResponse,
  PaymentDetailResponse,
  PaymentItem,
  PaymentsListResponse,
  PaymentVerifyResponse,
  PlanSummaryResponse,
  PlansResponse,
  ReferralsResponse,
  ResetTokenResponse,
  ReviewAnswerResult,
  ReviewGroupsResponse,
  ReviewQuestionsResponse,
  ReviewShareResult,
  RewardsBalanceResponse,
  RedeemResponse,
  RewardCatalogItem,
  SessionResponse,
  SessionUser,
  SubscriptionResponse,
} from "./contracts";

export * from "./contracts";
export { ApiError, apiClient };

function packListPath(limit?: number, offset?: number): string {
  // The first page keeps the bare URL (older contracts and test mocks match
  // it exactly); explicit paging appends clamped limit/offset query params.
  return limit === undefined
    ? "/api/v1/library"
    : `/api/v1/library?limit=${limit}&offset=${offset ?? 0}`;
}

export const api = {
  createBookletJob: (body: CreateBookletRequest, signal?: AbortSignal) =>
    apiClient.json<JobAdmissionResponse>("/api/v1/jobs", { method: "POST", body, signal, timeoutMs: 30000 }).then(jobResponse),
  getJob: (jobId: string, signal?: AbortSignal) =>
    apiClient.json<JobResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}`, { signal, timeoutMs: 30000 }).then(jobResponse),
  listJobs: (signal?: AbortSignal) => apiClient.json<JobListResponse>("/api/v1/jobs", { signal, timeoutMs: 30000 }).then(jobListResponse),
  cancelJob: (jobId: string, signal?: AbortSignal) =>
    apiClient.json<JobResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST", body: {}, signal, timeoutMs: 30000 }).then(jobResponse),
  retryJob: (jobId: string, signal?: AbortSignal) =>
    apiClient.json<JobAdmissionResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}/retry`, { method: "POST", body: {}, signal, timeoutMs: 30000 }).then(jobResponse),
  // ------------------------------------------------------------ web session
  auth: {
    /** Session restoration: answers 200 with `authenticated: false` when anonymous. */
    session: (signal?: AbortSignal) =>
      apiClient.json<SessionResponse>("/api/v1/auth/session", { signal }),
    register: (input: { email: string; password: string; display_name?: string }) =>
      apiClient.json<AuthSessionResponse>("/api/v1/auth/register", {
        method: "POST",
        body: input,
      }),
    login: (input: { email: string; password: string }) =>
      apiClient.json<AuthSessionResponse>("/api/v1/auth/login", {
        method: "POST",
        body: input,
      }),
    logout: () =>
      apiClient.json<OkResponse>("/api/v1/auth/logout", { method: "POST", body: {} }),
    verifyEmail: (input: { email: string; code: string }) =>
      apiClient.json<OkResponse>("/api/v1/auth/verify/email", {
        method: "POST",
        body: input,
      }),
    resendVerification: (input: { email: string }) =>
      apiClient.json<AcceptedResponse>("/api/v1/auth/verify/email/resend", {
        method: "POST",
        body: input,
      }),
    requestRecovery: (input: { email: string }) =>
      apiClient.json<AcceptedResponse>("/api/v1/auth/password/recovery", {
        method: "POST",
        body: input,
      }),
    verifyRecovery: (input: { email: string; code: string }) =>
      apiClient.json<ResetTokenResponse>("/api/v1/auth/password/recovery/verify", {
        method: "POST",
        body: input,
      }),
    resetPassword: (input: { reset_token: string; password: string }) =>
      apiClient.json<OkResponse>("/api/v1/auth/password/reset", {
        method: "POST",
        body: input,
      }),
    changePassword: (input: { current_password: string; new_password: string }) =>
      apiClient.json<OkResponse>("/api/v1/auth/password/change", {
        method: "POST",
        body: input,
      }),
  },

  // ---------------------------------------------------------------- account
  getMe: (signal?: AbortSignal) => apiClient.json<MeResponse>("/api/v1/me", { signal }),
  getSubscription: (signal?: AbortSignal) =>
    apiClient.json<SubscriptionResponse>("/api/v1/me/subscription", { signal }),
  getCredits: (signal?: AbortSignal) =>
    apiClient.json<CreditsResponse>("/api/v1/me/credits", { signal }),
  getPlan: (signal?: AbortSignal) =>
    apiClient.json<PlanSummaryResponse>("/api/v1/me/plan", { signal }),
  getPlans: (signal?: AbortSignal) =>
    apiClient.json<PlansResponse>("/api/v1/plans", { signal }),
  getReferrals: (signal?: AbortSignal) =>
    apiClient.json<ReferralsResponse>("/api/v1/me/referrals", { signal }),
  getPayments: (signal?: AbortSignal) =>
    apiClient.json<PaymentsListResponse>("/api/v1/me/payments", { signal }),
  getPayment: (paymentId: number, signal?: AbortSignal) =>
    apiClient.json<PaymentDetailResponse>(`/api/v1/me/payments/${paymentId}`, {
      signal,
    }),
  /** Create or replay a server-priced online payment order (only plan_code is sent). */
  createPaymentOrder: (plan_code: string, idempotency_key?: string) =>
    apiClient.json<CreatePaymentOrderResponse>("/api/v1/me/payments", {
      method: "POST",
      body: { plan_code, idempotency_key },
    }),
  cancelPaymentOrder: (paymentId: number) =>
    apiClient.json<{ payment: PaymentItem }>(
      `/api/v1/me/payments/${paymentId}/cancel`,
      { method: "POST", body: {} },
    ),
  verifyPaymentOrder: (paymentId: number) =>
    apiClient.json<PaymentVerifyResponse>(
      `/api/v1/me/payments/${paymentId}/verify`,
      { method: "POST", body: {} },
    ),

  // ---------------------------------------------------------------- rewards
  getRewardsBalance: (signal?: AbortSignal) =>
    apiClient.json<RewardsBalanceResponse>("/api/v1/rewards/balance", { signal }),
  getRewardCatalog: (signal?: AbortSignal) =>
    apiClient.json<{ catalog: RewardCatalogItem[] }>("/api/v1/rewards/catalog", {
      signal,
    }),
  // A redemption is idempotent per `idempotency_key`: a retry (double tap,
  // flaky network) returns the original result instead of spending again.
  redeemReward: (reward_code: string, idempotency_key?: string) =>
    apiClient.json<RedeemResponse>("/api/v1/rewards/redeem", {
      method: "POST",
      body: { reward_code, idempotency_key },
    }),

  // ------------------------------------------------------------- study packs
  listPacks: (limit?: number, offset?: number, signal?: AbortSignal) =>
    apiClient.json<PackListResponse>(packListPath(limit, offset), { signal }),
  /** Job creation: opens a Study Pack ingestion job (status is on the pack). */
  createPack: (input: PackCreateRequest) =>
    apiClient.json<{ pack: PackDetailResponse["pack"] }>("/api/packs", {
      method: "POST",
      body: input,
    }),
  /** Job status + outputs: `pack.status` is `processing`/`ready`/`partial`/`failed`. */
  getPack: (packId: number, signal?: AbortSignal) =>
    apiClient.json<PackDetailResponse>(`/api/v1/library/${packId}`, { signal }),
  deletePack: (packId: number) =>
    apiClient.json<PackDeleteResponse>(`/api/v1/library/${packId}`, { method: "DELETE" }),
  downloadAsset: (packId: number, assetId: number, signal?: AbortSignal) =>
    apiClient.download(`/api/v1/library/${packId}/download/${assetId}`, signal),

  // ----------------------------------------------------------------- review
  getReviewGroups: (limit = 200, signal?: AbortSignal) =>
    apiClient.json<ReviewGroupsResponse>(`/api/v1/review/groups?limit=${limit}`, {
      signal,
    }),
  getReviewQuestions: (groupKey: string, limit = 200, signal?: AbortSignal) =>
    apiClient.json<ReviewQuestionsResponse>(
      `/api/v1/review/questions?group_key=${encodeURIComponent(groupKey)}&limit=${limit}`,
      { signal },
    ),
  submitReviewAnswer: (question_id: number, chosen_index: number) =>
    apiClient.json<ReviewAnswerResult>("/api/v1/review/answers", {
      method: "POST",
      body: { question_id, chosen_index },
    }),
  shareReviewQuestion: (question_id: number) =>
    apiClient.json<ReviewShareResult>("/api/v1/review/share", {
      method: "POST",
      body: { question_id },
    }),

  // ---------------------------------------------------------------- explore
  /** One cursor-paginated page of the continuous Explore feed. */
  getExploreFeed: (cursor = "", limit = 12, signal?: AbortSignal) =>
    apiClient.json<ExploreFeedPage>(
      `/api/v1/explore/feed?limit=${limit}${
        cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""
      }`,
      { signal },
    ),
  submitExploreAnswer: (
    question_id: number,
    chosen_index: number,
    dwell_ms: number,
  ) =>
    apiClient.json<ExploreAnswerResult>("/api/v1/explore/answers", {
      method: "POST",
      body: { question_id, chosen_index, dwell_ms },
    }),
  /**
   * One meaningful engagement event for a card: how long it was on screen and
   * whether its source panel was opened. Fire-and-forget from the caller — the
   * feed never waits on analytics.
   */
  sendExploreEngagement: (
    question_id: number,
    dwell_ms: number,
    source_opened = false,
  ) =>
    apiClient.json<ExploreEngagementResponse>("/api/v1/explore/engagement", {
      method: "POST",
      body: { question_id, dwell_ms, source_opened },
    }),

  // ------------------------------------------------------------------ admin
  admin: {
    pendingExplore: (signal?: AbortSignal) =>
      apiClient.json<AdminPendingResponse>("/api/v1/admin/explore/pending", { signal }),
    moderateExplore: (question_id: number, action: "approve" | "reject") =>
      apiClient.json<AdminModerateResponse>("/api/v1/admin/explore/moderate", {
        method: "POST",
        body: { question_id, action },
      }),
  },
};

/** Save a fetched blob through the browser's download machinery. */
export function saveBlob(blob: Blob, filename: string): void {
  if (!blob || blob.size === 0) {
    throw new Error("فایل دریافتی خالی یا ناقص است.");
  }
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
