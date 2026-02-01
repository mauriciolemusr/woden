import { create } from 'zustand';

// ==========================================
// Validation Types
// ==========================================

export interface ValidationError {
  message: string;
  type: 'error' | 'warning';
}

export type ValidationErrors = Record<string, ValidationError | null>;

export type DirtyFields = Record<string, boolean>;

// ==========================================
// Settings Section Interfaces
// ==========================================

export type TradingMode = 'supervised' | 'paper' | 'live';

export interface TradingSettings {
  mode: TradingMode;
  maxPositionSize: number;
  maxDailyLoss: number;
}

export interface ApiSettings {
  anthropicApiKey: string; // Masked in UI
  claudeModel: string;
}

export interface DatabaseSettings {
  connectionUrl: string; // Read-only, masked
  poolSize: number;
  poolTimeout: number;
  connectionStatus: 'connected' | 'disconnected' | 'error';
}

export interface MessagingSettings {
  enableDiscord: boolean;
  enableTelegram: boolean;
  enableWhatsApp: boolean;
}

export interface ServerSettings {
  backendPort: number; // Read-only
  gatewayPort: number; // Read-only
  frontendPort: number; // Read-only
  backendStatus: 'online' | 'offline' | 'connecting';
  gatewayStatus: 'online' | 'offline' | 'connecting';
  frontendStatus: 'online' | 'offline' | 'connecting';
}

// Combined settings type
export interface AllSettings {
  trading: TradingSettings;
  api: ApiSettings;
  database: DatabaseSettings;
  messaging: MessagingSettings;
  server: ServerSettings;
}

// ==========================================
// Config Store Types
// ==========================================

export interface ConfigSetting {
  key: string;
  label: string;
  description: string;
  type: 'text' | 'number' | 'boolean' | 'select' | 'password' | 'status';
  value: string | number | boolean;
  options?: string[];
  readonly?: boolean;
  masked?: boolean;
  category: string;
}

export interface ConfigSection {
  id: string;
  name: string;
  description: string;
  icon: string;
}

// ==========================================
// Default Sections and Settings
// ==========================================

export const defaultSections: ConfigSection[] = [
  {
    id: 'trading',
    name: 'Trading',
    description: 'Trading mode and risk management settings',
    icon: 'TrendingUp',
  },
  {
    id: 'api',
    name: 'API',
    description: 'API keys and model configuration',
    icon: 'Key',
  },
  {
    id: 'database',
    name: 'Database',
    description: 'Database connection and pool settings',
    icon: 'Database',
  },
  {
    id: 'messaging',
    name: 'Messaging',
    description: 'Notification and messaging integrations',
    icon: 'MessageSquare',
  },
  {
    id: 'server',
    name: 'Server',
    description: 'Backend and gateway server settings',
    icon: 'Server',
  },
];

