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
  MediaInfo, MediaTranscribeRequest, MediaUploadSession, UploadKind,
  AdminArticlePayload,
  AdminAuditResponse,
  AdminBlogArticleResponse,
  AdminBlogListResponse,
  AdminCategoriesResponse,
  AdminCreditEventsResponse,
  AdminGrantCreditResponse,
  AdminJobsResponse,
  AdminModerateResponse,
  AdminOverviewResponse,
  AdminPaymentsResponse,
  AdminPendingResponse,
  AdminReportsResponse,
  AdminRoleResponse,
  AdminStatusResponse,
  AdminUserDetailResponse,
  AdminUsersResponse,
  AuthSessionResponse,
  UserRole,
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
  ReceiptMetadata,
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
  BookletEditorResponse,
  BookletStudioResponse,
  BookletVariant,
  SessionAskResponse,
  StudioTranscript,
  BookletExportsResponse,
  EditorQuestion,
  EditorTable,
  EditorSection,
  GenerateQuestionsRequest,
  QuestionFields,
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

const editorBase = (packId: number) => `/api/v1/booklets/${encodeURIComponent(String(packId))}`;

export const api = {
  getBookletEditor: (packId: number, signal?: AbortSignal) =>
    apiClient.json<BookletEditorResponse>(`${editorBase(packId)}/editor`, { signal, timeoutMs: 30000 }),
  getBookletStudio: (packId: number, signal?: AbortSignal) =>
    apiClient.json<BookletStudioResponse>(`${editorBase(packId)}/studio`, { signal, timeoutMs: 30000 }),
  saveTranscript: (packId: number, text: string) =>
    apiClient.json<StudioTranscript>(`${editorBase(packId)}/transcript`, {
      method: "PUT",
      body: { text },
      timeoutMs: 30000,
    }),
  askSession: (packId: number, question: string) =>
    apiClient.json<SessionAskResponse>(`${editorBase(packId)}/ask`, {
      method: "POST",
      body: { question },
      timeoutMs: 45000,
    }),
  downloadStudioFile: (packId: number, format: "pdf" | "docx" | "txt", variant: BookletVariant = "full", signal?: AbortSignal) =>
    apiClient.download(
      `${editorBase(packId)}/download?format=${encodeURIComponent(format)}&variant=${encodeURIComponent(variant)}`,
      signal,
    ),
  saveSection: (
    packId: number,
    section: Pick<EditorSection, "section_id" | "heading" | "body_md" | "version"> & { tables?: EditorTable[] },
    options: { keepalive?: boolean } = {},
  ) =>
    apiClient.json<{ section: EditorSection }>(`${editorBase(packId)}/sections/${section.section_id}`, {
      method: "PUT",
      body: {
        heading: section.heading, body_md: section.body_md, version: section.version,
        ...(section.tables ? { tables: section.tables } : {}),
      },
      ...(options.keepalive ? { keepalive: true } : { timeoutMs: 30000 }),
    }),
  createSection: (packId: number, body: { heading: string; body_md?: string; after_section_id?: number | null }) =>
    apiClient.json<{ section: EditorSection; sections: EditorSection[] }>(`${editorBase(packId)}/sections`, {
      method: "POST",
      body: { heading: body.heading, body_md: body.body_md ?? "", ...(body.after_section_id ? { after_section_id: body.after_section_id } : {}) },
      timeoutMs: 30000,
    }),
  deleteSection: (packId: number, sectionId: number, version: number) =>
    apiClient.json<{ deleted: boolean; section_id: number; detached_questions: number }>(
      `${editorBase(packId)}/sections/${sectionId}?version=${encodeURIComponent(String(version))}`,
      { method: "DELETE", timeoutMs: 30000 },
    ),
  reorderSections: (packId: number, sectionIds: number[]) =>
    apiClient.json<{ sections: EditorSection[] }>(`${editorBase(packId)}/sections/reorder`, {
      method: "POST", body: { section_ids: sectionIds }, timeoutMs: 30000,
    }),
  listExports: (packId: number, signal?: AbortSignal) =>
    apiClient.json<BookletExportsResponse>(`${editorBase(packId)}/exports`, { signal, timeoutMs: 30000 }),
  downloadExport: (packId: number, exportId: number, signal?: AbortSignal) =>
    apiClient.download(`${editorBase(packId)}/exports/${exportId}/download`, signal),
  createQuestion: (packId: number, fields: QuestionFields) =>
    apiClient.json<{ question: EditorQuestion }>(`${editorBase(packId)}/questions`, { method: "POST", body: fields, timeoutMs: 30000 }),
  saveQuestion: (packId: number, questionId: number, fields: QuestionFields & { version: number }, options: { keepalive?: boolean } = {}) =>
    apiClient.json<{ question: EditorQuestion }>(`${editorBase(packId)}/questions/${questionId}`, {
      method: "PUT", body: fields, ...(options.keepalive ? { keepalive: true } : { timeoutMs: 30000 }),
    }),
  deleteQuestion: (packId: number, questionId: number) =>
    apiClient.json<{ deleted: boolean }>(`${editorBase(packId)}/questions/${questionId}`, { method: "DELETE", timeoutMs: 30000 }),
  reorderQuestions: (packId: number, questionIds: number[]) =>
    apiClient.json<{ questions: EditorQuestion[] }>(`${editorBase(packId)}/questions/reorder`, {
      method: "POST", body: { question_ids: questionIds }, timeoutMs: 30000,
    }),
  generateQuestions: (packId: number, body: GenerateQuestionsRequest) =>
    apiClient.json<JobAdmissionResponse>(`${editorBase(packId)}/questions/generate`, { method: "POST", body, timeoutMs: 30000 }).then(jobResponse),
  regenerateQuestion: (packId: number, questionId: number, body: { idempotency_key?: string } = {}) =>
    apiClient.json<JobAdmissionResponse>(`${editorBase(packId)}/questions/${questionId}/regenerate`, { method: "POST", body, timeoutMs: 30000 }).then(jobResponse),
  exportBooklet: (packId: number, outputFormats: ("pdf" | "docx")[], idempotencyKey?: string, variant?: BookletVariant) =>
    apiClient.json<JobResponse & { deduplicated: boolean }>(`${editorBase(packId)}/export`, {
      method: "POST",
      body: {
        output_formats: outputFormats,
        ...(idempotencyKey ? { idempotency_key: idempotencyKey } : {}),
        ...(variant ? { variant } : {}),
      },
      timeoutMs: 30000,
    }).then(jobResponse),
  createBookletJob: (body: CreateBookletRequest, signal?: AbortSignal) =>
    apiClient.json<JobAdmissionResponse>("/api/v1/jobs", { method: "POST", body, signal, timeoutMs: 30000 }).then(jobResponse),
  getJob: (jobId: string, signal?: AbortSignal) =>
    apiClient.json<JobResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}`, { signal, timeoutMs: 30000 }).then(jobResponse),
  listJobs: (signal?: AbortSignal) => apiClient.json<JobListResponse>("/api/v1/jobs", { signal, timeoutMs: 30000 }).then(jobListResponse),
  cancelJob: (jobId: string, signal?: AbortSignal) =>
    apiClient.json<JobResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST", body: {}, signal, timeoutMs: 30000 }).then(jobResponse),
  retryJob: (jobId: string, signal?: AbortSignal) =>
    apiClient.json<JobAdmissionResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}/retry`, { method: "POST", body: {}, signal, timeoutMs: 30000 }).then(jobResponse),
  // ------------------------- any-input uploads (audio, video, documents, decks)
  media: {
    info: (signal?: AbortSignal) => apiClient.json<MediaInfo>("/api/v1/media/info", { signal, timeoutMs: 30000 }),
    createUpload: (body: { filename: string; mime_type: string; total_bytes: number }, signal?: AbortSignal) =>
      apiClient.json<MediaUploadSession>("/api/v1/media/uploads", { method: "POST", body, signal, timeoutMs: 30000 }),
    putChunk: (uploadId: string, index: number, chunk: Blob, signal?: AbortSignal) =>
      apiClient.json<{ received_bytes: number }>(
        `/api/v1/media/uploads/${encodeURIComponent(uploadId)}/chunks/${index}`,
        { method: "PUT", body: chunk, signal },
      ),
    commit: (uploadId: string, signal?: AbortSignal) =>
      apiClient.json<{ upload_id: string; status: string; kind?: UploadKind }>(
        `/api/v1/media/uploads/${encodeURIComponent(uploadId)}/commit`,
        { method: "POST", body: {}, signal },
      ),
    abandon: (uploadId: string) =>
      apiClient.json<OkResponse>(`/api/v1/media/uploads/${encodeURIComponent(uploadId)}/abandon`, {
        method: "POST", body: {},
      }),
    transcribe: (body: MediaTranscribeRequest, signal?: AbortSignal) =>
      apiClient.json<JobResponse>("/api/v1/media/transcribe", { method: "POST", body, signal }).then(jobResponse),
    transcript: (jobId: string, signal?: AbortSignal) =>
      apiClient.json<{ text: string }>(`/api/v1/media/jobs/${encodeURIComponent(jobId)}/transcript`, { signal }),
  },

  // ------------------------------------------------------------ web session
  auth: {
    /** Session restoration: answers 200 with `authenticated: false` when anonymous. */
    session: (signal?: AbortSignal) =>
      apiClient.json<SessionResponse>("/api/v1/auth/session", { signal }),
    register: (input: { email: string; password: string; display_name?: string; referral_code?: string }) =>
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
  /** Create or replay a server-priced card-to-card order (never a price). */
  createCardOrder: (plan_code: string, idempotency_key?: string, resubmit_of?: number) =>
    apiClient.json<CreatePaymentOrderResponse>("/api/v1/me/payments", {
      method: "POST",
      body: {
        plan_code,
        method: "card",
        idempotency_key,
        ...(resubmit_of ? { resubmit_of } : {}),
      },
    }),
  /** Upload one receipt image (+ optional metadata) for a card-to-card order. */
  uploadPaymentReceipt: (
    paymentId: number,
    file: File,
    metadata: ReceiptMetadata,
    options: { onProgress?: (fraction: number) => void; signal?: AbortSignal } = {},
  ) => {
    const form = new FormData();
    form.append("receipt", file, file.name || "receipt");
    for (const [key, value] of Object.entries(metadata)) {
      if (typeof value === "string" && value.trim()) form.append(key, value.trim());
    }
    return apiClient.upload<{ payment: PaymentItem }>(
      `/api/v1/me/payments/${paymentId}/receipt`,
      form,
      options,
    );
  },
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
    apiClient.json<{ pack: PackDetailResponse["pack"] }>("/api/v1/library", {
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
  // Every call below hits a server route that re-checks the caller's role
  // (`gamas.web_rbac`); a forbidden screen is a rendering of a 403, never
  // the permission check itself.
  admin: {
    pendingExplore: (signal?: AbortSignal) =>
      apiClient.json<AdminPendingResponse>("/api/v1/admin/explore/pending", { signal }),
    moderateExplore: (question_id: number, action: "approve" | "reject") =>
      apiClient.json<AdminModerateResponse>("/api/v1/admin/explore/moderate", {
        method: "POST",
        body: { question_id, action },
      }),
    overview: (period = "7d", signal?: AbortSignal) =>
      apiClient.json<AdminOverviewResponse>(
        `/api/v1/admin/overview?period=${encodeURIComponent(period)}`, { signal },
      ),
    users: (query: string, limit = 20, offset = 0, signal?: AbortSignal) =>
      apiClient.json<AdminUsersResponse>(
        `/api/v1/admin/users?limit=${limit}&offset=${offset}&q=${encodeURIComponent(query)}`,
        { signal },
      ),
    userDetail: (userId: number, signal?: AbortSignal) =>
      apiClient.json<AdminUserDetailResponse>(
        `/api/v1/admin/users/${userId}`, { signal },
      ),
    setUserRole: (userId: number, role: UserRole) =>
      apiClient.json<AdminRoleResponse>(`/api/v1/admin/users/${userId}/role`, {
        method: "POST",
        body: { role },
      }),
    setUserBan: (userId: number, banned: boolean) =>
      apiClient.json<{ user_id: number; banned: boolean }>(
        `/api/v1/admin/users/${userId}/ban`,
        { method: "POST", body: { banned } },
      ),
    jobs: (status: string, limit = 25, offset = 0, signal?: AbortSignal) =>
      apiClient.json<AdminJobsResponse>(
        `/api/v1/admin/jobs?limit=${limit}&offset=${offset}${
          status ? `&status=${encodeURIComponent(status)}` : ""
        }`,
        { signal },
      ),
    payments: (status: string, limit = 25, offset = 0, signal?: AbortSignal) =>
      apiClient.json<AdminPaymentsResponse>(
        `/api/v1/admin/payments?limit=${limit}&offset=${offset}${
          status ? `&status=${encodeURIComponent(status)}` : ""
        }`,
        { signal },
      ),
    /** The private receipt image, fetched with the admin session (never a public URL). */
    paymentReceipt: (paymentId: number, signal?: AbortSignal) =>
      apiClient.download(`/api/v1/admin/payments/${paymentId}/receipt`, signal),
    reviewPayment: (paymentId: number, approved: boolean, reason = "") =>
      apiClient.json<{ payment_id: number; status: string }>(
        `/api/v1/admin/payments/${paymentId}/review`,
        { method: "POST", body: { approved, reason } },
      ),
    creditEvents: (userId: number | null, limit = 50, offset = 0, signal?: AbortSignal) =>
      apiClient.json<AdminCreditEventsResponse>(
        `/api/v1/admin/credit-events?limit=${limit}&offset=${offset}${
          userId !== null ? `&user_id=${userId}` : ""
        }`,
        { signal },
      ),
    grantCredit: (input: { user_id: number; credits: number; note: string; validity_days?: number }) =>
      apiClient.json<AdminGrantCreditResponse>("/api/v1/admin/credits/grant", {
        method: "POST",
        body: input,
      }),
    blogList: (
      input: { status?: string; q?: string; limit?: number; offset?: number } = {},
      signal?: AbortSignal,
    ) => {
      const params = new URLSearchParams();
      if (input.status) params.set("status", input.status);
      if (input.q) params.set("q", input.q);
      params.set("limit", String(input.limit ?? 25));
      params.set("offset", String(input.offset ?? 0));
      return apiClient.json<AdminBlogListResponse>(
        `/api/v1/admin/blog?${params.toString()}`, { signal },
      );
    },
    blogGet: (articleId: number, signal?: AbortSignal) =>
      apiClient.json<AdminBlogArticleResponse>(
        `/api/v1/admin/blog/${articleId}`, { signal },
      ),
    blogCreate: (payload: AdminArticlePayload) =>
      apiClient.json<AdminBlogArticleResponse>("/api/v1/admin/blog", {
        method: "POST",
        body: payload,
      }),
    blogUpdate: (articleId: number, payload: AdminArticlePayload) =>
      apiClient.json<AdminBlogArticleResponse>(`/api/v1/admin/blog/${articleId}`, {
        method: "PUT",
        body: payload,
      }),
    blogSetStatus: (articleId: number, action: "publish" | "unpublish" | "archive") =>
      apiClient.json<AdminBlogArticleResponse>(
        `/api/v1/admin/blog/${articleId}/${action}`, { method: "POST", body: {} },
      ),
    blogDelete: (articleId: number) =>
      apiClient.json<{ deleted: boolean }>(`/api/v1/admin/blog/${articleId}`, {
        method: "DELETE",
      }),
    blogCategories: (signal?: AbortSignal) =>
      apiClient.json<AdminCategoriesResponse>(
        "/api/v1/admin/blog/categories", { signal },
      ),
    renameCategory: (from: string, to: string) =>
      apiClient.json<{ renamed: number }>(
        "/api/v1/admin/blog/categories/rename",
        { method: "POST", body: { from, to } },
      ),
    reports: (period = "7d", signal?: AbortSignal) =>
      apiClient.json<AdminReportsResponse>(
        `/api/v1/admin/reports?period=${encodeURIComponent(period)}`, { signal },
      ),
    status: (signal?: AbortSignal) =>
      apiClient.json<AdminStatusResponse>("/api/v1/admin/status", { signal }),
    audit: (limit = 50, offset = 0, signal?: AbortSignal) =>
      apiClient.json<AdminAuditResponse>(
        `/api/v1/admin/audit?limit=${limit}&offset=${offset}`, { signal },
      ),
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
