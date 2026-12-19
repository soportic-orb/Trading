import { useState } from 'react';
import { Alert, TextInput } from 'react-native';

import { Body, Button, Card, H2, Muted, Screen } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { ApiClient } from '@/lib/api';
import { registerForPush } from '@/lib/notifications';
import { normalizeUrl, useSettings } from '@/lib/settings';

export default function SettingsScreen() {
  const t = useTheme();
  const { serverUrl, token, save, clear, client } = useSettings();
  const [url, setUrl] = useState(serverUrl);
  const [tok, setTok] = useState(token);
  const [busy, setBusy] = useState<string | null>(null);

  const [src, setSrc] = useState({ serverUrl, token });
  if (src.serverUrl !== serverUrl || src.token !== token) {
    setSrc({ serverUrl, token });
    setUrl(serverUrl);
    setTok(token);
  }

  const input = { backgroundColor: t.background, color: t.text, borderRadius: 8, padding: 12, fontSize: 15 };

  const test = async () => {
    setBusy('test');
    try {
      const c = new ApiClient(normalizeUrl(url), tok.trim());
      await c.health();
      const s = await c.status();
      Alert.alert('Connexió correcta', `Bot ${s.status}, mode ${s.mode}.`);
    } catch (e) {
      Alert.alert('No funciona', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const onSave = async () => {
    if (!/^https?:\/\//.test(url.trim())) {
      Alert.alert('URL no vàlida', 'Ha de començar per https:// (o http://).');
      return;
    }
    if (tok.trim().length < 16) {
      Alert.alert('Token no vàlid', 'Ha de tenir com a mínim 16 caràcters.');
      return;
    }
    await save(url, tok);
    Alert.alert('Desat', 'La configuració s\'ha desat al Keychain.');
  };

  const push = async () => {
    if (!client) return;
    setBusy('push');
    try {
      const r = await registerForPush(client);
      Alert.alert(r.ok ? 'Notificacions activades' : 'No s\'han pogut activar', r.ok ? 'Rebràs avisos d\'operacions, stops i aturades.' : r.reason);
    } catch (e) {
      Alert.alert('Error', e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <Screen>
      <Card>
        <H2>Servidor</H2>
        <Muted>URL de l&apos;API per Tailscale, p. ex. https://servidor.el-teu-tailnet.ts.net</Muted>
        <TextInput
          value={url}
          onChangeText={setUrl}
          placeholder="https://..."
          placeholderTextColor={t.textSecondary}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="url"
          style={input}
        />
        <Muted>Token (API_TOKEN del fitxer .env del servidor)</Muted>
        <TextInput
          value={tok}
          onChangeText={setTok}
          placeholder="Token"
          placeholderTextColor={t.textSecondary}
          autoCapitalize="none"
          autoCorrect={false}
          secureTextEntry
          style={input}
        />
        <Button title="Prova la connexió" kind="secondary" onPress={test} busy={busy === 'test'} />
        <Button title="Desa" onPress={onSave} />
      </Card>

      <Card>
        <H2>Notificacions</H2>
        <Body>Avisos d&apos;operacions, stop-loss i aturades del bot.</Body>
        <Button title="Activa les notificacions" kind="secondary" onPress={push} busy={busy === 'push'} disabled={!client} />
      </Card>

      <Card>
        <H2>Seguretat</H2>
        <Muted>
          L&apos;URL i el token es desen al Keychain de l&apos;iPhone (només aquest dispositiu). L&apos;app demana Face ID en obrir-la,
          per a l&apos;aturada d&apos;emergència, per reprendre el bot i per afluixar límits de risc.
        </Muted>
        <Button
          title="Esborra la configuració"
          kind="danger"
          onPress={() =>
            Alert.alert('Esborrar', 'S\'esborraran l\'URL i el token d\'aquest dispositiu.', [
              { text: 'Cancel·la', style: 'cancel' },
              { text: 'Esborra', style: 'destructive', onPress: () => clear() },
            ])
          }
        />
      </Card>
    </Screen>
  );
}
