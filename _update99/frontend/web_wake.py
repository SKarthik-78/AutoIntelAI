"""Hands-free "Hey AutoIntel" listening inside the Streamlit web app (Chrome / Edge).

Uses the browser's continuous speech recognition. When the wake word is heard, the spoken command is
typed into the assistant box and submitted, so no button press is needed.
"""
from __future__ import annotations

WAKE_JS = r"""
<div id="st" style="font:13px system-ui;color:#0f766e;padding:2px 4px">Hands-free: starting...</div>
<script>
(function () {
  const status = document.getElementById('st');
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { status.textContent = 'Hands-free needs Chrome or Edge.'; return; }
  const doc = (function () { try { return window.parent.document; } catch (e) { return document; } })();
  const WAKE = /\bhey\s*auto\s*intel{1,2}\b|\bok\s*auto\s*intel{1,2}\b|\bhello\s*auto\s*intel{1,2}\b/i;
  let awaiting = false, stopped = false;

  function submit(text) {
    const box = doc.querySelector('textarea[placeholder^="Ask about"]') ||
                doc.querySelector('[data-testid="stChatInputTextArea"]');
    if (!box) { status.textContent = 'Open the AI Assistant page first.'; return false; }
    const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
    setter.call(box, text);
    box.dispatchEvent(new Event('input', { bubbles: true }));
    box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }));
    return true;
  }

  function handle(raw) {
    const text = (raw || '').trim();
    const m = text.match(WAKE);
    if (m) {
      const cmd = text.slice(m.index + m[0].length).replace(/^[\s,.:;-]+/, '');
      if (cmd) { awaiting = false; status.textContent = 'Heard: ' + cmd; submit(cmd); }
      else { awaiting = true; status.textContent = 'Yes? Say your question...'; }
    } else if (awaiting && text) {
      awaiting = false; status.textContent = 'Heard: ' + text; submit(text);
    }
  }
  window.__autointelHandle = handle;

  const rec = new SR();
  rec.continuous = true; rec.interimResults = false; rec.lang = 'en-IN';
  rec.onresult = e => { for (let i = e.resultIndex; i < e.results.length; i++) if (e.results[i].isFinal) handle(e.results[i][0].transcript); };
  rec.onstart = () => { if (!awaiting) status.textContent = 'Hands-free on: say "Hey AutoIntel ..."'; };
  rec.onerror = e => { status.textContent = 'Mic: ' + e.error; if (e.error === 'not-allowed') stopped = true; };
  rec.onend = () => { if (!stopped) { try { rec.start(); } catch (e) {} } };
  try { rec.start(); } catch (e) {}
  window.__autointelStop = () => { stopped = true; rec.stop(); };
})();
</script>
"""


def render_web_wake() -> None:
    """Shows a toggle; when on, starts continuous wake-word listening in the browser."""
    import streamlit as st
    import streamlit.components.v1 as components

    if st.toggle("Hands-free: say \"Hey AutoIntel\" (Chrome or Edge)", key="web_wake_on"):
        try:
            st.iframe(WAKE_JS, height=34)  # newer Streamlit (components.v1.html is being removed)
        except Exception:
            components.html(WAKE_JS, height=34)
