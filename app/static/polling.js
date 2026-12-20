/* Cohors — polling adaptatif partagé (remplace les setInterval en continu des pages).
 *
 *   - setTimeout récursif : la requête suivante n'est planifiée qu'APRÈS la fin de la
 *     précédente — jamais deux requêtes en vol pour un même poller ;
 *   - pause quand l'onglet est caché (document.hidden), rafraîchissement immédiat au retour ;
 *   - backoff progressif sur erreur (×2 à chaque échec, plafonné à maxDelay) ;
 *   - l'intervalle est choisi par la page selon son état : `interval` est un nombre ou une
 *     fonction appelée à chaque planification (3 s si une simulation tourne, 30 s sinon…) ;
 *     renvoyer un nombre depuis `run()` fixe le délai suivant ; renvoyer false = échec
 *     (déclenche le backoff, sans exception) ;
 *   - stop() arrête définitivement le poller : un polling qui suit une tâche précise
 *     s'arrête quand la tâche est finie.
 *
 * Usage :
 *   const p = Polling.create({ run: load, interval: () => busy ? 3000 : 30000 });
 *   p.start();        // lance tout de suite, puis selon l'intervalle
 *   p.now();          // force un passage immédiat (bouton « rafraîchir »)
 *   p.stop();         // plus aucun passage
 */
(function () {
  "use strict";

  function create(options) {
    const run = options.run;
    const intervalOpt = options.interval;
    const maxDelay = options.maxDelay || 60000;
    let timer = null, stopped = false, running = false, started = false, failures = 0;

    function intervalMs() {
      const v = Number(typeof intervalOpt === "function" ? intervalOpt() : intervalOpt);
      return Math.max(1000, isFinite(v) && v > 0 ? v : 5000);
    }

    function clear() { if (timer) { clearTimeout(timer); timer = null; } }

    function schedule(delay) {
      if (stopped) return;
      clear();
      timer = setTimeout(tick, delay);
    }

    async function tick() {
      timer = null;
      if (stopped || running) return;
      if (document.hidden) return;          // repris par visibilitychange au retour
      running = true;
      let next = null, ok = true;
      try {
        const r = await run();
        if (typeof r === "number") next = r;
        else if (r === false) ok = false;
      } catch (e) {
        ok = false;
        if (typeof options.onError === "function") {
          try { options.onError(e); } catch (e2) { /* rien */ }
        }
      }
      running = false;
      if (stopped) return;
      if (!ok) {
        failures += 1;
        schedule(Math.min(intervalMs() * Math.pow(2, failures - 1), maxDelay));
        return;
      }
      failures = 0;
      schedule(next === null ? intervalMs() : Math.max(1000, next));
    }

    function onVisibility() {
      if (document.hidden) { clear(); return; }
      if (started && !stopped && !running) schedule(0);
    }
    document.addEventListener("visibilitychange", onVisibility);

    return {
      start: function () { if (started) return; started = true; stopped = false; schedule(0); },
      stop: function () { stopped = true; started = false; clear(); },
      now: function () { if (!stopped) schedule(0); },
      isRunning: function () { return running; },
    };
  }

  window.Polling = { create: create };
})();
