export type Insight = {
  mode: "ai" | "keywords";
  model?: string;
  /** Day the AI read the documents and news; it isn't rerun on every refresh. */
  as_of?: string;
  headline: string;
  sentiment: "positive" | "neutral" | "negative" | "mixed" | null;
  thesis_change: boolean;
  thesis_note?: string;
  key_points?: { topic: string | null; point: string; source: string; quote: string }[];
  red_flags: string[];
  watch?: string[];
};

export type Row = {
  id: string;
  key: string;
  symbol: string;
  name: string;
  exchange: string;
  market: "US" | "IN";
  currency: "USD" | "INR";
  portfolio: string;
  quantity: number;
  price: number | null;
  prev_close: number | null;
  /** Day the price is from; `price_late` when its market has traded since, so its day change counts as zero. */
  price_date?: string | null;
  price_late?: boolean;
  value_usd: number | null;
  day_change_usd: number | null;
  day_change_pct: number | null;
  cost_usd: number | null;
  gain_usd: number | null;
  gain_pct: number | null;
  weight_pct: number | null;
  avg_cost_local: number | null;
  avg_cost_approx: boolean;
  first_buy: string | null;
  last_trade: string | null;
  realized_usd: number | null;
  cost_source: string;
  spark: number[];
  insight: Pick<Insight, "headline" | "sentiment" | "thesis_change" | "red_flags" | "mode"> | null;
  latest_doc: string | null;
  news_count: number;
  new_docs: { kind: string; title: string; date: string }[];
  new_insider: { date: string; title: string }[];
  xirr_pct: number | null;
  holding_days: number | null;
  xirr_approx: boolean;
  change_1y_pct: number | null;
  sec_return: Return;
};

export type Return = { xirr_pct: number | null; holding_days: number | null; xirr_approx: boolean; change_1y_pct?: number | null; change_1y_coverage?: number; change_1y_proxy?: string };

export type DigestItem = {
  symbol: string;
  kind: "red_flag" | "thesis" | "opportunity" | "watch" | "up" | "down";
  text: string;
  group?: "ai" | "movers" | "filings" | "insider";
  date?: string;
  label?: string;
  pct?: number;
};

export type Loan = {
  id: string;
  name: string;
  secures: string | null;
  rate_pct: number;
  original_amount: number;
  balance: number;
  balance_as_of: string;
  payment: number;
  payments_made: number;
  term_months: number;
  principal_paid: number;
  interest_paid: number;
  interest_exact: boolean;
  extra_principal: number;
  total_paid: number;
  remaining_payments: number;
  payoff: string;
};

export type Deposit = {
  name: string;
  amount: number;
  rate_pct: number;
  apy_pct: number;
  compounding: string;
  term_months: number;
  open_date: string;
  maturity_date: string;
  matured: boolean;
  days_left: number;
  progress: number;
  value: number;
  interest_earned: number;
  maturity_value: number;
  maturity_interest: number;
  history: { date: string; value: number }[];
};

export type NetWorth = {
  as_of: string;
  deposits?: Deposit[];
  home: {
    name: string;
    purchase_price: number;
    purchase_date: string;
    down_payment: number;
    value: number;
    estimates: { source: string; value: number; as_of: string }[];
    change_since_purchase: number;
    equity: number;
    equity_at_purchase_price: number;
    mortgage: string | null;
    monthly_costs: Record<string, number>;
    monthly_total: number;
    history?: { date: string; value: number; known: boolean; equity_paid: number; interest: number }[];
  } | null;
  vehicles: { name: string; purchase_price: number; purchase_date: string; value: number; loan: string | null; equity: number }[];
  loans: Loan[];
  depreciation_per_year: number;
  assets: number;
  liabilities: number;
};

export type Dividends = {
  received: number;
  withheld: number;
  estimated: number;
  pending: number;
  forward: number;
  since: string | null;
  recorded: boolean;
  as_of: string;
  xirr_pct: number | null;
};

type WithinDays = { times: string[]; values: number[]; volumes?: number[]; until?: string } | null;

export type PriceHistory = {
  /** Closing prices: daily for the last year, weekly for five, monthly before that. */
  dates: string[];
  values: number[];
  volumes?: number[];
  /** The latest trading day in 5-minute steps, and the last five in 15-minute steps, in the exchange's own time.
   * `until` is when the day ends, if it was still going on. */
  intraday?: WithinDays;
  five?: WithinDays;
};

export type Market = PriceHistory & {
  id: string;
  name: string;
  group: "Currency" | "US" | "India" | "Commodities";
  unit: "points" | "ounce" | "barrel" | "rupees";
  price: number;
  prev_close: number;
  day_pct: number;
  ytd_pct: number | null;
  high_52w: number;
  low_52w: number;
  as_of: string;
  inr_10g?: number;
};

