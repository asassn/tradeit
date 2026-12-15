/**
 * Why a candidate was refused, in words — keyed by the token the engine
 * records.
 *
 * The screens showed the engine's own text: "sizer: portfolio_heat_budget
 * allows 0.0000 shares, which rounds to none", eleven times in a row. The
 * token is kept on every refusal and shown beside the raw detail on demand;
 * this only says what it means.
 *
 * The tokens come from three places, and an unknown one falls back to the
 * token with its underscores removed rather than to a guess:
 * the risk rules' `name` (src/tradeit/risk/), the sizer's binding constraint
 * (`BindingConstraint` in src/tradeit/portfolio/sizing.py), and the ranker's
 * refusal reasons and the rounding stage (src/tradeit/execution/live_shape.py).
 */
const REASONS: Record<string, string> = {
  // risk rules
  max_positions: "Already holding the most positions allowed",
  portfolio_heat: "Total risk across holdings is at its limit",
  sector_exposure: "Too much already in this sector",
  correlation_cluster: "Moves too much like stocks already held",
  gross_exposure: "Fully invested",
  position_size: "Position would be larger than allowed",
  drawdown_halt: "Trading halted after a drawdown",
  daily_loss: "Daily loss limit reached",
  pyramid_entries: "No more adds to this position allowed",
  // the sizer's binding constraint
  portfolio_heat_budget: "Risk budget used up: no room for another position's stop-loss",
  risk_per_trade: "Per-trade risk limit leaves too little to buy",
  max_position_fraction: "Position would be larger than allowed",
  available_cash: "Not enough cash",
  liquidity_participation: "Too little trading volume to buy a useful amount",
  round_trip_cost: "Trading costs too high for a position this small",
  // the ranker
  heat_limit_exceeded: "Total risk across holdings is at its limit",
  sector_limit_reached: "Too much already in this sector",
  // a backtest's journal names the step rather than the limit that bound
  sizer: "The position size worked out to nothing",
  // rounding
  under_one_share: "Too small to buy a whole share",
};

export function reasonText(token: string): string {
  return REASONS[token] ?? token.replace(/_/g, " ");
}

/**
 * Why a position was sold, keyed by the order's recorded intent. The same
 * events Ask explains at length (EXIT_WORDS in src/tradeit/api/ask_route.py);
 * these are the short form a list needs.
 */
const SALES: Record<string, string> = {
  stop_loss: "Stop-loss hit",
  breakeven_stop: "Fell back to its purchase price",
  trailing_stop: "Fell to its raised stop",
  time_stop: "Held for the time limit",
  partial_profit: "Took part of the profit",
};

export function saleText(intent: string | null): string {
  if (!intent) return "No reason recorded";
  return SALES[intent] ?? intent.replace(/_/g, " ");
}

/** One sentence for a refusal that hit several limits at once. */
export function reasonsText(tokens: readonly string[]): string {
  if (tokens.length === 0) return "No reason recorded";
  return [...new Set(tokens.map(reasonText))].join("; ");
}
