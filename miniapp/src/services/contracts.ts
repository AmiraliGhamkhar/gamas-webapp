/**
 * Typed request/response contracts for the GAMAS backend.
 *
 * Every shape here mirrors `API_CONTRACT.md` exactly — nothing is invented and
 * nothing is derived on the client. The backend is the only source of truth
 * for identity, credits, prices, job status and permissions.
 */

// ------------------------------------------------------------- authentication
/** The web session identity. `user_id` is the backend ownership key. */
export interface SessionUser {
  user_id: number;
  email: string;
  display_name: string;
  email_verified: boolean;
  admin: boolean;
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
  credit_seconds: number;
  reward_points: number;
  free_uses: { quiz?: boolean };
  banned: boolean;
  /** Bot username (no @) — the documented referral link format uses it. */
  bot_username: string;
}

export interface SubscriptionResponse {
  required_channel: string | null;
  channel_url: string | null;
  required: boolean;
}

export interface ReferralsResponse {
  invited_count: number;
  /** Stable bot-side attribution code, not the Telegram user id. */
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
  purchased_seconds: number | null;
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
}

export interface PaymentsListResponse {
  payments: PaymentItem[];
  gateway_enabled?: boolean;
  gateway_provider?: string | null;
  gateway_sandbox?: boolean;
}

export interface CreatePaymentOrderResponse {
  payment: PaymentItem;
  redirect_url: string | null;
  reused: boolean;
}

export interface PaymentDetailResponse {
  payment: PaymentItem;
  credit_seconds: number;
}

export interface PaymentVerifyResponse {
  payment: PaymentItem;
  result: string;
  credited: boolean;
  credit_seconds: number;
}

export interface PlanOption {
  code: string;
  hours: number;
  price: number;
  original_price: number | null;
  validity_days: number | null;
}

export interface PlansResponse {
  plans: PlanOption[];
}

export interface CurrentPlan {
  code: string | null;
  hours: number | null;
  price: number | null;
  original_price: number | null;
  validity_days: number | null;
  purchased_at: string | null;
}

export interface PlanSummaryResponse {
  unlimited: boolean;
  credit_seconds: number;
  expires_at: string | null;
  plan: CurrentPlan | null;
}

export interface CreditsResponse {
  credit_seconds: number;
  free_uses: { quiz?: boolean };
}

// ------------------------------------------------------------------- rewards
export interface RewardCatalogItem {
  code: string;
  title: string;
  cost_points: number;
  credit_seconds: number;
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
// that grant no processing credit, and `credit_seconds_granted` is only
// non-zero once the credit ledger row exists.
export interface RedeemResponse {
  balance: number;
  credit_seconds_granted: number;
  credited: boolean;
  reward_code: string;
  redemption_id: number;
  ledger_id: number | null;
  available_seconds: number;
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
}

export interface BlogPage {
  articles: ArticleSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface BlogArticleResponse {
  article: Article;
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
  billing_status: string;
  can_retry: boolean;
  result_reference: { pack_id?: number; asset_ids?: number[]; submission_id?: number; title?: string } | null;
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
export interface JobAdmissionResponse extends JobResponse { deduplicated: boolean; price_seconds: number }
export interface JobListResponse { jobs: BookletJob[]; limit: number; offset: number }
