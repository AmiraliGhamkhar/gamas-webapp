/**
 * Typed request/response contracts for the GAMAS backend.
 *
 * Every shape here mirrors `API_CONTRACT.md` exactly — nothing is invented and
 * nothing is derived on the client. The backend is the only source of truth
 * for identity, credits, prices, job status and permissions.
 */

// ------------------------------------------------------------- authentication
/**
 * The three server-enforced roles. The backend resolves this per request
 * (`gamas.web_rbac`) and refuses every administrative route below the
 * route's required role — the UI only mirrors what the server already
 * decided.
 */
export type UserRole = "user" | "admin" | "super_admin";

/** The web session identity. `user_id` is the backend ownership key. */
export interface SessionUser {
  user_id: number;
  email: string;
  display_name: string;
  email_verified: boolean;
  admin: boolean;
  /** Absent on older payloads; `admin` remains the capability flag. */
  role?: UserRole;
}

export interface SessionResponse {
  authenticated: boolean;
  user: SessionUser | null;
  csrf_token: string;
  session_expired: boolean;
}

export interface AuthSessionResponse {
  user: SessionUser;
  csrf_token: string;
  /** Register only: a verification message was actually handed to the provider. */
  verification_sent?: boolean;
}

export interface OkResponse {
  ok: true;
}

export interface AcceptedResponse {
  status: "accepted";
}

export interface ResetTokenResponse {
  reset_token: string;
}

// ------------------------------------------------------------------ account
export interface MeResponse {
  user_id: number;
  /** Balance in credits («اعتبار»), floored by the server. */
  credits: number;
  /** @deprecated internal ledger seconds; use `credits`. */
  credit_seconds?: number;
  reward_points: number;
  free_uses: { quiz?: boolean };
  banned: boolean;
}

export interface ReferralsResponse {
  invited_count: number;
  /** Stable account referral code. */
  referral_code: string;
}

export interface PaymentItem {
  payment_id: number;
  plan_code: string;
  amount_toman: number;
  amount_rial?: number | null;
  currency?: string | null;
  status: string;
  created_at: string;
  /** Credits the order grants (server-derived). */
  purchased_credits?: number | null;
  /** @deprecated internal ledger seconds; use `purchased_credits`. */
  purchased_seconds?: number | null;
  purchased_validity_days?: number | null;
  payment_channel?: "manual" | "gateway" | string;
  gateway_provider?: string | null;
  gateway_ref_id?: string | null;
  gateway_card_pan?: string | null;
  verified_at?: string | null;
  reviewed_at?: string | null;
  review_reason?: string | null;
  expires_at?: string | null;
  is_open?: boolean;
  can_cancel?: boolean;
  can_verify?: boolean;
  /** Card-to-card (manual) orders only. */
  has_receipt?: boolean;
  receipt_submitted_at?: string | null;
  receipt_reference?: string | null;
  receipt_card_last4?: string | null;
  receipt_paid_at?: string | null;
  resubmission_of?: number | null;
  can_upload_receipt?: boolean;
  can_resubmit?: boolean;
}

export type CheckoutMethod = "gateway" | "card";

/** Destination of a card-to-card transfer; every value comes from server settings. */
export interface CardTransferDetails {
  card_number: string;
  card_holder: string;
  bank_name: string | null;
  sheba: string | null;
}

/** Optional payer metadata sent with a receipt image. */
export interface ReceiptMetadata {
  reference?: string;
  card_last4?: string;
  /** ISO 8601 with an explicit offset. */
  paid_at?: string;
}

export interface PaymentsListResponse {
  payments: PaymentItem[];
  gateway_enabled?: boolean;
  gateway_provider?: string | null;
  gateway_sandbox?: boolean;
  methods?: CheckoutMethod[];
  card_enabled?: boolean;
  card_transfer?: CardTransferDetails | null;
  /** Largest receipt image the server accepts, in bytes. */
  receipt_max_bytes?: number;
}

export interface CreatePaymentOrderResponse {
  payment: PaymentItem;
  redirect_url: string | null;
  reused: boolean;
  card_transfer?: CardTransferDetails | null;
}

