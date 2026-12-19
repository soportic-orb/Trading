import { useLocalSearchParams } from 'expo-router';
import { View } from 'react-native';

import { Badge, Body, Card, ErrorBox, H2, Loading, Muted, Row, Screen } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { ACTION_LABEL, ANALYST_LABEL, SIGNAL_LABEL, dateTime, pct } from '@/lib/format';
import { useApi } from '@/lib/use-api';

export default function DecisionScreen() {
  const t = useTheme();
  const { id } = useLocalSearchParams<{ id: string }>();
  const q = useApi((c) => c.decision(id), [id]);
  const d = q.data;

  if (q.error) {
    return (
      <Screen>
        <ErrorBox message={q.error} onRetry={q.reload} />
      </Screen>
    );
  }
  if (!d) {
    return (
      <Screen>
        <Loading />
      </Screen>
    );
  }

  const signalColor = (s: string) => (s === 'bullish' ? t.positive : s === 'bearish' ? t.negative : t.textSecondary);

  return (
    <Screen refreshing={q.loading} onRefresh={q.reload}>
      <Card>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
          <H2>{d.symbol}</H2>
          <Badge text={ACTION_LABEL[d.action] ?? d.action} color={d.action === 'buy' ? t.positive : d.action === 'sell' ? t.negative : t.textSecondary} />
        </View>
        <Muted>
          {dateTime(d.created_at)} · {d.model ?? 'model desconegut'} · cicle {d.cycle_id}
        </Muted>
        {d.confidence !== null ? <Row label="Confiança" value={`${Math.round(d.confidence * 100)} %`} /> : null}
        {d.size_pct !== null ? <Row label="Pes proposat" value={`${d.size_pct} %`} /> : null}
        {d.stop_loss_pct !== null ? <Row label="Stop-loss" value={pct(-d.stop_loss_pct, 1)} /> : null}
        {d.target_pct !== null ? <Row label="Objectiu" value={pct(d.target_pct, 1)} /> : null}
        {d.horizon_days !== null ? <Row label="Horitzó" value={`${d.horizon_days} dies`} /> : null}
      </Card>

      {d.error ? <ErrorBox message={d.error} /> : null}

      {d.rationale ? (
        <Card>
          <H2>Raonament del decisor</H2>
          <Body>{d.rationale}</Body>
        </Card>
      ) : null}

      <Card style={{ borderColor: d.risk_approved ? t.positive : t.warning }}>
        <H2>Veredicte del mòdul de risc</H2>
        <Badge text={d.risk_approved ? 'Aprovada' : 'No s\'opera'} color={d.risk_approved ? t.positive : t.warning} />
        {d.risk_reasons.map((r, i) => (
          <Body key={i}>• {r}</Body>
        ))}
        {d.order_id ? <Muted>Ordre #{d.order_id}</Muted> : null}
      </Card>

      {Object.entries(d.analysts).map(([name, a]) => (
        <Card key={name}>
          <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
            <H2>{ANALYST_LABEL[name] ?? name}</H2>
            <Badge text={`${SIGNAL_LABEL[a.signal] ?? a.signal} · ${Math.round(a.confidence * 100)} %`} color={signalColor(a.signal)} />
          </View>
          <Body>{a.summary}</Body>
          {a.key_points.length ? <Muted style={{ marginTop: 4 }}>Punts clau</Muted> : null}
          {a.key_points.map((p, i) => (
            <Body key={`k${i}`}>• {p}</Body>
          ))}
          {a.risks.length ? <Muted style={{ marginTop: 4 }}>Riscos</Muted> : null}
          {a.risks.map((p, i) => (
            <Body key={`r${i}`}>• {p}</Body>
          ))}
        </Card>
      ))}
    </Screen>
  );
}
