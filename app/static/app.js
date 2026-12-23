const form = document.querySelector("#upload-form");
const fileInput = document.querySelector("#media-file");
const fileName = document.querySelector("#file-name");
const fileDrop = document.querySelector("#file-drop");
const wizardTitle = document.querySelector("#wizard-title");
const wizardStepCount = document.querySelector("#wizard-step-count");
const setupStep = document.querySelector("#setup-step");
const optionsStep = document.querySelector("#options-step");
const backStepButton = document.querySelector("#back-step");
const modeSelect = form.elements.mode;
const backendSelect = form.elements.asr_backend;
const whisperModelField = document.querySelector("#whisper-model-field");
const qwenModelField = document.querySelector("#qwen-model-field");
const configureButton = document.querySelector("#configure-button");
const configureButtonLabel = document.querySelector("#configure-button-label");
const setupActions = document.querySelector("#setup-actions");
const actionDivider = document.querySelector("#action-divider");
const recommendedField = document.querySelector("#recommended-field");
const recommendedToggle = document.querySelector("#recommended-toggle");
const recommendedNote = document.querySelector("#recommended-note");
const directSubmitButton = document.querySelector("#direct-submit-button");
const speechSettings = document.querySelector("#speech-settings");
const musicSettings = document.querySelector("#music-settings");
const processingNote = document.querySelector("#processing-note");
const lyricsField = document.querySelector("#lyrics-field");
const lyricsInput = form.elements.known_lyrics;
const syncNote = document.querySelector("#sync-note");
const manualChunkReview = form.elements.manual_chunk_review;
const submitButton = document.querySelector("#submit-button");
const jobPanel = document.querySelector("#job-panel");
const jobTitle = document.querySelector("#job-title");
const jobDescription = document.querySelector("#job-description");
const jobMeta = document.querySelector("#job-meta");
const progressBar = document.querySelector("#progress-bar");
const progressTrack = document.querySelector(".progress-track");
const progressLabel = document.querySelector("#progress-label");
const jobStage = document.querySelector("#job-stage");
const jobResults = document.querySelector("#job-results");
const downloadSrt = document.querySelector("#download-srt");
const downloadTxt = document.querySelector("#download-txt");
const downloadLrc = document.querySelector("#download-lrc");
const transcriptPreviewText = document.querySelector("#transcript-preview-text");
const qualityPanel = document.querySelector("#quality-panel");
const qualitySummary = document.querySelector("#quality-summary");
const qualityHeatmap = document.querySelector("#quality-heatmap");
const qualityError = document.querySelector("#quality-error");
const reprocessBackend = document.querySelector("#reprocess-backend");
const reprocessWhisperModel = document.querySelector("#reprocess-whisper-model");
const reprocessQwenModel = document.querySelector("#reprocess-qwen-model");
const reprocessQualityButton = document.querySelector("#reprocess-quality");
const reprocessReview = document.querySelector("#reprocess-review");
const reprocessCandidates = document.querySelector("#reprocess-candidates");
const acceptReprocessButton = document.querySelector("#accept-reprocess");
const restoreReprocessButton = document.querySelector("#restore-reprocess");
const lyricsPreview = document.querySelector("#lyrics-preview");
const knownLyricsPreviewText = document.querySelector("#known-lyrics-preview-text");
const newJobButton = document.querySelector("#new-job");
const retryJobButton = document.querySelector("#retry-job");
const chunkReview = document.querySelector("#chunk-review");
const chunkList = document.querySelector("#chunk-list");
const transcribeSelectedButton = document.querySelector("#transcribe-selected");
const selectionError = document.querySelector("#selection-error");
const chunkReviewTitle = document.querySelector("#chunk-review-title");
const chunkReviewNote = document.querySelector(".review-note");
let pollTimer;
let previewJobId;
let activeJobId;
let reviewJobId;
let reprocessJobId;

