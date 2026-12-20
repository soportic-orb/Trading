/** Tipus de les respostes de l'API d'Inversio (backend/inversio/api/app.py). */

export type BotStatus = 'running' | 'paused' | 'halted' | 'killed';
export type AssetClass = 'stock' | 'etf' | 'crypto';

export interface Status {
  status: BotStatus;
  reason: string | null;
  mode: 'paper' | 'live';
  equity_eur: string;
  cash_eur: string;
  stock_value_eur: string;
  crypto_value_eur: string;
  day_pnl_eur: string;
  day_pnl_pct: number;
  peak_equity_eur: string;
  drawdown_pct: number;
  trades_today: number;
  max_trades_per_day: number;
  pending_orders: number;
  updated_at: string | null;
  pending_proposals: number;
  reconciliation: Record<string, { status: ReconciliationStatus; created_at: string }>;
}

export type ReconciliationStatus = 'ok' | 'warning' | 'mismatch' | 'error';

export interface ReconciliationIssue {
  severity: 'warning' | 'mismatch' | 'error';
  kind: string;
  message: string;
  symbol: string | null;
}

export interface Reconciliation {
  id: number;
  created_at: string;
  broker: string;
  status: ReconciliationStatus;
  issues: ReconciliationIssue[];
  snapshot: Record<string, unknown>;
}

export type ProposalStatus = 'pending' | 'approved' | 'rejected' | 'invalid' | 'revoked';

export interface ChangeProposal {
  id: number;
  review_id: number;
  created_at: string;
  kind: 'risk_limit' | 'universe' | 'lesson';
  payload: {
    field?: string;
    old_value?: number | boolean;
    new_value?: number;
    loosens?: boolean;
    symbol?: string;
    asset_class?: AssetClass;
    enabled?: boolean;
    text?: string;
  };
  rationale: string;
  status: ProposalStatus;
  status_note: string | null;
  decided_at: string | null;
}

export interface ReviewSummary {
  id: number;
  created_at: string;
  period_start: string;
  period_end: string;
  model: string | null;
  summary: string | null;
  error: string | null;
  proposals: number;
  pending_proposals: number;
}

export interface ReviewDetail extends Omit<ReviewSummary, 'proposals' | 'pending_proposals'> {
  details: { went_well?: string[]; went_wrong?: string[] };
  stats: Record<string, unknown>;
  proposals: ChangeProposal[];
}

export interface PositionRow {
  symbol: string;
  asset_class: AssetClass;
  broker: string;
  qty: string;
  currency: string;
  last_price: string | null;
  value_eur: string;
  cost_eur: string;
  pnl_eur: string;
  pnl_pct: number | null;
  stop_price: string | null;
  target_price: string | null;
  opened_at: string;
  price_updated_at: string | null;
}

export interface Portfolio {
  positions: PositionRow[];
  cash: { broker: string; cash_eur: string }[];
}

export interface AnalystReport {
  signal: 'bullish' | 'neutral' | 'bearish';
  score: number;
  confidence: number;
  summary: string;
  key_points: string[];
  risks: string[];
}

export interface DecisionRow {
  id: number;
  created_at: string;
  cycle_id: string;
  symbol: string;
  asset_class: AssetClass;
  model: string | null;
  action: 'buy' | 'sell' | 'hold' | 'none';
  confidence: number | null;
  size_pct: number | null;
  stop_loss_pct: number | null;
  target_pct: number | null;
  horizon_days: number | null;
  rationale: string | null;
  analysts: Record<string, AnalystReport>;
  risk_approved: boolean;
  risk_reasons: string[];
  order_id: number | null;
  error: string | null;
}

export interface OrderRow {
  id: number;
  created_at: string;
  symbol: string;
  side: 'buy' | 'sell';
  qty: string;
  limit_price: string;
  currency: string;
  status: 'pending' | 'filled' | 'cancelled' | 'rejected';
  source: 'agent' | 'stop' | 'target' | 'kill' | 'manual';
  avg_price: string | null;
  filled_at: string | null;
  note: string | null;
}

export interface EquityPoint {
  taken_at: string;
  equity_eur: string;
  cash_eur: string;
  stock_value_eur: string;
  crypto_value_eur: string;
}

export interface RiskLimits {
  max_position_pct: number;
  max_crypto_pct: number;
  default_stop_loss_pct: number;
  max_stop_loss_pct: number;
  max_daily_loss_pct: number;
  max_drawdown_pct: number;
  max_trades_per_day: number;
  min_confidence: number;
  min_order_eur: number;
  avoid_wash_sale: boolean;
}

export interface UniverseAsset {
  symbol: string;
  asset_class: AssetClass;
  enabled: boolean;
  name: string | null;
}

export interface TaxOperation {
  id: number;
  symbol: string;
  kind: string;
  date: string;
  qty: string;
  transmission_value_eur: string;
  acquisition_value_eur: string;
  gain_eur: string;
  blocked_loss_eur: string;
  released_loss_eur: string;
  computable_eur: string;
  wash_warning: boolean;
}

export interface TaxSection {
  renta_web_section: string;
  operations: TaxOperation[];
  transmission_total_eur: string;
  acquisition_total_eur: string;
  gains_eur: string;
  losses_eur: string;
  net_eur: string;
  blocked_losses_eur: string;
}

export interface TaxReport {
  year: number;
  disclaimer: string;
  stocks: TaxSection;
  crypto: TaxSection;
  summary: {
    net_gains_losses_eur: string;
    pending_losses_previous_years_eur: string;
    compensated_eur: string;
    savings_base_estimate_eur: string;
    tax_estimate_eur: string;
    losses_to_carry_forward_eur: string;
    notes: string[];
  };
  foreign_assets: {
    stock_broker_value_eur: string;
    crypto_value_eur: string;
    model_720_alert: boolean;
    model_721_alert: boolean;
  };
  warnings: string[];
  filing_guide: string[];
}

export interface PeriodMetrics {
  start?: string;
  end?: string;
  days: number;
  return_pct: number | null;
  cagr_pct: number | null;
  max_drawdown_pct: number | null;
  sharpe: number | null;
  trades?: number;
  win_rate_pct?: number | null;
}

export interface BacktestSummary {
  id: number;
  created_at: string;
  finished_at: string | null;
  status: 'running' | 'done' | 'error';
  progress: number;
  model: string | null;
  strategy: 'agents' | 'sma';
  start: string;
  end: string;
  assets: string[];
  strategy_return_pct: number | null;
  benchmark_return_pct: number | null;
  error: string | null;
}

export interface BacktestDetail extends BacktestSummary {
  result: null | {
    knowledge_cutoff: string | null;
    halted_on: string | null;
    decisions: number;
    decisions_without_answer: number;
    trades: { date: string; symbol: string; side: string; qty: string; price: string; reason: string; pnl_eur: string | null }[];
    curve: { date: string; equity: number; benchmark: number | null }[];
    metrics: {
      strategy: Record<'all' | 'before_cutoff' | 'after_cutoff', PeriodMetrics | undefined>;
      benchmark: Record<'all' | 'before_cutoff' | 'after_cutoff', PeriodMetrics | undefined>;
    };
    notes: string[];
  };
}

export interface ChatMessage {
  id: number;
  created_at: string;
  role: 'user' | 'assistant';
  content: string;
}

export interface ChatConversationSummary {
  id: number;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ChatConversation {
  id: number;
  title: string;
  messages: ChatMessage[];
}
