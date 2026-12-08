(() => {
  "use strict";

  const state = {
    activePage: "record",
    scriptMode: "devanagari",
    recording: false,
    mediaRecorder: null,
    mediaStream: null,
    audioCtx: null,
    analyser: null,
    vizFrameId: null,
    timerInterval: null,
    recordingStartedAt: 0,
    ws: null,
    wsReady: false,
    manualStopRequested: false,
    reconnectAttempts: 0,
    reconnectTimer: null,
    finalSegmentsText: [],
    partialText: "",
    detectedLanguages: new Set(),
    lastSavedId: null,
    history: {
      page: 1,
      pageSize: 8,
      q: "",
      sortBy: "created_at",
      sortOrder: "desc",
      totalPages: 1,
      items: [],
    },
    modalMode: "view", // view | edit | create
    editingId: null,
    deletingId: null,
  };

  // DOM helpers
  const $ = (id) => document.getElementById(id);

  const tabRecord = $("tab-record");
  const tabHistory = $("tab-history");
  const pageRecord = $("page-record");
  const pageHistory = $("page-history");
  const engineBadge = $("engine-badge");

  const wsStatusEl = $("ws-status");
  const wsStatusText = $("ws-status-text");
  const recordErrorBanner = $("record-error-banner");
  const recordErrorTitle = $("record-error-title");
  const recordErrorMsg = $("record-error-message");
  const sessionTitleInput = $("session-title-input");
  const scriptDevBtn = $("script-devanagari");
  const scriptHingBtn = $("script-hinglish");
  const recordToggleBtn = $("record-toggle-btn");
  const recordBtnLabel = $("record-btn-label");
  const recordTimerEl = $("record-timer");
  const recordHintEl = $("record-hint");
  const visualizerCanvas = $("audio-visualizer");

  const liveLangsEl = $("live-languages");
  const copyLiveBtn = $("copy-live-btn");
  const clearLiveBtn = $("clear-live-btn");
  const liveEmptyState = $("live-empty-state");
  const liveFinalEl = $("live-final-text");
  const livePartialEl = $("live-partial-text");
  const liveSavedBanner = $("live-saved-banner");
  const liveSavedMsg = $("live-saved-msg");
  const viewSavedBtn = $("view-saved-btn");

  const historyCountLabel = $("history-count-label");
  const newManualBtn = $("new-manual-btn");
  const historySearchInput = $("history-search-input");
  const historySortSelect = $("history-sort-select");
  const historyRefreshBtn = $("history-refresh-btn");
  const historyLoading = $("history-loading");
  const historyEmpty = $("history-empty");
  const historyEmptyDesc = $("history-empty-desc");
  const historyList = $("history-list");
  const historyPagination = $("history-pagination");
  const prevPageBtn = $("prev-page-btn");
  const nextPageBtn = $("next-page-btn");
  const pageIndicator = $("page-indicator");

  const modalBackdrop = $("modal-backdrop");
  const modalTitle = $("modal-title");
  const modalForm = $("modal-form");
  const modalFieldTitle = $("modal-field-title");
  const modalFieldText = $("modal-field-text");
  const modalFieldLangs = $("modal-field-langs");
  const modalMetaBlock = $("modal-meta-block");
  const modalMetaText = $("modal-meta-text");
  const modalSegmentsWrap = $("modal-segments-wrap");
  const modalSegmentsList = $("modal-segments-list");
  const modalSaveBtn = $("modal-save-btn");
  const modalCancelBtn = $("modal-cancel-btn");
  const modalCloseBtn = $("modal-close-btn");

  const deleteBackdrop = $("delete-backdrop");
  const deleteTargetTitle = $("delete-target-title");
  const deleteConfirmBtn = $("delete-confirm-btn");
  const deleteCancelBtn = $("delete-cancel-btn");
  const deleteCloseBtn = $("delete-close-btn");

  const toastContainer = $("toast-container");

  // Utilities
  function showToast(message, variant = "default") {
    const toast = document.createElement("div");
    toast.className = `toast ${variant !== "default" ? `toast-${variant}` : ""}`;
    toast.textContent = message;
    toastContainer.appendChild(toast);
    setTimeout(() => {
      toast.remove();
    }, 3600);
  }

  function formatDuration(seconds) {
    const total = Math.max(0, Math.round(seconds || 0));
    const mins = Math.floor(total / 60);
    const secs = total % 60;
    return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }

  function formatDate(isoString) {
    try {
      return new Date(isoString).toLocaleString(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      });
    } catch {
      return isoString;
    }
  }

  function setWsStatus(mode, label) {
    wsStatusEl.className = `ws-pill ws-${mode}`;
    wsStatusText.textContent = label;
  }

  function showRecordError(title, message) {
    recordErrorTitle.textContent = `${title}:`;
    recordErrorMsg.textContent = message;
    recordErrorBanner.classList.remove("hidden");
  }

  function clearRecordError() {
    recordErrorBanner.classList.add("hidden");
  }

  function renderLiveTranscript() {
    const finalJoined = state.finalSegmentsText.join(" ").trim();
    const partial = state.partialText.trim();
    const hasAny = Boolean(finalJoined || partial);

    liveEmptyState.classList.toggle("hidden", hasAny);
    liveFinalEl.textContent = finalJoined;
    livePartialEl.textContent = partial;
    copyLiveBtn.disabled = !hasAny;
    clearLiveBtn.disabled = !hasAny || state.recording;

    liveLangsEl.innerHTML = "";
    state.detectedLanguages.forEach((lang) => {
      const chip = document.createElement("span");
      chip.className = "badge badge-lang";
      chip.textContent = lang;
      liveLangsEl.appendChild(chip);
    });
  }

  // Navigation
  function switchPage(page) {
    state.activePage = page;
    const isRecord = page === "record";
    tabRecord.classList.toggle("active", isRecord);
    tabHistory.classList.toggle("active", !isRecord);
    tabRecord.setAttribute("aria-selected", String(isRecord));
    tabHistory.setAttribute("aria-selected", String(!isRecord));
    pageRecord.classList.toggle("hidden", !isRecord);
    pageHistory.classList.toggle("hidden", isRecord);
    if (!isRecord) {
      fetchHistory();
    }
  }

  tabRecord.addEventListener("click", () => switchPage("record"));
  tabHistory.addEventListener("click", () => switchPage("history"));
  viewSavedBtn.addEventListener("click", () => switchPage("history"));

  // Health check for engine badge
  async function loadHealth() {
    try {
      const res = await fetch("/health");
      if (!res.ok) throw new Error("Health endpoint failed");
      const data = await res.json();
      const label =
        data.stt_engine === "whisper"
          ? `whisper:${data.whisper_model}`
          : data.stt_engine;
      engineBadge.textContent = `Engine: ${label}`;
    } catch {
      engineBadge.textContent = "Engine: unavailable";
    }
  }

  // Script toggle
  function setScriptMode(mode) {
    state.scriptMode = mode;
    scriptDevBtn.classList.toggle("active", mode === "devanagari");
    scriptHingBtn.classList.toggle("active", mode === "hinglish");
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify({ type: "config", script: mode }));
    }
  }

  scriptDevBtn.addEventListener("click", () => setScriptMode("devanagari"));
  scriptHingBtn.addEventListener("click", () => setScriptMode("hinglish"));

  // Audio visualizer
  function startVisualizer(stream) {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    state.audioCtx = new AudioCtx();
    const source = state.audioCtx.createMediaStreamSource(stream);
    state.analyser = state.audioCtx.createAnalyser();
    state.analyser.fftSize = 64;
    source.connect(state.analyser);

    const ctx = visualizerCanvas.getContext("2d");
    const bufferLength = state.analyser.frequencyBinCount;
    const dataArray = new Uint8Array(bufferLength);

    const draw = () => {
      if (!state.recording) return;
      state.vizFrameId = requestAnimationFrame(draw);
      state.analyser.getByteFrequencyData(dataArray);
      const { width, height } = visualizerCanvas;
      ctx.clearRect(0, 0, width, height);

      const barCount = 28;
      const gap = 4;
      const barWidth = (width - gap * (barCount - 1)) / barCount;
      for (let i = 0; i < barCount; i++) {
        const val = dataArray[i % bufferLength] / 255;
        const barH = Math.max(4, val * (height - 8));
        const x = i * (barWidth + gap);
        const y = (height - barH) / 2;
        ctx.fillStyle = "#4f46e5";
        ctx.fillRect(x, y, barWidth, barH);
      }
    };
    draw();
  }

  function stopVisualizer() {
    if (state.vizFrameId) {
      cancelAnimationFrame(state.vizFrameId);
      state.vizFrameId = null;
    }
    if (state.audioCtx) {
      state.audioCtx.close().catch(() => {});
      state.audioCtx = null;
      state.analyser = null;
    }
    const ctx = visualizerCanvas.getContext("2d");
    ctx.clearRect(0, 0, visualizerCanvas.width, visualizerCanvas.height);
  }

  // WebSocket lifecycle with auto-reconnect
  function buildWsUrl(audioFormat = "auto") {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const params = new URLSearchParams({
      script: state.scriptMode,
      audio_format: audioFormat,
    });
    return `${proto}//${window.location.host}/ws/transcribe?${params.toString()}`;
  }

  function connectWebSocket(audioFormat = "auto") {
    return new Promise((resolve, reject) => {
      if (state.ws && state.ws.readyState === WebSocket.OPEN) {
        resolve(state.ws);
        return;
      }
      const ws = new WebSocket(buildWsUrl(audioFormat));
      ws.binaryType = "arraybuffer";
      state.ws = ws;
      state.wsReady = false;

      let settled = false;
      const connectTimeout = setTimeout(() => {
        if (!settled) {
          settled = true;
          reject(new Error("WebSocket connection timed out."));
        }
      }, 8000);

      ws.onopen = () => {
        state.reconnectAttempts = 0;
        setWsStatus("connected", "Connected");
      };

      ws.onmessage = (event) => {
        let msg;
        try {
          msg = JSON.parse(event.data);
        } catch {
          return;
        }

        if (msg.type === "ready") {
          state.wsReady = true;
          if (!settled) {
            settled = true;
            clearTimeout(connectTimeout);
            resolve(ws);
          }
        } else if (msg.type === "partial") {
          state.partialText = msg.text || "";
          if (msg.language && msg.language !== "unknown") {
            state.detectedLanguages.add(msg.language);
          }
          renderLiveTranscript();
        } else if (msg.type === "final") {
          if (msg.text) {
            state.finalSegmentsText.push(msg.text);
          }
          state.partialText = "";
          if (msg.language && msg.language !== "unknown") {
            state.detectedLanguages.add(msg.language);
          }
          renderLiveTranscript();
        } else if (msg.type === "saved") {
          const item = msg.transcription;
          state.lastSavedId = item?.id || null;
          liveSavedMsg.textContent = `Saved "${item?.title || "Transcription"}" to History.`;
          liveSavedBanner.classList.remove("hidden");
          showToast("Transcription saved to history.", "success");
          finalizeUiAfterStop();
        } else if (msg.type === "stopped") {
          showToast(msg.reason || "Recording stopped (no speech detected).", "warning");
          finalizeUiAfterStop();
        } else if (msg.type === "error") {
          showRecordError("Transcription Engine", msg.message || "Unknown server error.");
          showToast(msg.message || "Engine error occurred.", "error");
        }
      };

      ws.onerror = () => {
        if (!settled) {
          settled = true;
          clearTimeout(connectTimeout);
          reject(new Error("Failed to connect to transcription WebSocket."));
        }
      };

      ws.onclose = () => {
        state.wsReady = false;
        if (state.recording && !state.manualStopRequested) {
          scheduleReconnect(audioFormat);
        } else if (state.manualStopRequested) {
          setWsStatus("idle", "Ready");
        }
      };
    });
  }

  function scheduleReconnect(audioFormat) {
    if (!state.recording || state.manualStopRequested) return;
    state.reconnectAttempts += 1;
    const delayMs = Math.min(8000, 1000 * Math.pow(1.5, state.reconnectAttempts - 1));
    setWsStatus("reconnecting", `Reconnecting (${state.reconnectAttempts})...`);
    showToast("WebSocket dropped — attempting to reconnect...", "warning");
    clearTimeout(state.reconnectTimer);
    state.reconnectTimer = setTimeout(async () => {
      if (!state.recording || state.manualStopRequested) return;
      try {
        await connectWebSocket(audioFormat);
        showToast("Reconnected to transcription stream.", "success");
      } catch {
        scheduleReconnect(audioFormat);
      }
    }, delayMs);
  }

  function pickSupportedMimeType() {
    const candidates = [
      "audio/webm;codecs=opus",
      "audio/webm",
      "audio/ogg;codecs=opus",
      "audio/mp4",
    ];
    if (typeof MediaRecorder === "undefined") return "";
    return candidates.find((type) => MediaRecorder.isTypeSupported(type)) || "";
  }

  function mapMimeToFormat(mimeType) {
    if (!mimeType) return "auto";
    if (mimeType.includes("webm")) return "webm";
    if (mimeType.includes("ogg")) return "ogg";
    if (mimeType.includes("mp4")) return "mp4";
    return "auto";
  }

  async function startRecording() {
    clearRecordError();
    liveSavedBanner.classList.add("hidden");

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showRecordError(
        "Microphone Unavailable",
        "Your browser does not support microphone capture or requires HTTPS."
      );
      return;
    }

    recordToggleBtn.disabled = true;
    recordHintEl.textContent = "Requesting microphone access...";

    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    } catch (err) {
      recordToggleBtn.disabled = false;
      recordHintEl.textContent = "Click Start and allow microphone access";
      const detail =
        err.name === "NotAllowedError"
          ? "Microphone permission was denied. Allow mic access in your browser settings and try again."
          : err.name === "NotFoundError"
          ? "No microphone device was detected."
          : err.message || "Could not access microphone.";
      showRecordError("Microphone Error", detail);
      showToast("Microphone permission denied or unavailable.", "error");
      return;
    }

    const mimeType = pickSupportedMimeType();
    const audioFormat = mapMimeToFormat(mimeType);

    try {
      setWsStatus("reconnecting", "Connecting...");
      await connectWebSocket(audioFormat);
    } catch (err) {
      stream.getTracks().forEach((t) => t.stop());
      recordToggleBtn.disabled = false;
      setWsStatus("error", "Disconnected");
      showRecordError("Connection Error", err.message || "Could not connect to WebSocket.");
      showToast("Could not connect to WebSocket server.", "error");
      return;
    }

    state.mediaStream = stream;
    state.manualStopRequested = false;
    state.finalSegmentsText = [];
    state.partialText = "";
    state.detectedLanguages = new Set();
    renderLiveTranscript();

    const recorderOptions = mimeType ? { mimeType } : undefined;
    const recorder = new MediaRecorder(stream, recorderOptions);
    state.mediaRecorder = recorder;

    recorder.ondataavailable = async (event) => {
      if (!event.data || event.data.size === 0) return;
      if (state.ws && state.ws.readyState === WebSocket.OPEN) {
        const buf = await event.data.arrayBuffer();
        state.ws.send(buf);
      }
    };

    recorder.onerror = () => {
      showRecordError("Recorder Error", "Audio capture failed unexpectedly.");
    };

    recorder.start(1500);
    state.recording = true;
    state.recordingStartedAt = Date.now();
    recordToggleBtn.disabled = false;
    recordToggleBtn.classList.add("recording");
    recordToggleBtn.setAttribute("aria-pressed", "true");
    recordBtnLabel.textContent = "Stop Recording";
    recordHintEl.textContent = "Listening... speak in Hindi, English, or Hinglish";

    clearLiveBtn.disabled = true;
    startVisualizer(stream);
    state.timerInterval = setInterval(() => {
      const elapsedSec = (Date.now() - state.recordingStartedAt) / 1000;
      recordTimerEl.textContent = formatDuration(elapsedSec);
    }, 500);
  }

  async function stopRecording() {
    if (!state.recording) return;
    state.manualStopRequested = true;
    state.recording = false;
    recordToggleBtn.disabled = true;
    recordBtnLabel.textContent = "Finalizing...";
    recordHintEl.textContent = "Flushing final transcript and saving...";

    clearInterval(state.timerInterval);
    clearTimeout(state.reconnectTimer);
    stopVisualizer();

    const recorder = state.mediaRecorder;
    if (recorder && recorder.state !== "inactive") {
      await new Promise((resolve) => {
        recorder.addEventListener("stop", resolve, { once: true });
        recorder.stop();
      });
    }

    if (state.mediaStream) {
      state.mediaStream.getTracks().forEach((t) => t.stop());
      state.mediaStream = null;
    }

    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(
        JSON.stringify({
          type: "stop",
          title: sessionTitleInput.value.trim() || null,
        })
      );
      // Safety fallback if server doesn't reply within 12s
      setTimeout(() => {
        if (recordToggleBtn.disabled && !state.recording) {
          finalizeUiAfterStop();
        }
      }, 12000);
    } else {
      await fallbackSaveIfNeeded();
      finalizeUiAfterStop();
    }
  }

  async function fallbackSaveIfNeeded() {
    const text = [...state.finalSegmentsText, state.partialText].join(" ").trim();
    if (!text) return;
    try {
      const res = await fetch("/api/transcriptions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: sessionTitleInput.value.trim() || null,
          text,
          detected_languages: Array.from(state.detectedLanguages),
          engine: "ws-fallback",
          duration_seconds: Math.round((Date.now() - state.recordingStartedAt) / 1000),
        }),
      });
      if (res.ok) {
        const saved = await res.json();
        liveSavedMsg.textContent = `Saved "${saved.title}" via fallback.`;
        liveSavedBanner.classList.remove("hidden");
        showToast("Saved transcript via fallback REST API.", "success");
      }
    } catch {
      showToast("Failed to save transcript after WebSocket drop.", "error");
    }
  }

  function finalizeUiAfterStop() {
    recordToggleBtn.disabled = false;
    recordToggleBtn.classList.remove("recording");
    recordToggleBtn.setAttribute("aria-pressed", "false");
    recordBtnLabel.textContent = "Start Recording";
    recordHintEl.textContent = "Click Start and allow microphone access";
    renderLiveTranscript();
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.close(1000, "Recording stopped");
    }
    state.ws = null;
    setWsStatus("idle", "Ready");
  }

  recordToggleBtn.addEventListener("click", () => {
    if (state.recording) {
      stopRecording();
    } else {
      startRecording();
    }
  });

  copyLiveBtn.addEventListener("click", async () => {
    const full = [...state.finalSegmentsText, state.partialText].join(" ").trim();
    if (!full) return;
    await navigator.clipboard.writeText(full);
    showToast("Live transcript copied to clipboard.", "success");
  });

  clearLiveBtn.addEventListener("click", () => {
    if (state.recording) return;
    state.finalSegmentsText = [];
    state.partialText = "";
    state.detectedLanguages.clear();
    recordTimerEl.textContent = "00:00";
    liveSavedBanner.classList.add("hidden");
    renderLiveTranscript();
  });

  // HISTORY CRUD
  async function fetchHistory() {
    historyLoading.classList.remove("hidden");
    historyEmpty.classList.add("hidden");
    historyList.innerHTML = "";
    historyPagination.classList.add("hidden");

    const params = new URLSearchParams({
      page: String(state.history.page),
      page_size: String(state.history.pageSize),
      sort_by: state.history.sortBy,
      sort_order: state.history.sortOrder,
    });
    if (state.history.q.trim()) {
      params.set("q", state.history.q.trim());
    }

    try {
      const res = await fetch(`/api/transcriptions?${params.toString()}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      state.history.items = data.items || [];
      state.history.totalPages = data.total_pages || 1;
      historyCountLabel.textContent = `${data.total} total transcription${data.total === 1 ? "" : "s"}`;
      renderHistoryList(data);
    } catch (err) {
      historyCountLabel.textContent = "Failed to load history";
      showToast(`Error loading history: ${err.message}`, "error");
    } finally {
      historyLoading.classList.add("hidden");
    }
  }

  function renderHistoryList(data) {
    historyList.innerHTML = "";
    if (!data.items || data.items.length === 0) {
      historyEmptyDesc.textContent = state.history.q.trim()
        ? `No results matched "${state.history.q.trim()}". Try another search query.`
        : "Record audio on the Record tab or create a manual transcription to get started.";
      historyEmpty.classList.remove("hidden");
      return;
    }

    data.items.forEach((item) => {
      const card = document.createElement("article");
      card.className = "history-item";

      const main = document.createElement("div");
      main.className = "history-item-main";

      const title = document.createElement("h3");
      title.className = "history-item-title";
      title.textContent = item.title;
      title.addEventListener("click", () => openModal("view", item));

      const preview = document.createElement("p");
      preview.className = "history-item-preview";
      preview.textContent = item.text;

      const meta = document.createElement("div");
      meta.className = "history-item-meta";

      (item.detected_languages || []).forEach((lang) => {
        const badge = document.createElement("span");
        badge.className = "badge badge-lang";
        badge.textContent = lang;
        meta.appendChild(badge);
      });

      const infoSpan = document.createElement("span");
      infoSpan.textContent = `${item.engine} • ${formatDuration(item.duration_seconds)} • ${formatDate(
        item.created_at
      )}`;
      meta.appendChild(infoSpan);

      main.append(title, preview, meta);

      const actions = document.createElement("div");
      actions.className = "history-item-actions";

      const viewBtn = makeActionBtn("View", "btn-secondary", () => openModal("view", item));
      const editBtn = makeActionBtn("Edit", "btn-secondary", () => openModal("edit", item));
      const copyBtn = makeActionBtn("Copy", "btn-secondary", async () => {
        await navigator.clipboard.writeText(item.text);
        showToast("Transcript copied to clipboard.", "success");
      });
      const dlBtn = makeActionBtn("Download .txt", "btn-secondary", () => downloadTxt(item));
      const delBtn = makeActionBtn("Delete", "btn-danger-outline", () => openDeleteConfirm(item));

      actions.append(viewBtn, editBtn, copyBtn, dlBtn, delBtn);
      card.append(main, actions);
      historyList.appendChild(card);
    });

    pageIndicator.textContent = `Page ${data.page} of ${data.total_pages}`;
    prevPageBtn.disabled = data.page <= 1;
    nextPageBtn.disabled = data.page >= data.total_pages;
    historyPagination.classList.remove("hidden");
  }

  function makeActionBtn(label, className, onClick) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `btn ${className}`;
    btn.textContent = label;
    btn.addEventListener("click", onClick);
    return btn;
  }

  function downloadTxt(item) {
    const content = `${item.title}\n${"=".repeat(item.title.length)}\nDate: ${formatDate(
      item.created_at
    )}\nLanguages: ${(item.detected_languages || []).join(", ")}\nEngine: ${item.engine}\nDuration: ${formatDuration(
      item.duration_seconds
    )}\n\n${item.text}\n`;
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const safeName = item.title
      .toLowerCase()
      .replace(/[^a-z0-9\u0900-\u097f]+/gi, "-")
      .replace(/^-|-$/g, "") || "transcription";
    a.href = url;
    a.download = `${safeName.slice(0, 48)}.txt`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  // Search, sort, pagination
  let searchDebounce = null;
  historySearchInput.addEventListener("input", () => {
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(() => {
      state.history.q = historySearchInput.value;
      state.history.page = 1;
      fetchHistory();
    }, 300);
  });

  historySortSelect.addEventListener("change", () => {
    const [sortBy, sortOrder] = historySortSelect.value.split(":");
    state.history.sortBy = sortBy;
    state.history.sortOrder = sortOrder;
    state.history.page = 1;
    fetchHistory();
  });

  historyRefreshBtn.addEventListener("click", () => fetchHistory());
  prevPageBtn.addEventListener("click", () => {
    if (state.history.page > 1) {
      state.history.page -= 1;
      fetchHistory();
    }
  });
  nextPageBtn.addEventListener("click", () => {
    if (state.history.page < state.history.totalPages) {
      state.history.page += 1;
      fetchHistory();
    }
  });

  // Modal: View / Edit / Create
  function openModal(mode, item = null) {
    state.modalMode = mode;
    state.editingId = item ? item.id : null;

    const isView = mode === "view";
    const isCreate = mode === "create";

    modalTitle.textContent = isCreate
      ? "New Manual Transcription"
      : isView
      ? "View Transcription"
      : "Edit Transcription";

    modalFieldTitle.value = item ? item.title : "";
    modalFieldText.value = item ? item.text : "";
    modalFieldLangs.value = item ? (item.detected_languages || []).join(", ") : "";

    modalFieldTitle.readOnly = isView;
    modalFieldText.readOnly = isView;
    modalFieldLangs.readOnly = isView;
    modalSaveBtn.classList.toggle("hidden", isView);
    modalSaveBtn.textContent = isCreate ? "Create" : "Save Changes";

    if (item && !isCreate) {
      modalMetaBlock.classList.remove("hidden");
      modalMetaText.textContent = `${item.engine} • ${formatDuration(
        item.duration_seconds
      )} • ${formatDate(item.created_at)}`;
    } else {
      modalMetaBlock.classList.add("hidden");
    }

    if (item && item.segments && item.segments.length > 0) {
      modalSegmentsWrap.classList.remove("hidden");
      modalSegmentsList.innerHTML = "";
      item.segments.forEach((seg) => {
        const row = document.createElement("div");
        row.className = "segment-row";
        const t = document.createElement("span");
        t.className = "segment-time";
        t.textContent = `[${formatDuration(seg.start)}–${formatDuration(seg.end)}]`;
        const body = document.createElement("span");
        body.textContent = seg.text;
        row.append(t, body);
        modalSegmentsList.appendChild(row);
      });
    } else {
      modalSegmentsWrap.classList.add("hidden");
    }

    modalBackdrop.classList.remove("hidden");
  }

  function closeModal() {
    modalBackdrop.classList.add("hidden");
  }

  newManualBtn.addEventListener("click", () => openModal("create"));
  modalCancelBtn.addEventListener("click", closeModal);
  modalCloseBtn.addEventListener("click", closeModal);
  modalBackdrop.addEventListener("click", (e) => {
    if (e.target === modalBackdrop) closeModal();
  });

  modalForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (state.modalMode === "view") return;

    const title = modalFieldTitle.value.trim() || null;
    const text = modalFieldText.value.trim();
    const langs = modalFieldLangs.value
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

    if (!text) {
      showToast("Transcript text cannot be empty.", "error");
      return;
    }

    modalSaveBtn.disabled = true;
    try {
      const isCreate = state.modalMode === "create";
      const url = isCreate
        ? "/api/transcriptions"
        : `/api/transcriptions/${state.editingId}`;
      const method = isCreate ? "POST" : "PUT";
      const body = isCreate
        ? { title, text, detected_languages: langs, engine: "manual", duration_seconds: 0 }
        : { ...(title ? { title } : {}), text, detected_languages: langs };

      const res = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}));
        throw new Error(errBody.detail || `HTTP ${res.status}`);
      }
      closeModal();
      showToast(
        isCreate ? "Transcription created." : "Transcription updated.",
        "success"
      );
      await fetchHistory();
    } catch (err) {
      showToast(`Save failed: ${err.message}`, "error");
    } finally {
      modalSaveBtn.disabled = false;
    }
  });

  // Delete confirmation modal
  function openDeleteConfirm(item) {
    state.deletingId = item.id;
    deleteTargetTitle.textContent = `"${item.title}"`;
    deleteBackdrop.classList.remove("hidden");
  }

  function closeDeleteConfirm() {
    state.deletingId = null;
    deleteBackdrop.classList.add("hidden");
  }

  deleteCancelBtn.addEventListener("click", closeDeleteConfirm);
  deleteCloseBtn.addEventListener("click", closeDeleteConfirm);
  deleteBackdrop.addEventListener("click", (e) => {
    if (e.target === deleteBackdrop) closeDeleteConfirm();
  });

  deleteConfirmBtn.addEventListener("click", async () => {
    if (!state.deletingId) return;
    deleteConfirmBtn.disabled = true;
    try {
      const res = await fetch(`/api/transcriptions/${state.deletingId}`, {
        method: "DELETE",
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      closeDeleteConfirm();
      showToast("Transcription deleted.", "success");
      await fetchHistory();
    } catch (err) {
      showToast(`Delete failed: ${err.message}`, "error");
    } finally {
      deleteConfirmBtn.disabled = false;
    }
  });

  // Init
  loadHealth();
  renderLiveTranscript();
})();
