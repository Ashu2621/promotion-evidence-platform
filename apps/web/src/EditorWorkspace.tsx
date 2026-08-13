import { useEffect, useRef, useState } from "react";
import { Extension, mergeAttributes, Node } from "@tiptap/core";
import Bold from "@tiptap/extension-bold";
import Document from "@tiptap/extension-document";
import Heading from "@tiptap/extension-heading";
import { BulletList, ListItem, ListKeymap, OrderedList } from "@tiptap/extension-list";
import Paragraph from "@tiptap/extension-paragraph";
import Text from "@tiptap/extension-text";
import { EditorContent, useEditor } from "@tiptap/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  GatewayError,
  getEditorDocument,
  saveEditorDocument,
} from "./api";

const Article = Node.create({
  name: "article",
  group: "block",
  content: "block+",
  parseHTML: () => [{ tag: "article" }],
  renderHTML: ({ HTMLAttributes }) => ["article", mergeAttributes(HTMLAttributes), 0],
});

const Section = Node.create({
  name: "section",
  group: "block",
  content: "block+",
  parseHTML: () => [{ tag: "section" }],
  renderHTML: ({ HTMLAttributes }) => ["section", mergeAttributes(HTMLAttributes), 0],
});

const StableChunkIdentity = Extension.create({
  name: "stableChunkIdentity",
  addGlobalAttributes() {
    return [{
      types: ["heading", "paragraph", "listItem"],
      attributes: {
        dataChunkId: {
          default: null,
          parseHTML: (element) => element.getAttribute("data-chunk-id"),
          renderHTML: (attributes) => attributes.dataChunkId
            ? { "data-chunk-id": String(attributes.dataChunkId) }
            : {},
        },
      },
    }];
  },
});

const errorMessage = (error: unknown) => error instanceof GatewayError
  ? error.message
  : "The controlled document could not be saved.";

export default function EditorWorkspace({ packetId, documentId, editable }: {
  packetId: string; documentId: string; editable: boolean;
}) {
  const client = useQueryClient();
  const touched = useRef(new Set<string>());
  const [touchedIds, setTouchedIds] = useState<string[]>([]);
  const source = useQuery({
    queryKey: ["editor-document", packetId, documentId],
    queryFn: ({ signal }) => getEditorDocument(packetId, documentId, signal),
  });
  const editor = useEditor({
    extensions: [
      Document, Article, Section, Paragraph, Text,
      Heading.configure({ levels: [1, 2, 3, 4, 5, 6] }),
      Bold, BulletList, OrderedList, ListItem, ListKeymap, StableChunkIdentity,
    ],
    editable,
    onUpdate: ({ editor: current }) => {
      const selection = current.state.selection.$from;
      for (let depth = selection.depth; depth > 0; depth -= 1) {
        const chunkId = selection.node(depth).attrs.dataChunkId as unknown;
        if (typeof chunkId === "string" && chunkId) {
          touched.current.add(chunkId);
          setTouchedIds([...touched.current].sort());
          break;
        }
      }
    },
  });
  useEffect(() => editor.setEditable(editable), [editable, editor]);
  useEffect(() => {
    if (!source.data) return;
    editor.commands.setContent(source.data.content_html, { emitUpdate: false });
    touched.current.clear();
    setTouchedIds([]);
  }, [editor, source.data?.edit_version, source.data?.content_html]);
  const save = useMutation({
    mutationFn: async () => {
      if (!source.data) throw new Error("Editor is not ready.");
      return saveEditorDocument(
        packetId, source.data, editor.getHTML(), [...touched.current].sort(),
      );
    },
    onSuccess: async () => {
      touched.current.clear();
      setTouchedIds([]);
      await Promise.all([
        client.invalidateQueries({ queryKey: ["editor-document", packetId, documentId] }),
        client.invalidateQueries({ queryKey: ["documents", packetId] }),
      ]);
    },
  });

  if (source.isLoading) return <div className="editorShell editorLoading">Loading editor…</div>;
  if (source.error) return <p className="formError" role="alert">{errorMessage(source.error)}</p>;
  return <section className="workspacePreview" aria-label="Identity-preserving document editor">
    <div className="editorShell">
      <div className="editorToolbar" aria-label="Editor toolbar">
        <button type="button" onClick={() => editor.chain().focus().toggleBold().run()}
          disabled={!editable}>Bold</button>
        <button type="button" onClick={() => editor.chain().focus().toggleBulletList().run()}
          disabled={!editable}>List</button>
        <span>{String(touchedIds.length)} modified chunk(s)</span>
        <button type="button" onClick={() => save.mutate()}
          disabled={!editable || touchedIds.length === 0 || save.isPending}>
          {save.isPending ? "Saving…" : "Save controlled edit"}
        </button>
      </div>
      <EditorContent editor={editor} />
      <div className="evidenceNote">
        <span>Evidence gate</span> Stable chunk IDs and citation order are validated on every save.
      </div>
    </div>
    {save.error && <p className="formError" role="alert">{errorMessage(save.error)}</p>}
  </section>;
}
