'use strict';
// Render Markdown into an allowlisted DOM. Marked only tokenises; raw HTML in a
// transcription is shown as text and never executed.
window.renderMarkdown = (() => {
  const el = (tag, text) => { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; return e; };
  const decode = (text) => {
    const t = document.createElement('textarea'); t.innerHTML = String(text || ''); return t.value;
  };
  function inline(tokens, parent) {
    for (const token of tokens || []) {
      let node;
      switch (token.type) {
        case 'strong': case 'em': case 'del':
          node = el(token.type); inline(token.tokens, node); break;
        case 'codespan': node = el('code', decode(token.text)); break;
        case 'br': node = el('br'); break;
        case 'link':
          if (/^https?:\/\//i.test(token.href)) {
            node = el('a'); node.href = token.href; node.target = '_blank'; node.rel = 'noopener noreferrer';
            inline(token.tokens, node);
          } else { node = el('span'); inline(token.tokens, node); }
          break;
        case 'image': node = el('span', '[' + (token.text || 'image') + ']'); break;
        case 'text':
          if (token.tokens) { node = el('span'); inline(token.tokens, node); }
          else node = document.createTextNode(decode(token.text));
          break;
        default: node = document.createTextNode(token.raw || '');
      }
      parent.appendChild(node);
    }
  }
  function block(tokens, parent) {
    for (const token of tokens || []) {
      let node;
      switch (token.type) {
        case 'space': continue;
        case 'heading': node = el('h' + Math.min(6, Math.max(1, token.depth))); inline(token.tokens, node); break;
        case 'paragraph': node = el('p'); inline(token.tokens, node); break;
        case 'text': node = el('p'); if (token.tokens) inline(token.tokens, node); else node.textContent = decode(token.text); break;
        case 'blockquote': node = el('blockquote'); block(token.tokens, node); break;
        case 'code': node = el('pre'); node.appendChild(el('code', token.text)); break;
        case 'hr': node = el('hr'); break;
        case 'list':
          node = el(token.ordered ? 'ol' : 'ul');
          if (token.ordered && token.start && token.start !== 1) node.start = token.start;
          for (const item of token.items) { const li = el('li'); block(item.tokens, li); node.appendChild(li); }
          break;
        case 'table': {
          node = el('table');
          const head = el('thead'), tr = el('tr');
          for (const cell of token.header) { const th = el('th'); inline(cell.tokens, th); tr.appendChild(th); }
          head.appendChild(tr); node.appendChild(head);
          const body = el('tbody');
          for (const row of token.rows) {
            const r = el('tr');
            for (const cell of row) { const td = el('td'); inline(cell.tokens, td); r.appendChild(td); }
            body.appendChild(r);
          }
          node.appendChild(body); break;
        }
        default: node = el('p', token.raw || '');
      }
      parent.appendChild(node);
    }
  }
  return function render(text) {
    const root = el('div'); root.className = 'prose';
    try { block(marked.lexer(String(text || ''), { gfm: true, breaks: true }), root); }
    catch (_) { root.appendChild(el('pre', String(text || ''))); }
    return root;
  };
})();
