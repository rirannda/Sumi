import { Capacitor, registerPlugin } from '@capacitor/core';

export interface PickedFolderFile {
  path: string;
  content: string;
  encoding: 'utf8' | 'base64';
}

export interface PickFolderResult {
  canceled: boolean;
  folderName?: string;
  files?: PickedFolderFile[];
}

interface FolderPickerPluginInterface {
  pickFolder(): Promise<PickFolderResult>;
}

const FolderPicker = registerPlugin<FolderPickerPluginInterface>('FolderPicker');

export function supportsNativeFolderPicker(): boolean {
  return Capacitor.isNativePlatform();
}

export async function pickNativeFolder(): Promise<PickFolderResult> {
  return FolderPicker.pickFolder();
}
