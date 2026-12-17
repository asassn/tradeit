/**
 * The information architecture, in one place.
 *
 * **Portfolio comes first, because that is what the product is.** CLAUDE.md
 * says the system behaves "like a portfolio manager rather than a stock
 * picker", and that only *"is this a great trade for this portfolio right
 * now"* may authorise a trade. The first version of this rail opened on
 * Securities, which made the product a stock research browser: every area had
 * data and none of them answered the question the system is for.
 *
 * **What is still unpopulated stays honestly named.** Measured 2026-11-17,
 * roughly thirty tables in this schema are declared and hold zero rows in
 * every database — positions, patterns, breakouts, strategies, indicators,
 * regimes, breadth, watchlists. `portfolios` was among them until 2026-11-24,
 * when the paper run began recording its book; since 2026-11-28 that book is
 * the home screen ("Today"), and the view over a portfolio an operator
 * declares is "What-if plan", under Research, because it is a hypothesis
 * rather than the portfolio.
 *
 * So the unpopulated capabilities live under one heading that names what each
 * needs before it can exist, which is the `UNRESOLVED` discipline of the data
 * layer applied to the product surface.
 */

export interface NavItem {
  label: string;
  to: string;
  /**
   * What the area is for, in one line a newcomer understands. Shown under the
   * label in the rail: on 2026-12-08 the owner could not tell what the app
   * did after ten seconds of clicking through it, and five bare nouns were
   * most of the reason (docs/UI_OVERHAUL_2026-12-08.md).
   */
  hint?: string;
  /** What this view reads, shown when a database is not attached. */
  source?: "record" | "corpus" | "forward";
}

export interface NavGroup {
  label: string;
  items: NavItem[];
  /**
   * Folded until opened. The audit screens are for checking the system, not
   * for using it, and on 2026-12-08 they took seven of the rail's twelve lines.
   * Rejected: deleting them -- every one answers a question somebody checking
   * the system asks, and several are where a defect was first seen.
   */
  collapsible?: boolean;
}

export const NAV: NavGroup[] = [
  {
    // **The five things you do**, from docs/PRODUCT_GAP_2026-11-28.md, in
    // that order: they are the product. Until 2026-11-28 the rail was grouped
    // by what each screen reads, which is how the database is organised, not
    // how a day with the app goes.
    label: "",
    items: [
      { label: "Today", to: "/today", hint: "How the portfolio is doing" },
      { label: "Opportunities", to: "/opportunities", hint: "Stocks near a buy signal" },
      { label: "Stocks", to: "/securities", hint: "Look up any company", source: "corpus" },
      { label: "Strategies", to: "/strategies", hint: "The rules and their evidence" },
      { label: "Ask", to: "/ask", hint: "Why it bought or sold" },
    ],
  },
  {
    label: "System",
    collapsible: true,
    items: [
      {
        label: "Notifications",
        to: "/notifications",
        hint: "Each night's summary, in full",
      },
      // **Five, from seven, on 2026-12-15.** "Strategy runs" and
      // "Walk-forward" were two halves of one question (how did it do on past
      // prices?), and "Decisions" and "Horizons" were one record read by day
      // and by stock. Each pair is one screen; every old address still lands.
      {
        label: "Backtests",
        to: "/system/backtests",
        hint: "How the rules did on past prices",
        source: "record",
      },
      {
        label: "Past decisions",
        to: "/decisions",
        hint: "What a backtest bought",
        source: "record",
      },
      // Not "Today's plan": it plans a portfolio typed into a file, as of the
      // session that file names, and on 2026-11-28 that was 14 August.
      {
        label: "What-if plan",
        to: "/plan",
        hint: "Try the rules on holdings",
        source: "corpus",
      },
      {
        label: "Data health",
        to: "/system/capture",
        hint: "Whether prices are up to date",
        source: "forward",
      },
      // "Not yet produced" until 2026-12-08: a menu item named for an
      // absence reads as a broken product. It is what is planned.
      { label: "Roadmap", to: "/not-yet", hint: "Built but waiting, and why" },
    ],
  },
];

/** What TradeIt is, in one line. The rail and the phone header both carry it. */
export const TAGLINE = "Practice portfolio, run by rules";
