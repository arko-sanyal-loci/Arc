/* Arc permission cards: page-lifetime choices only; browser/OS permission is separate. */
(() => {
  "use strict";
  let pending = null;
  let generation = 0;
  let notificationsAllowed = false;
  const streams = new Set();
  const notifications = new Set();
  const stop = stream => { for (const track of stream.getTracks()) track.stop(); };
  const abortError = () => new DOMException("Permission request cancelled", "AbortError");

  function cancel() {
    generation += 1;
    notificationsAllowed = false;
    if (pending) pending(false);
    for (const stream of streams) stop(stream);
    streams.clear();
    for (const notification of notifications) notification.close();
    notifications.clear();
  }

  function card(kind) {
    // A second request cancels the first; no implicit approval or saved grants.
    cancel();
    const epoch = generation;
    return new Promise(resolve => {
      const previous = document.activeElement;
      const dialog = document.createElement("dialog");
      dialog.className = "arc-permission-card";
      dialog.setAttribute("aria-labelledby", "arc-permission-title");
      dialog.setAttribute("aria-describedby", "arc-permission-detail");
      const media = kind !== "notifications";
      dialog.innerHTML = `<h2 id="arc-permission-title">${media ? "Review recording access" : "Review notification access"}</h2>
        <p id="arc-permission-detail">${media
          ? "This feature records and saves. While recording, complete 30-second segments and a final segment upload to the connected Arc server. The server stores encrypted media in its private workspace; its administrator can access it. Recording can continue in a background tab. Review every choice below, or Cancel."
          : "Allow generic task status notifications during this page session. Notifications may appear on your desktop or lock screen. No message, profile, recording, or private history content will be included. This does not enable background sync or a task publisher."}</p>
        <p>${media ? "Only record people who have agreed. A profile label, administrator token, or consent reference is not proof of their permission. This card does not grant model, provider, or private history access." : "This choice does not grant access to your microphone, camera, models, or private history."}</p>
        <div data-choices></div>
        <p>Nothing is enabled by default. Continue opens the browser/OS permission step, which may use an existing browser grant. ${media ? "These choices apply to one recording only; restarting requires a new card." : "Notification approval applies only during this page session and clears on cancellation or navigation."}</p>
        <p><a href="/static/privacy_permissions.html" target="_blank" rel="noopener noreferrer">Privacy and permission practices (beta draft)</a></p>
        <p data-feedback role="status"></p>
        <div class="arc-permission-actions"><button type="button" data-cancel>Cancel</button><button type="button" data-allow disabled>Continue to browser permission</button></div>`;
      const choices = dialog.querySelector("[data-choices]");
      const required = kind === "video" ? ["microphone", "camera", "saving"] : [media ? "microphone" : "notifications", ...(media ? ["saving"] : [])];
      const boxes = required.map(name => {
        const label = document.createElement("label");
        const box = document.createElement("input");
        box.type = "checkbox";
        label.append(box, document.createTextNode(name === "saving"
          ? " I agree to upload and save this recording on the connected Arc server"
          : " I allow " + name + (media ? " for this recording" : " during this page session")));
        choices.append(label);
        return box;
      });
      const allow = dialog.querySelector("[data-allow]");
      const ready = () => boxes.every(box => box.checked);
      for (const box of boxes) box.addEventListener("change", () => { allow.disabled = !ready(); });
      const finish = accepted => {
        if (pending !== finish) return;
        pending = null;
        if (dialog.open && typeof dialog.close === "function") dialog.close();
        dialog.remove();
        if (previous && previous.isConnected) previous.focus();
        resolve(accepted && epoch === generation ? {epoch} : null);
      };
      pending = finish;
      dialog.querySelector("[data-cancel]").addEventListener("click", () => finish(false));
      dialog.addEventListener("cancel", event => { event.preventDefault(); finish(false); });
      dialog.addEventListener("close", () => finish(false));
      allow.addEventListener("click", () => { if (ready()) finish(true); });
      document.body.append(dialog);
      // Fail closed in browsers without accessible modal dialog support.
      if (typeof dialog.showModal !== "function") { finish(false); return; }
      try { dialog.showModal(); dialog.querySelector("[data-cancel]").focus(); }
      catch (_) { finish(false); }
    });
  }

  async function capture(kind) {
    if (!["audio", "video"].includes(kind)) throw new TypeError("Unknown recording source");
    const approval = await card(kind);
    if (!approval || approval.epoch !== generation) throw abortError();
    const acquired = await navigator.mediaDevices.getUserMedia({audio: true, video: kind === "video"});
    if (approval.epoch !== generation) { stop(acquired); throw abortError(); }
    streams.add(acquired);
    for (const track of acquired.getTracks()) track.addEventListener("ended", () => {
      // Revoking either device ends this capture session, including its other tracks.
      stop(acquired);
      streams.delete(acquired);
    }, {once: true});
    return acquired;
  }

  async function requestNotifications() {
    const approval = await card("notifications");
    if (!approval || approval.epoch !== generation || !("Notification" in window)) return false;
    const result = await Notification.requestPermission();
    notificationsAllowed = approval.epoch === generation && result === "granted";
    return notificationsAllowed;
  }
  function notifyGeneric() {
    if (!notificationsAllowed || !("Notification" in window) || Notification.permission !== "granted") return null;
    const notification = new Notification("Arc task status", {body: "A task status update is available. Open Arc to review.", tag: "arc-task-status"});
    notifications.add(notification);
    notification.addEventListener("close", () => notifications.delete(notification), {once: true});
    return notification;
  }
  const style = document.createElement("style");
  style.textContent = `.arc-permission-card{color-scheme:dark;box-sizing:border-box;background:#17221C;color:#F2F3E9;border:1px solid #425541;border-radius:14px;padding:24px;width:min(560px,calc(100vw - 32px));max-height:90vh;overflow:auto;font:15px/1.6 system-ui,sans-serif}.arc-permission-card::backdrop{background:rgba(0,0,0,.72)}.arc-permission-card h2{margin:0 0 12px;font-size:22px}.arc-permission-card p{margin:12px 0}.arc-permission-card label{display:block;margin:12px 0}.arc-permission-card input{margin-right:8px;accent-color:#C5F07A}.arc-permission-card a{color:#C5F07A}.arc-permission-card button{background:#101712;color:#F2F3E9;border:1px solid #688445;border-radius:8px;padding:10px 14px;font:inherit;cursor:pointer}.arc-permission-card button:disabled{opacity:.5;cursor:default}.arc-permission-card :focus-visible{outline:3px solid #C5F07A;outline-offset:3px}.arc-permission-actions{display:flex;flex-wrap:wrap;gap:12px;justify-content:flex-end}`;
  document.head.append(style);
  window.ArcPermissions = Object.freeze({capture, requestNotifications, notifyGeneric, cancel});
  window.addEventListener("pagehide", cancel);
  window.addEventListener("beforeunload", cancel);
})();
