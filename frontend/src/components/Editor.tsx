"use client";
import { useEffect, useRef } from "react";
import { EditorView, basicSetup } from "codemirror";
import { python } from "@codemirror/lang-python";
import { oneDark } from "@codemirror/theme-one-dark";
import { keymap, placeholder } from "@codemirror/view";
import { Compartment, EditorState } from "@codemirror/state";

export default function Editor({
  disabled,
  initial,
  line,
  change,
  run,
}: {
  disabled: boolean;
  initial: string;
  line?: number | null;
  change: (value: string) => void;
  run: () => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const handler = useRef(run);
  const view = useRef<EditorView | null>(null);
  const lock = useRef(new Compartment());
  useEffect(() => {
    handler.current = run;
  }, [run]);
  useEffect(() => {
    if (!host.current) return;
    const editor = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: initial,
        extensions: [
          basicSetup,
          lock.current.of(EditorState.readOnly.of(false)),
          python(),
          oneDark,
          EditorState.tabSize.of(4),
          EditorView.contentAttributes.of({ "aria-label": "CadQuery Python 源码", spellcheck: "false" }),
          EditorView.theme({
            "&": { fontSize: "13px", background: "#0d1118", height: "100%" },
            ".cm-scroller": { fontFamily: "var(--mono)", lineHeight: "1.7" },
            ".cm-content": { padding: "16px 0" },
            ".cm-line": { padding: "0 18px" },
            ".cm-gutters": { background: "#11161e", color: "#94a3b9", borderRight: "1px solid #252c38" },
            ".cm-activeLine": { backgroundColor: "#242e3b66" },
            ".cm-activeLineGutter": { backgroundColor: "#202833", color: "#ebeef4" },
          }),
          placeholder("输入 CadQuery Python 脚本。第一条赋值为 PARAMS 字典，最终实体赋给 result。"),
          keymap.of([
            {
              key: "Mod-Enter",
              run: () => {
                handler.current();
                return true;
              },
            },
          ]),
          EditorView.updateListener.of((update) => {
            if (update.docChanged) change(update.state.doc.toString());
          }),
        ],
      }),
    });
    view.current = editor;
    if (line && line <= editor.state.doc.lines) {
      const at = editor.state.doc.line(line);
      editor.dispatch({
        selection: { anchor: at.from },
        effects: EditorView.scrollIntoView(at.from, { y: "center" }),
      });
    }
    editor.focus();
    return () => {
      view.current = null;
      editor.destroy();
    };
  }, [initial, line, change]);
  useEffect(() => {
    view.current?.dispatch({ effects: lock.current.reconfigure(EditorState.readOnly.of(disabled)) });
  }, [disabled, initial]);
  return <div className="code-editor" ref={host} />;
}
