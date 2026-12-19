import { Link } from 'expo-router';
import { useState } from 'react';
import { Alert, Pressable, Text, TextInput, View } from 'react-native';

import { Badge, Body, Button, Card, ErrorBox, H2, Muted, Row, Screen } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { ApiError } from '@/lib/api';
import { day, isoDate, pct } from '@/lib/format';
import { useSettings } from '@/lib/settings';
import { useApi } from '@/lib/use-api';

export default function BacktestsScreen() {
  const t = useTheme();
  const { client } = useSettings();
  const list = useApi((c) => c.backtests());
  const universe = useApi((c) => c.universe());
  const [strategy, setStrategy] = useState<'agents' | 'sma'>('sma');
  const [start, setStart] = useState(() => isoDate(new Date(Date.now() - 2 * 365 * 86400_000)));
  const [end, setEnd] = useState(() => isoDate(new Date()));
  const [step, setStep] = useState('7');
  const [busy, setBusy] = useState(false);

  const assets = (universe.data ?? []).filter((a) => a.enabled).map(({ symbol, asset_class }) => ({ symbol, asset_class }));

  const launch = async () => {
    if (!client) return;
    const body = {
      assets,
      start,
      end,
      step_days: Math.max(1, Number(step) || 7),
      strategy,
      initial_cash_eur: 10000,
      confirm: false,
    };
    setBusy(true);
    try {
      try {
        await client.startBacktest(body);
      } catch (e) {
        if (!(e instanceof ApiError) || e.status !== 409) throw e;
        const calls = (e.detail as { estimated_llm_calls?: number } | null)?.estimated_llm_calls ?? 0;
        const ok = await new Promise<boolean>((resolve) =>
          Alert.alert(
            'Cost d\'API',
            `Aquest backtest farà unes ${calls} crides a Claude (cost real a la teva factura d'Anthropic). Vols continuar?`,
            [
              { text: 'Cancel·la', style: 'cancel', onPress: () => resolve(false) },
              { text: 'Continua', onPress: () => resolve(true) },
            ],
          ),
        );
        if (!ok) return;
        await client.startBacktest({ ...body, confirm: true });
      }
      list.reload();
    } catch (e) {
      Alert.alert('Error', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const input = { backgroundColor: t.background, color: t.text, borderRadius: 8, padding: 8, fontSize: 15, minWidth: 120, textAlign: 'right' as const };

  return (
    <Screen refreshing={list.loading} onRefresh={list.reload}>
      <Card>
        <H2>Nou backtest</H2>
        <Muted>
          Reprodueix l&apos;estratègia amb dades històriques i la compara amb comprar i mantenir l&apos;S&amp;P 500. Els resultats se
          separen abans i després del tall de coneixement del model: només el tram posterior és realment fora de mostra.
        </Muted>
        <View style={{ flexDirection: 'row', gap: 6 }}>
          {(['sma', 'agents'] as const).map((s) => (
            <Pressable
              key={s}
              onPress={() => setStrategy(s)}
              style={{ flex: 1, padding: 8, borderRadius: 8, alignItems: 'center', backgroundColor: strategy === s ? t.accent : t.background }}>
              <Text style={{ color: strategy === s ? '#FFFFFF' : t.text }}>{s === 'sma' ? 'Referència (SMA)' : 'Agents de Claude'}</Text>
            </Pressable>
          ))}
        </View>
        <Row label="Inici (AAAA-MM-DD)" value={<TextInput value={start} onChangeText={setStart} style={input} />} />
        <Row label="Final (AAAA-MM-DD)" value={<TextInput value={end} onChangeText={setEnd} style={input} />} />
        <Row label="Dies entre decisions" value={<TextInput value={step} onChangeText={setStep} keyboardType="number-pad" style={input} />} />
        <Muted>Actius: {assets.map((a) => a.symbol).join(', ') || '—'} (univers actiu)</Muted>
        <Button title="Llança el backtest" onPress={launch} busy={busy} disabled={assets.length === 0} />
      </Card>

      {list.error ? <ErrorBox message={list.error} onRetry={list.reload} /> : null}
      {(list.data ?? []).map((b) => (
        <Link key={b.id} href={{ pathname: '/backtests/[id]', params: { id: String(b.id) } }} asChild>
          <Pressable>
            <Card>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
                <H2>#{b.id} · {b.strategy === 'agents' ? 'Agents' : 'SMA'}</H2>
                <Badge
                  text={b.status === 'running' ? `${Math.round(b.progress * 100)} %` : b.status === 'done' ? 'Fet' : 'Error'}
                  color={b.status === 'done' ? t.positive : b.status === 'error' ? t.negative : t.warning}
                />
              </View>
              <Muted>
                {day(b.start)} – {day(b.end)} · {b.assets.join(', ')}
              </Muted>
              {b.status === 'done' ? (
                <Body>
                  Estratègia {pct(b.strategy_return_pct)} · S&amp;P 500 {pct(b.benchmark_return_pct)}
                </Body>
              ) : null}
              {b.error ? <Muted style={{ color: t.negative }}>{b.error}</Muted> : null}
            </Card>
          </Pressable>
        </Link>
      ))}
    </Screen>
  );
}
