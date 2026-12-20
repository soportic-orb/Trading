import { Link } from 'expo-router';
import { useState } from 'react';
import { Alert, Pressable, View } from 'react-native';

import { Badge, Body, Button, Card, ErrorBox, H2, Muted, Screen } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { day } from '@/lib/format';
import { confirmAsync } from '@/lib/limits';
import { useSettings } from '@/lib/settings';
import { useApi } from '@/lib/use-api';

export default function ReviewsScreen() {
  const t = useTheme();
  const { client } = useSettings();
  const list = useApi((c) => c.reviews());
  const [busy, setBusy] = useState(false);

  const runNow = async () => {
    if (!client) return;
    if (!(await confirmAsync('Autoavaluació', 'Es farà una crida a Claude per revisar els darrers 7 dies.', 'Genera'))) return;
    setBusy(true);
    try {
      await client.runReview();
      Alert.alert('Autoavaluació en marxa', 'Estira per actualitzar d\'aquí a un minut.');
    } catch (e) {
      Alert.alert('Error', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Screen refreshing={list.loading} onRefresh={list.reload}>
      <Card>
        <H2>Autoavaluació setmanal</H2>
        <Muted>
          Cada dissabte Claude revisa les decisions, operacions i rendiment de la setmana i proposa canvis de límits, de
          l&apos;univers d&apos;actius o lliçons per al decisor. Res s&apos;aplica sense la teva aprovació, i afluixar un límit
          demana Face ID.
        </Muted>
        <Button title="Genera-la ara" kind="secondary" onPress={runNow} busy={busy} />
      </Card>

      {list.error ? <ErrorBox message={list.error} onRetry={list.reload} /> : null}
      {list.data && list.data.length === 0 ? <Muted>Encara no hi ha cap autoavaluació.</Muted> : null}
      {(list.data ?? []).map((r) => (
        <Link key={r.id} href={{ pathname: '/reviews/[id]', params: { id: String(r.id) } }} asChild>
          <Pressable>
            <Card>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
                <H2>
                  {day(r.period_start)} – {day(r.period_end)}
                </H2>
                {r.error ? (
                  <Badge text="Error" color={t.negative} />
                ) : r.pending_proposals > 0 ? (
                  <Badge text={`${r.pending_proposals} pendents`} color={t.warning} />
                ) : (
                  <Badge text={`${r.proposals} propostes`} color={t.textSecondary} />
                )}
              </View>
              {r.summary ? <Body>{r.summary}</Body> : null}
              {r.error ? <Muted style={{ color: t.negative }}>{r.error}</Muted> : null}
            </Card>
          </Pressable>
        </Link>
      ))}
    </Screen>
  );
}
