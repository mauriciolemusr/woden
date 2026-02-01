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
  {
    id: 'system-test',
    name: 'System Test',
    description: 'End-to-end connection and trade flow tests',
    icon: 'TestTube',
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
    value: 'claude-sonnet-4-5-20250929',
    options: [
      'claude-sonnet-4-5-20250929',
      'claude-opus-4-5-20251101',
      'claude-sonnet-4-20250514',
      'claude-opus-4-1-20250805',
    ],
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

// ==========================================
// System Health Types
// ==========================================

export type SystemHealthStatus = 'healthy' | 'degraded' | 'critical' | 'unknown';
export type ConnectionStatus = 'online' | 'offline' | 'connecting' | 'error';

export interface SystemHealth {
  overall: SystemHealthStatus;
  percentage: number;
  connections: {
    database: ConnectionStatus;
    broker: ConnectionStatus;
    websocket: ConnectionStatus;
    gateway: ConnectionStatus;
  };
  latencies: {
    database?: number;
    broker?: number;
    websocket?: number;
    gateway?: number;
  };
}

export interface SectionHealth {
  id: string;
  status: 'active' | 'configured' | 'needs-attention' | 'error' | 'pending';
  completionPercentage: number;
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

  // System health state
  systemHealth: SystemHealth;
  sectionHealth: SectionHealth[];

  // Computed getters
  isDirty: () => boolean;
  isValid: () => boolean;
  getFieldError: (key: string) => ValidationError | null;
  isFieldDirty: (key: string) => boolean;
  getSystemHealth: () => SystemHealth;
  getSectionHealth: (sectionId: string) => SectionHealth | undefined;

  // Actions
  setSections: (sections: ConfigSection[]) => void;
  setSettings: (settings: ConfigSetting[]) => void;
  setSelectedSection: (id: string) => void;
  updateSetting: (key: string, value: string | number | boolean) => void;
  validateField: (key: string, value: string | number | boolean) => ValidationError | null;
  validateAll: () => boolean;
  saveChanges: () => Promise<void>;
  discardChanges: () => void;
  reset: () => void;
  loadConfig: () => Promise<void>;
  saveConfig: () => Promise<boolean>;
  clearErrors: () => void;
  updateConnectionStatus: (connection: keyof SystemHealth['connections'], status: ConnectionStatus, latency?: number) => void;
  updateSectionHealth: (sectionId: string, health: Partial<SectionHealth>) => void;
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

// Initial system health state
const initialSystemHealth: SystemHealth = {
  overall: 'unknown',
  percentage: 0,
  connections: {
    database: 'offline',
    broker: 'offline',
    websocket: 'offline',
    gateway: 'offline',
  },
  latencies: {},
};

// Initial section health based on default sections
const initialSectionHealth: SectionHealth[] = defaultSections.map((section) => ({
  id: section.id,
  status: 'pending' as const,
  completionPercentage: 0,
}));

// Helper to compute overall system health from connection statuses
const computeOverallHealth = (connections: SystemHealth['connections']): { status: SystemHealthStatus; percentage: number } => {
  const statuses = Object.values(connections);
  const onlineCount = statuses.filter((s) => s === 'online').length;
  const errorCount = statuses.filter((s) => s === 'error' || s === 'offline').length;
  const total = statuses.length;

  const percentage = Math.round((onlineCount / total) * 100);

  if (errorCount === total) {
    return { status: 'critical', percentage };
  } else if (errorCount > 0) {
    return { status: 'degraded', percentage };
  } else if (onlineCount === total) {
    return { status: 'healthy', percentage };
  }
  return { status: 'unknown', percentage };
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
  systemHealth: initialSystemHealth,
  sectionHealth: initialSectionHealth,
};

// API base URL - uses relative path for same-origin requests
const API_BASE = '/api/config';

// localStorage key for config cache
const LOCALSTORAGE_KEY = 'woden_config_cache';
const LOCALSTORAGE_TIMESTAMP_KEY = 'woden_config_cache_timestamp';
const CACHE_TTL_MS = 5 * 60 * 1000; // 5 minutes

// Helper to check if we're in a browser environment
const isBrowser = typeof window !== 'undefined';

// Helper to save settings to localStorage
function saveToLocalStorage(settings: ConfigSetting[]): void {
  if (!isBrowser) return;
  try {
    // Filter out sensitive/masked values before caching
    const safeToCacheSettings = settings.filter((s) => !s.masked);
    localStorage.setItem(LOCALSTORAGE_KEY, JSON.stringify(safeToCacheSettings));
    localStorage.setItem(LOCALSTORAGE_TIMESTAMP_KEY, Date.now().toString());
  } catch {
    // localStorage might be full or disabled - fail silently
    console.warn('Failed to cache config to localStorage');
  }
}

// Helper to load settings from localStorage
function loadFromLocalStorage(): ConfigSetting[] | null {
  if (!isBrowser) return null;
  try {
    const timestampStr = localStorage.getItem(LOCALSTORAGE_TIMESTAMP_KEY);
    if (!timestampStr) return null;

    const timestamp = parseInt(timestampStr, 10);
    const now = Date.now();

    // Check if cache is still valid
    if (now - timestamp > CACHE_TTL_MS) {
      // Cache expired, clear it
      localStorage.removeItem(LOCALSTORAGE_KEY);
      localStorage.removeItem(LOCALSTORAGE_TIMESTAMP_KEY);
      return null;
    }

    const cached = localStorage.getItem(LOCALSTORAGE_KEY);
    if (!cached) return null;

    return JSON.parse(cached) as ConfigSetting[];
  } catch {
    // Parse error or localStorage disabled
    return null;
  }
}

// Helper to clear localStorage cache
function clearLocalStorageCache(): void {
  if (!isBrowser) return;
  try {
    localStorage.removeItem(LOCALSTORAGE_KEY);
    localStorage.removeItem(LOCALSTORAGE_TIMESTAMP_KEY);
  } catch {
    // Fail silently
  }
}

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
      // Show warning if model is set but API key is missing (doesn't block save)
      const model = getCurrentValue('api.claudeModel');
      if (model && (!value || String(value).trim() === '')) {
        return { message: 'API key recommended for AI features', type: 'warning' };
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

  getSystemHealth: () => {
    return get().systemHealth;
  },

  getSectionHealth: (sectionId: string) => {
    return get().sectionHealth.find((s) => s.id === sectionId);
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

  saveChanges: async () => {
    const state = get();

    // Don't save if there are validation errors
    if (!state.isValid()) {
      return;
    }

    // If there are pending changes, save to backend first
    if (Object.keys(state.pendingChanges).length > 0) {
      const success = await get().saveConfig();
      if (!success) {
        // saveConfig sets the error, just return
        return;
      }
    } else {
      // No pending changes, just clear the UI state
      set({
        pendingChanges: {},
        dirtyFields: {},
        validationErrors: {},
        hasUnsavedChanges: false,
      });
    }
  },

  discardChanges: () =>
    set({
      pendingChanges: {},
      dirtyFields: {},
      validationErrors: {},
      hasUnsavedChanges: false,
      saveError: null,
    }),

  reset: () => set(initialState),

  clearErrors: () => set({ saveError: null, loadError: null }),

  loadConfig: async () => {
    set({ isLoading: true, loadError: null });

    // First, try to load from localStorage for quick display
    const cachedSettings = loadFromLocalStorage();
    if (cachedSettings && cachedSettings.length > 0) {
      // Merge cached settings with defaults (in case new settings were added)
      const state = get();
      const mergedSettings = state.settings.map((setting) => {
        const cached = cachedSettings.find((c) => c.key === setting.key);
        return cached ? { ...setting, value: cached.value } : setting;
      });

      set({
        settings: mergedSettings,
        originalValues: buildOriginalValues(mergedSettings),
      });
    }

    // Then fetch from backend to get latest values
    try {
      const response = await fetch(API_BASE);

      if (!response.ok) {
        throw new Error(`Failed to load config: ${response.statusText}`);
      }

      const data: SystemConfigResponse = await response.json();
      const state = get();

      // Map API response to settings format
      const updatedSettings = state.settings.map((setting) => {
        // Map trading settings
        if (setting.key === 'trading.mode') {
          return { ...setting, value: data.trading_mode };
        }
        if (setting.key === 'trading.maxPositionSize') {
          const maxPct = data.trading?.max_position_size_pct as number;
          // Convert percentage to USD (assuming a base of 10000)
          return { ...setting, value: maxPct ? Math.round(maxPct * 100000) : setting.value };
        }
        if (setting.key === 'trading.maxDailyLoss') {
          return { ...setting, value: (data.trading?.max_daily_loss as number) ?? setting.value };
        }

        // Map server settings
        if (setting.key === 'server.backendPort') {
          return { ...setting, value: (data.server?.port as number) ?? setting.value };
        }

        // Map database connection status from broker_status
        if (setting.key === 'database.connectionStatus') {
          return { ...setting, value: data.broker_status === 'connected' ? 'connected' : 'disconnected' };
        }

        return setting;
      });

      // Save to localStorage for future quick loads
      saveToLocalStorage(updatedSettings);

      set({
        settings: updatedSettings,
        originalValues: buildOriginalValues(updatedSettings),
        isLoading: false,
      });
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Failed to load configuration';

      // If we have cached data, continue with that and show a warning
      const state = get();
      if (cachedSettings && cachedSettings.length > 0) {
        set({
          loadError: `${errorMessage} (using cached data)`,
          isLoading: false,
        });
      } else {
        set({ loadError: errorMessage, isLoading: false });
      }
    }
  },

  saveConfig: async () => {
    const state = get();

    // Don't save if there are validation errors
    if (!state.isValid()) {
      set({ saveError: 'Please fix validation errors before saving' });
      return false;
    }

    if (Object.keys(state.pendingChanges).length === 0) {
      return true;
    }

    set({ isSaving: true, saveError: null });

    try {
      // Save each pending change to the backend
      const savePromises = Object.entries(state.pendingChanges).map(async ([key, value]) => {
        // Skip readonly fields
        const setting = state.settings.find((s) => s.key === key);
        if (setting?.readonly) {
          return { skipped: true, key };
        }

        // Map frontend keys to backend keys
        const backendKey = mapFrontendKeyToBackend(key);

        const response = await fetch(`${API_BASE}/value`, {
          method: 'PUT',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ key: backendKey, value }),
        });

        if (!response.ok) {
          const errorData = await response.json().catch(() => ({}));
          throw new Error(errorData.detail || `Failed to save ${key}: ${response.statusText}`);
        }

        return response.json();
      });

      await Promise.all(savePromises);

      // Apply changes locally after successful save
      const updatedSettings = state.settings.map((setting) => {
        if (setting.key in state.pendingChanges) {
          return { ...setting, value: state.pendingChanges[setting.key] };
        }
        return setting;
      });

      // Update localStorage cache with new values
      saveToLocalStorage(updatedSettings);

      set({
        settings: updatedSettings,
        originalValues: buildOriginalValues(updatedSettings),
        pendingChanges: {},
        dirtyFields: {},
        validationErrors: {},
        hasUnsavedChanges: false,
        isSaving: false,
      });

      return true;
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Failed to save configuration';
      set({ saveError: errorMessage, isSaving: false });
      return false;
    }
  },

  updateConnectionStatus: (connection, status, latency) => {
    set((state) => {
      const newConnections = {
        ...state.systemHealth.connections,
        [connection]: status,
      };
      const newLatencies = {
        ...state.systemHealth.latencies,
        [connection]: latency,
      };
      const { status: overallStatus, percentage } = computeOverallHealth(newConnections);

      return {
        systemHealth: {
          ...state.systemHealth,
          overall: overallStatus,
          percentage,
          connections: newConnections,
          latencies: newLatencies,
        },
      };
    });
  },

  updateSectionHealth: (sectionId, health) => {
    set((state) => ({
      sectionHealth: state.sectionHealth.map((s) =>
        s.id === sectionId ? { ...s, ...health } : s
      ),
    }));
  },
}));

export default useConfigStore;