function updateModeControls() {
  const mode = modeSelect.value;
  const syncing = mode === "sync";
  if (syncing) backendSelect.value = "qwen3";
  backendSelect.querySelector('option[value="whisper"]').disabled = syncing;

  const useQwen = backendSelect.value === "qwen3";
  whisperModelField.hidden = useQwen;
  whisperModelField.querySelector("select").disabled = useQwen;
  qwenModelField.hidden = !useQwen;
  qwenModelField.querySelector("select").disabled = !useQwen;

  speechSettings.hidden = mode !== "speech";
  speechSettings.querySelector("select").disabled = mode !== "speech";
  musicSettings.hidden = mode !== "music";
  musicSettings.querySelector("select").disabled = mode !== "music";
  const recommendationsEnabled = recommendedToggle.value === "true";
  processingNote.hidden = mode === "speech";
  processingNote.textContent = mode === "sync"
    ? "A sincronização usa o áudio original, sem VAD ou Demucs, para preservar os timestamps."
    : mode === "music"
      ? "O Demucs pode separar os vocais; alguns modelos reamostram internamente."
      : "";
  lyricsField.hidden = !syncing;
  lyricsInput.disabled = !syncing;
  lyricsInput.required = syncing;
  syncNote.hidden = !syncing;

  directSubmitButton.hidden = syncing;
  actionDivider.hidden = syncing;
  recommendedField.hidden = syncing;
  recommendedToggle.disabled = syncing;
  setupActions.classList.toggle("single-action", syncing);
  recommendedNote.textContent = syncing
    ? "A sincronização usa o áudio original, sem filtros."
    : mode === "music"
      ? recommendationsEnabled
        ? "Demucs separa os vocais antes da transcrição."
        : "Usa o áudio original, sem filtros."
      : recommendationsEnabled
        ? ""
        : "Usa o áudio original, sem filtros.";
  recommendedNote.hidden = mode === "speech" && recommendationsEnabled;
  configureButtonLabel.textContent = syncing
    ? "Informar texto para sincronizar"
    : "Configurar antes de transcrever";
  submitButton.querySelector("span").textContent = syncing
    ? "Sincronizar texto"
    : "Enviar para transcrição";
  wizardTitle.textContent = optionsStep.hidden
    ? "Envie sua mídia"
    : syncing
      ? "Configurar sincronização"
      : "Configurar transcrição";
}

modeSelect.addEventListener("change", updateModeControls);
backendSelect.addEventListener("change", updateModeControls);
recommendedToggle.addEventListener("change", updateModeControls);

configureButton.addEventListener("click", () => {
  if (!fileInput.reportValidity()) return;
  speechSettings.querySelector("select").value =
    modeSelect.value === "speech" && recommendedToggle.value === "true" ? "true" : "false";
  musicSettings.querySelector("select").value =
    modeSelect.value === "music" && recommendedToggle.value === "true" ? "true" : "false";
  setupStep.hidden = true;
  optionsStep.hidden = false;
  wizardStepCount.innerHTML = '02 <span>/ 02</span>';
  updateModeControls();
  optionsStep.querySelector("select").focus();
});

backStepButton.addEventListener("click", () => {
  optionsStep.hidden = true;
  setupStep.hidden = false;
  wizardStepCount.innerHTML = '01 <span>/ 02</span>';
  updateModeControls();
});

updateModeControls();

fileInput.addEventListener("change", () => {
  const file = fileInput.files?.[0];
  fileName.textContent = file ? file.name : "Arraste um arquivo ou procure no dispositivo";
});

