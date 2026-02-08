import { create } from 'zustand';

export interface ToolCall {
  id: string;
  name: string;
  inputSummary: string;
  resultSummary?: string;
  status: 'running' | 'completed' | 'error';
  startedAt: number;
  completedAt?: number;
}

export interface Message {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  messageType?: 'text' | 'tool_use' | 'thinking' | 'error';
  toolCalls?: ToolCall[];
  metadata?: Record<string, unknown>;
  createdAt: number;
}

interface ChatState {
  messages: Message[];
  isLoading: boolean;
  historyLoaded: boolean;

  addMessage: (message: Message) => void;
  updateMessage: (id: string, updates: Partial<Message>) => void;
  setMessages: (messages: Message[]) => void;
  setLoading: (loading: boolean) => void;

  fetchHistory: () => Promise<void>;
}

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8765';

export const useChatStore = create<ChatState>((set, get) => ({
  messages: [],
  isLoading: false,
  historyLoaded: false,

  addMessage: (message) =>
    set((state) => ({ messages: [...state.messages, message] })),

  updateMessage: (id, updates) =>
    set((state) => ({
      messages: state.messages.map((m) =>
        m.id === id ? { ...m, ...updates } : m,
      ),
    })),

  setMessages: (messages) => set({ messages }),

  setLoading: (loading) => set({ isLoading: loading }),

  fetchHistory: async () => {
    if (get().historyLoaded) return;

    try {
      const res = await fetch(`${API_BASE}/api/chat/history`);
      if (!res.ok) {
        set({ historyLoaded: true });
        return;
      }
      const data = await res.json();
      const msgs = Array.isArray(data) ? data : data.messages;
      if (Array.isArray(msgs)) {
        set({ messages: msgs, historyLoaded: true });
      } else {
        set({ historyLoaded: true });
      }
    } catch {
      // API not available yet — start with empty history
      set({ historyLoaded: true });
    }
  },
}));

export default useChatStore;
