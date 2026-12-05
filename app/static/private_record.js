// Browser permission and a visible start gesture are required for each session.
let recorder = null;
let stream = null;
let token = "";
let rootAssetId = null;
let uploadQueue = Promise.resolve();
let uploadCount = 0;
let pendingUploads = 0;
let active = false;
let stopping = false;
let segmentTimer = null;
let session = null;
let attempt = 0;
let finishing = false;
let awaitingStop = false;
const byId = id => document.getElementById(id);
const status = message => { byId("status").textContent = message; };

async function loadProfiles() {
  try {
    const response = await fetch("/api/profiles", {cache: "no-store"});
    const data = await response.json();
    const select = byId("profile");
    for (const profile of data.profiles || []) {
      const option = document.createElement("option");
      option.value = profile.id;
      option.textContent = profile.name;
      select.appendChild(option);
    }
  } catch (_) { status("Could not load profile labels."); }
}

async function uploadChunk(blob, capturedAt) {
  if (!blob.size) return;
  const body = new FormData();
  body.append("profile_id", session.profileId);
  body.append("kind", session.kind);
  body.append("consent_ref", session.consentRef);
  body.append("captured_at", String(capturedAt));
  if (rootAssetId) body.append("parent_id", rootAssetId);
  body.append("file", new File([blob], session.kind + "-segment.webm",
                                {type: session.kind + "/webm"}));
  const response = await fetch("/api/private-media/assets", {
    method: "POST", headers: {Authorization: "Bearer " + token}, body,
    cache: "no-store",
  });
  if (!response.ok) throw new Error("Upload failed (HTTP " + response.status + ")");
  const result = await response.json();
  if (!rootAssetId) rootAssetId = result.asset.id;
  uploadCount += 1;
  if (!stopping) status("Recording. " + uploadCount + " private segment(s) saved.");
}

function stopTracks() {
  if (stream) for (const track of stream.getTracks()) track.stop();
  stream = null;
}

function stopRecording() {
  if (!active || stopping) return;
  stopping = true;
  attempt += 1; // Late browser grants must never restart capture.
  if (segmentTimer) clearTimeout(segmentTimer);
  segmentTimer = null;
  const recording = recorder && recorder.state !== "inactive";
  if (recording) {
    awaitingStop = true;
    recorder.stop();
  }
  stopTracks(); // Release devices immediately, before any upload completes.
  window.ArcPermissions.cancel();
  status("Capture stopped. Saving queued segments…");
  if (!awaitingStop) finishRecording();
}

async function finishRecording() {
  if (finishing) return;
  finishing = true;
  try {
    await uploadQueue;
    status("Stopped. " + uploadCount + " private segment(s) saved.");
  } catch (error) { status(error.message + ". Some segments may be missing."); }
  stopTracks();
  recorder = null;
  active = false;
  stopping = false;
  token = "";
  session = null;
  byId("start").disabled = false;
  byId("stop").disabled = true;
}

function startSegment() {
  if (stopping || !stream) return;
  recorder = new MediaRecorder(stream, {
    mimeType: session.mime, audioBitsPerSecond: 64000,
    ...(session.kind === "video" ? {videoBitsPerSecond: 2000000} : {}),
  });
  recorder.ondataavailable = event => {
    const capturedAt = Date.now() / 1000; // source clock claim, distinct from server ingest time
    if (!event.data.size) return;
    pendingUploads += 1;
    uploadQueue = uploadQueue.then(() => uploadChunk(event.data, capturedAt))
      .then(() => { pendingUploads -= 1; }, error => { pendingUploads -= 1; throw error; });
    if (pendingUploads > 3) {
      stopRecording();
      status("Uploads are behind; stopping capture. Wait for saved segments.");
    }
    uploadQueue.catch(error => {
      if (!stopping) stopRecording();
      status(error.message + ". Capture stopped; inspect saved segments before retrying.");
    });
  };
  recorder.onstop = () => {
    awaitingStop = false;
    if (segmentTimer) clearTimeout(segmentTimer);
    segmentTimer = null;
    if (stopping || !stream || !stream.active) {
      finishRecording();
    } else {
      try { startSegment(); }
      catch (error) {
        stopRecording();
        status("Could not start the next segment: " + error.name);
      }
    }
  };
  recorder.start();
  segmentTimer = setTimeout(() => {
    if (recorder && recorder.state !== "inactive") {
      awaitingStop = true;
      recorder.stop();
    }
  }, 30000);
}

async function startRecording() {
  if (active) return;
  token = byId("token").value;
  const profileId = byId("profile").value;
  const consentRef = byId("consent").value.trim();
  const kind = byId("source").value;
  if (token.length < 32 || !profileId || !consentRef) {
    status("Enter an administrator token, profile and active consent ID first.");
    token = "";
    return;
  }
  const mime = kind === "audio" ? "audio/webm" : "video/webm";
  if (!navigator.mediaDevices || typeof MediaRecorder === "undefined" ||
      !MediaRecorder.isTypeSupported(mime)) {
    status("This browser does not support the selected WebM recording format.");
    token = "";
    return;
  }
  finishing = false;
  awaitingStop = false;
  uploadCount = 0;
  pendingUploads = 0;
  uploadQueue = Promise.resolve();
  const currentAttempt = ++attempt;
  active = true;
  stopping = false;
  byId("start").disabled = true;
  byId("stop").disabled = false;
  status("Review the permission card. No capture has started.");
  try {
    const acquired = await window.ArcPermissions.capture(kind);
    if (currentAttempt !== attempt || stopping) {
      for (const track of acquired.getTracks()) track.stop();
      return;
    }
    stream = acquired;
    for (const track of stream.getTracks()) track.addEventListener("ended", stopRecording, {once: true});
    session = {profileId, consentRef, kind, mime};
    rootAssetId = null;
    uploadCount = 0;
    pendingUploads = 0;
    uploadQueue = Promise.resolve();
    active = true;
    stopping = false;
    byId("token").value = "";
    byId("start").disabled = true;
    byId("stop").disabled = false;
    status("Recording. Browser permission granted; saving complete 30-second segments.");
    startSegment();
  } catch (error) {
    if (currentAttempt !== attempt) return;
    window.ArcPermissions.cancel();
    stopTracks();
    token = "";
    session = null;
    active = false;
    byId("start").disabled = false;
    byId("stop").disabled = true;
    status(error.name === "AbortError" ? "Cancelled. No capture started." : "Capture permission or recording failed: " + error.name);
  }
}

byId("start").addEventListener("click", startRecording);
byId("stop").addEventListener("click", stopRecording);
window.addEventListener("beforeunload", event => {
  if (active) {
    stopRecording();
    event.preventDefault(); event.returnValue = "";
  }
});
window.addEventListener("pagehide", stopRecording);
loadProfiles();
