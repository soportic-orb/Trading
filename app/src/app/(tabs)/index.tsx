import { Link } from 'expo-router';
import { useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { LineChart } from '@/components/line-chart';
import { Badge, Button, Card, ErrorBox, H2, Muted, NotConfigured, Row, Screen, Stat } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { STATUS_LABEL, dateTime, eur, num, pct, signedEur } from '@/lib/format';
import { useSettings } from '@/lib/settings';
import { useApi } from '@/lib/use-api';

const RANGES = [
  { days: 7, label: '7 d' },
  { days: 30, label: '1 m' },
  { days: 90, label: '3 m' },
  { days: 365, label: '1 a' },
];

export default function HomeScreen() {
  const t = useTheme();
  const { client, loaded } = useSettings();
  const [days, setDays] = useState(30);
  const status = useApi((c) => c.status());
  const equity = useApi((c) => c.equity(days), [days]);
  const orders = useApi((c) => c.orders(5));

  const refresh = () => {
    status.reload();
    equity.reload();
    orders.reload();
  };

  if (loaded && !client) {
    return (
      <Screen title="Inici">
        <NotConfigured />
      </Screen>
    );
  }

  const s = status.data;
  const statusColor =
    s?.status === 'running' ? t.positive : s?.status === 'paused' ? t.warning : s ? t.negative : t.textSecondary;
  const dayPnl = Number(s?.day_pnl_eur ?? 0);

  return (
    <Screen title="Inici" refreshing={status.loading} onRefresh={refresh}>
      {status.error ? <ErrorBox message={status.error} onRetry={refresh} /> : null}

      {s ? (
        <Card>
          <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
            <Badge text={STATUS_LABEL[s.status] ?? s.status} color={statusColor} />
            <Badge text={s.mode === 'paper' ? 'PAPER' : 'LIVE'} color={s.mode === 'paper' ? t.accent : t.negative} />
          </View>
          {s.reason ? <Muted>{s.reason}</Muted> : null}
          {s.mode === 'live' ? <Muted style={{ color: t.negative }}>Diners reals: les ordres van als teus comptes d&apos;IBKR i Kraken.</Muted> : null}
          <Muted style={{ marginTop: 8 }}>Patrimoni</Muted>
          <Text style={{ color: t.text, fontSize: 36, fontWeight: '700', fontVariant: ['tabular-nums'] }}>{eur(s.equity_eur)}</Text>
          <View style={{ flexDirection: 'row', gap: 12, marginTop: 4 }}>
            <Stat
              label="P&L d'avui"
              value={`${signedEur(s.day_pnl_eur)} (${pct(s.day_pnl_pct)})`}
              color={dayPnl > 0 ? t.positive : dayPnl < 0 ? t.negative : t.text}
            />
            <Stat label="Drawdown" value={pct(-s.drawdown_pct)} color={s.drawdown_pct > 5 ? t.negative : t.text} />
          </View>
        </Card>
      ) : null}

      <Card>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
          <H2>Evolució</H2>
          <View style={{ flexDirection: 'row', gap: 4 }}>
            {RANGES.map((r) => (
              <Pressable
                key={r.days}
                onPress={() => setDays(r.days)}
                style={{ paddingHorizontal: 8, paddingVertical: 4, borderRadius: 8, backgroundColor: r.days === days ? t.border : 'transparent' }}>
                <Text style={{ color: r.days === days ? t.text : t.textSecondary, fontSize: 13 }}>{r.label}</Text>
              </Pressable>
            ))}
          </View>
        </View>
        {equity.error ? <Muted>{equity.error}</Muted> : null}
        <LineChart series={[{ name: 'Patrimoni (€)', color: t.accent, values: (equity.data ?? []).map((p) => Number(p.equity_eur)) }]} />
      </Card>

      {s && s.pending_proposals > 0 ? (
        <Link href="/reviews" asChild>
          <Pressable>
            <Card style={{ borderColor: t.warning }}>
              <H2>Propostes per revisar</H2>
              <Muted>
                L&apos;autoavaluació setmanal té {s.pending_proposals} {s.pending_proposals === 1 ? 'proposta' : 'propostes'} de canvi
                pendents de la teva aprovació.
              </Muted>
            </Card>
          </Pressable>
        </Link>
      ) : null}

      {s ? (
        <Card>
          <H2>Composició</H2>
          <Row label="Efectiu" value={eur(s.cash_eur)} />
          <Row label="Accions i ETF" value={eur(s.stock_value_eur)} />
          <Row label="Cripto" value={eur(s.crypto_value_eur)} />
          <Row label="Màxim històric" value={eur(s.peak_equity_eur)} />
          <Row label="Operacions avui" value={`${s.trades_today} / ${s.max_trades_per_day}`} />
          <Row label="Ordres pendents" value={String(s.pending_orders)} />
        </Card>
      ) : null}

      <Card>
        <H2>Últimes ordres</H2>
        {(orders.data ?? []).length === 0 ? <Muted>Encara no hi ha ordres.</Muted> : null}
        {(orders.data ?? []).map((o) => (
          <Row
            key={o.id}
            label={`${dateTime(o.created_at)} · ${o.side === 'buy' ? 'Compra' : 'Venda'} ${o.symbol}`}
            value={`${num(o.qty)} · ${o.status}`}
            valueColor={o.status === 'filled' ? t.text : t.textSecondary}
          />
        ))}
      </Card>

      <Link href="/tax" asChild>
        <Button title="Fiscalitat" kind="secondary" onPress={() => {}} />
      </Link>
      <Link href="/reviews" asChild>
        <Button title="Autoavaluació setmanal" kind="secondary" onPress={() => {}} />
      </Link>
      <Link href="/backtests" asChild>
        <Button title="Backtesting" kind="secondary" onPress={() => {}} />
      </Link>
    </Screen>
  );
}
