import type { AppManifest } from '@/os/types/manifest';
import { IcLauncher } from './res/icons';

/**
 * Peacock Mythos as an app on the simulated phone.
 *
 * The app is a thin shell: it shows the Peacock Mythos web app (served by `peacock-mythos serve` on the
 * host) full-screen, and mirrors what the server wants from you — approvals, questions,
 * background results — into the simulator's notification shade.
 */
export const manifest: AppManifest = {
  id: 'peacock-mythos',
  packageName: 'org.peacock_mythos.app',
  displayName: 'Peacock Mythos',
  displayNameEn: 'Peacock Mythos',
  aliases: ['muse', 'open muse', 'personal agent', 'assistant'],
  version: '0.2.0',
  versionCode: 2,
  type: 'plugin',
  icon: IcLauncher,
  iconBackground: '#ffffff', // the Android app's light tile; the mark keeps its own colours
  iconForeground: '#0a66e4',
  designViewportWidth: 360,
  // the web app's palette (web/src/index.css) and the Android app's action blue (MuseTones)
  theme: {
    colors: {
      primary: '#0a66e4',
      primaryDark: '#0859c8',
      onPrimary: '#ffffff',
      accent: '#0064d4',
      background: '#fcfcfc',
      surface: '#ffffff',
      textPrimary: '#111112',
      textSecondary: '#6b6b71',
      border: '#e5e5ea',
      statusBarForeground: 'dark',
      navigationBarForeground: 'dark',
    },
    colorsDark: {
      primary: '#1793ff',
      primaryDark: '#0f7fe0',
      onPrimary: '#ffffff',
      accent: '#1793ff',
      background: '#181819',
      surface: '#1c1c1e',
      textPrimary: '#ffffff',
      textSecondary: '#9d9da4',
      border: '#3a3a3c',
      statusBarForeground: 'light',
      navigationBarForeground: 'light',
    },
  },
  // the system splash — the icon on the app's background, as Android's — nothing added
};