export interface PaymentDetailResponse {
  payment: PaymentItem;
  credits: number;
  /** @deprecated */
  credit_seconds?: number;
}

export interface PaymentVerifyResponse {
  payment: PaymentItem;
  result: string;
  credited: boolean;
  credits: number;
  /** @deprecated */
  credit_seconds?: number;
}

export interface PlanOption {
  code: string;
  /** Credits the pack grants. */
  credits: number;
  /** @deprecated pack size in hours; use `credits`. */
  hours?: number;
  price: number;
  original_price: number | null;
  /** `null` = no time limit; purchased packs never expire. */
  validity_days: number | null;
}

/** Operation costs in credits, published by the server. */
export interface CreditTariffs {
  booklet_credits: number;
  question_credits: number;
  export_credits: number;
}

export interface PlansResponse {
  plans: PlanOption[];
  tariffs?: CreditTariffs;
}

export interface CurrentPlan {
  code: string | null;
  credits: number | null;
  /** @deprecated */
  hours?: number | null;
  price: number | null;
  original_price: number | null;
  /** `null` = no time limit (every credit pack). */
  validity_days: number | null;
  purchased_at: string | null;
}

export interface PlanSummaryResponse {
  unlimited: boolean;
  credits: number;
  /** @deprecated */
  credit_seconds?: number;
  /** Earliest expiry among live credit lots; `null` when none expires. */
  expires_at: string | null;
  plan: CurrentPlan | null;
}

export interface CreditsResponse {
  credits: number;
  /** @deprecated */
  credit_seconds?: number;
  free_uses: { quiz?: boolean };
}

// ------------------------------------------------------------------- rewards
export interface RewardCatalogItem {
  code: string;
  title: string;
  cost_points: number;
  /** Credits the reward grants (0 for cosmetic rewards). */
  credits: number;
  /** @deprecated */
  credit_seconds?: number;
}

export interface RewardHistoryEntry {
  entry_id: number;
  delta: number;
  reason: string;
  ref_id: string | null;
  created_at: string;
}

export interface RewardsBalanceResponse {
  balance: number;
  history: RewardHistoryEntry[];
}

// What the server actually committed. `credited` is false for catalog entries
// that grant no processing credit, and `credits_granted` is only
// non-zero once the credit ledger row exists.
export interface RedeemResponse {
  balance: number;
  credits_granted: number;
  /** @deprecated */
  credit_seconds_granted?: number;
  credited: boolean;
  reward_code: string;
  redemption_id: number;
  ledger_id: number | null;
  available_credits: number;
  /** @deprecated */
  available_seconds?: number;
  idempotent: boolean;
}

// -------------------------------------------------------------- study packs
export interface StudyPack {
  pack_id: number;
  user_id: number;
  title: string;
  source_type: string;
  /** `processing` (in progress) or terminal `ready` / `partial` / `failed`. */
  status: string;
  created_at: string;
  updated_at: string;
  submission_id?: number | null;
  document_id?: number | null;
  source_item_id?: number | null;
  source_filename?: string | null;
  error_kind?: string | null;
  asset_count?: number;
}

export interface StudyAsset {
  asset_id: number;
  pack_id: number;
  kind: string;
  title: string;
  mime_type: string;
  byte_size: number;
  sha256?: string;
  created_at: string;
}

export interface PackListResponse {
  packs: StudyPack[];
  limit: number;
  offset: number;
  total: number;
}

export interface PackDetailResponse {
  pack: StudyPack;
  assets: StudyAsset[];
  /** Questions this pack owns; the Review action is offered only when > 0. */
  question_count: number;
}

export interface PackCreateRequest {
  title: string;
  source_type: string;
}

export interface PackDeleteResponse {
  deleted: boolean;
  pack_id: number;
}

// ------------------------------------------------------------------- review
// Review is grouped by the Study Pack that produced the questions. A group is
// either a pack ("pack:<id>") or, for questions generated before packs
// existed, their real library row ("legacy:<item_id>").
export interface ReviewGroup {
  group_key: string;
  pack_id: number | null;
  title: string;
  source_type: string;
  processing_status: string;
  legacy: boolean;
  question_count: number;
  answered_count: number;
  correct_count: number;
  latest_at: string;
}

