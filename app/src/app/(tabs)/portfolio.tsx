import { Link } from 'expo-router';
import { View } from 'react-native';

import { Badge, Button, Card, ErrorBox, H2, Muted, NotConfigured, Row, Screen } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { day, eur, num, pct, signedEur } from '@/lib/format';
import { useSettings } from '@/lib/settings';
import { useApi } from '@/lib/use-api';

const CLASS_LABEL = { stock: 'Acció', etf: 'ETF', crypto: 'Cripto' } as const;

export default function PortfolioScreen() {
  const t = useTheme();
  const { client, loaded } = useSettings();
  const pf = useApi((c) => c.portfolio());

  if (loaded && !client) {
    return (
      <Screen title="Cartera">
        <NotConfigured />
      </Screen>
    );
  }

  const positions = pf.data?.positions ?? [];
  const total = positions.reduce((acc, p) => acc + Number(p.value_eur), 0);
  const pnl = positions.reduce((acc, p) => acc + Number(p.pnl_eur), 0);

  return (
    <Screen title="Cartera" refreshing={pf.loading} onRefresh={pf.reload}>
      {pf.error ? <ErrorBox message={pf.error} onRetry={pf.reload} /> : null}

      {pf.data ? (
        <Card>
          <Row label="Valor de les posicions" value={eur(total)} />
          <Row label="P&L latent" value={signedEur(pnl)} valueColor={pnl >= 0 ? t.positive : t.negative} />
          {pf.data.cash.map((c) => (
            <Row key={c.broker} label={`Efectiu (${c.broker})`} value={eur(c.cash_eur)} />
          ))}
        </Card>
      ) : null}

      {pf.data && positions.length === 0 ? (
        <Card>
          <Muted>No hi ha posicions obertes.</Muted>
        </Card>
      ) : null}

      {positions.map((p) => {
        const up = Number(p.pnl_eur) >= 0;
        return (
          <Card key={p.symbol}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
              <H2>{p.symbol}</H2>
              <Badge text={CLASS_LABEL[p.asset_class]} color={t.textSecondary} />
            </View>
            <Row label="Quantitat" value={num(p.qty)} />
            <Row label={`Últim preu (${p.currency})`} value={num(p.last_price)} />
            <Row label="Valor" value={eur(p.value_eur)} />
            <Row label="Cost" value={eur(p.cost_eur)} />
            <Row label="P&L" value={`${signedEur(p.pnl_eur)} (${pct(p.pnl_pct)})`} valueColor={up ? t.positive : t.negative} />
            <Row label="Stop-loss" value={num(p.stop_price)} valueColor={t.negative} />
            <Row label="Objectiu" value={num(p.target_price)} valueColor={t.positive} />
            <Muted>Oberta el {day(p.opened_at)}</Muted>
          </Card>
        );
      })}
      <Link href="/tax" asChild>
        <Button title="Informe fiscal" kind="secondary" onPress={() => {}} />
      </Link>
    </Screen>
  );
}
