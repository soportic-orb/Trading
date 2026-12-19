/** Gràfic de línies senzill amb react-native-svg (patrimoni, backtest vs. S&P 500). */

import { useState } from 'react';
import { Text, View, type LayoutChangeEvent } from 'react-native';
import Svg, { Line, Polyline } from 'react-native-svg';

import { useTheme } from '@/hooks/use-theme';

export interface Series {
  name: string;
  color: string;
  values: (number | null)[];
  dashed?: boolean;
}

export function LineChart({
  series,
  height = 180,
  markerIndex,
  markerLabel,
}: {
  series: Series[];
  height?: number;
  markerIndex?: number; // línia vertical (p. ex. tall de coneixement)
  markerLabel?: string;
}) {
  const t = useTheme();
  const [width, setWidth] = useState(0);
  const onLayout = (e: LayoutChangeEvent) => setWidth(e.nativeEvent.layout.width);

  const all = series.flatMap((s) => s.values.filter((v): v is number => v !== null && Number.isFinite(v)));
  const n = Math.max(...series.map((s) => s.values.length), 0);
  if (all.length < 2 || n < 2) {
    return (
      <View style={{ height, justifyContent: 'center', alignItems: 'center' }}>
        <Text style={{ color: t.textSecondary }}>Encara no hi ha prou dades</Text>
      </View>
    );
  }
  const min = Math.min(...all);
  const max = Math.max(...all);
  const span = max - min || 1;
  const pad = 6;
  const x = (i: number) => (i / (n - 1)) * (width - 2 * pad) + pad;
  const y = (v: number) => height - pad - ((v - min) / span) * (height - 2 * pad);

  return (
    <View>
      <View style={{ height }} onLayout={onLayout} accessibilityLabel="Gràfic">
        {width > 0 ? (
          <Svg width={width} height={height}>
            {markerIndex !== undefined && markerIndex >= 0 && markerIndex < n ? (
              <Line x1={x(markerIndex)} x2={x(markerIndex)} y1={0} y2={height} stroke={t.warning} strokeDasharray="4 4" strokeWidth={1} />
            ) : null}
            {series.map((s) => {
              const pts = s.values
                .map((v, i) => (v === null || !Number.isFinite(v) ? null : `${x(i).toFixed(1)},${y(v).toFixed(1)}`))
                .filter(Boolean)
                .join(' ');
              return (
                <Polyline
                  key={s.name}
                  points={pts}
                  fill="none"
                  stroke={s.color}
                  strokeWidth={2}
                  strokeDasharray={s.dashed ? '5 4' : undefined}
                  strokeLinejoin="round"
                />
              );
            })}
          </Svg>
        ) : null}
      </View>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 12, marginTop: 6 }}>
        {series.map((s) => (
          <View key={s.name} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
            <View style={{ width: 12, height: 3, backgroundColor: s.color, borderRadius: 2 }} />
            <Text style={{ color: t.textSecondary, fontSize: 12 }}>{s.name}</Text>
          </View>
        ))}
        {markerLabel ? (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
            <View style={{ width: 12, height: 3, backgroundColor: t.warning, borderRadius: 2 }} />
            <Text style={{ color: t.textSecondary, fontSize: 12 }}>{markerLabel}</Text>
          </View>
        ) : null}
      </View>
    </View>
  );
}
