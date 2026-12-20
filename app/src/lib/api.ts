/** Client de l'API de control d'Inversio. */

import type {
  ChatConversation,
  ChatConversationSummary,
  ChatMessage,
  ChangeProposal,
  Reconciliation,
  ReviewDetail,
  ReviewSummary,
  AssetClass,
  BacktestDetail,
  BacktestSummary,
  DecisionRow,
  EquityPoint,
  OrderRow,
  Portfolio,
  RiskLimits,
  Status,
  TaxReport,
  UniverseAsset,
} from '@/lib/types';

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public detail: unknown = null,
  ) {
    super(message);
  }
}

function messageFrom(status: number, body: unknown): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === 'string') return d;
    if (d && typeof d === 'object' && 'message' in d) return String((d as { message: unknown }).message);
    if (Array.isArray(d)) return d.map((e) => (e && typeof e === 'object' && 'msg' in e ? String(e.msg) : String(e))).join('\n');
  }
  if (status === 401) return 'Token no vàlid';
  return `Error del servidor (${status})`;
}

export class ApiClient {
  constructor(
    private baseUrl: string,
    private token: string,
    private timeoutMs = 20000,
  ) {}

  async request<T>(method: string, path: string, body?: unknown, timeoutMs = this.timeoutMs): Promise<T> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    let res: Response;
    try {
      res = await fetch(`${this.baseUrl}${path}`, {
        method,
        headers: {
          Authorization: `Bearer ${this.token}`,
          Accept: 'application/json',
          ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
        signal: controller.signal,
      });
    } catch (e) {
      const aborted = e instanceof Error && e.name === 'AbortError';
      throw new ApiError(0, aborted ? 'El servidor no respon (temps esgotat)' : 'No es pot connectar amb el servidor. Tens Tailscale actiu?');
    } finally {
      clearTimeout(timer);
    }
    const text = await res.text();
    let json: unknown = null;
    try {
      json = text ? JSON.parse(text) : null;
    } catch {
      json = text;
    }
    if (!res.ok) {
      const detail = json && typeof json === 'object' && 'detail' in json ? (json as { detail: unknown }).detail : json;
      throw new ApiError(res.status, messageFrom(res.status, json), detail);
    }
    return json as T;
  }

  health = () => this.request<{ status: string }>('GET', '/health');
  status = () => this.request<Status>('GET', '/status');
  portfolio = () => this.request<Portfolio>('GET', '/portfolio');
  decisions = (params: { limit?: number; symbol?: string; before_id?: number } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => v !== undefined && v !== '' && q.set(k, String(v)));
    return this.request<DecisionRow[]>('GET', `/decisions?${q.toString()}`);
  };
  decision = (id: number | string) => this.request<DecisionRow>('GET', `/decisions/${id}`);
  orders = (limit = 50) => this.request<OrderRow[]>('GET', `/orders?limit=${limit}`);
  equity = (days = 30) => this.request<EquityPoint[]>('GET', `/equity?days=${days}`);
  tax = (year: number) => this.request<TaxReport>('GET', `/tax/${year}`);

  pause = () => this.request<Status>('POST', '/bot/pause');
  resume = () => this.request<Status>('POST', '/bot/resume');
  kill = () => this.request<{ status: string; sell_orders: number[]; errors: string[] }>('POST', '/bot/kill', { confirm: true });
  cycle = (group: 'stock' | 'crypto') => this.request<{ status: string }>('POST', `/cycle/${group}`);
  registerDevice = (token: string, platform: 'ios' | 'android') =>
    this.request<{ id: number }>('POST', '/devices', { token, platform });

  riskLimits = () => this.request<RiskLimits>('GET', '/risk-limits');
  putRiskLimits = (limits: RiskLimits, confirm: boolean) =>
    this.request<{ limits: RiskLimits; loosened: string[] }>('PUT', '/risk-limits', { ...limits, confirm });

  universe = () => this.request<UniverseAsset[]>('GET', '/universe');
  putUniverse = (assets: { symbol: string; asset_class: AssetClass; enabled: boolean; name?: string | null }[]) =>
    this.request<UniverseAsset[]>('PUT', '/universe', { assets });

  reconciliations = (limit = 20) => this.request<Reconciliation[]>('GET', `/reconciliations?limit=${limit}`);
  // La conciliació consulta els brokers: pot trigar més que una petició normal.
  reconcile = () => this.request<Reconciliation[]>('POST', '/reconcile', undefined, 90000);

  reviews = () => this.request<ReviewSummary[]>('GET', '/reviews');
  review = (id: number | string) => this.request<ReviewDetail>('GET', `/reviews/${id}`);
  runReview = () => this.request<{ status: string }>('POST', '/reviews/run');
  approveProposal = (id: number, confirm: boolean) =>
    this.request<ChangeProposal>('POST', `/proposals/${id}/approve`, { confirm });
  rejectProposal = (id: number) => this.request<ChangeProposal>('POST', `/proposals/${id}/reject`);
  revokeProposal = (id: number) => this.request<ChangeProposal>('POST', `/proposals/${id}/revoke`);

  // El tutor pot trigar a respondre: temps d'espera més llarg.
  chat = (message: string, conversationId: number | null) =>
    this.request<{ conversation_id: number; message: ChatMessage }>(
      'POST',
      '/chat',
      { message, conversation_id: conversationId },
      120000,
    );
  chatConversations = () => this.request<ChatConversationSummary[]>('GET', '/chat/conversations');
  chatConversation = (id: number) => this.request<ChatConversation>('GET', `/chat/conversations/${id}`);
  deleteChatConversation = (id: number) => this.request<null>('DELETE', `/chat/conversations/${id}`);

  backtests = () => this.request<BacktestSummary[]>('GET', '/backtests');
  backtest = (id: number) => this.request<BacktestDetail>('GET', `/backtests/${id}`);
  startBacktest = (body: {
    assets: { symbol: string; asset_class: AssetClass }[];
    start: string;
    end: string;
    step_days: number;
    strategy: 'agents' | 'sma';
    initial_cash_eur: number;
    confirm: boolean;
  }) => this.request<{ id: number; estimated_llm_calls: number }>('POST', '/backtests', body);
}
