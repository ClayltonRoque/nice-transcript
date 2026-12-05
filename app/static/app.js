const form = document.querySelector("#upload-form");
const fileInput = document.querySelector("#media-file");
const fileName = document.querySelector("#file-name");
const fileDrop = document.querySelector("#file-drop");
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
const transcriptEditor = document.querySelector("#transcript-editor");
const transcriptEditorTitle = document.querySelector("#transcript-editor-title");
const editorStatus = document.querySelector("#editor-status");
const saveTranscriptButton = document.querySelector("#save-transcript");
const newJobButton = document.querySelector("#new-job");
const retryJobButton = document.querySelector("#retry-job");
const deleteJobButton = document.querySelector("#delete-job");
let pollTimer;
let previewJobId;
let activeJobId;
let editableSegments = [];
let editableSegmentSet = "transcript";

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
  deleteJobButton.hidden = true;
  previewJobId = undefined;
  submitButton.disabled = true;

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
    const response = parseJson(request.responseText);
    if (request.status !== 202) {
      showError(response?.error?.message || "Não foi possível enviar a mídia.");
      return;
    }
    showJob(response.job);
    if (["queued", "processing"].includes(response.job.status)) pollJob(response.job.id);
  });
  request.addEventListener("error", () => {
    submitButton.disabled = false;
    showError("Falha de conexão ao enviar a mídia. Tente novamente.");
  });
  request.send(new FormData(form));
});

deleteJobButton.addEventListener("click", async () => {
  if (!activeJobId || !window.confirm("Apagar este job e os arquivos que ainda estiverem armazenados?")) return;
  deleteJobButton.disabled = true;
  try {
    const response = await fetch(`/api/jobs/${encodeURIComponent(activeJobId)}`, { method: "DELETE" });
    if (!response.ok) {
      const payload = await response.json();
      throw new Error(payload?.error?.message || "Não foi possível apagar o job.");
    }
    clearTimeout(pollTimer);
    activeJobId = undefined;
    previewJobId = undefined;
    jobPanel.hidden = true;
    form.reset();
    fileName.textContent = "Arraste um arquivo ou procure no dispositivo";
  } catch (error) {
    jobDescription.textContent = error.message;
  } finally {
    deleteJobButton.disabled = false;
  }
});

newJobButton.addEventListener("click", () => {
  clearTimeout(pollTimer);
  form.reset();
  fileName.textContent = "Arraste um arquivo ou procure no dispositivo";
  jobPanel.hidden = true;
  jobResults.hidden = true;
  retryJobButton.hidden = true;
  previewJobId = undefined;
  editableSegments = [];
  editableSegmentSet = "transcript";
  transcriptEditor.replaceChildren();
  fileInput.focus();
});