for (const eventName of ["dragenter", "dragover"]) {
  fileDrop.addEventListener(eventName, (event) => {
    event.preventDefault();
    fileDrop.classList.add("dragging");
  });
}
for (const eventName of ["dragleave", "drop"]) {
  fileDrop.addEventListener(eventName, (event) => {
    event.preventDefault();
    fileDrop.classList.remove("dragging");
  });
}
fileDrop.addEventListener("drop", (event) => {
  const [file] = event.dataTransfer.files;
  if (!file) return;
  const transfer = new DataTransfer();
  transfer.items.add(file);
  fileInput.files = transfer.files;
  fileInput.dispatchEvent(new Event("change", { bubbles: true }));
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!fileInput.files.length) return;

  const submissionPath = event.submitter?.dataset.submissionPath || "custom";
  clearTimeout(pollTimer);
  jobPanel.hidden = false;
  jobTitle.textContent = "Enviando mídia…";
  jobDescription.textContent = "Aguarde enquanto o arquivo é enviado e validado.";
  jobMeta.textContent = "";
  progressBar.style.width = "0%";
  progressBar.setAttribute("aria-valuenow", "0");
  progressLabel.textContent = "0%";
  jobStage.textContent = "Enviando arquivo";
  jobResults.hidden = true;
  retryJobButton.hidden = true;
  qualityPanel.hidden = true;
  reprocessReview.hidden = true;
  restoreReprocessButton.hidden = true;
  previewJobId = undefined;
  reviewJobId = undefined;
  chunkReview.hidden = true;
  submitButton.disabled = true;
  directSubmitButton.disabled = true;

  const request = new XMLHttpRequest();
  request.open("POST", "/api/jobs");
  request.upload.addEventListener("progress", (progressEvent) => {
    if (!progressEvent.lengthComputable) return;
    setProgress(Math.round((progressEvent.loaded / progressEvent.total) * 100));
  });
  request.upload.addEventListener("load", () => {
    jobTitle.textContent = "Preparando áudio…";
    jobDescription.textContent = "Upload concluído. Validando a mídia e extraindo a faixa de áudio.";
  });
  request.addEventListener("load", () => {
    submitButton.disabled = false;
    directSubmitButton.disabled = false;
    const response = parseJson(request.responseText);
    if (![200, 202].includes(request.status)) {
      showError(response?.error?.message || "Não foi possível enviar a mídia.");
      return;
    }
    showJob(response.job);
    if (response.cache_hit) {
      jobTitle.textContent = "Resultado existente reutilizado";
      jobDescription.textContent = "Este arquivo já foi processado com estas configurações. Exibindo o resultado salvo.";
    }
    if (["queued", "processing"].includes(response.job.status)) pollJob(response.job.id);
  });
  request.addEventListener("error", () => {
    submitButton.disabled = false;
    directSubmitButton.disabled = false;
    showError("Falha de conexão ao enviar a mídia. Tente novamente.");
  });
  const formData = new FormData(form);
  formData.delete("manual_chunk_review");
  formData.delete("recommended_toggle");
  formData.set("submission_path", submissionPath);
  formData.set("use_recommended", recommendedToggle.value);
  formData.set(
    "auto_select_chunks",
    submissionPath === "direct" || !manualChunkReview.checked ? "true" : "false",
  );
  request.send(formData);
});

newJobButton.addEventListener("click", () => {
  clearTimeout(pollTimer);
  form.reset();
  setupStep.hidden = false;
  optionsStep.hidden = true;
  wizardStepCount.innerHTML = '01 <span>/ 02</span>';
  updateModeControls();
  fileName.textContent = "Arraste um arquivo ou procure no dispositivo";
  jobPanel.hidden = true;
  chunkReview.hidden = true;
  jobResults.hidden = true;
  retryJobButton.hidden = true;
  previewJobId = undefined;
  fileInput.focus();
});

transcribeSelectedButton.addEventListener("click", async () => {
  if (!reviewJobId) return;
  const selected = [...chunkList.querySelectorAll(".chunk-card")]
    .filter((card) => card.querySelector("input[type=checkbox]").checked)
    .map((card) => ({
      index: Number(card.dataset.index),
      start_ms: Math.round(Number(card.querySelector("[name=start]").value) * 1000),
      end_ms: Math.round(Number(card.querySelector("[name=end]").value) * 1000),
    }));
  selectionError.hidden = true;
  transcribeSelectedButton.disabled = true;
  try {
    const response = await fetch(`/api/jobs/${encodeURIComponent(reviewJobId)}/chunks/selection`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ chunks: selected }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload?.error?.message || "Não foi possível enviar a seleção.");
    chunkReview.hidden = true;
    showJob(payload.job);
    pollJob(payload.job.id);
  } catch (error) {
    selectionError.textContent = error.message;
    selectionError.hidden = false;
  } finally {
    transcribeSelectedButton.disabled = false;
  }
});

