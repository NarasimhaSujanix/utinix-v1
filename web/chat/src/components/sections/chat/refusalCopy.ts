import type { Message } from "components/blocks/types";

type RefusalType = NonNullable<Message["refusalType"]>;

export interface RefusalCopy {
  title: string;
  hint: string;
}

export const refusalCopy = (type: RefusalType | undefined): RefusalCopy => {
  switch (type) {
    case "not_permitted":
      return {
        title: "I can't share that here.",
        hint: "This is outside what your role is allowed to see. Ask your admin if you need access.",
      };
    case "out_of_scope":
      return {
        title: "That's outside what I can help with.",
        hint: "Try the team or system that owns this topic — I'm not set up to answer it.",
      };
    case "not_found":
      return {
        title: "I couldn't find anything that answers this.",
        hint: "Nothing in the sources I can see covers it. Try rephrasing, or check with a colleague who may have access.",
      };
    default:
      return {
        title: "I couldn't answer this.",
        hint: "Try rephrasing, or start a new chat.",
      };
  }
};