/** A stock on the watchlist, with nothing about owning it except whether you do. */
export type Watched = Pick<Row, "id" | "symbol" | "name" | "exchange" | "market" | "currency" | "price" | "prev_close" | "price_date" | "price_late" | "day_change_pct" | "change_1y_pct" | "spark" | "insight" | "latest_doc"> & {
  change_1m_pct: number | null;
  change_ytd_pct: number | null;
  high_52w: number | null;
  low_52w: number | null;
  added: string;
  owned: boolean;
  since_added_pct: number | null;
};

export type Portfolio = {
  generated_at: string;
  usd_inr: number;
  usd_inr_change?: { day_pct?: number | null; year_pct?: number | null };
  ai_model: string;
  taste: Record<string, string>;
  warnings: string[];
  digest: { mode: string; model: string; summary: string; items: DigestItem[] };
  portfolios: string[];
  portfolio_returns?: Record<string, Return>;
  holdings: Row[];
  markets?: Market[];
  watchlist?: Watched[];
  networth?: NetWorth | null;
  dividends?: Record<string, Dividends>;
  value_history?: Record<string, { date: string; value: number }[]>;
  balance_history?: Record<string, { date: string; value: number; paid: number }[]>;
  /** Daily and longer periods by tab (the two above are weekly). 1D and 5D have UTC times ("2026-06-12T14:35Z"). */
  chart_ranges?: {
    value: Record<string, Partial<Record<"1D" | "5D" | "1M" | "1Y" | "5Y" | "MAX", { date: string; value: number }[]>>>;
    balance: Record<string, Partial<Record<"5D" | "1M" | "1Y" | "5Y" | "MAX", { date: string; value: number; paid: number }[]>>>;
    /** Percent of today's value that already had a price when the period starts. */
    coverage: Record<string, Partial<Record<"1M" | "1Y" | "5Y" | "MAX", number>>>;
    /** When the trading day of the 1D chart ends, if it was still going on. */
    until?: Record<string, string>;
    /** Tabs whose balance also counts what has been sold since. */
    sold?: string[];
  };
};

export type FeedItem = {
  title: string;
  url: string;
  source: string;
  published: string | null;
  tickers: string[];
  kind: "news" | "filing";
  /** The person's own holdings and watched stocks it's about. */
  ids: string[];
  lists: ("sp500" | "nasdaq100")[];
};
export type FeedData = { updated: string | null; names: Record<string, string>; items: FeedItem[] };

export type Snippet = { text: string; tags: string[]; score: number };
export type Doc = { kind: string; title: string; date: string; url: string; source: string; snippets?: Snippet[]; note?: string };
export type Filing = { kind: string; date: string; category: string; subcategory: string; title: string; url: string | null };
export type News = { title: string; url: string; source: string; published: string | null; summary?: string };

export type Position = Pick<
  Row,
  "portfolio" | "quantity" | "first_buy" | "last_trade" | "cost_source" | "realized_usd" | "price" | "prev_close" | "value_usd" | "day_change_usd" | "day_change_pct" | "cost_usd" | "gain_usd" | "gain_pct" | "weight_pct" | "avg_cost_local" | "avg_cost_approx"
>;

export type Company = Omit<Row, "key" | "portfolio" | "last_trade" | "cost_source" | "realized_usd" | "spark" | "insight" | "latest_doc" | "news_count" | "new_docs" | "new_insider" | "sec_return"> & {
  positions: Position[];
  quote: { price: number; prev_close: number; high_52w?: number; low_52w?: number; change_1m_pct?: number; change_ytd_pct?: number; spark: number[]; as_of?: string } | null;
  /** The day it was added to the watchlist. */
  watching?: string | null;
  chart?: PriceHistory | null;
  /** The public fund past prices are estimated from, if this one has no public price. */
  chart_proxy?: string | null;
  lots: { date: string; type: string; shares: number; price: number; portfolio: string }[];
  generated_at: string;
  documents: Doc[];
  filings: Filing[];
  news: News[];
  insight: Insight | null;
  notes: string[];
  errors: string[];
};

const base = process.env.NEXT_PUBLIC_BASE_PATH || "";
/** Local API address for this copy of the app; the demo has its own under /demo/api. */
export const apiUrl = (path: string) => `${base}/api/${path}`;

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(`${base}/data/${path}`, { cache: "no-store" });
  if (res.status === 401) window.location.assign(`/signin/?next=${encodeURIComponent(window.location.pathname + window.location.search)}`);
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return res.json();
}

export const loadPortfolio = () => getJson<Portfolio>("portfolio.json");
export const loadFeed = () => getJson<FeedData>("feed.json");
export const loadCompany = (id: string) => getJson<Company>(`companies/${encodeURIComponent(id)}.json`);
