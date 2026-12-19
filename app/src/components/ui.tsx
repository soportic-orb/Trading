/** Components bàsics de la interfície. */

import { Link } from 'expo-router';
import type { ReactNode } from 'react';
import {
  ActivityIndicator,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
  type TextStyle,
  type ViewStyle,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

export function Screen({
  title,
  children,
  refreshing = false,
  onRefresh,
  settingsLink = true,
}: {
  title?: string;
  children: ReactNode;
  refreshing?: boolean;
  onRefresh?: () => void;
  settingsLink?: boolean;
}) {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  return (
    <ScrollView
      style={{ flex: 1, backgroundColor: t.background }}
      contentContainerStyle={{ padding: Spacing.lg, paddingTop: title ? insets.top + Spacing.md : Spacing.lg, paddingBottom: insets.bottom + 90, gap: Spacing.md }}
      refreshControl={onRefresh ? <RefreshControl refreshing={refreshing} onRefresh={onRefresh} /> : undefined}>
      {title ? (
        <View style={styles.header}>
          <Text style={[styles.title, { color: t.text }]}>{title}</Text>
          {settingsLink ? (
            <Link href="/settings" asChild>
              <Pressable hitSlop={12} accessibilityLabel="Configuració">
                <Text style={{ color: t.accent, fontSize: 16 }}>Configuració</Text>
              </Pressable>
            </Link>
          ) : null}
        </View>
      ) : null}
      {children}
    </ScrollView>
  );
}

export function Card({ children, style }: { children: ReactNode; style?: ViewStyle }) {
  const t = useTheme();
  return <View style={[styles.card, { backgroundColor: t.card, borderColor: t.border }, style]}>{children}</View>;
}

export function H2({ children }: { children: ReactNode }) {
  const t = useTheme();
  return <Text style={[styles.h2, { color: t.text }]}>{children}</Text>;
}

export function Muted({ children, style }: { children: ReactNode; style?: TextStyle }) {
  const t = useTheme();
  return <Text style={[{ color: t.textSecondary, fontSize: 13, lineHeight: 18 }, style]}>{children}</Text>;
}

export function Body({ children, style }: { children: ReactNode; style?: TextStyle }) {
  const t = useTheme();
  return <Text style={[{ color: t.text, fontSize: 15, lineHeight: 21 }, style]}>{children}</Text>;
}

export function Row({ label, value, valueColor }: { label: string; value: ReactNode; valueColor?: string }) {
  const t = useTheme();
  return (
    <View style={styles.row}>
      <Text style={{ color: t.textSecondary, fontSize: 14, flexShrink: 1 }}>{label}</Text>
      {typeof value === 'string' || typeof value === 'number' ? (
        <Text style={{ color: valueColor ?? t.text, fontSize: 15, fontVariant: ['tabular-nums'], textAlign: 'right' }}>{value}</Text>
      ) : (
        value
      )}
    </View>
  );
}

export function Stat({ label, value, color }: { label: string; value: string; color?: string }) {
  const t = useTheme();
  return (
    <View style={{ flex: 1, gap: 2 }}>
      <Text style={{ color: t.textSecondary, fontSize: 12 }}>{label}</Text>
      <Text style={{ color: color ?? t.text, fontSize: 18, fontWeight: '600', fontVariant: ['tabular-nums'] }}>{value}</Text>
    </View>
  );
}

export function Badge({ text, color }: { text: string; color: string }) {
  return (
    <View style={[styles.badge, { borderColor: color }]}>
      <Text style={{ color, fontSize: 12, fontWeight: '600' }}>{text}</Text>
    </View>
  );
}

type ButtonKind = 'primary' | 'secondary' | 'danger';

export function Button({
  title,
  onPress,
  kind = 'primary',
  disabled = false,
  busy = false,
}: {
  title: string;
  onPress: () => void;
  kind?: ButtonKind;
  disabled?: boolean;
  busy?: boolean;
}) {
  const t = useTheme();
  const bg = kind === 'danger' ? t.negative : kind === 'primary' ? t.accent : 'transparent';
  const fg = kind === 'secondary' ? t.accent : '#FFFFFF';
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      disabled={disabled || busy}
      style={({ pressed }) => [
        styles.button,
        { backgroundColor: bg, borderColor: kind === 'secondary' ? t.accent : bg, opacity: disabled ? 0.4 : pressed ? 0.7 : 1 },
      ]}>
      {busy ? <ActivityIndicator color={fg} /> : <Text style={{ color: fg, fontSize: 16, fontWeight: '600' }}>{title}</Text>}
    </Pressable>
  );
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  const t = useTheme();
  return (
    <Card style={{ borderColor: t.negative }}>
      <Text style={{ color: t.negative, fontSize: 14 }}>{message}</Text>
      {onRetry ? <Button title="Torna-ho a provar" kind="secondary" onPress={onRetry} /> : null}
    </Card>
  );
}

export function Loading() {
  return (
    <View style={{ padding: Spacing.xl, alignItems: 'center' }}>
      <ActivityIndicator />
    </View>
  );
}

export function NotConfigured() {
  return (
    <Card>
      <Body>Encara no has configurat el servidor.</Body>
      <Link href="/settings" asChild>
        <Button title="Configura el servidor" onPress={() => {}} />
      </Link>
    </Card>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: Spacing.xs },
  title: { fontSize: 32, fontWeight: '700' },
  h2: { fontSize: 17, fontWeight: '600' },
  card: { borderRadius: 14, borderWidth: StyleSheet.hairlineWidth, padding: Spacing.lg, gap: Spacing.sm },
  row: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: Spacing.md, paddingVertical: 2 },
  badge: { borderWidth: 1, borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2, alignSelf: 'flex-start' },
  button: { borderRadius: 12, borderWidth: 1.5, paddingVertical: 12, paddingHorizontal: 16, alignItems: 'center', justifyContent: 'center', minHeight: 48 },
});
