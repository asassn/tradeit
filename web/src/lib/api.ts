/**
 * The typed client for the read side.
 *
 * Hand-written for now and deliberately thin. The plan is to generate it from
 * FastAPI's own `/openapi.json` so the frontend cannot drift from the
 * backend; until the route surface settles that generation would churn more
 * than it protects, so the types here mirror the Python response shapes and a
 * test on the Python side will assert they still match.
 *
 * `BASE` is relative, so the bundle works wherever FastAPI mounts it and the
 * dev server's proxy sends the same paths to the same places.
 */

const BASE = import.meta.env.DEV ? "http://127.0.0.1:8000" : ".";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function get<T>(path: string): Promise<T> {
  return request<T>(path);
}

/** A write: strategy drafts (ADR-0041) and the nightly notification (ADR-0043), only. */
async function post<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = init ? await fetch(`${BASE}${path}`, init) : await fetch(`${BASE}${path}`);
  if (!response.ok) {
    // A bare "path → 500" was the whole content of the Decisions screen on
    // 2026-11-28. The status stays in the sentence for whoever debugs it.
    let detail =
      response.status >= 500
        ? `the service failed while reading this (error ${response.status} on ${path}); the terminal running the dashboard shows why`
        : `${path} → ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      /* the body was not JSON; the status line is the message */
    }
    throw new ApiError(detail, response.status);
  }
  return (await response.json()) as T;
}

/* ---- health ------------------------------------------------------------ */

export interface Health {
  reachable: boolean;
  record: string;
  /** The yearly tests' own file; null when they are read from `record`. */
  walkforward?: string | null;
  corpus_attached: boolean;
  forward_attached: boolean;
  paper_attached?: boolean;
  has_scores: boolean;
  has_runs: boolean;
  note: string | null;
}

export const getHealth = () => get<Health>("/health");

/* ---- the plan ---------------------------------------------------------- */

/**
 * **The shape the product is for.**
 *
 * Every other type in this file describes a research answer — what a price
 * did, what a filing said, what a backtest scored. This one describes a
 * portfolio decision: what is held, what would be bought or sold, and
 * **what was refused and by which limit**.
 *
 * `refused` and `declined` are separate on purpose and must stay separate.
 * A refusal came from the ranker before any sizing and names a `VetoReason`;
 * a decline came from the risk engine after sizing and names a rule. Showing
 * them as one list loses which control acted.
 */
export interface PlanHolding {
  instrument_id: number;
  reference: string;
  quantity: number;
  average_entry_price: number;
  last_price: number;
  /** Null, never 0 — a stop at zero is unlimited risk, not an absent stop. */
  stop_price: number | null;
  market_value: number;
  open_risk: number;
  weight: number;
}

export interface PlanEntry {
  instrument_id: number;
  reference: string;
  quantity: number;
  entry_price: number;
  stop_price: number;
  notional: number;
  risk_amount: number;
  risk_fraction: number;
  /** Which of the five caps decided the size. */
  binding_constraint: string;
  weight: number;
  standalone: number;
  accepted: boolean;
  /** For a decline: the risk rule that rejected it, after sizing. */
  declined_by: string | null;
  detail: string;
}

export interface PlanExit {
  instrument_id: number;
  reference: string;
  reason: string;
  fraction: number;
  detail: string;
}

export interface PlanRefusal {
  instrument_id: number;
  reference: string;
  /** Every limit that bound it, not the first. */
  reasons: string[];
  ranker: string;
  /** Where it would have ranked — what the limit cost. */
  standing: number;
  detail: string;
}

export interface AbsentControl {
  name: string;
  reason: string;
}

export interface Plan {
  mandate: string;
  timeframe: string;
  session_date: string;
  equity: number;
  cash: number;
  heat: number;
  position_count: number;
  candidates_considered: number;
  capital_deployed: number;
  holdings: PlanHolding[];
  would_buy: PlanEntry[];
  declined: PlanEntry[];
  would_sell: PlanExit[];
  refused: PlanRefusal[];
  not_armed: AbsentControl[];
  caveats: string[];
}

export interface PlanDeclared {
  mandate: string;
  equity: number;
  cash: number;
  universe_size: number;
  warmup_from: string;
  as_of: string;
  holdings_declared: number;
  score_range: { lower: number; upper: number };
  fast: number;
  slow: number;
  stop_pct: number;
  note: string;
}

export interface PlanCarried {
  reference: string;
  session: string;
}

export interface PlanLoaded {
  unresolved: string[];
  /** Holdings marked at an older close because they did not print. */
  carried: PlanCarried[];
  /** The correlation rule fails closed, so coverage explains a silent plan. */
  correlation_pairs: number;
  correlation_over_limit: number;
  sectors_classified: number;
  sessions_loaded: number;
  bars_loaded: number;
  seconds: number;
}

export interface PlanHorizon {
  mandate: string;
  available: boolean;
  note?: string;
  declared: PlanDeclared;
  loaded?: PlanLoaded;
  plan?: Plan;
  /** Trading sessions closed since the planned one. */
  sessions_behind?: number;
}

export interface PlanPayload {
  available: boolean;
  declaration: string;
  generated_at?: string;
  note?: string;
  portfolios: PlanHorizon[];
}

export const getPlan = () => get<PlanPayload>("/plan");

/* ---- securities -------------------------------------------------------- */

export interface SearchHit {
  security_id: number;
  ticker: string;
  name: string;
  is_current: boolean;
  first_day: string | null;
  last_day: string | null;
}

export const searchSecurities = (q: string) =>
  get<{ query: string; results: SearchHit[] }>(
    `/securities/search?q=${encodeURIComponent(q)}`,
  );

export interface Identity {
  ticker: string;
  /** The name it traded under: today's, or the one before its last day. */
  name: string;
  /** The name the corpus recorded, when it differs; absent from older servers. */
  earlier_name?: string | null;
  is_current: boolean;
  first_day: string | null;
  last_day: string | null;
}

export interface Multiple {
  basis: string;
  value: number;
  rank: number | null;
  rank_means: string;
  history_size: number | null;
  explanation: string;
}

export interface Valuation {
  security_id: number;
  available: boolean;
  identity: Identity | null;
  note?: string;
  as_of?: string;
  price?: { close: number; session: string; sessions_behind?: number };
  /** The newest close the nightly capture holds, when newer data exists. */
  latest_capture?: { close: number; session: string; sessions_behind: number } | null;
  fcf_yield?: number | null;
  fcf_yield_rank?: number | null;
  fcf_yield_history_size?: number;
  fcf_yield_history?: { session: string; value: number }[];
  free_cash_flow?: {
    value: number;
    operating_cash: number;
    capital_expenditure: number;
    fiscal_year_end: string;
    first_filed: string;
  } | null;
  enterprise_value?: {
    value: number;
    market_cap: number;
    debt: number;
    cash: number;
    debt_metrics: string[];
    debt_may_be_understated: string | null;
  } | null;
  implied_growth?: { discount_rate: number; growth: number }[];
  quality?: { name: string; detail: string }[];
  multiples?: Multiple[];
  unresolved?: { basis: string; reason: string }[];
  /** Why figures divided by a share count are withheld, said once. */
  share_count_doubt?: string | null;
  /** What an annual report's cover established about the shares that trade. */
  share_count_note?: string | null;
  explanations?: string[];
  caveats?: string[];
}

export const getValuation = (id: number | string) =>
  get<Valuation>(`/securities/${id}/valuation`);

/* ---- evidence ---------------------------------------------------------- */

export interface Run {
  id: number;
  name: string;
  status: string;
  start: string;
  end: string;
  universe: string;
  is_out_of_sample: boolean;
  run_manifest_id: number;
  trades_recorded: number;
  trade_count_column: number;
  trade_count_disagrees: string | null;
  statistically_meaningful: boolean;
  metrics: {
    total_return_pct: number | null;
    cagr: number | null;
    max_drawdown_pct: number | null;
    sharpe: number | null;
    win_rate: number | null;
    profit_factor: number | null;
    exposure_pct: number | null;
    benchmark_return_pct: number | null;
  };
}

export const getRuns = () => get<Run[]>("/runs");

/* ---- decisions --------------------------------------------------------- */

export interface SessionSummary {
  session_date: string;
  scores: number;
}

export const getSessions = () =>
  // Every day, not the route's default 200: the record runs 2003 to 2019 and
  // the newest 200 days stopped in late 2017.
  get<{ returned: number; sessions: SessionSummary[] }>("/sessions?limit=2000");

export interface SessionDetail {
  session_date: string;
  portfolio_id: number;
  walkable_end_to_end: boolean;
  missing: string[];
  scores: {
    instrument_id: number;
    ticker: string | null;
    direction: string;
    total: number;
    components: Record<string, number>;
    rank: number | null;
  }[];
  orders: {
    client_order_id: string;
    instrument_id: number;
    ticker: string | null;
    side: string;
    quantity: string;
    status: string;
    intent: string | null;
    submitted_at: string | null;
    /** What became of it: normally one fill, on the next session. */
    fills: { session_date: string; quantity: string; price: string }[];
  }[];
  /** Who was refused and by which rule, read out of the journal. */
  refused: { instrument_id: number; ticker: string | null; reason: string }[];
  executions: {
    order_id: number;
    instrument_id: number;
    quantity: string;
    price: string;
    commission: string;
    slippage: string;
    venue: string;
  }[];
  journal: {
    entry_type: string;
    summary: string;
    rationale: string | null;
    context: unknown;
  }[];
}

export const getSession = (date: string) =>
  get<SessionDetail>(`/sessions/${date}`);

/* ---- horizons ---------------------------------------------------------- */

export interface InstrumentRow {
  instrument_id: number;
  ticker: string | null;
  ticker_note: string | null;
  /** Where the ticker came from: the record, or the corpus as of a date. */
  ticker_source?: string | null;
  scores: number;
  first_session: string;
  last_session: string;
  horizons: string[];
}

export const getInstruments = () =>
  get<{ returned: number; instruments: InstrumentRow[]; note: string }>(
    "/instruments",
  );

export interface HorizonPanel {
  instrument_id: number;
  horizons: Record<
    string,
    {
      session_date: string;
      timeframe: string;
      direction: string;
      total: number;
      components: Record<string, number>;
    }[]
  >;
  absent: Record<string, string>;
  note: string;
  unrecorded_horizon_rows: number;
  /** Set only when the record predates migration 0020. */
  horizons_not_recorded: string | null;
}

export const getPanel = (id: number | string) =>
  get<HorizonPanel>(`/instruments/${id}/panel?per_horizon=100`);

/* ---- the nightly capture ----------------------------------------------- */

export interface ForwardHealth {
  available: boolean;
  note?: string;
  latest_ask?: string;
  age_days?: number;
  stale?: boolean;
  stale_after_days?: number;
  /** The newest session the agent asked about. */
  last_session?: string;
  /** Sessions whose data should exist by now and were never asked about. */
  missed_count?: number;
  missed_sessions?: string[];
  liveness_note?: string;
  asks: number;
  symbols?: number;
  sessions?: number;
  interpretable_asks?: number;
  earlier_asks?: number;
  earlier_note?: string;
  silent_observations?: number;
  silent_note?: string;
  recent_sessions?: { session_date: string; asks: number; silent: number }[];
}

export const getForwardHealth = () => get<ForwardHealth>("/forward/health");

/* ---- provenance -------------------------------------------------------- */

export interface TickerInterval {
  ticker: string;
  first_day: string;
  last_day: string | null;
  is_current: boolean;
  evidence: string;
  citation: string | null;
}

export interface SplitVerdict {
  ex_date: string;
  verdict: string;
  decided_by: string;
  stored_raw_close: number | null;
  vendor_printed_close: number | null;
  vendor_adjusted_close: number | null;
  citation: string | null;
}

export interface Provenance {
  security_id: number;
  available?: boolean;
  note?: string;
  issuer: { name: string; source: string } | null;
  tickers: TickerInterval[];
  ticker_note: string;
  action_counts: {
    action_type: string;
    count: number;
    first: string;
    last: string;
  }[];
  actions: {
    ex_date: string;
    action_type: string;
    ratio: number | null;
    cash_amount: number | null;
  }[];
  actions_truncated: boolean;
  split_verdicts: SplitVerdict[];
  split_verdict_note: string;
}

export const getProvenance = (id: number | string) =>
  get<Provenance>(`/securities/${id}/provenance`);

/* ---- walk-forward ------------------------------------------------------ */

export interface WalkForwardLeg {
  start: string;
  end: string;
  cagr: number | null;
  sharpe: number | null;
  max_drawdown_pct: number | null;
}

export interface WalkForwardWindow {
  window: string;
  strategy: string;
  in_sample: WalkForwardLeg;
  out_of_sample: WalkForwardLeg;
  edge_retained: number | null;
  unresolved: string | null;
  clears_bar: boolean | null;
}

export interface WalkForward {
  windows: WalkForwardWindow[];
  window_count: number;
  resolved_count: number;
  unresolved_count: number;
  mean_edge_retained: number | null;
  median_edge_retained: number | null;
  windows_clearing_bar: number | null;
  windows_negative: number | null;
  smallest_in_sample_cagr: number | null;
  distribution_note: string | null;
  mean_clears_bar: boolean | null;
  bar: number | null;
  bar_citation: string;
  unpaired: string[];
  note: string;
}

export const getWalkForward = () => get<WalkForward>("/walkforward");

/* ---- prices ------------------------------------------------------------ */

export interface PriceHistory {
  security_id: number;
  basis: string;
  basis_note?: string;
  available: boolean;
  note?: string;
  /** First session in the window; null for the whole history. */
  since?: string | null;
  sessions?: number;
  first_session?: string;
  last_session?: string;
  low?: number | null;
  high?: number | null;
  peak_close?: { session: string; close: number } | null;
  series?: { session: string; close: number }[];
  drawn?: number;
  sampled?: boolean;
  sampling_note?: string;
  splits?: { ex_date: string; ratio: number | null }[];
}

export const getPrices = (
  id: number | string,
  basis: "raw" | "total",
  years: number | null = null,
) =>
  get<PriceHistory>(
    `/securities/${id}/prices?basis=${basis}${years === null ? "" : `&years=${years}`}`,
  );

/* ---- what the paper book did with one stock ---------------------------- */

export interface PaperHoldingOf {
  name: string;
  horizon?: string | null;
  title?: string | null;
  /** False when no stop can close its holdings: its stop price is then only
   * what each purchase was sized with, never shown as a stop. */
  price_exits?: boolean;
  mode: string;
  last_session: string | null;
  held: {
    side?: string;
    quantity: number;
    average_entry_price: number;
    stop_price: number | null;
    opened_on: string;
  } | null;
  times_closed: number;
  last_closed_on: string | null;
  last_refused: { session: string; reasons: string[] } | null;
}

/** What each horizon says about one stock: Opportunities' own row, filtered. */
export interface StockHorizons {
  rule: { fast: number; slow: number; stop_pct: number; text: string };
  caveat: string;
  /** Why the horizons without a strategy have nothing to say. */
  horizons: Record<string, string>;
  portfolios: (
    | { name: string; observed: false; note: string }
    | {
        name: string;
        observed: true;
        session: string;
        sessions_behind: number;
        record_from: string;
        /** How many stocks the rule watches; this one may not be among them. */
        watched: number;
        row: OpportunityRow | null;
      }
  )[];
}

/* ---- the Retirement draw ------------------------------------------------- */

export interface DrawPick {
  instrument_id: number;
  ticker: string | null;
  bought: boolean;
  quantity: number | null;
  /** Why it was passed over; empty for a purchase. */
  reasons: string[];
  /** What became of a purchase; null for a stock passed over. */
  standing:
    | { kind: "waiting" }
    | { kind: "unfilled" }
    | { kind: "held"; since: string }
    | { kind: "sold"; on: string | null }
    | null;
}

export interface DrawBook {
  name: string;
  title: string;
  role: string | null;
  price_exits: boolean;
  last_session: string | null;
  sessions_behind: number | null;
  /** From the rule's own calendar, after the last recorded close. */
  next_draw: string | null;
  draws: number;
  drawn_on: string | null;
}

export interface RetirementDraws {
  rule: string;
  caveat: string;
  portfolios: (DrawBook & { picks: DrawPick[] })[];
}

export interface RetirementReading {
  rule: string;
  caveat: string;
  /** Whether the stock is on the list both horizons choose from; null: unknown. */
  watched: boolean | null;
  portfolios: (DrawBook & { considered: number; pick: DrawPick | null })[];
}

export const getPaperHolding = (id: number | string) =>
  get<{
    available: boolean;
    security_id: number;
    portfolios: PaperHoldingOf[];
    horizons: StockHorizons;
    retirement?: RetirementReading;
  }>(`/paper/securities/${id}`);

/* ---- what companies have told the SEC ------------------------------------ */

/** One 8-K or 6-K, worded by the kinds of event it declares. */
export interface Announcement {
  instrument_id: number;
  /** The kinds of event, the weightiest first. Never empty. */
  says: string[];
  /** It corrects or adds to an earlier report. */
  amends: boolean;
  form_type: string;
  items: string | null;
  public_at: string;
  /** Only the day is known: filed in the evening, released the next morning. */
  time_estimated: boolean;
  url: string;
}

/** The past week's, for the stocks one portfolio holds or is about to buy. */
export type BookAnnouncements =
  | { available: false; note: string }
  | {
      available: true;
      days: number;
      stocks: number;
      /** How many of those the SEC answered about on the last run. */
      answered: number;
      checked_at: string | null;
      unchecked: string[];
      items: (Announcement & { reference: string })[];
      note: string;
    };

/** Everything recorded for one stock, newest first. */
export type StockAnnouncements =
  | { available: false; note: string }
  | { available: true; watched: false; watched_stocks: number; items: []; note: string }
  | {
      available: true;
      watched: true;
      answered: boolean;
      checked_at: string;
      covers_from: string | null;
      items: Announcement[];
      note: string;
    };

export const getAnnouncements = (id: number | string) =>
  get<StockAnnouncements>(`/announcements/${id}`);

/* ---- opportunities: what each horizon's rule saw ------------------------ */

export type OpportunityGroup = "signalled" | "below" | "above" | "not_considered";

export type OpportunityAction =
  | { kind: "bought" }
  | { kind: "refused"; stage: string | null; reasons: string[] }
  | { kind: "held"; since: string };

export interface OpportunityRow {
  instrument_id: number;
  ticker: string | null;
  group: OpportunityGroup;
  close: number | null;
  /** False when the stock had no price at this close; the averages are older. */
  printed: boolean;
  /** Short average over long, minus one: 0.02 is 2% above. */
  gap: number | null;
  sessions_held: number;
  volatility_60: number | null;
  /** Share of the other watched stocks that were more volatile. */
  quieter_than: number | null;
  /** Why the rule was not shown this stock at all. */
  excluded: string | null;
  book: OpportunityAction | null;
  /** Recorded readings up to this close, oldest first, this close last. */
  trail: OpportunityReading[];
  /** The last earlier recorded close at which it signalled, if any. */
  signalled_before: string | null;
}

export interface OpportunityReading {
  session: string;
  group: OpportunityGroup;
  gap: number | null;
}

export type OpportunityBook =
  | {
      name: string;
      mode: string;
      observed: false;
      note: string;
      /** Present when a close was asked for and not recorded. */
      sessions?: string[];
    }
  | {
      name: string;
      mode: string;
      observed: true;
      session: string;
      /** Whether this is the newest recorded close. */
      latest: boolean;
      /** Every recorded close, newest first. */
      sessions: string[];
      /** The first recorded close: where every trail starts at the earliest. */
      record_from: string;
      sessions_behind: number;
      watched: number;
      rows: OpportunityRow[];
    };

export interface OpportunitiesPayload {
  available: boolean;
  rule: { fast: number; slow: number; stop_pct: number; text: string };
  caveat: string;
  horizons: Record<string, string>;
  portfolios: OpportunityBook[];
  retirement?: RetirementDraws;
}

export const getOpportunities = (session?: string | null) =>
  get<OpportunitiesPayload>(
    session
      ? `/paper/opportunities?session=${encodeURIComponent(session)}`
      : "/paper/opportunities",
  );

/* ---- strategies --------------------------------------------------------- */

export interface StrategyRung {
  state: string;
  label: string;
  needs: string;
  reached: boolean;
  current: boolean;
}

export interface StrategyBook {
  name: string;
  title?: string | null;
  attached: boolean;
  found?: boolean;
  mode?: string;
  inception_date?: string;
  sessions_recorded?: number;
  first_session?: string | null;
  last_session?: string | null;
  initial_capital?: number;
  equity?: number | null;
}

export interface Strategy {
  name: string;
  title: string;
  mandate: string;
  summary: string;
  purpose: string;
  version: number;
  digest: string;
  /** What changed from the previous version, and who approved it. */
  revision?: string | null;
  parent_digest?: string | null;
  parameters: { label: string; value: string }[];
  state: string;
  state_label: string;
  standing: string;
  ladder: StrategyRung[];
  next: { state: string; label: string; needs: string } | null;
  /** False for a strategy the builder cannot store or draft versions of. */
  in_builder?: boolean;
  first_gate: {
    passes: boolean;
    /** What its findings mean for this strategy, when it fails. */
    note?: string | null;
    findings: { defect: string; subject: string; detail: string }[];
  };
  history: { from: string; to: string; citation: string; recorded_at: string }[];
  findings: { source: string; recorded: string; text: string; caveat: string | null }[];
  runs_in: StrategyBook[];
}

/** One version in the definition store, as the builder lists it. */
export interface StrategyVersion {
  name: string;
  version: number;
  digest: string;
  parent_digest: string | null;
  /** What changed from the parent and why, in the author's words. */
  note: string;
  created_at: string;
  author: string;
  summary: string;
  state: string;
  state_label: string;
  /** The version the nightly run builds from. */
  runs: boolean;
  first_gate: { passes: boolean; findings: number };
  fields: { key: string; label: string; value: string }[];
  inputs: { fast: number; slow: number; stop_pct: string };
}

export type TrialCost =
  | {
      available: true;
      recorded: number;
      next_trial: number;
      hurdle_now: number;
      hurdle_next: number;
      source: string;
    }
  | { available: false; note: string };

export interface StrategiesPayload {
  available: boolean;
  strategies: Strategy[];
  unserved: Record<string, string>;
  not_built: string[];
  store: {
    attached: boolean;
    writable: boolean;
    problems: { file: string; reason: string }[];
  };
  /** Every stored version, by strategy name, oldest first. */
  versions: Record<string, StrategyVersion[]>;
  trial_cost: TrialCost;
  not_composable: string[];
}

export const getStrategies = () => get<StrategiesPayload>("/strategies");

export interface DraftFields {
  parent: string;
  fast: number;
  slow: number;
  stop_pct: string;
}

export type DraftCheck =
  | { ok: false; problems: string[] }
  | {
      ok: true;
      problems: [];
      digest: string;
      summary: string;
      differs: string[];
      existing: { version: number; digest: string } | null;
      first_gate: {
        passes: boolean;
        findings: { defect: string; subject: string; detail: string }[];
      };
    };

export const checkDraft = (draft: DraftFields) => post<DraftCheck>("/strategies/check", draft);

export const saveDraft = (draft: DraftFields & { note: string }) =>
  post<{ created: boolean; version: StrategyVersion }>("/strategies/drafts", draft);

export interface ComparedVersion extends StrategyVersion {
  findings: { source: string; recorded: string; text: string; caveat: string | null }[];
  trials: unknown[];
}

export type Comparison =
  | {
      available: true;
      a: ComparedVersion;
      b: ComparedVersion;
      differs: string[];
      same_strategy: boolean;
      results_note: string;
    }
  | { available: false; note: string };

export const getComparison = (a: string, b: string) =>
  get<Comparison>(`/strategies/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`);

/* ---- ask ---------------------------------------------------------------- */

/** One thing the book did, as a question the record can answer. */
export interface AskQuestion {
  kind: "bought" | "sold" | "shorted" | "covered" | "refused";
  session: string;
  instrument_id: number;
  ticker: string | null;
  text: string;
}

/** "What changed at this close?", for each recorded close with one before it. */
export interface AskChangeQuestion {
  kind: "changed";
  session: string;
  instrument_id: null;
  ticker: null;
  text: string;
}

export interface AskIndex {
  available: boolean;
  caveat: string;
  portfolio: string | null;
  title?: string | null;
  /** Every portfolio a question can be put to. */
  portfolios?: { name: string; title: string | null }[];
  /** "drawn": only stocks this portfolio has ever drawn, not every one watched. */
  stocks_are?: "watched" | "drawn";
  note?: string;
  sessions?: string[];
  latest?: string | null;
  questions?: AskQuestion[];
  /** Newest first. */
  changes?: AskChangeQuestion[];
  stocks?: { instrument_id: number; ticker: string | null }[];
}

/** One sentence of an answer, and the row it was read from. */
export interface AskSentence {
  text: string;
  source: string;
}

export interface AskAnswer {
  available: boolean;
  caveat: string;
  portfolio?: string;
  session?: string;
  instrument_id?: number | null;
  ticker?: string | null;
  question: string | null;
  answer: AskSentence[];
  /** What the record cannot say. Never filled in with a likely story. */
  unknown: string[];
}

const of = (portfolio: string | null | undefined) =>
  portfolio ? `&portfolio=${encodeURIComponent(portfolio)}` : "";

export const getAskIndex = (portfolio?: string | null) =>
  get<AskIndex>(
    `/paper/ask${portfolio ? `?portfolio=${encodeURIComponent(portfolio)}` : ""}`,
  );

/* ---- what changed at a close ------------------------------------------ */

/** One difference from the close before, and the rows it was read from. */
export interface ChangeItem {
  group: ChangeGroup["key"];
  text: string;
  source: string;
  instrument_id: number | null;
}

export interface ChangeGroup {
  key: "value" | "filled" | "decided" | "stops" | "refused" | "rule";
  title: string;
  items: ChangeItem[];
}

/** What differed at one close from the close before (src/tradeit/api/changes_route.py). */
export interface SessionChanges {
  available: boolean;
  /** Why nothing can be compared, when `available` is false. */
  note?: string;
  session?: string;
  previous_session?: string;
  /** The earlier close the rule's readings are compared with. */
  rule_since?: string | null;
  decision_recorded?: boolean;
  groups?: ChangeGroup[];
  tickers?: Record<string, string>;
  /** What the record cannot say. Never filled in. */
  unknown?: string[];
  sessions?: string[];
}

export const getChanges = (session: string, portfolio?: string | null) =>
  get<SessionChanges>(
    `/paper/changes?session=${encodeURIComponent(session)}${of(portfolio)}`,
  );

export const getAskAnswer = (
  session: string,
  instrument?: number | null,
  portfolio?: string | null,
) =>
  get<AskAnswer>(
    `/paper/ask/answer?session=${encodeURIComponent(session)}` +
      (instrument !== undefined && instrument !== null ? `&instrument=${instrument}` : "") +
      of(portfolio),
  );

/* ---- fundamentals ------------------------------------------------------ */

export interface FundamentalCell {
  period_end: string;
  value: number | null;
  tag: string | null;
  first_filed?: string;
  point_in_time?: boolean;
}

export interface FundamentalLine {
  statement: string;
  label: string;
  values: FundamentalCell[];
}

export interface Fundamentals {
  security_id: number;
  available: boolean;
  note?: string;
  periods?: string[];
  lines?: FundamentalLine[];
  tag_changes?: string[];
  tag_change_note?: string | null;
  first_filed_note?: string;
  point_in_time_note?: string | null;
}

export const getFundamentals = (id: number | string) =>
  get<Fundamentals>(`/securities/${id}/fundamentals`);

/* ---- industry ---------------------------------------------------------- */

export type IndustryMeasureKey =
  | "change_3m"
  | "change_12m"
  | "revenue_growth"
  | "fcf_yield"
  | "price_to_earnings"
  | "price_to_book"
  | "market_cap";

export interface IndustryMeasure {
  key: IndustryMeasureKey;
  label: string;
  /** What a higher value means, in words ("rose more"); never "better". */
  higher_means: string;
  value: number | null;
  peers_with_value: number;
  median: number | null;
  /** Peers below, above and level with the stock; null when it has no value. */
  position: { below: number; above: number; level: number } | null;
}

export type IndustryRow = {
  security_id: number;
  ticker: string | null;
  name: string | null;
  sic_code: number;
} & Record<IndustryMeasureKey, number | null>;

export interface IndustrySource {
  list: string;
  url: string;
  retrieved: string;
}

export interface Industry {
  security_id: number;
  available: boolean;
  note?: string;
  as_of?: string | null;
  built_at?: string;
  source?: IndustrySource;
  stock?: IndustryRow;
  industry?: {
    code: number;
    title: string | null;
    division: string | null;
    observed_on: string | null;
  };
  group?: {
    digits: number;
    label: string;
    widened: boolean;
    thin: boolean;
    companies: number;
    codes: { code: number; title: string | null; companies: number }[];
  };
  measures?: IndustryMeasure[];
  peers?: IndustryRow[];
  /** Why this stock's market value and figures per share are blank. */
  share_count_doubt?: string | null;
  /** What an annual report's cover established about the shares that trade. */
  share_count_note?: string | null;
  caveats?: string[];
}

export const getIndustry = (id: number | string) =>
  get<Industry>(`/securities/${id}/industry`);

/* ---- filings ----------------------------------------------------------- */

export interface Filings {
  security_id: number;
  available: boolean;
  note?: string;
  issuer?: { name: string; source: string };
  total?: number;
  first_filed?: string;
  last_filed?: string;
  last_session?: string | null;
  stops_early?: string | null;
  source_note?: string;
  forms?: { form_type: string; count: number; first: string; last: string }[];
  recent?: {
    accession: string;
    form_type: string;
    filed_at: string;
    period_end: string | null;
  }[];
  truncated?: boolean;
  scope_note?: string;
}

export const getFilings = (id: number | string) =>
  get<Filings>(`/securities/${id}/filings`);

/* ---- the paper book ------------------------------------------------------ */

export interface PaperHolding {
  instrument_id: number;
  reference: string;
  /** "long" or "short". A short's quantity is positive too; this says which way. */
  side?: string;
  quantity: number;
  average_entry_price: number;
  stop_price: number | null;
  initial_stop_price: number | null;
  opened_on: string;
  sessions_held: number | null;
  highest_since_entry: number | null;
  /** Null when no price was captured — never the entry price. */
  last_price: number | null;
  marked_on: string | null;
  market_value: number | null;
  unrealised: number | null;
  open_risk: number | null;
}

export interface PaperOrder {
  client_order_id: string;
  instrument_id: number;
  reference: string;
  side: string;
  quantity: number;
  filled_quantity: number;
  status: string;
  decided_on: string | null;
  intended_stop_price: number | null;
}

export interface PaperClosed {
  instrument_id: number;
  reference: string;
  opened_on: string;
  closed_on: string | null;
  quantity: number;
  average_entry_price: number;
  sessions_held: number | null;
  /** Null when the book never wrote this trade's fills — never 0. */
  exit_price: number | null;
  gross_pnl: number | null;
  /** Commissions both ways; null when the entry fills were not recorded. */
  costs: number | null;
  net_pnl: number | null;
  return_pct: number | null;
}

export interface PaperClosedSummary {
  closed: number;
  with_result: number;
  won: number;
  gross_pnl: number | null;
  net_pnl: number | null;
}

export interface IndustryHolding {
  instrument_id: number;
  reference: string | null;
  sic_code: number | null;
  industry: string | null;
  /** Of the portfolio's value; null when the holding has no price that day. */
  share: number | null;
}

export interface HoldingsByIndustry {
  available: boolean;
  note?: string;
  as_of?: string;
  divisions?: { division: string | null; share: number | null; holdings: IndustryHolding[] }[];
  source?: IndustrySource;
}

export interface PaperBook {
  name: string;
  mode: string;
  initial_capital: number;
  inception_date: string;
  /** Which horizon the book serves; null for a book the API does not know. */
  horizon?: "swing" | "retirement" | null;
  /** How a reader names it ("Retirement yardstick"); null to fall back on the key. */
  title?: string | null;
  /** Absent from a service older than 2026-12-16. */
  announcements?: BookAnnouncements;
  /** "strategy", or "yardstick" for a book that exists to be compared with. */
  role?: "strategy" | "yardstick" | null;
  /** What the book does, in two sentences, when the API states it. */
  about?: string | null;
  /** This book's own caveat, in place of the page-wide one. */
  caveat?: string | null;
  /** False when no stop can close its holdings. */
  price_exits?: boolean;
  recorded: boolean;
  /** Set when nothing is recorded yet. */
  note?: string;
  first_session?: string;
  last_session?: string;
  sessions_recorded?: number;
  cash?: number;
  equity?: number;
  peak_equity?: number | null;
  drawdown_pct?: number | null;
  return_since_inception?: number | null;
  /** From the first recorded close: the window the benchmark is measured over. */
  return_since_first_session?: number | null;
  /** Trading sessions closed since `last_session`; 0 means current. */
  sessions_behind?: number;
  /** The overdue sessions by date, when there are few enough to name. */
  missed_sessions?: string[];
  benchmark?: PaperBenchmark;
  /** What differed from the close before the last one. */
  since_last_close?: SessionChanges;
  position_count?: number;
  risk?: {
    heat_pct: number;
    gross_exposure_pct: number;
    largest_position_pct: number;
    limit_breaches: string[];
  } | null;
  equity_history?: { session: string; equity: number }[];
  holdings?: PaperHolding[];
  /** Open holdings grouped by the SEC's broad sector, each with its industry. */
  industries?: HoldingsByIndustry;
  in_flight?: PaperOrder[];
  recent_orders?: PaperOrder[];
  closed?: PaperClosed[];
  closed_count?: number;
  /** False for a book written before fills were recorded (2026-11-28). */
  results_recorded?: boolean;
  closed_summary?: PaperClosedSummary;
  /** False for a book written before refusals were journalled. */
  refusals_recorded?: boolean;
  decisions?: PaperDecision[];
  refused?: PaperRefusal[];
  marks_from?: string | null;
  names_from?: string | null;
}

/** Equal-weight buy-and-hold of every stock the book could pick. */
export interface PaperBenchmark {
  available: boolean;
  note: string;
  stocks?: number;
  /** Stocks left out for a price jump the record cannot explain. */
  left_out?: number;
  from_session?: string;
  return?: number;
  history?: { session: string; level: number }[];
}

export interface PaperDecision {
  session: string;
  summary: string;
  declined: number;
  undecided: string | null;
}

export interface PaperRefusal {
  session: string;
  instrument_id: number | null;
  reference: string;
  /** ranker · risk · sizing · rounding */
  stage: string | null;
  reasons: string[];
  detail: string | null;
}

export interface PaperPayload {
  available: boolean;
  generated_at: string;
  portfolios: PaperBook[];
  not_recorded: string;
  headline_caveat: string;
  caveats: string[];
}

export const getPaper = () => get<PaperPayload>("/paper");

/* ---- the nightly notification ------------------------------------------ */

export const getNotifications = () =>
  get<{ public_key: string; devices: number }>("/notifications");

export interface SentNotification {
  id: string;
  at: string;
  title: string;
  /** Blocks separated by a blank line, as the phone was sent them. */
  body: string;
}

export const getSentNotifications = () =>
  get<{ items: SentNotification[]; total: number }>("/notifications/sent");

/** Remembers this browser and sends it a first notification; fails if that is refused. */
export const notificationsOn = (subscription: PushSubscriptionJSON) =>
  post<{ on: boolean }>("/notifications/on", subscription);

export const notificationsOff = (endpoint: string) =>
  post<{ on: boolean }>("/notifications/off", { endpoint });
