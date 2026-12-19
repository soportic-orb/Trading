import { Link } from 'expo-router';
import { useState } from 'react';
import { Pressable, Text, TextInput, View } from 'react-native';

import { Badge, Button, Card, ErrorBox, H2, Muted, NotConfigured, Screen } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { ACTION_LABEL, dateTime } from '@/lib/format';
import { useSettings } from '@/lib/settings';
import type { DecisionRow } from '@/lib/types';
import { useApi } from '@/lib/use-api';

const PAGE = 30;

export default function JournalScreen() {
  const t = useTheme();
  const { client, loaded } = useSettings();
  const [symbol, setSymbol] = useState('');
  const [filter, setFilter] = useState('');
  const [more, setMore] = useState<DecisionRow[]>([]);
  const [exhausted, setExhausted] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const list = useApi(
    async (c) => {
      const rows = await c.decisions({ limit: PAGE, symbol: filter || undefined });
      setMore([]);
      setExhausted(rows.length < PAGE);
      return rows;
    },
    [filter],
  );

  if (loaded && !client) {
    return (
      <Screen title="Diari">
        <NotConfigured />
      </Screen>
    );
  }

  const rows = [...(list.data ?? []), ...more];

  const loadMore = async () => {
    if (!client || rows.length === 0) return;
    setLoadingMore(true);
    try {
      const next = await client.decisions({ limit: PAGE, symbol: filter || undefined, before_id: rows[rows.length - 1].id });
      setMore((m) => [...m, ...next]);
      setExhausted(next.length < PAGE);
    } finally {
      setLoadingMore(false);
    }
  };

  const actionColor = (a: string) => (a === 'buy' ? t.positive : a === 'sell' ? t.negative : t.textSecondary);

  return (
    <Screen title="Diari" refreshing={list.loading} onRefresh={list.reload}>
      <TextInput
        value={symbol}
        onChangeText={setSymbol}
        onSubmitEditing={() => setFilter(symbol.trim().toUpperCase())}
        placeholder="Filtra per símbol (p. ex. AAPL) i prem Intro"
        placeholderTextColor={t.textSecondary}
        autoCapitalize="characters"
        autoCorrect={false}
        returnKeyType="search"
        clearButtonMode="while-editing"
        style={{ backgroundColor: t.card, color: t.text, borderRadius: 10, padding: 12, fontSize: 15 }}
      />
      {list.error ? <ErrorBox message={list.error} onRetry={list.reload} /> : null}
      {list.data && rows.length === 0 ? (
        <Card>
          <Muted>Encara no hi ha decisions.</Muted>
        </Card>
      ) : null}

      {rows.map((d) => (
        <Link key={d.id} href={{ pathname: '/decision/[id]', params: { id: String(d.id) } }} asChild>
          <Pressable>
            <Card>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
                <H2>{d.symbol}</H2>
                <Muted>{dateTime(d.created_at)}</Muted>
              </View>
              <View style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
                <Badge text={ACTION_LABEL[d.action] ?? d.action} color={actionColor(d.action)} />
                {d.confidence !== null ? <Badge text={`Confiança ${Math.round(d.confidence * 100)} %`} color={t.textSecondary} /> : null}
                {d.action === 'buy' || d.action === 'sell' ? (
                  <Badge text={d.risk_approved ? 'Risc: aprovada' : 'Risc: rebutjada'} color={d.risk_approved ? t.positive : t.warning} />
                ) : null}
              </View>
              <Text style={{ color: t.text, fontSize: 14, lineHeight: 20 }} numberOfLines={3}>
                {d.error ?? d.rationale ?? d.risk_reasons.join(' ')}
              </Text>
            </Card>
          </Pressable>
        </Link>
      ))}

      {rows.length > 0 && !exhausted ? <Button title="Carrega'n més" kind="secondary" onPress={loadMore} busy={loadingMore} /> : null}
    </Screen>
  );
}
