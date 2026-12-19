import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { Badge, Body, Button, Card, ErrorBox, H2, Loading, Muted, Row, Screen } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { ApiError } from '@/lib/api';
import { authenticate } from '@/lib/auth';
import { PROPOSAL_STATUS_LABEL, day, pct } from '@/lib/format';
import { confirmAsync, limitLabel } from '@/lib/limits';
import { useSettings } from '@/lib/settings';
import type { ChangeProposal } from '@/lib/types';
import { useApi } from '@/lib/use-api';

const CLASS_LABEL: Record<string, string> = { stock: 'acció', etf: 'ETF', crypto: 'cripto' };

function value(v: number | boolean | undefined): string {
  if (v === undefined) return '—';
  if (typeof v === 'boolean') return v ? 'sí' : 'no';
  return String(v).replace('.', ',');
}

function describe(p: ChangeProposal): string {
  if (p.kind === 'risk_limit') {
    return `${limitLabel(p.payload.field ?? '')}: ${value(p.payload.old_value)} → ${value(p.payload.new_value)}`;
  }
  if (p.kind === 'universe') {
    const verb = p.payload.enabled === false ? 'Desactiva' : 'Afegeix o activa';
    return `${verb} ${p.payload.symbol} (${CLASS_LABEL[p.payload.asset_class ?? ''] ?? p.payload.asset_class})`;
  }
  return `«${p.payload.text}»`;
}

const KIND_LABEL: Record<string, string> = { risk_limit: 'Límit de risc', universe: 'Univers', lesson: 'Lliçó' };

export default function ReviewScreen() {
  const t = useTheme();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { client } = useSettings();
  const q = useApi((c) => c.review(id), [id]);
  const [busy, setBusy] = useState<string | null>(null);

  const act = async (key: string, fn: () => Promise<unknown>) => {
    setBusy(key);
    try {
      await fn();
      q.reload();
    } catch (e) {
      Alert.alert('Error', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const approve = (p: ChangeProposal) =>
    act(`a${p.id}`, async () => {
      if (!client) return;
      try {
        await client.approveProposal(p.id, false);
      } catch (e) {
        if (!(e instanceof ApiError) || e.status !== 409) throw e;
        const loosened = (e.detail as { loosened?: string[] } | null)?.loosened ?? [];
        const names = loosened.map(limitLabel).join(', ');
        if (!(await confirmAsync('Afluixar límits', `Aquesta proposta fa més permissiu: ${names}. Cal confirmar-ho amb Face ID.`, 'Confirma'))) return;
        if (!(await authenticate('Confirma que afluixes els límits de risc'))) return;
        await client.approveProposal(p.id, true);
      }
    });

  if (q.error) {
    return (
      <Screen>
        <ErrorBox message={q.error} onRetry={q.reload} />
      </Screen>
    );
  }
  const r = q.data;
  if (!r) {
    return (
      <Screen>
        <Loading />
      </Screen>
    );
  }

  const statusColor = (st: string) =>
    st === 'pending' ? t.warning : st === 'approved' ? t.positive : st === 'invalid' ? t.negative : t.textSecondary;

  return (
    <Screen refreshing={q.loading} onRefresh={q.reload}>
      <Card>
        <H2>
          {day(r.period_start)} – {day(r.period_end)}
        </H2>
        {r.model ? <Muted>{r.model}</Muted> : null}
        {r.error ? <Muted style={{ color: t.negative }}>{r.error}</Muted> : null}
        {r.summary ? <Body>{r.summary}</Body> : null}
      </Card>

      {(r.details.went_well ?? []).length > 0 ? (
        <Card>
          <H2>Què ha anat bé</H2>
          {(r.details.went_well ?? []).map((x, i) => (
            <Body key={i}>• {x}</Body>
          ))}
        </Card>
      ) : null}
      {(r.details.went_wrong ?? []).length > 0 ? (
        <Card>
          <H2>Què cal millorar</H2>
          {(r.details.went_wrong ?? []).map((x, i) => (
            <Body key={i}>• {x}</Body>
          ))}
        </Card>
      ) : null}

      <H2>Propostes</H2>
      {r.proposals.length === 0 ? <Muted>Cap proposta de canvi aquesta setmana.</Muted> : null}
      {r.proposals.map((p) => (
        <Card key={p.id} style={p.payload.loosens && p.status === 'pending' ? { borderColor: t.warning } : undefined}>
          <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
            <Muted>{KIND_LABEL[p.kind] ?? p.kind}</Muted>
            <Badge text={PROPOSAL_STATUS_LABEL[p.status] ?? p.status} color={statusColor(p.status)} />
          </View>
          <Body>{describe(p)}</Body>
          {p.payload.loosens ? <Muted style={{ color: t.warning }}>Afluixa un límit: demanarà Face ID.</Muted> : null}
          <Muted>{p.rationale}</Muted>
          {p.status_note ? <Muted style={{ color: t.negative }}>{p.status_note}</Muted> : null}
          {p.status === 'pending' ? (
            <View style={{ flexDirection: 'row', gap: 8 }}>
              <View style={{ flex: 1 }}>
                <Button title="Rebutja" kind="secondary" busy={busy === `r${p.id}`} onPress={() => act(`r${p.id}`, () => client!.rejectProposal(p.id))} />
              </View>
              <View style={{ flex: 1 }}>
                <Button title="Aprova" busy={busy === `a${p.id}`} onPress={() => approve(p)} />
              </View>
            </View>
          ) : null}
          {p.kind === 'lesson' && p.status === 'approved' ? (
            <Button title="Retira la lliçó" kind="secondary" busy={busy === `v${p.id}`} onPress={() => act(`v${p.id}`, () => client!.revokeProposal(p.id))} />
          ) : null}
        </Card>
      ))}

      <Card>
        <H2>Dades de la setmana</H2>
        <Row label="Decisions" value={String((r.stats.decisions as { total?: number } | undefined)?.total ?? '—')} />
        <Row label="Operacions executades" value={String((r.stats.operacions_executades as { total?: number } | undefined)?.total ?? '—')} />
        <Row label="Rendiment" value={pct((r.stats.patrimoni as { rendiment_pct?: number | null } | undefined)?.rendiment_pct)} />
        <Row label="S&P 500" value={pct(r.stats.sp500_rendiment_pct as number | null | undefined)} />
      </Card>
    </Screen>
  );
}