saveTranscriptButton.addEventListener("click", async () => {
  if (!activeJobId) return;
  const payloadSegments = [...transcriptEditor.querySelectorAll(".editor-segment")].map((row) => ({
    id: row.dataset.segmentId,
    text: row.querySelector("textarea").value,
    start_ms: Number(row.querySelector("[data-start]").value),
    end_ms: Number(row.querySelector("[data-end]").value),
    line_break: row.querySelector("[data-line-break]").checked,
  }));
  saveTranscriptButton.disabled = true;
  editorStatus.textContent = "Salvando…";
  try {
    const response = await fetch(`/api/jobs/${encodeURIComponent(activeJobId)}/transcript`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ segments: payloadSegments, segment_set: editableSegmentSet }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result?.error?.message || "Não foi possível salvar a transcrição.");
    editableSegments = result.segments;
    renderTranscriptEditor(editableSegments);
    editorStatus.textContent = "Alterações salvas.";
  } catch (error) {
    editorStatus.textContent = error.message;
  } finally {
    saveTranscriptButton.disabled = false;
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
  deleteJobButton.hidden = !["failed", "completed"].includes(job.status);
  jobTitle.textContent = statusTitle(job.status, job.current_step);
  if (job.status === "queued" && job.current_step === "extracting_audio") {
    jobDescription.textContent = "O worker está extraindo e normalizando a faixa de áudio.";
    jobStage.textContent = "Etapa 2 de 5 · Preparação do áudio";
  } else if (job.status === "queued" && job.current_step === "chunking_audio") {
    jobDescription.textContent = "Dividindo o áudio em trechos com sobreposição para preservar palavras nas bordas.";
    jobStage.textContent = "Etapa 3 de 5 · Divisão em trechos";
  } else if (job.status === "queued" && job.current_step === "chunks_ready") {
    jobDescription.textContent = `${job.chunk_count} trechos prontos. Aguardando a etapa de transcrição.`;
    jobStage.textContent = "Etapa 3 de 5 concluída · Aguardando transcrição";
  } else if (job.status === "queued" && job.audio_prepared) {
    jobDescription.textContent = "Áudio preparado. Aguardando a divisão em trechos.";
    jobStage.textContent = "Etapa 2 de 5 concluída · Preparação do áudio";
  } else if (job.status === "queued") {
    jobDescription.textContent = "Arquivo recebido e validado. Aguardando um worker disponível.";
    jobStage.textContent = "Etapa 1 de 5 · Na fila";
  } else if (job.status === "processing" && job.current_step === "transcribing") {
    const backend = job.options?.asr_backend === "qwen3" ? "Qwen3-ASR" : "Whisper";
    jobDescription.textContent = `${backend} está processando os trechos (${job.chunks_completed}/${job.chunk_count}).`;
    jobStage.textContent = job.options?.mode === "music" ? "Etapa 4 de 5 · Reconhecimento de canto" : "Etapa 4 de 5 · Reconhecimento de fala";
  } else if (job.status === "processing" && job.current_step === "transcription_complete") {
    jobDescription.textContent = `${job.transcript_segment_count} segmentos reconhecidos. Aguardando junção e ajuste dos tempos.`;
    jobStage.textContent = "Etapa 4 de 5 concluída · Preparando junção";
  } else if (job.status === "processing" && job.current_step === "merging_segments") {
    jobDescription.textContent = "Removendo repetições do overlap e corrigindo os tempos para a mídia original.";
    jobStage.textContent = "Etapa 5 de 5 · Junção e correção dos tempos";
  } else if (job.status === "processing" && job.current_step === "merge_complete") {
    jobDescription.textContent = `${job.transcript_segment_count} segmentos estão prontos na linha do tempo original.`;
    jobStage.textContent = "Etapa 5 de 5 concluída · Transcrição pronta para exportação";
  } else if (job.status === "completed") {
    const language = job.detected_language ? ` Idioma detectado: ${job.detected_language}.` : "";
    jobDescription.textContent = `${job.transcript_segment_count} segmentos concluídos.${language} Baixe a transcrição ou revise a prévia.`;
    jobStage.textContent = "Etapas concluídas · TXT, SRT e LRC disponíveis";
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
    transcriptPreviewText.textContent = (payload.transcript_segments || []).map((segment) => segment.text).join("\n");
    editableSegments = payload.segments;
    editableSegmentSet = payload.segment_set || "transcript";
    transcriptEditorTitle.textContent = editableSegmentSet === "known_lyrics" ? "Revisar e editar letra alinhada" : "Revisar e editar transcrição";
    renderTranscriptEditor(editableSegments);
  } catch (error) {
    transcriptPreviewText.textContent = error.message;
    previewJobId = undefined;
  }
}

function renderTranscriptEditor(segments) {
  const fragment = document.createDocumentFragment();
  for (const segment of segments) {
    const row = document.createElement("article");
    row.className = "editor-segment";
    row.dataset.segmentId = segment.id;
    const text = document.createElement("textarea");
    text.rows = 2;
    text.maxLength = 10000;
    text.setAttribute("aria-label", `Texto do segmento ${segment.id}`);
    text.value = segment.text;
    const times = document.createElement("div");
    times.className = "editor-times";
    for (const [key, value, label] of [["start", segment.start_ms, "Início (ms)"], ["end", segment.end_ms, "Fim (ms)"]]) {
      const timeLabel = document.createElement("label");
      timeLabel.textContent = label;
      const input = document.createElement("input");
      input.type = "number";
      input.min = "0";
      input.step = "1";
      input.dataset[key] = "";
      input.value = value;
      timeLabel.append(input);
      times.append(timeLabel);
    }
    const footer = document.createElement("div");
    footer.className = "editor-segment-footer";
    const lineBreakLabel = document.createElement("label");
    lineBreakLabel.className = "line-break-label";
    const lineBreak = document.createElement("input");
    lineBreak.type = "checkbox";
    lineBreak.dataset.lineBreak = "";
    lineBreak.checked = Boolean(segment.line_break);
    lineBreakLabel.append(lineBreak, document.createTextNode("Nova linha no LRC"));
    const metadata = document.createElement("span");
    metadata.className = "segment-metadata";
    const flags = segment.uncertainty_flags || [];
    metadata.textContent = `${segment.source || "asr"}${flags.length ? ` · revisar: ${flags.join(", ")}` : ""}`;
    if (flags.length) row.classList.add("has-warning");
    footer.append(lineBreakLabel, metadata);
    row.append(text, times, footer);
    fragment.append(row);
  }
  transcriptEditor.replaceChildren(fragment);
}

function setProgress(value) {
  const percent = Math.max(0, Math.min(100, Number(value) || 0));
  progressBar.style.width = `${percent}%`;
  progressBar.setAttribute("aria-valuenow", String(percent));
  progressTrack.setAttribute("aria-valuenow", String(percent));
  progressLabel.textContent = `${percent}%`;
}

function statusTitle(status, stage) {
  if (stage === "extracting_audio") return "Preparando áudio…";
  if (stage === "chunking_audio") return "Dividindo áudio…";
  if (stage === "chunks_ready") return "Trechos prontos para transcrição";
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
    keepPolling = ["queued", "processing"].includes(payload.job.status);
  } catch (error) {
    jobDescription.textContent = error.message;
  }
  if (keepPolling) pollTimer = setTimeout(() => pollJob(jobId), 3000);
}
