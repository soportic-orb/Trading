/** Notificacions push (operacions, stop-loss, aturades) amb expo-notifications. */

import Constants from 'expo-constants';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import { Platform } from 'react-native';

import type { ApiClient } from '@/lib/api';

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: false,
  }),
});

export type PushResult = { ok: true; token: string } | { ok: false; reason: string };

export async function registerForPush(client: ApiClient): Promise<PushResult> {
  if (!Device.isDevice) return { ok: false, reason: 'Les notificacions push només funcionen en un dispositiu físic.' };

  if (Platform.OS === 'android') {
    await Notifications.setNotificationChannelAsync('default', {
      name: 'Inversio',
      // eslint-disable-next-line import/namespace
      importance: Notifications.AndroidImportance.HIGH,
    });
  }

  const current = await Notifications.getPermissionsAsync();
  let granted = current.granted;
  if (!granted) {
    const req = await Notifications.requestPermissionsAsync();
    granted = req.granted;
  }
  if (!granted) return { ok: false, reason: 'Permís de notificacions denegat. Activa-les a Configuració de l\'iPhone.' };

  const projectId = Constants.expoConfig?.extra?.eas?.projectId ?? Constants.easConfig?.projectId;
  if (!projectId) return { ok: false, reason: 'Falta el projectId d\'EAS (executa `eas init`).' };

  const { data: token } = await Notifications.getExpoPushTokenAsync({ projectId });
  await client.registerDevice(token, Platform.OS === 'android' ? 'android' : 'ios');
  return { ok: true, token };
}
