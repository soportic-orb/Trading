/** Face ID (o el codi del dispositiu com a alternativa) amb expo-local-authentication. */

import * as LocalAuthentication from 'expo-local-authentication';
import { Platform } from 'react-native';

export async function authenticate(reason: string): Promise<boolean> {
  // Només per provar l'app al navegador en desenvolupament (no hi ha Face ID al web).
  if (__DEV__ && Platform.OS === 'web') return true;
  const [hasHardware, enrolled] = await Promise.all([
    LocalAuthentication.hasHardwareAsync(),
    LocalAuthentication.isEnrolledAsync(),
  ]);
  if (!hasHardware || !enrolled) {
    // Sense biometria configurada, iOS demana el codi del dispositiu.
    const res = await LocalAuthentication.authenticateAsync({ promptMessage: reason });
    return res.success;
  }
  const res = await LocalAuthentication.authenticateAsync({
    promptMessage: reason,
    cancelLabel: 'Cancel·la',
    fallbackLabel: 'Fes servir el codi',
    disableDeviceFallback: false,
  });
  return res.success;
}
