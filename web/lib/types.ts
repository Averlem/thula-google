// Shapes from docs/api.md. Keep in sync with the API contract.

export type Role = "teacher" | "principal" | "board" | "ministry" | "admin" | "public";
export type Lang = "en" | "si" | "ta";

export interface School {
  id: string;
  name: string;
  zone: string;
  school_class: string;
  lat: number;
  lon: number;
  students?: number;
}

export interface District {
  district: string;
  zones: string[];
  schools: School[];
  totals?: Record<string, number>;
}

export interface PostRow {
  post_id: string;
  subject: string;
  medium: string;
  level: string;
  required: number;
  staffed: number;
}

export interface SchoolDetail extends School {
  posts: PostRow[];
}

/** Principal's confirmation of the school's staffing needs (GET /schools/{id}/staffing-confirmation). */
export interface StaffingConfirmation {
  school_id: string;
  status: "pending" | "confirmed" | "flagged";
  note?: string;
  by?: string;
  at?: string;
  vacancies?: number;
}

export interface TeacherRequest {
  teacher_id: string;
  preferred_schools: string[];
  reason: string;
  evidence_ok?: boolean;
  source?: "chat" | "voice" | "scan" | "form";
  language?: Lang;
  status?: string;
  confirmed_by?: string | null;
  note?: string;
}

export interface Teacher {
  id: string;
  post_id: string;
  years_at_station: number;
  request?: TeacherRequest | null;
  [k: string]: unknown;
}

export interface StageResult {
  name: string;
  sense: "min" | "max";
  value: number;
  optimal: boolean;
  wall_s: number;
}

export type Metrics = Record<string, number | string | null | Record<string, number | null>>;

export interface PlanSummary {
  plan_id: string;
  created_at: string;
  status: "draft" | "approved";
  district: string;
  rulebook_id: string;
  rulebook_version?: number | string;
  scenario_id: string;
  stages: StageResult[];
  metrics: { before: Metrics; baseline: Metrics; thula: Metrics };
  counts: Record<string, number>;
}

export interface RuledOut {
  school_id: string;
  rank: number | null;
  rule_id: string;
  reason: string;
}

export interface PlanItem {
  plan_id: string;
  person_id: string;
  kind: "teacher" | "recruit";
  from_post: string | null;
  to_post: string | null;
  from_school: string | null;
  to_school: string | null;
  moved: boolean;
  granted: boolean;
  rank: number | null;
  chain_id: string | null;
  priority?: number;
  ruled_out: RuledOut[];
}

export interface ChainLink {
  person_id: string;
  kind: "teacher" | "recruit";
  from_school: string | null;
  to_school: string;
  from_post: string | null;
  to_post: string;
  replaces: string | null;
}

export interface Chain {
  plan_id: string;
  chain_id: string;
  kind: "recruit_chain" | "open_start" | "cycle";
  teachers_released: number;
  people_placed: number;
  links: ChainLink[];
}

export interface NewlyEmpty {
  post_id: string;
  school_id: string;
  school: string;
  subject: string;
  medium: string;
  level: string;
  places: number;
}

export interface WhyNot {
  answer: "granted" | "ruled_out" | "blocked_capacity" | "cost" | "no_request" | "not_requested";
  school_id?: string;
  rank?: number | null;
  rule_id?: string | null;
  reason?: string;
  first_worse_stage?: string | null;
  newly_empty_posts?: NewlyEmpty[];
  teachers_losing_transfer?: string[];
  others_moved?: string[];
}

export interface RuleSource {
  document: string;
  circular_no?: string;
  document_uri?: string;
  language: Lang;
  clause: string;
  page: number;
  bbox?: [number, number, number, number];
  quote: string;
  quote_verified?: boolean;
}

export interface Rule {
  rule_id: string;
  kind: string;
  title?: string;
  params: Record<string, unknown>;
  strength: string;
  source: RuleSource;
  status: "draft" | "needs_interpretation" | "approved" | "rejected" | "superseded";
  version: number;
  interpretation_note?: string;
  approved_by?: string | null;
  approved_at?: string | null;
  circular_id?: string;
}

export interface Rulebook {
  rulebook_id: string;
  title?: string;
  version?: number;
  status?: string;
  counts_by_status?: Record<string, number>;
  rules?: Rule[];
}

export interface Citation {
  title?: string;
  /** circular id in our store (e.g. "nttp-2007-en"); links to /circular?id=&page= */
  document?: string;
  clause?: string;
  page?: number | null;
  snippet?: string;
  uri?: string | null;
}

export interface AssistantReply {
  answer: string;
  citations: Citation[];
  scenario?: ScenarioResult | null;
  handoff?: boolean;
  session_id?: string;
  /** true when no AI model is configured: the reply is retrieval only */
  offline?: boolean;
}

export interface AskResult {
  answer?: string;
  sql?: string;
  columns?: string[];
  rows?: Array<Record<string, unknown> | unknown[]>;
  map_layer?: { school_ids?: string[]; points?: Array<{ lat: number; lon: number; label?: string }> };
  error?: string;
}

export interface LetterAudit {
  pass: boolean;
  failures: Array<string | Record<string, unknown>>;
  /** how many claims the Auditor checked (a count from the API; older letters may carry the list) */
  checked_claims?: number | unknown[];
  back_translation?: string | null;
}

export interface AuditEntry {
  at: string;
  actor: string;
  action: string;
  target: string;
  detail?: Record<string, unknown>;
}

export interface Letter {
  id: string;
  person_id: string;
  plan_id: string;
  language: Lang;
  /** e.g. "needs_native_review" for machine-drafted si/ta */
  language_review?: string | null;
  text: string;
  segments?: unknown[];
  status: string;
  released_at?: string | null;
  audit?: LetterAudit;
}

export interface PublicRow {
  school_id: string;
  name: string;
  zone: string;
  vacancies_before: number;
  vacancies_after: number;
  placed_in: number;
  moved_out: number;
  lat?: number | null;
  lon?: number | null;
}

/** GET /public/results: the latest approved plan (or latest plan) aggregated per school. */
export interface PublicResults {
  plan_id: string | null;
  plan_status?: string;
  synthetic?: boolean;
  schools: PublicRow[];
}

export interface ScenarioResult {
  scenario_id?: string;
  id?: string;
  label?: string;
  base_plan_id?: string;
  plan_id?: string;
  overrides?: Record<string, unknown>;
  metrics?: { base?: Metrics; scenario?: Metrics; [k: string]: Metrics | undefined };
  comparison?: Record<string, unknown>;
  [k: string]: unknown;
}