retryJobButton.addEventListener("click", async () => {
  if (!activeJobId) return;
  retryJobButton.disabled = true;
  jobTitle.textContent = "Enfileirando nova tentativa…";
  try {
    const response = await fetch(`/api/jobs/${encodeURIComponent(activeJobId)}/retry`, { method: "POST" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload?.error?.message || "Não foi possível repetir o job.");
    showJob(payload.job);
    pollJob(payload.job.id);
  } catch (error) {
    jobTitle.textContent = "Não foi possível reenviar";
    jobDescription.textContent = error.message;
  } finally {
    retryJobButton.disabled = false;
  }
});

function parseJson(value) {
  try { return JSON.parse(value); } catch { return null; }
}

function showError(message) {
  jobTitle.textContent = "Não foi possível enviar";
  jobDescription.textContent = message;
  jobMeta.textContent = "";
  progressBar.style.width = "0%";
  progressBar.setAttribute("aria-valuenow", "0");
  progressTrack.setAttribute("aria-valuenow", "0");
  progressLabel.textContent = "0%";
  jobStage.textContent = "Envio não concluído";
}

function showJob(job) {
  activeJobId = job.id;
  jobResults.hidden = job.status !== "completed";
  retryJobButton.hidden = !(job.status === "failed" && job.retry_available);
  jobTitle.textContent = statusTitle(job.status, job.current_step);
  if (job.status === "queued" && job.current_step === "extracting_audio") {
    jobDescription.textContent = "O worker está extraindo e normalizando a faixa de áudio.";
    jobStage.textContent = "Etapa 2 de 5 · Preparação do áudio";
  } else if (job.status === "queued" && job.current_step === "chunking_audio") {
    jobDescription.textContent = "Dividindo o áudio em trechos com sobreposição para preservar palavras nas bordas.";
    jobStage.textContent = "Etapa 4 de 6 · Divisão em trechos";
  } else if (job.status === "queued" && job.current_step === "detecting_speech") {
    jobDescription.textContent = "Silero VAD está localizando a fala e preservando 0,5 segundo de margem ao redor das regiões detectadas.";
    jobStage.textContent = "Etapa 3 de 6 · Detecção e recorte de silêncio";
  } else if (job.status === "queued" && job.current_step === "detecting_vocals") {
    jobDescription.textContent = "O detector está localizando canto no stem vocal do Demucs para recortar os trechos sem voz.";
    jobStage.textContent = "Etapa 3 de 6 · Detecção de canto";
  } else if (job.status === "queued" && job.current_step === "chunks_ready") {
    jobDescription.textContent = `${job.chunk_count} trechos prontos. Ouça e escolha os trechos antes de iniciar a transcrição.`;
    jobStage.textContent = "Revisão manual · Transcrição ainda não iniciada";
    loadChunkReview(job.id);
  } else if (job.status === "queued" && job.current_step === "transcription_queued") {
    jobDescription.textContent = `${job.selected_chunk_count || job.chunk_count} trechos selecionados automaticamente. Iniciando a transcrição.`;
    jobStage.textContent = "Modo automático · Transcrição na fila";
  } else if (job.status === "queued" && job.audio_prepared) {
    jobDescription.textContent = "Áudio preparado. Aguardando a divisão em trechos.";
    jobStage.textContent = "Etapa 2 de 5 concluída · Preparação do áudio";
  } else if (job.status === "queued") {
    jobDescription.textContent = "Arquivo recebido e validado. Aguardando um worker disponível.";
    jobStage.textContent = "Etapa 1 de 5 · Na fila";
  } else if (job.status === "processing" && job.current_step === "transcribing") {
    const backend = job.options?.asr_backend === "qwen3"
      ? `Qwen3-ASR ${job.options?.qwen_model || "1.7b"}`
      : `Whisper ${job.options?.whisper_model || "large"}`;
    const selectedCount = job.selected_chunk_count || job.chunk_count;
    jobDescription.textContent = `${backend} está processando os trechos selecionados (${job.chunks_completed}/${selectedCount}).`;
    jobStage.textContent = job.options?.mode === "music"
      ? "Etapa 5 de 6 · Reconhecimento de canto"
      : job.options?.mode === "sync"
        ? "Etapa 5 de 6 · Preparando alinhamento do texto"
        : "Etapa 5 de 6 · Reconhecimento de fala";
  } else if (job.status === "processing" && job.current_step === "preparing_selected_chunks") {
    jobDescription.textContent = "Aplicando os cortes escolhidos e preparando os áudios para transcrição.";
    jobStage.textContent = "Preparando trechos selecionados";
  } else if (job.status === "processing" && job.current_step === "transcription_complete") {
    jobDescription.textContent = `${job.transcript_segment_count} segmentos reconhecidos. Aguardando junção e ajuste dos tempos.`;
    jobStage.textContent = "Etapa 5 de 6 concluída · Preparando junção";
  } else if (job.status === "processing" && job.current_step === "merging_segments") {
    jobDescription.textContent = "Removendo repetições do overlap e corrigindo os tempos para a mídia original.";
    jobStage.textContent = "Etapa 6 de 6 · Junção e correção dos tempos";
  } else if (job.status === "processing" && job.current_step === "merge_complete") {
    jobDescription.textContent = `${job.transcript_segment_count} segmentos estão prontos na linha do tempo original.`;
    jobStage.textContent = "Etapa 5 de 5 concluída · Transcrição pronta para exportação";
  } else if (job.status === "completed") {
    const language = job.detected_language ? ` Idioma detectado: ${job.detected_language}.` : "";
    jobDescription.textContent = `${job.transcript_segment_count} segmentos concluídos.${language} Baixe a transcrição ou revise a prévia.`;
    jobStage.textContent = "Etapas concluídas · TXT e SRT disponíveis";
    showJobResults(job.id);
  } else if (job.status === "failed") {
    jobDescription.textContent = job.error_message || "O processamento falhou.";
    jobStage.textContent = "Processamento interrompido";
    retryJobButton.hidden = !job.retry_available;
  } else {
    jobDescription.textContent = job.error_message || "O estado do processamento foi atualizado.";
    jobStage.textContent = job.current_step || "Processamento em andamento";
  }
  jobMeta.textContent = `ID ${job.id} · ${job.original_filename}`;
  setProgress(job.progress || 0);
  if (!(job.status === "queued" && job.current_step === "chunks_ready")) chunkReview.hidden = true;
}

async function loadChunkReview(jobId) {
  if (reviewJobId === jobId) return;
  reviewJobId = jobId;
  selectionError.hidden = true;
  chunkList.replaceChildren();
  const isSync = modeSelect.value === "sync";
  chunkReviewTitle.textContent = isSync
    ? "Revise os chunks antes de alinhar"
    : "Escolha os trechos para transcrever";
  transcribeSelectedButton.querySelector("span").textContent = isSync
    ? "Alinhar texto fornecido"
    : "Transcrever chunks selecionados";
  chunkReviewNote.textContent = isSync
    ? "Ouça os chunks. Para preservar o alinhamento, todos devem permanecer selecionados e sem cortes."
    : "Ouça cada chunk, desmarque os que não quer processar e ajuste início e fim em segundos. Os tempos são relativos ao chunk.";
  try {
    const response = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/chunks`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload?.error?.message || "Não foi possível carregar os chunks.");
    for (const chunk of payload.chunks) {
      const card = document.createElement("article");
      card.className = "chunk-card";
      card.dataset.index = String(chunk.index);
      const heading = document.createElement("div");
      heading.className = "chunk-heading";
      const checkboxLabel = document.createElement("label");
      checkboxLabel.className = "chunk-check";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = true;
      checkbox.disabled = isSync;
      const title = document.createElement("strong");
      title.textContent = `Chunk ${chunk.index + 1}`;
      checkboxLabel.append(checkbox, title);
      const range = document.createElement("span");
      range.textContent = `${(chunk.start_ms / 1000).toFixed(2)}s – ${(chunk.end_ms / 1000).toFixed(2)}s no áudio`;
      heading.append(checkboxLabel, range);
      const audio = document.createElement("audio");
      audio.controls = true;
      audio.preload = "none";
      audio.src = chunk.audio_url;
      const controls = document.createElement("div");
      controls.className = "chunk-times";
      for (const [name, label, value] of [["start", "Início (s)", 0], ["end", "Fim (s)", chunk.duration_ms / 1000]]) {
        const field = document.createElement("label");
        field.textContent = label;
        const input = document.createElement("input");
        input.name = name;
        input.type = "number";
        input.min = "0";
        input.max = String(chunk.duration_ms / 1000);
        input.step = "0.01";
        input.value = String(value);
        input.disabled = isSync;
        field.append(input);
        controls.append(field);
      }
      card.append(heading, audio, controls);
      chunkList.append(card);
    }
    chunkReview.hidden = false;
  } catch (error) {
    selectionError.textContent = error.message;
    selectionError.hidden = false;
    chunkReview.hidden = false;
  }
}

async function showJobResults(jobId) {
  const encodedId = encodeURIComponent(jobId);
  downloadSrt.href = `/api/jobs/${encodedId}/export?format=srt`;
  downloadTxt.href = `/api/jobs/${encodedId}/export?format=txt`;
  downloadLrc.href = `/api/jobs/${encodedId}/export?format=lrc`;
  if (previewJobId === jobId) return;
  previewJobId = jobId;
  transcriptPreviewText.textContent = "Carregando transcrição…";
  try {
    const response = await fetch(`/api/jobs/${encodedId}/transcript`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload?.error?.message || "Não foi possível carregar a transcrição.");
    transcriptPreviewText.textContent = payload.segments.map((segment) => segment.text).join("\n");
    renderQualityHeatmap(payload);
    lyricsPreview.hidden = !payload.known_lyrics;
    knownLyricsPreviewText.textContent = payload.known_lyrics_segments?.length
      ? payload.known_lyrics_segments.map((segment) => segment.text).join(" ")
      : payload.known_lyrics || "A letra foi recebida, mas não há alinhamento disponível para este job.";
  } catch (error) {
    transcriptPreviewText.textContent = error.message;
    previewJobId = undefined;
  }
}

function renderQualityHeatmap(payload) {
  const segments = payload.segments || [];
  qualityHeatmap.replaceChildren();
  qualityError.hidden = true;
  reprocessReview.hidden = true;
  if (!segments.length || !segments.some((segment) => segment.quality_level)) {
    qualityPanel.hidden = true;
    return;
  }
  const counts = { good: 0, attention: 0, critical: 0, unknown: 0 };
  for (const segment of segments) {
    const level = counts[segment.quality_level] === undefined ? "unknown" : segment.quality_level;
    counts[level] += 1;
    const label = document.createElement("label");
    label.className = `quality-cell quality-${level}`;
    label.title = `${(segment.start_ms / 1000).toFixed(2)}s · ${segment.quality_reasons?.join(", ") || "sem alerta"}`;
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.dataset.segmentId = String(segment.id);
    checkbox.checked = level === "critical" || level === "attention";
    checkbox.disabled = level === "unknown";
    const text = document.createElement("span");
    text.textContent = segment.text;
    label.append(checkbox, text);
    qualityHeatmap.append(label);
  }
  qualitySummary.textContent = `${counts.critical} críticas · ${counts.attention} em atenção · ${counts.good} boas`;
  qualityPanel.hidden = false;
}

reprocessQualityButton.addEventListener("click", async () => {
  if (!activeJobId) return;
  const segmentIds = [...qualityHeatmap.querySelectorAll("input[data-segment-id]:checked")]
    .map((input) => Number(input.dataset.segmentId));
  if (!segmentIds.length) {
    qualityError.textContent = "Selecione pelo menos uma região no mapa.";
    qualityError.hidden = false;
    return;
  }
  qualityError.hidden = true;
  reprocessQualityButton.disabled = true;
  try {
    const response = await fetch(`/api/jobs/${encodeURIComponent(activeJobId)}/reprocess`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        segment_ids: segmentIds,
        backend: reprocessBackend.value,
        whisper_model: reprocessWhisperModel.value,
        qwen_model: reprocessQwenModel.value,
      }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload?.error?.message || "Não foi possível iniciar o reprocessamento.");
    reprocessJobId = payload.job.id;
    reprocessReview.hidden = false;
    reprocessCandidates.textContent = "Reprocessando as regiões selecionadas…";
    pollReprocessJob(reprocessJobId, activeJobId);
  } catch (error) {
    qualityError.textContent = error.message;
    qualityError.hidden = false;
  } finally {
    reprocessQualityButton.disabled = false;
  }
});

async function pollReprocessJob(jobId, parentId) {
  try {
    const response = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload?.error?.message || "Não foi possível consultar o reprocessamento.");
    if (payload.job.status === "completed" && payload.job.current_step === "reprocess_complete") {
      const transcriptResponse = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/transcript`);
      const transcript = await transcriptResponse.json();
      renderReprocessCandidates(transcript.segments || [], jobId, parentId);
      return;
    }
    if (payload.job.status === "failed") {
      reprocessCandidates.textContent = payload.job.error_message || "O reprocessamento falhou.";
      return;
    }
    setTimeout(() => pollReprocessJob(jobId, parentId), 2500);
  } catch (error) {
    reprocessCandidates.textContent = error.message;
  }
}

