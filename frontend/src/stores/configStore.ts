import { create } from 'zustand';

export interface ConfigSetting {
  key: string;
  label: string;
  description: string;
  type: 'text' | 'number' | 'boolean' | 'select' | 'password';
  value: string | number | boolean;
  options?: string[];
  readonly?: boolean;
  category: string;
}

export interface ConfigSection {
  id: string;
  name: string;
  description: string;
  icon: string;
}

interface ConfigState {
  sections: ConfigSection[];
  settings: ConfigSetting[];
  selectedSection: string;
  hasUnsavedChanges: boolean;
  pendingChanges: Record<string, string | number | boolean>;

  // Actions
  setSections: (sections: ConfigSection[]) => void;
  setSettings: (settings: ConfigSetting[]) => void;
  setSelectedSection: (id: string) => void;
  updateSetting: (key: string, value: string | number | boolean) => void;
  saveChanges: () => void;
  discardChanges: () => void;
  reset: () => void;
}

const initialState = {
  sections: [],
  settings: [],
  selectedSection: 'trading',
  hasUnsavedChanges: false,
  pendingChanges: {},
};

export const useConfigStore = create<ConfigState>((set, get) => ({
  ...initialState,

  setSections: (sections) => set({ sections }),

  setSettings: (settings) => set({ settings }),

  setSelectedSection: (id) => set({ selectedSection: id }),

  updateSetting: (key, value) =>
    set((state) => ({
      pendingChanges: { ...state.pendingChanges, [key]: value },
      hasUnsavedChanges: true,
    })),

  saveChanges: () => {
    const state = get();
    const updatedSettings = state.settings.map((setting) => {
      if (setting.key in state.pendingChanges) {
        return { ...setting, value: state.pendingChanges[setting.key] };
      }
      return setting;
    });

    set({
      settings: updatedSettings,
      pendingChanges: {},
      hasUnsavedChanges: false,
    });
  },

  discardChanges: () =>
    set({
      pendingChanges: {},
      hasUnsavedChanges: false,
    }),

  reset: () => set(initialState),
}));

export default useConfigStore;