export interface ReviewAnsweredState {
  chosen_index: number;
  is_correct: boolean;
  answered_at: string;
  correct_index: number;
  explanation: string;
}

export type PublicationStatus = "pending" | "approved" | "rejected" | null;

export interface ReviewQuestion {
  question_id: number;
  session_id: number;
  group_key: string;
  pack_id: number | null;
  pack_title: string;
  legacy: boolean;
  idx: number;
  question: string;
  options: string[];
  answered: ReviewAnsweredState | null;
  publication_status: PublicationStatus;
}

export interface ReviewAnswerResult {
  is_correct: boolean;
  correct_index: number;
  explanation: string;
  already_answered: boolean;
}

export interface ReviewShareResult {
  shared: boolean;
  explore_question_id: number;
  status: string;
  already_shared: boolean;
}

export interface ReviewGroupsResponse {
  groups: ReviewGroup[];
  limit: number;
  offset: number;
  total: number;
}

export interface ReviewQuestionsResponse {
  questions: ReviewQuestion[];
  limit: number;
  offset: number;
  total: number;
}

// ------------------------------------------------------------------- explore
/** The verifiable academic backing of one Explore question. */
export interface ExploreSource {
  source_type: string;
  source_title: string;
  source_author: string;
  source_institution: string;
  source_url: string;
  source_year: string;
  source_page_or_section: string;
  /** `textbook` (Tier 1) · `institutional` (Tier 2) · `educational` (Tier 3). */
  evidence_level: string;
  /** The server's own verification verdict, as a string flag. */
  verified: string;
}

/** The four weighted components behind a card's rank, for explainability. */
export interface ExploreExplain {
  affinity: number;
  quality: number;
  freshness: number;
  discovery: number;
  score: number;
}

export interface ExploreItem {
  question_id: number;
  topic: string;
  difficulty: string;
  question_text: string;
  options: string[];
  /** `null` when the question's source is not verified — never rendered as one. */
  source: ExploreSource | null;
  verified: boolean;
  explain?: ExploreExplain;
}

export interface ExploreFeedPage {
  items: ExploreItem[];
  /** Opaque token that continues this feed session; `""` when exhausted. */
  next_cursor: string;
  has_more: boolean;
}

export interface ExploreAnswerResult {
  is_correct: boolean;
  correct_index: number;
  explanation: string;
  points_awarded: number;
  source?: ExploreSource | null;
  verified?: boolean;
}

export interface ExploreEngagementResponse {
  recorded: boolean;
}

// --------------------------------------------------------------------- admin
export interface AdminPendingItem {
  question_id: number;
  topic: string;
  difficulty: string;
  question_text: string;
  options_json?: string;
  options: string[];
  correct_index: number;
  explanation: string | null;
  status: string;
  created_at: string;
}

export interface AdminPendingResponse {
  items: AdminPendingItem[];
}

export interface AdminModerateResponse {
  question_id: number;
  status: string;
}

// ------------------------------------------------- admin management surfaces
export interface AdminOverviewResponse {
  period: { start: string | null; end: string };
  users: {
    total: number; new: number; active: number; delivered: number;
    banned: number; unlimited: number;
  };
  processing: {
    by_status: Record<string, number>;
    by_kind: Record<string, number>;
    delivered: number; completed: number; partial: number;
    undelivered: number; terminal: number; success_rate: number | null;
  };
  payments: {
    by_status: Record<string, { count: number; toman: number }>;
    pending_review: number;
    expiring: { within_days: number; count: number; seconds: number };
  };
  health: { last_success: string | null; db_bytes: number; wal_bytes: number };
  queue: Record<string, unknown>;
  blog: { draft: number; published: number; archived: number };
  pending_review_payments: number;
}

