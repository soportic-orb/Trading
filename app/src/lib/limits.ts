/** Etiquetes dels límits de risc i diàleg de confirmació compartits. */

import { Alert } from 'react-native';

import type { RiskLimits } from '@/lib/types';

export const LIMIT_FIELDS: { key: Exclude<keyof RiskLimits, 'avoid_wash_sale'>; label: string; unit: string }[] = [
  { key: 'max_position_pct', label: 'Màx. per actiu', unit: '%' },
  { key: 'max_crypto_pct', label: 'Màx. en cripto', unit: '%' },
  { key: 'default_stop_loss_pct', label: 'Stop-loss per defecte', unit: '%' },
  { key: 'max_stop_loss_pct', label: 'Stop-loss màxim', unit: '%' },
  { key: 'max_daily_loss_pct', label: 'Pèrdua diària màx.', unit: '%' },
  { key: 'max_drawdown_pct', label: 'Drawdown màx.', unit: '%' },
  { key: 'max_trades_per_day', label: 'Operacions per dia', unit: '' },
  { key: 'min_confidence', label: 'Confiança mínima', unit: '0–1' },
  { key: 'min_order_eur', label: 'Import mínim', unit: '€' },
];

export function limitLabel(key: string): string {
  return LIMIT_FIELDS.find((f) => f.key === key)?.label ?? (key === 'avoid_wash_sale' ? 'Evitar recompres amb pèrdues' : key);
}

export function confirmAsync(title: string, message: string, ok: string, destructive = false): Promise<boolean> {
  return new Promise((resolve) =>
    Alert.alert(title, message, [
      { text: 'Cancel·la', style: 'cancel', onPress: () => resolve(false) },
      { text: ok, style: destructive ? 'destructive' : 'default', onPress: () => resolve(true) },
    ]),
  );
}
