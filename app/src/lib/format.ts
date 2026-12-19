/** Format de xifres i dates en català. */

const eurFmt = new Intl.NumberFormat('ca-ES', { style: 'currency', currency: 'EUR', maximumFractionDigits: 2 });
const numFmt = new Intl.NumberFormat('ca-ES', { maximumFractionDigits: 8 });

export function eur(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === '') return '—';
  const n = typeof v === 'number' ? v : Number(v);
  return Number.isFinite(n) ? eurFmt.format(n) : '—';
}

export function signedEur(v: string | number | null | undefined): string {
  const n = Number(v);
  if (!Number.isFinite(n)) return '—';
  return (n > 0 ? '+' : '') + eurFmt.format(n);
}

export function pct(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—';
  return `${v > 0 ? '+' : ''}${v.toFixed(digits).replace('.', ',')} %`;
}

export function num(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === '') return '—';
  const n = Number(v);
  return Number.isFinite(n) ? numFmt.format(n) : String(v);
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleString('ca-ES', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
}

export function day(iso: string | null | undefined): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleDateString('ca-ES', { day: '2-digit', month: 'short', year: 'numeric' });
}

export function isoDate(d: Date): string {
  return d.toISOString().slice(0, 10);
}

export const STATUS_LABEL: Record<string, string> = {
  running: 'En marxa',
  paused: 'En pausa',
  halted: 'Aturat (drawdown)',
  killed: 'Aturada d\'emergència',
};

export const ACTION_LABEL: Record<string, string> = {
  buy: 'Comprar',
  sell: 'Vendre',
  hold: 'Mantenir',
  none: 'Sense decisió',
};

export const ANALYST_LABEL: Record<string, string> = {
  technical: 'Tècnic',
  news: 'Notícies i sentiment',
  fundamentals: 'Fonaments',
};

export const SIGNAL_LABEL: Record<string, string> = {
  bullish: 'Alcista',
  neutral: 'Neutral',
  bearish: 'Baixista',
};

export const RECONCILIATION_LABEL: Record<string, string> = {
  ok: 'Quadra',
  warning: 'Avisos',
  mismatch: 'Discrepància',
  error: 'Sense dades',
};

export const PROPOSAL_STATUS_LABEL: Record<string, string> = {
  pending: 'Pendent',
  approved: 'Aprovada',
  rejected: 'Rebutjada',
  invalid: 'No vàlida',
  revoked: 'Retirada',
};
