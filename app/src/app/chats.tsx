import { router } from 'expo-router';
import { Alert, Pressable, View } from 'react-native';

import { Body, Button, Card, ErrorBox, Muted, Screen } from '@/components/ui';
import { useTheme } from '@/hooks/use-theme';
import { dateTime } from '@/lib/format';
import { confirmAsync } from '@/lib/limits';
import { useSettings } from '@/lib/settings';
import { useApi } from '@/lib/use-api';

export default function ChatsScreen() {
  const t = useTheme();
  const { client } = useSettings();
  const list = useApi((c) => c.chatConversations());

  const remove = async (id: number) => {
    if (!client) return;
    if (!(await confirmAsync('Esborrar la conversa', 'S’esborraran tots els missatges.', 'Esborra', true))) return;
    try {
      await client.deleteChatConversation(id);
      list.reload();
    } catch (e) {
      Alert.alert('Error', e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <Screen refreshing={list.loading} onRefresh={list.reload}>
      {list.error ? <ErrorBox message={list.error} onRetry={list.reload} /> : null}
      {list.data && list.data.length === 0 ? <Muted>Encara no hi ha cap conversa.</Muted> : null}
      {(list.data ?? []).map((c) => (
        <Card key={c.id}>
          <Pressable onPress={() => router.navigate({ pathname: '/chat', params: { c: String(c.id) } })}>
            <Body>{c.title}</Body>
            <Muted>{dateTime(c.updated_at)}</Muted>
          </Pressable>
          <View style={{ flexDirection: 'row', justifyContent: 'flex-end' }}>
            <Button title="Esborra" kind="secondary" onPress={() => remove(c.id)} />
          </View>
        </Card>
      ))}
      <Muted style={{ color: t.textSecondary }}>
        Les converses es desen al teu servidor. Esborrar-ne una l’elimina del tot.
      </Muted>
    </Screen>
  );
}
