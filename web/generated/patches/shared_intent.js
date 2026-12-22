(function () {
  'use strict';

  if (window.__AG_SHARED_INTENT__) return;
  window.__AG_SHARED_INTENT__ = true;

  var pendingText = null;
  var retryTimer = null;

  function findChatInput() {
    var candidates = document.querySelectorAll(
      'textarea:not([disabled]):not([readonly]), [contenteditable="true"][role="textbox"], [contenteditable="true"]'
    );
    var best = null;
    for (var i = 0; i < candidates.length; i++) {
      var el = candidates[i];
      var rect = el.getBoundingClientRect();
      if (rect.width > 40 && rect.height > 16) {
        best = el;
      }
    }
    return best;
  }

  function insertTextIntoElement(el, text) {
    try {
      el.focus();
      if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') {
        var proto = el.tagName === 'TEXTAREA'
          ? window.HTMLTextAreaElement.prototype
          : window.HTMLInputElement.prototype;
        var setter = Object.getOwnPropertyDescriptor(proto, 'value');
        var nextVal = el.value ? (el.value + '\n' + text) : text;
        if (setter && setter.set) {
          setter.set.call(el, nextVal);
        } else {
          el.value = nextVal;
        }
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
        return true;
      }

      if (el.isContentEditable) {
        var ok = false;
        try {
          ok = document.execCommand('insertText', false, text);
        } catch (e) {}
        if (!ok) {
          el.textContent = el.textContent ? (el.textContent + '\n' + text) : text;
          el.dispatchEvent(new InputEvent('input', { bubbles: true, data: text, inputType: 'insertText' }));
        }
        return true;
      }
    } catch (e) {
      console.warn('[AGY SharedIntent] insert failed:', e);
    }
    return false;
  }

  function flushPending(attemptsLeft) {
    if (!pendingText) return;
    var el = findChatInput();
    if (el && insertTextIntoElement(el, pendingText)) {
      console.log('[AGY SharedIntent] Inserted shared text into chat input.');
      pendingText = null;
      return;
    }
    if (attemptsLeft > 0) {
      retryTimer = setTimeout(function () {
        flushPending(attemptsLeft - 1);
      }, 400);
    }
  }

  window.__AG_RECEIVE_SHARED_TEXT__ = function (text) {
    if (!text || typeof text !== 'string') return;
    pendingText = text;
    if (retryTimer) clearTimeout(retryTimer);
    flushPending(25);
  };
})();