function renderReprocessCandidates(segments, jobId, parentId) {
  reprocessCandidates.replaceChildren();
  if (!segments.length) {
    reprocessCandidates.textContent = "O modelo não retornou texto para as regiões selecionadas.";
    return;
  }
  for (const segment of segments) {
    const row = document.createElement("label");
    row.className = "reprocess-candidate";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.className = "candidate-check";
    checkbox.dataset.candidateId = String(segment.id);
    checkbox.checked = true;
    const text = document.createElement("span");
    text.textContent = `${segment.text} · ${(segment.start_ms / 1000).toFixed(2)}s–${(segment.end_ms / 1000).toFixed(2)}s`;
    row.append(checkbox, text);
    reprocessCandidates.append(row);
  }
  acceptReprocessButton.dataset.jobId = jobId;
  acceptReprocessButton.dataset.parentId = parentId;
}

acceptReprocessButton.addEventListener("click", async () => {
  const candidateIds = [...reprocessCandidates.querySelectorAll(".candidate-check:checked")]
    .map((input) => input.dataset.candidateId);
  if (!candidateIds.length) return;
  acceptReprocessButton.disabled = true;
  try {
    const parentId = acceptReprocessButton.dataset.parentId;
    const response = await fetch(`/api/jobs/${encodeURIComponent(parentId)}/reprocess/accept`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reprocess_job_id: acceptReprocessButton.dataset.jobId, candidate_ids: candidateIds }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload?.error?.message || "Não foi possível aplicar as alternativas.");
    previewJobId = undefined;
    showJob(payload.job);
    showJobResults(payload.job.id);
    const revision = payload.job.transcript_revision_ids?.at(-1);
    if (revision) {
      restoreReprocessButton.dataset.revisionId = revision.revision_id;
      restoreReprocessButton.dataset.parentId = payload.job.id;
      restoreReprocessButton.hidden = false;
    }
  } catch (error) {
    qualityError.textContent = error.message;
    qualityError.hidden = false;
  } finally {
    acceptReprocessButton.disabled = false;
  }
});