export const defaultSettings: ConfigSetting[] = [
  // Trading Settings
  {
    key: 'trading.mode',
    label: 'Trading Mode',
    description: 'Select the trading execution mode',
    type: 'select',
    value: 'supervised',
    options: ['supervised', 'paper', 'live'],
    category: 'trading',
  },
  {
    key: 'trading.maxPositionSize',
    label: 'Max Position Size',
    description: 'Maximum position size per trade (in USD)',
    type: 'number',
    value: 10000,
    category: 'trading',
  },
  {
    key: 'trading.maxDailyLoss',
    label: 'Max Daily Loss',
    description: 'Maximum allowed daily loss before trading is paused (in USD)',
    type: 'number',
    value: 1000,
    category: 'trading',
  },
  // API Settings
  {
    key: 'api.anthropicApiKey',
    label: 'Anthropic API Key',
    description: 'Your Anthropic API key for Claude',
    type: 'password',
    value: '',
    masked: true,
    category: 'api',
  },
  {
    key: 'api.claudeModel',
    label: 'Claude Model',
    description: 'Select the Claude model to use',
    type: 'select',
    value: 'claude-sonnet-4-20250514',
    options: ['claude-sonnet-4-20250514', 'claude-opus-4-20250514', 'claude-3-5-haiku-20241022'],
    category: 'api',
  },
  // Database Settings
  {
    key: 'database.connectionUrl',
    label: 'Connection URL',
    description: 'PostgreSQL database connection string',
    type: 'password',
    value: 'postgresql://***',
    readonly: true,
    masked: true,
    category: 'database',
  },
  {
    key: 'database.poolSize',
    label: 'Pool Size',
    description: 'Maximum number of database connections in the pool',
    type: 'number',
    value: 10,
    category: 'database',
  },
  {
    key: 'database.poolTimeout',
    label: 'Pool Timeout',
    description: 'Connection timeout in seconds',
    type: 'number',
    value: 30,
    category: 'database',
  },
  {
    key: 'database.connectionStatus',
    label: 'Connection Status',
    description: 'Current database connection status',
    type: 'status',
    value: 'connected',
    readonly: true,
    category: 'database',
  },
  // Messaging Settings
  {
    key: 'messaging.enableDiscord',
    label: 'Enable Discord',
    description: 'Send notifications to Discord',
    type: 'boolean',
    value: false,
    category: 'messaging',
  },
  {
    key: 'messaging.enableTelegram',
    label: 'Enable Telegram',
    description: 'Send notifications to Telegram',
    type: 'boolean',
    value: false,
    category: 'messaging',
  },
  {
    key: 'messaging.enableWhatsApp',
    label: 'Enable WhatsApp',
    description: 'Send notifications to WhatsApp',
    type: 'boolean',
    value: false,
    category: 'messaging',
  },
  // Server Settings
  {
    key: 'server.backendPort',
    label: 'Backend Port',
    description: 'Port for the backend API server',
    type: 'number',
    value: 8765,
    readonly: true,
    category: 'server',
  },
  {
    key: 'server.backendStatus',
    label: 'Backend Status',
    description: 'Current backend server status',
    type: 'status',
    value: 'online',
    readonly: true,
    category: 'server',
  },
  {
    key: 'server.gatewayPort',
    label: 'Gateway Port',
    description: 'Port for the WebSocket gateway',
    type: 'number',
    value: 18789,
    readonly: true,
    category: 'server',
  },
  {
    key: 'server.gatewayStatus',
    label: 'Gateway Status',
    description: 'Current gateway server status',
    type: 'status',
    value: 'online',
    readonly: true,
    category: 'server',
  },
  {
    key: 'server.frontendPort',
    label: 'Frontend Port',
    description: 'Port for the Next.js frontend server',
    type: 'number',
    value: 3000,
    readonly: true,
    category: 'server',
  },
  {
    key: 'server.frontendStatus',
    label: 'Frontend Status',
    description: 'Current frontend server status',
    type: 'status',
    value: 'online',
    readonly: true,
    category: 'server',
  },
];

// ==========================================
// Store State Interface
// ==========================================

// ==========================================
// API Response Types
// ==========================================

interface SystemConfigResponse {
  environment: string;
  trading_mode: string;
  is_sandbox: boolean;
  server: Record<string, unknown>;
  trading: Record<string, unknown>;
  evolution: Record<string, unknown>;
  persona: Record<string, unknown>;
  market: Record<string, unknown>;
  logging: Record<string, unknown>;
  broker_status: string;
}

interface ConfigState {
  sections: ConfigSection[];
  settings: ConfigSetting[];
  selectedSection: string;
  hasUnsavedChanges: boolean;
  pendingChanges: Record<string, string | number | boolean>;
  dirtyFields: DirtyFields;
  validationErrors: ValidationErrors;
  originalValues: Record<string, string | number | boolean>;
  isLoading: boolean;
  isSaving: boolean;
  saveError: string | null;
  loadError: string | null;

  // Computed getters
  isDirty: () => boolean;
  isValid: () => boolean;
  getFieldError: (key: string) => ValidationError | null;
  isFieldDirty: (key: string) => boolean;