export interface AdminUserItem {
  user_id: number;
  joined_at: string | null;
  last_seen_at?: string | null;
  banned: boolean;
  is_unlimited: boolean;
  display_name: string;
  email: string;
  role: UserRole;
  available_credits: number;
  /** @deprecated */
  available_seconds?: number;
}

export interface AdminUsersResponse {
  users: AdminUserItem[];
  limit: number;
  offset: number;
  total: number;
}

export interface AdminUserDetailResponse {
  user: AdminUserItem;
  credit_events: AdminCreditEvent[];
}

export interface AdminRoleResponse {
  user_id: number;
  role: UserRole;
  previous_role: UserRole;
}

export interface AdminJobItem {
  job_id: string;
  user_id: number;
  job_type: string;
  source: string;
  status: string;
  stage: string;
  progress: number;
  attempts: number;
  max_attempts: number;
  error_code: string | null;
  safe_error_message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface AdminJobsResponse {
  jobs: AdminJobItem[];
  limit: number;
  offset: number;
  total: number;
  queue: Record<string, unknown>;
}

export interface AdminPaymentItem {
  payment_id: number;
  user_id: number;
  plan_code: string;
  status: string;
  payment_channel: string;
  purchased_credits: number;
  /** @deprecated */
  purchased_seconds?: number;
  purchased_price: number;
  currency: string;
  created_at: string;
  reviewed_at: string | null;
  reviewed_by: number | null;
  review_reason: string | null;
  expires_at: string | null;
  gateway_provider: string | null;
  has_receipt: boolean;
  credit_ledger_id: number | null;
  amount_rial?: number;
  receipt_submitted_at?: string | null;
  receipt_reference?: string | null;
  receipt_card_last4?: string | null;
  receipt_paid_at?: string | null;
  resubmission_of?: number | null;
}

export interface AdminPaymentsResponse {
  payments: AdminPaymentItem[];
  limit: number;
  offset: number;
  total: number;
  pending_review: number;
}

export interface AdminCreditEvent {
  event_id: number;
  source: string;
  user_id: number;
  /** Signed credits (additions floored, deductions rounded up). */
  amount_credits: number;
  /** @deprecated */
  amount_seconds?: number;
  transaction_type: string;
  reference_kind: string | null;
  reference_id: number | null;
  status: string;
  description: string | null;
  created_at: string;
}

export interface AdminCreditEventsResponse {
  events: AdminCreditEvent[];
  limit: number;
  offset: number;
  total: number;
}

export interface AdminGrantCreditResponse {
  user_id: number;
  credits: number;
  available_credits: number;
  /** @deprecated */
  seconds?: number;
  /** @deprecated */
  available_seconds?: number;
}

export interface AdminAuditEntry {
  admin_id: number;
  action: string;
  detail: string | null;
  subject_user: number | null;
  created_at: string;
}

export interface AdminAuditResponse {
  entries: AdminAuditEntry[];
  limit: number;
  offset: number;
  total: number;
}

export interface AdminStatusResponse {
  health: {
    last_success: string | null;
    db_bytes: number;
    wal_bytes: number;
    probe_ok: boolean | null;
    probe_seconds: number | null;
    schema_version: string | null;
  };
  queue: Record<string, unknown>;
  runtime_metrics: Record<string, number>;
  blog: { draft: number; published: number; archived: number };
  pending_review_payments: number;
  schema_version: string | null;
  /** Credential-free LLM/ASR provider view; `null` when unavailable. */
  providers?: AdminProviders | null;
}

/** One booklet-generation provider as the server will attempt it (no secrets). */
export interface AdminLlmProvider {
  slug: string;
  label: string;
  selected: boolean;
  position: number | null;
  configured: boolean;
  model: string;
  host: string;
  credential_configured: boolean;
}

/** One speech-to-text provider's configuration and shared health (no secrets). */
export interface AdminAsrProvider {
  name: string;
  external: boolean;
  selected: boolean;
  position: number | null;
  credentials_configured: boolean;
  model: string;
  languages: string[];
  timeout_seconds: number;
  max_upload_bytes: number;
  problems: string[];
  health: {
    healthy: boolean;
    consecutive_failures: number;
    last_error_at: string | null;
    last_error_code: string | null;
  } | null;
}

export interface AdminProviders {
  llm: {
    mode: "explicit" | "policy";
    primary: string | null;
    fallback: string[];
    order: string[];
    providers: AdminLlmProvider[];
    problems: string[];
  };
  asr: {
    mode: "explicit" | "policy";
    primary: string | null;
    fallback: string[];
    order: string[];
    external_transfer_allowed: boolean;
    consent_required: boolean;
    providers: AdminAsrProvider[];
  };
}

/** The real `admin_report` payload; sections we render are typed below. */
export interface AdminReportData {
  period: { start: string | null; end: string; series_since: string };
  users: Record<string, number>;
  processing: {
    by_status: Record<string, number>;
    by_kind: Record<string, number>;
    delivered: number;
    completed: number;
    partial: number;
    undelivered: number;
    terminal: number;
    success_rate: number | null;
    errors: { kind: string; count: number }[];
    partial_issues: { kind: string; count: number }[];
    series: {
      day: string; new_users: number; jobs: number;
      completed: number; partial: number; delivered: number; undelivered: number;
    }[];
  };
  artifacts: Record<string, unknown>;
  payments: {
    by_status: Record<string, { count: number; toman: number }>;
    pending_review: number;
    expiring: { within_days: number; count: number; seconds: number };
  };
  health: Record<string, unknown>;
}

export interface AdminReportsResponse {
  report: AdminReportData;
  engines: { engine: string; count: number }[];
}

// ------------------------------------------------------------------ blog CMS
/** Every field of one article, as the editor and admin lists receive it. */
export interface AdminArticle {
  article_id: number;
  slug: string;
  title: string;
  body_text: string;
  body_format: "plain" | "markdown";
  excerpt: string;
  category: string;
  tags: string[];
  cover_url: string | null;
  reading_minutes: number;
  seo_title: string;
  seo_description: string;
  author_name: string;
  author_user_id: number | null;
  status: "draft" | "published" | "archived";
  created_at: string;
  updated_at: string;
  published_at: string | null;
}

export interface AdminBlogListResponse {
  articles: AdminArticle[];
  limit: number;
  offset: number;
  total: number;
  counts: Record<string, number>;
}

export interface AdminBlogArticleResponse {
  article: AdminArticle;
}

export interface AdminCategory {
  name: string;
  article_count: number;
  published_count: number;
}

export interface AdminCategoriesResponse {
  categories: AdminCategory[];
}

/** Fields an editor may send when creating or updating an article. */
export interface AdminArticlePayload {
  title?: string;
  slug?: string | null;
  excerpt?: string;
  body_text?: string;
  category?: string;
  tags?: string[];
  cover_url?: string | null;
  seo_title?: string;
  seo_description?: string;
  author_name?: string;
}

// ---------------------------------------------------------------------- blog
export interface ArticleSummary {
  slug: string;
  title: string;
  excerpt: string;
  category: string;
  tags: string[];
  author_name: string;
  published_at: string;
  reading_minutes: number;
  cover_url: string | null;
  seo_title: string;
  seo_description: string;
  updated_at: string;
}

export interface Article extends ArticleSummary {
  body_text: string;
  /**
   * How `body_text` must be rendered: `markdown` goes through the safe
   * allowlist renderer, legacy `plain` stays verbatim text. The server never
   * returns trusted HTML.
   */
  body_format?: "plain" | "markdown";
}

export interface BlogPage {
  articles: ArticleSummary[];
  total: number;
  limit: number;
  offset: number;
}

/** Published-only category/tag counts for the public journal filters. */
export interface BlogTaxonomy {
  categories: { name: string; count: number }[];
  tags: { name: string; count: number }[];
}

// ----------------------------------------------------------- durable booklets
export type JobStatus = "queued" | "running" | "retry_wait" | "completed" | "failed" | "cancelled";
export interface BookletJob {
  job_id: string;
  job_type: string;
  status: JobStatus;
  stage: string;
  progress: number;
  progress_message: string;
  attempts: number;
  max_attempts: number;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
  error_code: string | null;
  safe_error_message: string | null;
  submission_id: number | null;
  reserved_seconds: number;
  /** Credits held for this job (server-derived). */
  reserved_credits?: number;
  billing_status: string;
  can_retry: boolean;
  result_reference: {
    pack_id?: number; asset_ids?: number[]; submission_id?: number; title?: string;
    question_ids?: number[]; requested?: number; generated?: number;
    /** Question-generation counters; also present on a failed `question_generation` job. */
    quality?: QuestionQuality;
    /** Pages/slides with no text layer that ingestion could not read (no OCR). */
    skipped_image_pages?: SkippedImagePages;
    /** Short Persian notices about source content the booklet does not include. */
    source_warnings?: SourceWarning[];
  } | null;
}
/** Image-only pages or slides of an uploaded document/deck (count is exact, pages bounded). */
export interface SkippedImagePages {
  unit: "page" | "slide";
  count: number;
  pages: number[];
  /** e.g. «۳ صفحه فقط تصویر بود و متنی از آن خوانده نشد». */
  message: string;
}
export interface SourceWarning {
  code: string;
  message: string;
}
/** Accepted/rejected model items of one question-generation job (counts only). */
export interface QuestionQuality {
  accepted: number;
  rejected: number;
  rejected_by_reason: Record<string, number>;
  invalid_responses: number;
  /** Short Persian summary, e.g. «۸ سؤال پذیرفته شد، ۲ سؤال به دلیل نبود شاهد در متن رد شد». */
  summary: string;
}
export interface CreateBookletRequest {
  raw_text: string;
  title: string;
  language: "auto" | "fa" | "fa-IR";
  note_mode: "full";
  output_formats: ("pdf" | "docx")[];
  idempotency_key: string;
}
export interface JobResponse { job: BookletJob }
export interface JobAdmissionResponse extends JobResponse {
  deduplicated: boolean;
  price_credits: number;
  /** @deprecated */
  price_seconds?: number;
}
export interface JobListResponse { jobs: BookletJob[]; limit: number; offset: number }

/** What the any-input upload area accepts; the server confirms the kind from the bytes. */
export type UploadKind = "audio" | "video" | "document" | "presentation";
export interface UploadKindInfo {
  extensions: string[];
  max_file_size_bytes: number;
  /** False when the kind needs speech recognition and none is configured. */
  available: boolean;
}
export interface MediaInfo {
  available: boolean;
  /** Speech recognition (audio/video) can run; absent on older servers. */
  media_available?: boolean;
  local_available: boolean;
  external_available: boolean;
  max_file_size_bytes: number;
  max_duration_seconds: number;
  local_max_duration_seconds: number;
  extensions: string[];
  kinds?: Record<UploadKind, UploadKindInfo>;
  document_max_pages?: number;
  document_max_chars?: number;
  /** Booklet generation tariff in credits. */
  price_credits: number;
  /** @deprecated */
  price_seconds?: number;
}
export interface MediaUploadSession { upload_id: string; chunk_size: number; chunk_count: number }
export interface MediaTranscribeRequest {
  upload_id: string;
  language: "fa" | "en";
  title: string;
  output_formats: ("pdf" | "docx")[];
  external_consent: boolean;
}

/* ---------------- Booklet editor and question generator (API_CONTRACT §Booklet editor) */

export type QuestionType = "mcq" | "true_false" | "short_answer" | "essay" | "fill_blank";
export type Difficulty = "easy" | "medium" | "hard";

export interface EditorTable {
  caption: string;
  headers: string[];
  rows: string[][];
}

export interface EditorSection {
  section_id: number;
  position: number;
  heading: string;
  body_md: string;
  version: number;
  updated_at: string;
  /** Tables of the section as the export renders them (primary first). */
  tables: EditorTable[];
}

export interface BookletExportFile {
  export_id: number;
  format: "pdf" | "docx";
  filename: string;
  content_type: string;
  byte_size: number;
  sha256: string;
}

export interface BookletExport {
  export_no: number;
  job_id: string;
  created_at: string;
  files: BookletExportFile[];
}

export interface BookletExportsResponse {
  exports: BookletExport[];
  latest: BookletExport | null;
  /** How many exports the server keeps per booklet (older ones are pruned). */
  keep: number;
}

export interface EditorQuestion {
  question_id: number;
  pack_id: number;
  section_id: number | null;
  position: number;
  qtype: QuestionType;
  difficulty: Difficulty;
  stem: string;
  options: string[];
  correct_index: number | null;
  answer: string;
  explanation: string;
  origin: "generated" | "manual";
  version: number;
  updated_at: string;
}

export interface EditorLimits {
  question_types: QuestionType[];
  difficulties: Difficulty[];
  max_per_type: number;
  max_total: number;
  max_questions_per_booklet: number;
  max_source_chars: number;
  price_per_question_credits: number;
  max_sections?: number;
  max_heading_chars?: number;
  max_body_chars?: number;
  max_tables_per_section?: number;
  max_table_columns?: number;
  max_table_rows?: number;
  max_table_cell_chars?: number;
  /** @deprecated */
  price_per_question_seconds?: number;
}

export interface BookletEditorResponse {
  pack: { pack_id: number; title: string; status: string };
  sections: EditorSection[];
  questions: EditorQuestion[];
  limits: EditorLimits;
}

export interface QuestionFields {
  qtype: QuestionType;
  difficulty: Difficulty;
  stem: string;
  options: string[];
  correct_index: number | null;
  answer: string;
  explanation: string;
  section_id?: number | null;
}

export interface GenerateQuestionsRequest {
  counts: Partial<Record<QuestionType, number>>;
  difficulty: Difficulty;
  explanations: boolean;
  section_ids: number[];
  idempotency_key?: string;
}


export type BookletVariant = "full" | "summary";

export interface StudioCallout {
  kind: string;
  text: string;
}

export interface StudioDefinition {
  term: string;
  definition: string;
  term_en?: string;
}

export interface StudioTable {
  caption?: string;
  headers: string[];
  rows: string[][];
}

export interface StudioSection {
  heading: string;
  paragraphs?: string[];
  bullets?: string[];
  definitions?: StudioDefinition[];
  examples?: string[];
  steps?: string[];
  formulas?: string[];
  key_points?: string[];
  callouts?: StudioCallout[];
  table?: StudioTable | null;
  tables?: StudioTable[];
}

export interface StudioBooklet {
  title: string;
  subtitle?: string;
  summary?: string;
  learning_objectives?: string[];
  sections: StudioSection[];
  key_points?: string[];
  practical_tips?: { text: string; basis?: string; kind?: string }[];
  common_mistakes?: string[];
  glossary?: { term: string; definition: string; term_en?: string }[];
  practice_questions?: { question: string; answer?: string; kind?: string }[];
  review_questions?: string[];
  final_review?: string[];
}

export interface StudioHighlight {
  id: string;
  kind: "professor" | "warning" | "reminder" | "note" | "key" | "definition" | "formula" | "exam" | "practical" | "mistake";
  label: string;
  title: string;
  body: string;
  section_heading: string;
  term_en?: string;
}

export interface TranscriptSegment {
  id: string;
  index: number;
  timestamp: string;
  seconds: number;
  speaker: string;
  text: string;
}

export interface StudioTranscript {
  text: string;
  segments: TranscriptSegment[];
  editable: boolean;
  updated_at: string | null;
}

export interface SessionAskCitation {
  segment_id: string;
  timestamp: string;
  seconds: number;
  speaker: string;
  quote: string;
  section_heading: string;
}

export interface SessionAskResponse {
  answer: string;
  citations: SessionAskCitation[];
  grounded: boolean;
}

export interface BookletStudioResponse {
  pack: { pack_id: number; title: string; status: string };
  booklet: StudioBooklet | null;
  summary_booklet: StudioBooklet | null;
  highlights: StudioHighlight[];
  transcript: StudioTranscript;
  sections: EditorSection[];
  questions: EditorQuestion[];
  assets: StudyAsset[];
  limits: EditorLimits;
  quick_prompts: string[];
}
