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
const newJobButton = document.querySelector("#new-job");
let pollTimer;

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
  submitButton.disabled = true;

  const request = new XMLHttpRequest();
  request.open("POST", "/api/jobs");
  request.upload.addEventListener("progress", (progressEvent) => {
    if (!progressEvent.lengthComputable) return;
    progressBar.style.width = `${Math.round((progressEvent.loaded / progressEvent.total) * 100)}%`;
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

newJobButton.addEventListener("click", () => {
  clearTimeout(pollTimer);
  form.reset();
  fileName.textContent = "Arraste um arquivo ou procure no dispositivo";
  jobPanel.hidden = true;
  fileInput.focus();
});

function parseJson(value) {
  try { return JSON.parse(value); } catch { return null; }
}

function showError(message) {
  jobTitle.textContent = "Não foi possível enviar";
  jobDescription.textContent = message;
  jobMeta.textContent = "";
  progressBar.style.width = "0%";
}

function showJob(job) {
  jobTitle.textContent = job.status === "queued" && job.current_step === "extracting_audio"
    ? "Preparando áudio…"
    : statusTitle(job.status);
  if (job.status === "queued" && job.current_step === "extracting_audio") {
    jobDescription.textContent = "O worker está extraindo e normalizando a faixa de áudio.";
  } else if (job.status === "queued" && job.audio_prepared) {
    jobDescription.textContent = "Áudio preparado. Aguardando a etapa de transcrição.";
  } else if (job.status === "queued") {
    jobDescription.textContent = "Arquivo recebido e validado. Aguardando um worker disponível.";
  } else {
    jobDescription.textContent = job.error_message || "O estado do processamento foi atualizado.";
  }
  jobMeta.textContent = `ID ${job.id} · ${job.original_filename}`;
  progressBar.style.width = `${job.progress || 0}%`;
}

function statusTitle(status) {
  return ({ queued: "Mídia na fila", processing: "Transcrição em andamento", completed: "Transcrição concluída", failed: "Processamento com erro" })[status] || "Status do job";
}

async function pollJob(jobId) {
  try {
    const response = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload?.error?.message || "Não foi possível consultar o job.");
    showJob(payload.job);
  } catch (error) {
    jobDescription.textContent = error.message;
  }
  if (jobTitle.textContent === "Mídia na fila" || jobTitle.textContent === "Transcrição em andamento") {
    pollTimer = setTimeout(() => pollJob(jobId), 3000);
  }
}
