import { useLocalSearchParams } from 'expo-router';
import { useEffect } from 'react';
import { Text, View } from 'react-native';

import { LineChart } from '@/components/line-chart';
import { Badge, Body, Card, ErrorBox, H2, Loading, Muted, Row, Screen } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { day, eur, pct } from '@/lib/format';
import type { PeriodMetrics } from '@/lib/types';
import { useApi } from '@/lib/use-api';

function MetricsTable({ title, s, b }: { title: string; s?: PeriodMetrics; b?: PeriodMetrics }) {
  const t = useTheme();
  if (!s || s.days < 2) return null;
  const cell = { flex: 1, textAlign: 'right' as const, fontVariant: ['tabular-nums' as const], color: t.text, fontSize: 14 };
  const rows: [string, string, string][] = [
    ['Rendiment', pct(s.return_pct), pct(b?.return_pct)],
    ['CAGR', pct(s.cagr_pct), pct(b?.cagr_pct)],
    ['Drawdown màx.', pct(s.max_drawdown_pct === null ? null : -s.max_drawdown_pct), pct(b?.max_drawdown_pct == null ? null : -b.max_drawdown_pct)],
    ['Sharpe', s.sharpe?.toFixed(2) ?? '—', b?.sharpe?.toFixed(2) ?? '—'],
  ];
  return (
    <Card>
      <H2>{title}</H2>
      <Muted>
        {day(s.start)} – {day(s.end)}
      </Muted>
      <View style={{ flexDirection: 'row' }}>
        <Text style={{ flex: 1.3, color: t.textSecondary }} />
        <Text style={[cell, { color: t.textSecondary }]}>Estratègia</Text>
        <Text style={[cell, { color: t.textSecondary }]}>S&amp;P 500</Text>
      </View>
      {rows.map(([label, a, c]) => (
        <View key={label} style={{ flexDirection: 'row' }}>
          <Text style={{ flex: 1.3, color: t.textSecondary, fontSize: 14 }}>{label}</Text>
          <Text style={cell}>{a}</Text>
          <Text style={cell}>{c}</Text>
        </View>
      ))}
      {s.trades !== undefined ? <Row label="Operacions tancades" value={`${s.trades} (encert ${pct(s.win_rate_pct ?? null, 0)})`} /> : null}
    </Card>
  );
}

export default function BacktestDetailScreen() {
  const t = useTheme();
  const { id } = useLocalSearchParams<{ id: string }>();
  const q = useApi((c) => c.backtest(Number(id)), [id]);
  const b = q.data;

  // Mentre s'executa, refresca cada 5 segons.
  useEffect(() => {
    if (b?.status !== 'running') return;
    const timer = setInterval(q.reload, 5000);
    return () => clearInterval(timer);
  }, [b?.status, q.reload]);

  if (q.error) {
    return (
      <Screen>
        <ErrorBox message={q.error} onRetry={q.reload} />
      </Screen>
    );
  }
  if (!b) {
    return (
      <Screen>
        <Loading />
      </Screen>
    );
  }
  const r = b.result;
  const cutoffIdx = r?.knowledge_cutoff ? r.curve.findIndex((p) => p.date >= r.knowledge_cutoff!) : -1;

  return (
    <Screen refreshing={q.loading} onRefresh={q.reload}>
      <Card>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
          <H2>
            Backtest #{b.id} · {b.strategy === 'agents' ? `Agents (${b.model ?? '—'})` : 'Referència SMA'}
          </H2>
          <Badge
            text={b.status === 'running' ? `${Math.round(b.progress * 100)} %` : b.status === 'done' ? 'Fet' : 'Error'}
            color={b.status === 'done' ? t.positive : b.status === 'error' ? t.negative : t.warning}
          />
        </View>
        <Muted>
          {day(b.start)} – {day(b.end)} · {b.assets.join(', ')}
        </Muted>
        {b.error ? <Body style={{ color: t.negative }}>{b.error}</Body> : null}
      </Card>

      {r ? (
        <>
          <Card>
            <H2>Patrimoni (€) vs. S&amp;P 500</H2>
            <LineChart
              height={220}
              series={[
                { name: 'Estratègia', color: t.accent, values: r.curve.map((p) => p.equity) },
                { name: 'S&P 500', color: t.benchmark, values: r.curve.map((p) => p.benchmark), dashed: true },
              ]}
              markerIndex={cutoffIdx >= 0 ? cutoffIdx : undefined}
              markerLabel={r.knowledge_cutoff ? `Tall de coneixement (${day(r.knowledge_cutoff)})` : undefined}
            />
            <Row label="Valor final" value={eur(r.curve[r.curve.length - 1]?.equity)} />
            <Row label="Decisions / sense resposta" value={`${r.decisions} / ${r.decisions_without_answer}`} />
            {r.halted_on ? <Row label="Aturat per drawdown" value={day(r.halted_on)} valueColor={t.negative} /> : null}
          </Card>

          <MetricsTable title="Tot el període" s={r.metrics.strategy.all} b={r.metrics.benchmark.all} />
          <MetricsTable title="Abans del tall (possible contaminació)" s={r.metrics.strategy.before_cutoff} b={r.metrics.benchmark.before_cutoff} />
          <MetricsTable title="Després del tall (fora de mostra)" s={r.metrics.strategy.after_cutoff} b={r.metrics.benchmark.after_cutoff} />

          <Card>
            <H2>Notes</H2>
            {r.notes.map((n, i) => (
              <Muted key={i}>• {n}</Muted>
            ))}
          </Card>

          <Card>
            <H2>Operacions ({r.trades.length})</H2>
            {r.trades.slice(-50).reverse().map((tr, i) => (
              <Row
                key={i}
                label={`${day(tr.date)} · ${tr.side === 'buy' ? 'Compra' : 'Venda'} ${tr.symbol} (${tr.reason})`}
                value={tr.pnl_eur ? eur(tr.pnl_eur) : tr.price}
                valueColor={tr.pnl_eur ? (Number(tr.pnl_eur) >= 0 ? t.positive : t.negative) : t.text}
              />
            ))}
            {r.trades.length > 50 ? <Muted>Es mostren les 50 últimes.</Muted> : null}
          </Card>
        </>
      ) : null}
    </Screen>
  );
}
