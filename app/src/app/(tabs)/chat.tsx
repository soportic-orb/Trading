import { Link, useLocalSearchParams } from 'expo-router';
import { type ComponentRef, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Muted, NotConfigured, Screen } from '@/components/ui';
import { Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';
import { ApiError } from '@/lib/api';
import { useSettings } from '@/lib/settings';
import type { ChatMessage } from '@/lib/types';

const SUGGESTIONS = [
  'Per què el bot ha fet l’última operació?',
  'Què és un stop-loss i com el fa servir el bot?',
  'Explica’m la meva situació fiscal d’aquest any',
  'Què vol dir drawdown?',
];

const MAX_CHARS = 4000;

/** Format senzill de les respostes: **negreta**, llistes amb guió i títols (#) com a negreta. */
function RichText({ text, color }: { text: string; color: string }) {
  const lines = text.split('\n');
  return (
    <Text selectable style={{ color, fontSize: 16, lineHeight: 22 }}>
      {lines.map((raw, i) => {
        let line = raw;
        let heading = false;
        const h = /^\s*#{1,6}\s+/.exec(line);
        if (h) {
          heading = true;
          line = line.slice(h[0].length);
        }
        line = line.replace(/^(\s*)[-*]\s+/, '$1• ');
        const parts = line.split(/\*\*(.+?)\*\*/g);
        return (
          <Text key={i} style={heading ? { fontWeight: '700' } : undefined}>
            {parts.map((part, j) => (j % 2 === 1 ? <Text key={j} style={{ fontWeight: '700' }}>{part}</Text> : part))}
            {i < lines.length - 1 ? '\n' : ''}
          </Text>
        );
      })}
    </Text>
  );
}

export default function ChatScreen() {
  const t = useTheme();
  const insets = useSafeAreaInsets();
  const { client, loaded } = useSettings();
  const { c } = useLocalSearchParams<{ c?: string }>();
  const [convId, setConvId] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const scrollRef = useRef<ComponentRef<typeof ScrollView>>(null);
  // Identificadors temporals (negatius) per a les preguntes encara sense resposta del servidor.
  const localId = useRef(0);

  // Obre la conversa indicada per la ruta (des de l'historial), sense efectes que facin setState.
  const [paramSeen, setParamSeen] = useState<string | undefined>(undefined);
  if (c !== paramSeen) {
    setParamSeen(c);
    if (c) {
      setConvId(Number(c));
      setMessages([]);
      setError(null);
    }
  }

  useEffect(() => {
    if (!client || convId === null) return;
    let cancelled = false;
    client
      .chatConversation(convId)
      .then((conv) => {
        if (!cancelled) setMessages(conv.messages);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [client, convId]);

  if (loaded && !client) {
    return (
      <Screen title="Xat">
        <NotConfigured />
      </Screen>
    );
  }

  const send = async (raw: string) => {
    const msg = raw.trim();
    if (!client || !msg || sending) return;
    setText('');
    setError(null);
    setSending(true);
    localId.current -= 1;
    const pending: ChatMessage = { id: localId.current, created_at: '', role: 'user', content: msg };
    setMessages((m) => [...m, pending]);
    try {
      const res = await client.chat(msg, convId);
      setConvId(res.conversation_id);
      setMessages((m) => [...m, res.message]);
    } catch (e) {
      // Si el model no respon, la pregunta queda desada al servidor: mantenim la conversa.
      const detail = e instanceof ApiError ? (e.detail as { conversation_id?: number } | null) : null;
      if (detail?.conversation_id) setConvId(detail.conversation_id);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSending(false);
    }
  };

  const newConversation = () => {
    setConvId(null);
    setMessages([]);
    setError(null);
  };

  const bubble = (m: ChatMessage) => {
    const mine = m.role === 'user';
    return (
      <View
        key={m.id}
        style={{
          alignSelf: mine ? 'flex-end' : 'flex-start',
          maxWidth: '88%',
          backgroundColor: mine ? t.accent : t.card,
          borderColor: t.border,
          borderWidth: mine ? 0 : 1,
          borderRadius: 16,
          paddingHorizontal: 12,
          paddingVertical: 8,
        }}>
        {mine ? (
          <Text selectable style={{ color: '#FFFFFF', fontSize: 16, lineHeight: 22 }}>
            {m.content}
          </Text>
        ) : (
          <RichText text={m.content} color={t.text} />
        )}
      </View>
    );
  };

  return (
    <KeyboardAvoidingView
      style={{ flex: 1, backgroundColor: t.background }}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <View
        style={{
          paddingTop: insets.top + Spacing.md,
          paddingHorizontal: Spacing.lg,
          paddingBottom: Spacing.sm,
          flexDirection: 'row',
          alignItems: 'center',
          justifyContent: 'space-between',
        }}>
        <Text style={{ color: t.text, fontSize: 34, fontWeight: '700' }}>Xat</Text>
        <View style={{ flexDirection: 'row', gap: 16 }}>
          <Link href="/chats" asChild>
            <Pressable hitSlop={10} accessibilityLabel="Converses">
              <Text style={{ color: t.accent, fontSize: 16 }}>Converses</Text>
            </Pressable>
          </Link>
          <Pressable hitSlop={10} onPress={newConversation} accessibilityLabel="Nova conversa">
            <Text style={{ color: t.accent, fontSize: 16 }}>Nova</Text>
          </Pressable>
        </View>
      </View>

      <ScrollView
        ref={scrollRef}
        style={{ flex: 1 }}
        contentContainerStyle={{ padding: Spacing.lg, gap: Spacing.sm }}
        keyboardShouldPersistTaps="handled"
        onContentSizeChange={() => scrollRef.current?.scrollToEnd({ animated: true })}>
        {messages.length === 0 && !sending ? (
          <View style={{ gap: Spacing.sm }}>
            <Text style={{ color: t.text, fontSize: 17, fontWeight: '600' }}>Tutor d’inversió</Text>
            <Muted>
              Pregunta-li sobre inversió o sobre el que fa el teu bot: coneix la cartera, el diari de decisions, els límits
              de risc i l’informe fiscal. És només de lectura (no pot operar ni canviar res) i no és assessorament
              financer ni fiscal.
            </Muted>
            {SUGGESTIONS.map((s) => (
              <Pressable
                key={s}
                onPress={() => send(s)}
                style={{ borderColor: t.border, borderWidth: 1, borderRadius: 12, padding: 10, backgroundColor: t.card }}>
                <Text style={{ color: t.text, fontSize: 15 }}>{s}</Text>
              </Pressable>
            ))}
          </View>
        ) : null}
        {messages.map(bubble)}
        {sending ? (
          <View style={{ flexDirection: 'row', gap: 8, alignItems: 'center' }}>
            <ActivityIndicator />
            <Muted>El tutor està pensant…</Muted>
          </View>
        ) : null}
        {error ? <Muted style={{ color: t.negative }}>{error}</Muted> : null}
      </ScrollView>

      <View
        style={{
          flexDirection: 'row',
          gap: 8,
          alignItems: 'flex-end',
          paddingHorizontal: Spacing.md,
          paddingTop: Spacing.sm,
          // Deixa lloc per a la barra de pestanyes.
          paddingBottom: insets.bottom + 56,
          borderTopWidth: 1,
          borderTopColor: t.border,
          backgroundColor: t.background,
        }}>
        <TextInput
          value={text}
          onChangeText={setText}
          placeholder="Escriu una pregunta…"
          placeholderTextColor={t.textSecondary}
          multiline
          maxLength={MAX_CHARS}
          style={{
            flex: 1,
            maxHeight: 120,
            color: t.text,
            backgroundColor: t.card,
            borderColor: t.border,
            borderWidth: 1,
            borderRadius: 18,
            paddingHorizontal: 14,
            paddingVertical: 8,
            fontSize: 16,
          }}
        />
        <Pressable
          onPress={() => send(text)}
          disabled={sending || !text.trim()}
          accessibilityLabel="Envia"
          style={{
            backgroundColor: sending || !text.trim() ? t.border : t.accent,
            borderRadius: 18,
            paddingHorizontal: 16,
            paddingVertical: 9,
          }}>
          <Text style={{ color: '#FFFFFF', fontSize: 16, fontWeight: '600' }}>Envia</Text>
        </Pressable>
      </View>
    </KeyboardAvoidingView>
  );
}
