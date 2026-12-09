(() => {
  "use strict";

  const root = window;
  const MarkdownIt = root.markdownit;
  const purifier = root.DOMPurify;
  const allowedTags = [
    "a", "blockquote", "br", "code", "del", "div", "em",
    "h1", "h2", "h3", "h4", "h5", "h6", "hr",
    "li", "ol", "p", "pre", "span", "strong", "table",
    "tbody", "td", "th", "thead", "tr", "ul"
  ];
  const sanitizeOptions = {
    ALLOWED_TAGS: allowedTags,
    ALLOWED_ATTR: ["href", "title", "target", "rel", "class", "start", "colspan", "rowspan", "scope"],
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
    ALLOW_UNKNOWN_PROTOCOLS: false,
    FORBID_TAGS: ["audio", "embed", "form", "iframe", "img", "input", "math", "object", "script", "style", "svg", "textarea", "video"],
    FORBID_ATTR: ["style"],
    RETURN_DOM_FRAGMENT: true
  };

  let parser = null;
  if (typeof MarkdownIt === "function") {
    parser = MarkdownIt({
      html: false,
      linkify: true,
      breaks: false,
      typographer: false,
      maxNesting: 20
    });
    // Model output must not trigger remote image requests. Image attachments
    // are handled by the existing, separately validated multimodal path.
    parser.disable("image");

    const defaultLinkOpen = parser.renderer.rules.link_open
      || ((tokens, index, options, env, renderer) => renderer.renderToken(tokens, index, options));
    parser.renderer.rules.link_open = (tokens, index, options, env, renderer) => {
      const token = tokens[index];
      const href = token.attrGet("href") || "";
      if (/^https?:\/\//i.test(href)) {
        token.attrSet("target", "_blank");
        token.attrSet("rel", "noopener noreferrer");
      }
      return defaultLinkOpen(tokens, index, options, env, renderer);
    };

    const defaultTableOpen = parser.renderer.rules.table_open
      || ((tokens, index, options, env, renderer) => renderer.renderToken(tokens, index, options));
    const defaultTableClose = parser.renderer.rules.table_close
      || ((tokens, index, options, env, renderer) => renderer.renderToken(tokens, index, options));
    parser.renderer.rules.table_open = (tokens, index, options, env, renderer) =>
      '<div class="chat-table-wrap">' + defaultTableOpen(tokens, index, options, env, renderer);
    parser.renderer.rules.table_close = (tokens, index, options, env, renderer) =>
      defaultTableClose(tokens, index, options, env, renderer) + "</div>";
  }

  function addCodeBlockCopyControls(target) {
    const actions = root.betterVRAMdMessageActions;
    if (!actions || typeof actions.createCopyButton !== "function") return;
    target.querySelectorAll("pre").forEach((pre) => {
      if (pre.parentElement?.classList.contains("chat-code-block")) return;
      const wrapper = document.createElement("div");
      wrapper.className = "chat-code-block";
      const toolbar = document.createElement("div");
      toolbar.className = "chat-code-toolbar";
      const code = pre.querySelector("code") || pre;
      const copyButton = actions.createCopyButton(
        () => code.textContent || "",
        {
          onCopied: () => root.dispatchEvent(new CustomEvent("bettervramd:code-copied")),
          onError: () => root.dispatchEvent(new CustomEvent("bettervramd:code-copy-failed")),
        },
        "Copy code block",
      );
      copyButton.classList.add("code-copy-button");
      copyButton.textContent = "Copy code";
      toolbar.appendChild(copyButton);
      pre.parentNode.insertBefore(wrapper, pre);
      wrapper.append(toolbar, pre);
    });
  }

  function render(target, markdown) {
    if (!target) return false;
    const source = markdown == null ? "" : String(markdown);
    if (!parser || !purifier || typeof purifier.sanitize !== "function") {
      // Fail closed: without both libraries, show literal text rather than
      // inserting parser output that has not passed the sanitizer.
      target.textContent = source;
      return false;
    }
    try {
      const generatedHtml = parser.render(source);
      const safeFragment = purifier.sanitize(generatedHtml, sanitizeOptions);
      if (!safeFragment || safeFragment.nodeType !== 11) {
        target.textContent = source;
        return false;
      }
      target.replaceChildren(safeFragment);
      addCodeBlockCopyControls(target);
      return true;
    } catch (error) {
      target.textContent = source;
      return false;
    }
  }

  function createStreamRenderer(target) {
    let latest = "";
    let frameId = null;

    function update(markdown) {
      latest = markdown == null ? "" : String(markdown);
      if (frameId !== null) return;
      if (typeof root.requestAnimationFrame !== "function") {
        render(target, latest);
        return;
      }
      frameId = root.requestAnimationFrame(() => {
        frameId = null;
        render(target, latest);
      });
    }

    function flush(markdown) {
      if (arguments.length) latest = markdown == null ? "" : String(markdown);
      if (frameId !== null && typeof root.cancelAnimationFrame === "function") {
        root.cancelAnimationFrame(frameId);
      }
      frameId = null;
      return render(target, latest);
    }

    function cancel() {
      if (frameId !== null && typeof root.cancelAnimationFrame === "function") {
        root.cancelAnimationFrame(frameId);
      }
      frameId = null;
    }

    return { update, flush, cancel };
  }

  root.betterVRAMdMarkdownRenderer = {
    render,
    createStreamRenderer,
    isReady: Boolean(parser && purifier && typeof purifier.sanitize === "function"),
    versions: { markdownIt: "14.3.1", dompurify: "3.4.17" }
  };
})();
