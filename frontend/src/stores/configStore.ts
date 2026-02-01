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

interface ConfigState {
  sections: ConfigSection[];
  settings: ConfigSetting[];
  selectedSection: string;
  hasUnsavedChanges: boolean;
  pendingChanges: Record<string, string | number | boolean>;
  dirtyFields: DirtyFields;
  validationErrors: ValidationErrors;
  originalValues: Record<string, string | number | boolean>;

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
}

const initialState = {
  sections: defaultSections,
  settings: defaultSettings,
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
