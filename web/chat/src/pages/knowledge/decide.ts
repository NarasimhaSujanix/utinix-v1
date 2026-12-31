import { knowledgeEdits, suggestionContent, type KnowledgeDocItem } from "services/api/knowledge";

/** What the owner is told. The server hands an approved file to Lens; the mock adds it at once. */
export const decided = (decision: "approve" | "reject"): string => {
  if (decision === "reject") return "Not added";
  return knowledgeEdits ? "Added to the collection" : "Approved. It can be found once it has been read";
};

/** Save the waiting file, so that it can be read before deciding. */
export const openSuggestion = async (collectionId: string, doc: KnowledgeDocItem): Promise<void> => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await suggestionContent(collectionId, doc.id));
  a.download = doc.name;
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); }, 1000);
};
