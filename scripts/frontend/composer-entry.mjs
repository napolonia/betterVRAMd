import { bootstrapTextareaMarkdown } from "@can3p/headless-mde/headless";
import { installComposerEditing } from "../../vramd/web/composer-editor.mjs";

const textarea = document.getElementById("chat-input");
const form = document.getElementById("chat-form");

if (textarea instanceof HTMLTextAreaElement && form instanceof HTMLFormElement) {
  window.betterVRAMdComposer = installComposerEditing(textarea, {
    bootstrapTextareaMarkdown,
    onSubmit: () => form.requestSubmit(),
  });
}
