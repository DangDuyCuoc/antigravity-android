(function () {
  'use strict';

  if (window.__AG_AUTO_RECOVERY__) return;
  window.__AG_AUTO_RECOVERY__ = true;

  console.log('[AGY AutoRecovery v2] Installed smart resume & anti-freeze watchdog.');

  var isChecking = false;
  var pageBootTime = Date.now();
  var lastMutationTime = Date.now();
  var hiddenAt = 0;
  var resumeCheckTimer = null;

  if (!sessionStorage.getItem('__agy_last_reload__')) {
    sessionStorage.setItem('__agy_last_reload__', String(pageBootTime));
  }

  // Track DOM mutations: never interrupt while AI is actively streaming
  try {
    if (window.MutationObserver) {
      var observer = new MutationObserver(function () {
        lastMutationTime = Date.now();
      });
      observer.observe(document.documentElement || document.body, {
        childList: true,
        subtree: true,
        characterData: true
      });
    }
  } catch (e) {}

  function hasDraftInput() {
    try {
      var els = document.querySelectorAll('textarea, [contenteditable="true"]');
      for (var i = 0; i < els.length; i++) {
        var el = els[i];
        var val = (el.tagName === 'TEXTAREA' ? el.value : el.innerText) || '';
        if (val.trim().length > 0) return true;
      }
    } catch (e) {}
    return false;
  }

  function isUiWorking() {
    try {
      var text = document.body ? document.body.innerText : '';
      if (
        text.indexOf('Working') !== -1 ||
        text.indexOf('Thinking') !== -1 ||
        text.indexOf('Running') !== -1
      ) {
        return true;
      }
      var stopBtn = document.querySelector(
        'button[aria-label*="Stop"], button[aria-label*="Cancel"], [data-testid*="stop"], [data-testid*="cancel"]'
      );
      if (stopBtn) return true;

      var redSquare = document.querySelector(
        'button svg rect, button svg [fill*="rgb(239, 68, 68)"], button svg [fill*="#ef4444"], button .bg-red-500'
      );
      if (redSquare) return true;
    } catch (e) {}
    return false;
  }

  function safeReload(reason) {
    if (hasDraftInput()) {
      console.log('[AGY AutoRecovery] Skip reload because user has draft input.');
      return;
    }
    var now = Date.now();
    var lastAuto = parseInt(sessionStorage.getItem('__agy_last_auto_reload__') || '0', 10);
    if (now - lastAuto < 15000) {
      return;
    }
    console.log('[AGY AutoRecovery] Auto-recovering UI: ' + reason);
    sessionStorage.setItem('__agy_last_reload__', String(now));
    sessionStorage.setItem('__agy_last_auto_reload__', String(now));
    setTimeout(function () {
      window.location.reload();
    }, 120);
  }

  function checkRecovery(forceZombieCheck, resumedAt) {
    if (isChecking) return;
    if (!isUiWorking()) return;
    if (hasDraftInput()) return;

    if (Date.now() - lastMutationTime < 1800) {
      return;
    }

    isChecking = true;
    var url = './task_status.json?_t=' + Date.now();
    fetch(url, { cache: 'no-store' })
      .then(function (res) {
        if (!res.ok) return null;
        return res.json();
      })
      .then(function (data) {
        isChecking = false;
        var lastReload = parseInt(sessionStorage.getItem('__agy_last_reload__') || '0', 10);

        if (
          data &&
          data.timestamp &&
          data.timestamp > lastReload &&
          Date.now() - data.timestamp > 1200 &&
          Date.now() - lastMutationTime > 1800 &&
          isUiWorking()
        ) {
          safeReload('Task completed (' + (data.title || '') + ') while UI stuck on Working');
          return;
        }

        if (
          forceZombieCheck &&
          resumedAt &&
          lastMutationTime < resumedAt &&
          isUiWorking()
        ) {
          safeReload('Detected frozen stream after background resume');
        }
      })
      .catch(function () {
        isChecking = false;
        if (
          forceZombieCheck &&
          resumedAt &&
          lastMutationTime < resumedAt &&
          isUiWorking()
        ) {
          safeReload('Detected frozen stream after background resume (offline check)');
        }
      });
  }

  function onAppResume() {
    var now = Date.now();
    var awayMs = hiddenAt ? (now - hiddenAt) : 0;
    hiddenAt = 0;

    if (resumeCheckTimer) clearTimeout(resumeCheckTimer);
    setTimeout(function () {
      checkRecovery(false, now);
    }, 1200);

    if (awayMs >= 12000) {
      resumeCheckTimer = setTimeout(function () {
        checkRecovery(true, now);
      }, 2800);
    }
  }

  window.addEventListener('agy:host-resume', onAppResume);

  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'hidden') {
      hiddenAt = Date.now();
    } else if (document.visibilityState === 'visible') {
      onAppResume();
    }
  });

  window.addEventListener('pagehide', function () {
    hiddenAt = Date.now();
  });

  setInterval(function () {
    if (document.visibilityState === 'visible' && isUiWorking()) {
      checkRecovery(false, 0);
    }
  }, 2500);
})();

