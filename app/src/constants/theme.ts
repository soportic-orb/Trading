/** Colors i espaiats de l'app (mode clar i fosc). */

export const Colors = {
  light: {
    text: '#0B0D10',
    background: '#F2F2F7',
    card: '#FFFFFF',
    border: '#E2E3E8',
    textSecondary: '#60646C',
    accent: '#1F6FEB',
    positive: '#16833A',
    negative: '#C9302C',
    warning: '#B26A00',
    benchmark: '#8E8E93',
  },
  dark: {
    text: '#F5F5F7',
    background: '#000000',
    card: '#1C1C1E',
    border: '#2C2C2E',
    textSecondary: '#A1A4AA',
    accent: '#4C9AFF',
    positive: '#30D158',
    negative: '#FF453A',
    warning: '#FFB340',
    benchmark: '#8E8E93',
  },
} as const;

export type Palette = { [K in keyof typeof Colors.light]: string };

export const Spacing = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
} as const;