  // Actions
  setSections: (sections: ConfigSection[]) => void;
  setSettings: (settings: ConfigSetting[]) => void;
  setSelectedSection: (id: string) => void;
  updateSetting: (key: string, value: string | number | boolean) => void;
  validateField: (key: string, value: string | number | boolean) => ValidationError | null;
  validateAll: () => boolean;
  saveChanges: () => void;
  discardChanges: () => void;
  reset: () => void;
  loadConfig: () => Promise<void>;
  saveConfig: () => Promise<boolean>;
  clearErrors: () => void;
}

// Build original values from default settings
const buildOriginalValues = (
  settings: ConfigSetting[]
): Record<string, string | number | boolean> => {
  return settings.reduce(
    (acc, setting) => {
      acc[setting.key] = setting.value;
      return acc;
    },
    {} as Record<string, string | number | boolean>
  );
};

const initialState = {
  sections: defaultSections,
  settings: defaultSettings,
  selectedSection: 'trading',
  hasUnsavedChanges: false,
  pendingChanges: {} as Record<string, string | number | boolean>,
  dirtyFields: {} as DirtyFields,
  validationErrors: {} as ValidationErrors,
  originalValues: buildOriginalValues(defaultSettings),
  isLoading: false,
  isSaving: false,
  saveError: null as string | null,
  loadError: null as string | null,
};

// API base URL - uses relative path for same-origin requests
const API_BASE = '/api/config';

// Helper to map frontend config keys to backend keys
function mapFrontendKeyToBackend(frontendKey: string): string {
  const keyMap: Record<string, string> = {
    'trading.mode': 'trading.mode',
    'trading.maxPositionSize': 'trading.max_position_size_pct',
    'trading.maxDailyLoss': 'trading.max_daily_loss',
    'api.claudeModel': 'claude.model',
    'database.poolSize': 'database.pool_size',
    'database.poolTimeout': 'database.pool_timeout',
  };

  return keyMap[frontendKey] || frontendKey;
}

// ==========================================
// Validation Logic
// ==========================================

const validateFieldValue = (
  key: string,
  value: string | number | boolean,
  allSettings: ConfigSetting[],
  pendingChanges: Record<string, string | number | boolean>
): ValidationError | null => {
  // Get the current value for checking related fields
  const getCurrentValue = (k: string) => {
    if (k in pendingChanges) return pendingChanges[k];
    const setting = allSettings.find((s) => s.key === k);
    return setting?.value;
  };

  switch (key) {
    case 'trading.maxPositionSize': {
      const numValue = typeof value === 'number' ? value : Number(value);
      if (isNaN(numValue)) {
        return { message: 'Must be a valid number', type: 'error' };
      }
      if (numValue < 0 || numValue > 100) {
        return { message: 'Must be between 0 and 100', type: 'error' };
      }
      return null;
    }

    case 'trading.maxDailyLoss': {
      const numValue = typeof value === 'number' ? value : Number(value);
      if (isNaN(numValue)) {
        return { message: 'Must be a valid number', type: 'error' };
      }
      if (numValue <= 0) {
        return { message: 'Must be a positive number', type: 'error' };
      }
      return null;
    }

    case 'api.anthropicApiKey': {
      // Check if any AI-related features are enabled that would require an API key
      // For now, we consider the API key required if the model is set
      const model = getCurrentValue('api.claudeModel');
      if (model && (!value || String(value).trim() === '')) {
        return { message: 'API key is required when AI features are enabled', type: 'error' };
      }
      return null;
    }

    case 'api.claudeModel': {
      if (!value || String(value).trim() === '') {
        return { message: 'A model must be selected', type: 'error' };
      }
      return null;
    }

    case 'database.poolSize': {
      const numValue = typeof value === 'number' ? value : Number(value);
      if (isNaN(numValue) || numValue < 1) {
        return { message: 'Pool size must be at least 1', type: 'error' };
      }
      if (numValue > 100) {
        return { message: 'Pool size should not exceed 100', type: 'warning' };
      }
      return null;
    }

    case 'database.poolTimeout': {
      const numValue = typeof value === 'number' ? value : Number(value);
      if (isNaN(numValue) || numValue < 1) {
        return { message: 'Timeout must be at least 1 second', type: 'error' };
      }
      return null;
    }

    default:
      return null;
  }
};

