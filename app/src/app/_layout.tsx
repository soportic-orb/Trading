import * as Notifications from 'expo-notifications';
import { DarkTheme, DefaultTheme, Stack, ThemeProvider, router } from 'expo-router';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { AppState, StyleSheet, Text, View, useColorScheme } from 'react-native';

import { Button } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { authenticate } from '@/lib/auth';
import { registerForPush } from '@/lib/notifications';
import { SettingsProvider, useSettings } from '@/lib/settings';

const RELOCK_AFTER_MS = 60_000;

/** Demana Face ID en obrir l'app i en tornar-hi després d'un minut en segon pla. */
function LockGate({ children }: { children: ReactNode }) {
  const t = useTheme();
  const [locked, setLocked] = useState(true);
  const [busy, setBusy] = useState(false);
  const backgroundAt = useRef<number | null>(null);

  const unlock = async () => {
    setBusy(true);
    try {
      if (await authenticate('Desbloqueja Inversio')) setLocked(false);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    authenticate('Desbloqueja Inversio').then((ok) => ok && setLocked(false));
    const sub = AppState.addEventListener('change', (state) => {
      if (state === 'background') backgroundAt.current = Date.now();
      if (state === 'active' && backgroundAt.current && Date.now() - backgroundAt.current > RELOCK_AFTER_MS) {
        setLocked(true);
        authenticate('Desbloqueja Inversio').then((ok) => ok && setLocked(false));
      }
    });
    return () => sub.remove();
  }, []);

  if (!locked) return <>{children}</>;
  return (
    <View style={[styles.lock, { backgroundColor: t.background }]}>
      <Text style={{ color: t.text, fontSize: 28, fontWeight: '700' }}>Inversio</Text>
      <Text style={{ color: t.textSecondary, textAlign: 'center' }}>L&apos;app està bloquejada.</Text>
      <Button title="Desbloqueja amb Face ID" onPress={unlock} busy={busy} />
    </View>
  );
}

/** Registra el dispositiu per a notificacions push un cop hi ha servidor configurat. */
function PushRegistration() {
  const { client } = useSettings();
  useEffect(() => {
    if (!client) return;
    registerForPush(client).catch(() => {});
  }, [client]);

  useEffect(() => {
    const sub = Notifications.addNotificationResponseReceivedListener((response) => {
      const data = response.notification.request.content.data ?? {};
      const type = data.type;
      if (type === 'order') router.push('/portfolio');
      else if (type === 'review' && data.review_id != null) {
        router.push({ pathname: '/reviews/[id]', params: { id: String(data.review_id) } });
      } else if (type === 'reconcile' || type === 'halt' || type === 'kill') router.push('/control');
      else router.push('/');
    });
    return () => sub.remove();
  }, []);
  return null;
}

export default function RootLayout() {
  const scheme = useColorScheme();
  return (
    <ThemeProvider value={scheme === 'dark' ? DarkTheme : DefaultTheme}>
      <SettingsProvider>
        <LockGate>
          <PushRegistration />
          <Stack screenOptions={{ headerBackTitle: 'Enrere' }}>
            <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
            <Stack.Screen name="settings" options={{ title: 'Configuració', presentation: 'modal' }} />
            <Stack.Screen name="backtests/index" options={{ title: 'Backtesting' }} />
            <Stack.Screen name="backtests/[id]" options={{ title: 'Resultat' }} />
            <Stack.Screen name="decision/[id]" options={{ title: 'Decisió' }} />
            <Stack.Screen name="tax" options={{ title: 'Fiscalitat' }} />
            <Stack.Screen name="chats" options={{ title: 'Converses' }} />
            <Stack.Screen name="reviews/index" options={{ title: 'Autoavaluació' }} />
            <Stack.Screen name="reviews/[id]" options={{ title: 'Setmana' }} />
          </Stack>
        </LockGate>
      </SettingsProvider>
    </ThemeProvider>
  );
}

const styles = StyleSheet.create({
  lock: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 16, padding: 32 },
});
