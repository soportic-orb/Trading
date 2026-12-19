import { useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { Badge, Body, Card, ErrorBox, H2, Muted, NotConfigured, Row, Screen } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { day, eur, num, signedEur } from '@/lib/format';
import { useSettings } from '@/lib/settings';
import type { TaxSection } from '@/lib/types';
import { useApi } from '@/lib/use-api';

function Section({ title, s }: { title: string; s: TaxSection }) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const net = Number(s.net_eur);
  return (
    <Card>
      <H2>{title}</H2>
      <Muted>Renta Web: {s.renta_web_section}</Muted>
      <Row label="Valor de transmissió" value={eur(s.transmission_total_eur)} />
      <Row label="Valor d'adquisició" value={eur(s.acquisition_total_eur)} />
      <Row label="Guanys" value={eur(s.gains_eur)} valueColor={t.positive} />
      <Row label="Pèrdues" value={eur(s.losses_eur)} valueColor={t.negative} />
      <Row label="Saldo net" value={signedEur(s.net_eur)} valueColor={net >= 0 ? t.positive : t.negative} />
      {Number(s.blocked_losses_eur) > 0 ? <Row label="Pèrdues bloquejades (2 mesos)" value={eur(s.blocked_losses_eur)} valueColor={t.warning} /> : null}
      {s.operations.length > 0 ? (
        <Pressable onPress={() => setOpen(!open)}>
          <Text style={{ color: t.accent, fontSize: 15 }}>
            {open ? 'Amaga' : 'Mostra'} les {s.operations.length} operacions
          </Text>
        </Pressable>
      ) : (
        <Muted>Cap operació aquest any.</Muted>
      )}
      {open
        ? s.operations.map((o) => (
            <View key={o.id} style={{ borderTopWidth: 0.5, borderColor: t.border, paddingTop: 6, gap: 2 }}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between' }}>
                <Body>
                  {o.symbol} · {num(o.qty)}
                </Body>
                <Muted>{day(o.date)}</Muted>
              </View>
              <Row label="Transmissió / adquisició" value={`${eur(o.transmission_value_eur)} / ${eur(o.acquisition_value_eur)}`} />
              <Row label="Computable" value={signedEur(o.computable_eur)} valueColor={Number(o.computable_eur) >= 0 ? t.positive : t.negative} />
              {Number(o.blocked_loss_eur) > 0 ? <Badge text={`Pèrdua bloquejada ${eur(o.blocked_loss_eur)}`} color={t.warning} /> : null}
              {Number(o.released_loss_eur) > 0 ? <Badge text={`Pèrdua alliberada ${eur(o.released_loss_eur)}`} color={t.accent} /> : null}
              {o.wash_warning ? <Badge text="Avís: recompra propera" color={t.warning} /> : null}
            </View>
          ))
        : null}
    </Card>
  );
}

export default function TaxScreen() {
  const t = useTheme();
  const { client, loaded } = useSettings();
  const thisYear = new Date().getFullYear();
  const years = [thisYear, thisYear - 1, thisYear - 2, thisYear - 3];
  const [year, setYear] = useState(thisYear);
  const q = useApi((c) => c.tax(year), [year]);

  if (loaded && !client) {
    return (
      <Screen title="Fiscalitat">
        <NotConfigured />
      </Screen>
    );
  }
  const r = q.data;

  return (
    <Screen title="Fiscalitat" refreshing={q.loading} onRefresh={q.reload}>
      <View style={{ flexDirection: 'row', gap: 6 }}>
        {years.map((y) => (
          <Pressable
            key={y}
            onPress={() => setYear(y)}
            style={{ flex: 1, padding: 8, borderRadius: 8, alignItems: 'center', backgroundColor: y === year ? t.accent : t.card }}>
            <Text style={{ color: y === year ? '#FFFFFF' : t.text, fontWeight: '600' }}>{y}</Text>
          </Pressable>
        ))}
      </View>
      {q.error ? <ErrorBox message={q.error} onRetry={q.reload} /> : null}

      {r ? (
        <>
          <Card style={{ borderColor: t.warning }}>
            <Muted>{r.disclaimer}</Muted>
          </Card>

          <Card>
            <H2>Resum {r.year}</H2>
            <Row label="Saldo net de l'any" value={signedEur(r.summary.net_gains_losses_eur)} />
            <Row label="Pèrdues d'anys anteriors pendents" value={eur(r.summary.pending_losses_previous_years_eur)} />
            <Row label="Compensat" value={eur(r.summary.compensated_eur)} />
            <Row label="Base de l'estalvi (estimació)" value={eur(r.summary.savings_base_estimate_eur)} />
            <Row label="Impost estimat" value={eur(r.summary.tax_estimate_eur)} valueColor={t.text} />
            {Number(r.summary.losses_to_carry_forward_eur) > 0 ? (
              <Row label="Pèrdues a compensar (4 anys)" value={eur(r.summary.losses_to_carry_forward_eur)} valueColor={t.warning} />
            ) : null}
            {r.summary.notes.map((n, i) => (
              <Muted key={i}>• {n}</Muted>
            ))}
          </Card>

          {r.warnings.length ? (
            <Card style={{ borderColor: t.warning }}>
              <H2>Avisos</H2>
              {r.warnings.map((w, i) => (
                <Body key={i}>• {w}</Body>
              ))}
            </Card>
          ) : null}

          <Section title="Accions i ETF" s={r.stocks} />
          <Section title="Monedes virtuals" s={r.crypto} />

          <Card>
            <H2>Béns a l&apos;estranger a 31/12</H2>
            <Row label="Broker de valors" value={eur(r.foreign_assets.stock_broker_value_eur)} />
            <Row label="Cripto" value={eur(r.foreign_assets.crypto_value_eur)} />
            <Row label="Model 720" value={r.foreign_assets.model_720_alert ? 'Revisa-ho' : 'Per sota de 50.000 €'} valueColor={r.foreign_assets.model_720_alert ? t.warning : t.textSecondary} />
            <Row label="Model 721" value={r.foreign_assets.model_721_alert ? 'Revisa-ho' : 'Per sota de 50.000 €'} valueColor={r.foreign_assets.model_721_alert ? t.warning : t.textSecondary} />
          </Card>

          <Card>
            <H2>Com declarar-ho</H2>
            {r.filing_guide.map((g, i) => (
              <Body key={i}>
                {i + 1}. {g}
              </Body>
            ))}
          </Card>
        </>
      ) : null}
    </Screen>
  );
}