restoreReprocessButton.addEventListener("click", async () => {
  const parentId = restoreReprocessButton.dataset.parentId;
  const revisionId = restoreReprocessButton.dataset.revisionId;
  if (!parentId || !revisionId) return;
  restoreReprocessButton.disabled = true;
  try {
    const response = await fetch(`/api/jobs/${encodeURIComponent(parentId)}/reprocess/restore`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ revision_id: revisionId }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload?.error?.message || "Não foi possível restaurar a versão anterior.");
    showJob(payload.job);
    await showJobResults(payload.job.id);
  } catch (error) {
    qualityError.textContent = error.message;
    qualityError.hidden = false;
  } finally {
    restoreReprocessButton.disabled = false;
  }
});

function setProgress(value) {
  const percent = Math.max(0, Math.min(100, Number(value) || 0));
  progressBar.style.width = `${percent}%`;
  progressBar.setAttribute("aria-valuenow", String(percent));
  progressTrack.setAttribute("aria-valuenow", String(percent));
  progressLabel.textContent = `${percent}%`;
}

function statusTitle(status, stage) {
  if (stage === "extracting_audio") return "Preparando áudio…";
  if (stage === "detecting_speech") return "Detectando fala…";
  if (stage === "detecting_vocals") return "Detectando vocais…";
  if (stage === "chunking_audio") return "Dividindo áudio…";
  if (stage === "chunks_ready") return "Trechos prontos para transcrição";
  if (stage === "transcription_queued") return "Transcrição na fila";
  if (stage === "preparing_selected_chunks") return "Preparando trechos selecionados…";
  if (stage === "transcribing") return "Transcrevendo áudio…";
  if (stage === "transcription_complete") return "Reconhecimento concluído";
  if (stage === "merging_segments") return "Juntando os segmentos…";
  if (stage === "merge_complete") return "Transcrição pronta";
  if (stage === "export_complete") return "Transcrição pronta";
  return ({ queued: "Mídia na fila", processing: "Transcrição em andamento", completed: "Transcrição concluída", failed: "Processamento com erro" })[status] || "Status do job";
}

async function pollJob(jobId) {
  let keepPolling = true;
  try {
    const response = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload?.error?.message || "Não foi possível consultar o job.");
    showJob(payload.job);
    keepPolling = ["queued", "processing"].includes(payload.job.status)
      && !(payload.job.status === "queued" && payload.job.current_step === "chunks_ready");
  } catch (error) {
    jobDescription.textContent = error.message;
  }
  if (keepPolling) pollTimer = setTimeout(() => pollJob(jobId), 3000);
}