export const useConfigStore = create<ConfigState>((set, get) => ({
  ...initialState,

  // Computed getters
  isDirty: () => {
    const state = get();
    return Object.keys(state.dirtyFields).some((key) => state.dirtyFields[key]);
  },

  isValid: () => {
    const state = get();
    return !Object.values(state.validationErrors).some(
      (error) => error !== null && error.type === 'error'
    );
  },

  getFieldError: (key: string) => {
    return get().validationErrors[key] || null;
  },

  isFieldDirty: (key: string) => {
    return get().dirtyFields[key] || false;
  },

  // Actions
  setSections: (sections) => set({ sections }),

  setSettings: (settings) =>
    set({
      settings,
      originalValues: buildOriginalValues(settings),
    }),

  setSelectedSection: (id) => set({ selectedSection: id }),

  validateField: (key, value) => {
    const state = get();
    return validateFieldValue(key, value, state.settings, state.pendingChanges);
  },

  validateAll: () => {
    const state = get();
    const errors: ValidationErrors = {};
    let isValid = true;

    // Validate all settings with pending changes
    for (const [key, value] of Object.entries(state.pendingChanges)) {
      const error = validateFieldValue(key, value, state.settings, state.pendingChanges);
      errors[key] = error;
      if (error && error.type === 'error') {
        isValid = false;
      }
    }

    // Also validate current settings that might have cross-field dependencies
    for (const setting of state.settings) {
      if (!(setting.key in errors)) {
        const currentValue =
          setting.key in state.pendingChanges
            ? state.pendingChanges[setting.key]
            : setting.value;
        const error = validateFieldValue(
          setting.key,
          currentValue,
          state.settings,
          state.pendingChanges
        );
        if (error) {
          errors[setting.key] = error;
          if (error.type === 'error') {
            isValid = false;
          }
        }
      }
    }

    set({ validationErrors: errors });
    return isValid;
  },

  updateSetting: (key, value) =>
    set((state) => {
      const originalValue = state.originalValues[key];
      const isDirty = originalValue !== value;
      const error = validateFieldValue(key, value, state.settings, {
        ...state.pendingChanges,
        [key]: value,
      });

      // Also re-validate API key if model changes (cross-field dependency)
      const updatedErrors = { ...state.validationErrors, [key]: error };
      if (key === 'api.claudeModel') {
        const apiKeyValue =
          'api.anthropicApiKey' in state.pendingChanges
            ? state.pendingChanges['api.anthropicApiKey']
            : state.settings.find((s) => s.key === 'api.anthropicApiKey')?.value || '';
        const apiKeyError = validateFieldValue(
          'api.anthropicApiKey',
          apiKeyValue,
          state.settings,
          { ...state.pendingChanges, [key]: value }
        );
        updatedErrors['api.anthropicApiKey'] = apiKeyError;
      }

      return {
        pendingChanges: { ...state.pendingChanges, [key]: value },
        dirtyFields: { ...state.dirtyFields, [key]: isDirty },
        validationErrors: updatedErrors,
        hasUnsavedChanges: true,
      };
    }),

  saveChanges: () => {
    const state = get();

    // Don't save if there are validation errors
    if (!state.isValid()) {
      return;
    }

    const updatedSettings = state.settings.map((setting) => {
      if (setting.key in state.pendingChanges) {
        return { ...setting, value: state.pendingChanges[setting.key] };
      }
      return setting;
    });

    set({
      settings: updatedSettings,
      originalValues: buildOriginalValues(updatedSettings),
      pendingChanges: {},
      dirtyFields: {},
      validationErrors: {},
      hasUnsavedChanges: false,
    });
  },

  discardChanges: () =>
    set({
      pendingChanges: {},
      dirtyFields: {},
      validationErrors: {},
      hasUnsavedChanges: false,
    }),

  reset: () => set(initialState),
}));

export default useConfigStore;
