import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'io.github.rirannda.sumi',
  appName: 'Sumi',
  webDir: 'dist',
  android: {
    backgroundColor: '#171d1b',
    allowMixedContent: false,
  },
  plugins: {
    StatusBar: {
      overlaysWebView: false,
      style: 'DARK',
      backgroundColor: '#1b221f',
    },
  },
};

export default config;
