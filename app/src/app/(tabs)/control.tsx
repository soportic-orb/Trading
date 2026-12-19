import { Link } from 'expo-router';
import { useState } from 'react';
import { Alert, Pressable, Switch, Text, TextInput, View } from 'react-native';

import { Badge, Body, Button, Card, ErrorBox, H2, Muted, NotConfigured, Screen } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { ApiError } from '@/lib/api';
import { authenticate } from '@/lib/auth';
import { RECONCILIATION_LABEL, STATUS_LABEL, dateTime } from '@/lib/format';
import { useSettings } from '@/lib/settings';
import type { AssetClass, Reconciliation, RiskLimits, UniverseAsset } from '@/lib/types';
import { LIMIT_FIELDS, confirmAsync, limitLabel } from '@/lib/limits';
import { useApi } from '@/lib/use-api';

const CLASSES: { value: AssetClass; label: string }[] = [
  { value: 'stock', label: 'Acció' },
  { value: 'etf', label: 'ETF' },
  { value: 'crypto', label: 'Cripto' },
];

export default function ControlScreen() {
  const t = useTheme();
  const { client, loaded } = useSettings();
  const status = useApi((c) => c.status());
  const limitsQ = useApi((c) => c.riskLimits());
  const universeQ = useApi((c) => c.universe());
  const recsQ = useApi((c) => c.reconciliations(10));
  const [busy, setBusy] = useState<string | null>(null);
  const [limits, setLimits] = useState<Record<string, string>>({});
  const [washSale, setWashSale] = useState(true);
  const [universe, setUniverse] = useState<UniverseAsset[]>([]);
  const [newSymbol, setNewSymbol] = useState('');
  const [newClass, setNewClass] = useState<AssetClass>('stock');

  // Sincronitza els formularis quan arriben dades noves del servidor (sense efectes).
  const [limitsSrc, setLimitsSrc] = useState<RiskLimits | null>(null);
  if (limitsQ.data && limitsQ.data !== limitsSrc) {
    setLimitsSrc(limitsQ.data);
    setLimits(Object.fromEntries(LIMIT_FIELDS.map((f) => [f.key, String(limitsQ.data![f.key])])));
    setWashSale(limitsQ.data.avoid_wash_sale);
  }
  const [universeSrc, setUniverseSrc] = useState<UniverseAsset[] | null>(null);
  if (universeQ.data && universeQ.data !== universeSrc) {
    setUniverseSrc(universeQ.data);
    setUniverse(universeQ.data);
  }

  if (loaded && !client) {
    return (
      <Screen title="Control">
        <NotConfigured />
      </Screen>
    );
  }
  if (!client) return <Screen title="Control">{null}</Screen>;

  const run = async (key: string, fn: () => Promise<unknown>, done?: string) => {
    setBusy(key);
    try {
      await fn();
      if (done) Alert.alert(done);
      status.reload();
    } catch (e) {
      Alert.alert('Error', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const kill = async () => {
    if (!(await confirmAsync('Aturada d\'emergència', 'S\'aturarà el bot, es cancel·laran les ordres pendents i es vendran TOTES les posicions.', 'Continua', true))) return;
    if (!(await confirmAsync('Confirmació final', 'Segur? Aquesta acció no es pot desfer.', 'Atura i ven tot', true))) return;
    if (!(await authenticate('Confirma l\'aturada d\'emergència'))) return;
    await run('kill', async () => {
      const r = await client.kill();
      Alert.alert('Bot aturat', `${r.sell_orders.length} ordres de venda enviades.${r.errors.length ? `\nErrors: ${r.errors.join(', ')}` : ''}`);
    });
  };

  const saveLimits = async () => {
    const parsed: Partial<RiskLimits> = { avoid_wash_sale: washSale };
    for (const f of LIMIT_FIELDS) {
      const n = Number(String(limits[f.key] ?? '').replace(',', '.'));
      if (!Number.isFinite(n)) {
        Alert.alert('Valor no vàlid', f.label);
        return;
      }
      (parsed as Record<string, number | boolean>)[f.key] = f.key === 'max_trades_per_day' ? Math.round(n) : n;
    }
    const body = parsed as RiskLimits;
    setBusy('limits');
    try {
      try {
        await client.putRiskLimits(body, false);
        Alert.alert('Límits desats');
      } catch (e) {
        if (!(e instanceof ApiError) || e.status !== 409) throw e;
        const loosened = (e.detail as { loosened?: string[] } | null)?.loosened ?? [];
        const names = loosened.map(limitLabel).join(', ');
        if (!(await confirmAsync('Afluixar límits', `Estàs fent més permissius: ${names}. Cal confirmar-ho amb Face ID.`, 'Confirma'))) return;
        if (!(await authenticate('Confirma que afluixes els límits de risc'))) return;
        await client.putRiskLimits(body, true);
        Alert.alert('Límits desats');
      }
      limitsQ.reload();
    } catch (e) {
      Alert.alert('Error', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const addAsset = () => {
    const sym = newSymbol.trim().toUpperCase();
    if (!sym) return;
    if (newClass === 'crypto' && !sym.includes('/')) {
      Alert.alert('Format', 'Els parells cripto han de ser BASE/QUOTE, p. ex. BTC/EUR.');
      return;
    }
    if (universe.some((a) => a.symbol === sym)) return;
    setUniverse([...universe, { symbol: sym, asset_class: newClass, enabled: true, name: null }]);
    setNewSymbol('');
  };

  const reconcileNow = async () => {
    setBusy('reconcile');
    try {
      const res = await client.reconcile();
      const msg = res.length
        ? res.map((r) => `${r.broker}: ${RECONCILIATION_LABEL[r.status]}`).join('\n')
        : 'No hi ha brokers reals per conciliar (mode paper amb broker simulat).';
      Alert.alert('Conciliació', msg);
      recsQ.reload();
      status.reload();
    } catch (e) {
      Alert.alert('Error', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  // Última conciliació de cada broker.
  const latestRecs: Reconciliation[] = [];
  for (const r of recsQ.data ?? []) {
    if (!latestRecs.some((x) => x.broker === r.broker)) latestRecs.push(r);
  }
  const recColor = (st: string) => (st === 'ok' ? t.positive : st === 'warning' ? t.warning : t.negative);

  const s = status.data;
  const input = { backgroundColor: t.background, color: t.text, borderRadius: 8, padding: 8, minWidth: 80, textAlign: 'right' as const, fontSize: 15 };

  return (
    <Screen title="Control" refreshing={status.loading} onRefresh={() => (status.reload(), limitsQ.reload(), universeQ.reload(), recsQ.reload())}>
      {status.error ? <ErrorBox message={status.error} onRetry={status.reload} /> : null}

      <Card>
        <H2>Bot</H2>
        {s ? <Badge text={STATUS_LABEL[s.status] ?? s.status} color={s.status === 'running' ? t.positive : s.status === 'paused' ? t.warning : t.negative} /> : null}
        {s?.reason ? <Muted>{s.reason}</Muted> : null}
        {s?.status === 'running' ? (
          <Button title="Pausa" kind="secondary" busy={busy === 'pause'} onPress={() => run('pause', client.pause)} />
        ) : (
          <Button
            title="Reprèn"
            busy={busy === 'resume'}
            onPress={async () => {
              if (await authenticate('Confirma que reprens el bot')) run('resume', client.resume);
            }}
          />
        )}
        <View style={{ flexDirection: 'row', gap: 8 }}>
          <View style={{ flex: 1 }}>
            <Button title="Cicle accions" kind="secondary" busy={busy === 'cs'} onPress={() => run('cs', () => client.cycle('stock'), 'Cicle d\'accions iniciat')} />
          </View>
          <View style={{ flex: 1 }}>
            <Button title="Cicle cripto" kind="secondary" busy={busy === 'cc'} onPress={() => run('cc', () => client.cycle('crypto'), 'Cicle de cripto iniciat')} />
          </View>
        </View>
      </Card>

      <Card>
        <H2>Conciliació amb els brokers</H2>
        <Muted>
          Cada nit es compara la cartera del bot amb el compte real d&apos;IBKR i Kraken. Si falten posicions o efectiu, o hi
          ha saldos negatius, el bot es posa en pausa (els stops continuen actius).
        </Muted>
        {latestRecs.length === 0 ? <Muted>Encara no hi ha cap conciliació.</Muted> : null}
        {latestRecs.map((r) => (
          <View key={r.id} style={{ gap: 4 }}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
              <Body>
                {r.broker} <Text style={{ color: t.textSecondary }}>· {dateTime(r.created_at)}</Text>
              </Body>
              <Badge text={RECONCILIATION_LABEL[r.status] ?? r.status} color={recColor(r.status)} />
            </View>
            {r.issues.map((i, idx) => (
              <Muted key={idx} style={{ color: i.severity === 'warning' ? t.textSecondary : t.negative }}>
                • {i.message}
              </Muted>
            ))}
          </View>
        ))}
        <Button title="Concilia ara" kind="secondary" busy={busy === 'reconcile'} onPress={reconcileNow} />
      </Card>

      <Card style={{ borderColor: t.negative }}>
        <H2>Aturada d&apos;emergència</H2>
        <Muted>Atura el bot, cancel·la les ordres pendents i ven totes les posicions amb ordres limitades. Demana doble confirmació i Face ID.</Muted>
        <Button title="ATURA I VEN TOT" kind="danger" busy={busy === 'kill'} onPress={kill} />
      </Card>

      <Card>
        <H2>Límits de risc</H2>
        <Muted>Endurir és immediat; afluixar demana Face ID.</Muted>
        {limitsQ.error ? <Muted>{limitsQ.error}</Muted> : null}
        {LIMIT_FIELDS.map((f) => (
          <View key={f.key} style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
            <Body>
              {f.label} {f.unit ? <Text style={{ color: t.textSecondary }}>({f.unit})</Text> : null}
            </Body>
            <TextInput
              value={limits[f.key] ?? ''}
              onChangeText={(v) => setLimits({ ...limits, [f.key]: v })}
              keyboardType="decimal-pad"
              style={input}
            />
          </View>
        ))}
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
          <Body>Evitar recompres que bloquegin pèrdues</Body>
          <Switch value={washSale} onValueChange={setWashSale} />
        </View>
        <Button title="Desa els límits" busy={busy === 'limits'} onPress={saveLimits} disabled={!limitsQ.data} />
      </Card>

      <Card>
        <H2>Univers d&apos;actius</H2>
        {universe.map((a, i) => (
          <View key={a.symbol} style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <View style={{ flex: 1 }}>
              <Body>{a.symbol}</Body>
              <Muted>{CLASSES.find((c) => c.value === a.asset_class)?.label}{a.name ? ` · ${a.name}` : ''}</Muted>
            </View>
            <Switch value={a.enabled} onValueChange={(v) => setUniverse(universe.map((x, j) => (j === i ? { ...x, enabled: v } : x)))} />
            <Pressable onPress={() => setUniverse(universe.filter((_, j) => j !== i))} hitSlop={8} accessibilityLabel={`Elimina ${a.symbol}`}>
              <Text style={{ color: t.negative, fontSize: 14 }}>Treu</Text>
            </Pressable>
          </View>
        ))}
        <View style={{ flexDirection: 'row', gap: 8, alignItems: 'center' }}>
          <TextInput
            value={newSymbol}
            onChangeText={setNewSymbol}
            placeholder="Símbol (AAPL, BTC/EUR)"
            placeholderTextColor={t.textSecondary}
            autoCapitalize="characters"
            autoCorrect={false}
            style={[input, { flex: 1, textAlign: 'left' }]}
          />
          <Button title="Afegeix" kind="secondary" onPress={addAsset} />
        </View>
        <View style={{ flexDirection: 'row', gap: 6 }}>
          {CLASSES.map((c) => (
            <Pressable
              key={c.value}
              onPress={() => setNewClass(c.value)}
              style={{ flex: 1, padding: 8, borderRadius: 8, alignItems: 'center', backgroundColor: newClass === c.value ? t.accent : t.background }}>
              <Text style={{ color: newClass === c.value ? '#FFFFFF' : t.text }}>{c.label}</Text>
            </Pressable>
          ))}
        </View>
        <Button
          title="Desa l'univers"
          busy={busy === 'universe'}
          onPress={() =>
            run('universe', async () => {
              await client.putUniverse(universe.map(({ symbol, asset_class, enabled, name }) => ({ symbol, asset_class, enabled, name })));
              universeQ.reload();
            }, 'Univers desat')
          }
        />
      </Card>

      <Link href="/backtests" asChild>
        <Button title="Backtesting" kind="secondary" onPress={() => {}} />
      </Link>
    </Screen>
  );
}
