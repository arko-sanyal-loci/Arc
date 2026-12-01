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
  status("Recording. " + uploadCount + " private segment(s) saved.");
}

function stopTracks() {
  if (stream) for (const track of stream.getTracks()) track.stop();
  stream = null;
}

function stopRecording() {
  stopping = true;
  if (segmentTimer) clearTimeout(segmentTimer);
  segmentTimer = null;
  if (recorder && recorder.state !== "inactive") recorder.stop();
  status("Stopping and saving final segment…");
}

async function finishRecording() {
  try {
    await uploadQueue;
    status("Stopped. " + uploadCount + " private segment(s) saved.");
  } catch (error) { status(error.message + ". Some segments may be missing."); }
  stopTracks();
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
    if (pendingUploads > 3) {
      stopRecording();
      status("Uploads are behind; stopping capture. Wait for saved segments.");
    }
    uploadQueue = uploadQueue.then(() => uploadChunk(event.data, capturedAt))
      .then(() => { pendingUploads -= 1; }, error => { pendingUploads -= 1; throw error; });
    uploadQueue.catch(error => {
      if (!stopping) stopRecording();
      status(error.message + ". Capture stopped; inspect saved segments before retrying.");
    });
  };
  recorder.onstop = () => {
    if (segmentTimer) clearTimeout(segmentTimer);
    segmentTimer = null;
    if (stopping || !stream || !stream.active) {
      finishRecording();
    } else {
      try { startSegment(); }
      catch (error) {
        stopping = true;
        status("Could not start the next segment: " + error.name);
        finishRecording();
      }
    }
  };
  recorder.start();
  segmentTimer = setTimeout(() => {
    if (recorder && recorder.state !== "inactive") recorder.stop();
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
  try {
    stream = await navigator.mediaDevices.getUserMedia({audio: true, video: kind === "video"});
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
    stopTracks();
    token = "";
    session = null;
    active = false;
    byId("start").disabled = false;
    byId("stop").disabled = true;
    status("Capture permission or recording failed: " + error.name);
  }
}

byId("start").addEventListener("click", startRecording);
byId("stop").addEventListener("click", stopRecording);
window.addEventListener("beforeunload", event => {
  if (active) { event.preventDefault(); event.returnValue = ""; }
});
loadProfiles();
