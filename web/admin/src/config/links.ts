// Links out of the console. The chat app's address is set per build (VITE_CHAT_URL); without it,
// buttons that open the chat app are left out.
const chat: unknown = import.meta.env.VITE_CHAT_URL;

export const chatUrl: string | null = typeof chat === "string" && chat !== "" ? chat : null;
