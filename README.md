# Nice Transcript

Nice Transcript é uma aplicação web em Flask para transcrever áudio e vídeo com Whisper ou Qwen3-ASR. O upload cria um job assíncrono, o processamento é executado por workers RQ/Redis e o usuário pode revisar chunks, verificar regiões de baixa confiança e exportar o resultado.

## Recursos

- Upload de MP3, WAV, M4A, FLAC, OGG, MP4, MOV, MKV e WebM.
- Processamento assíncrono com Redis/RQ.
- Modos de fala, música/canto e automático.
- Whisper com os modelos `tiny`, `small`, `medium`, `turbo` e `large`.
- Qwen3-ASR com os modelos `0.6b` e `1.7b`.
- Silero VAD opcional para fala.
- Separação vocal com Demucs no modo música.
- Seleção manual dos chunks e ajustes de início/fim antes da transcrição.
- Exportação em TXT, SRT e LRC.
- Mapa de confiança por segmento.
- Reprocessamento manual ou automático das regiões críticas.
- Histórico de revisões da transcrição com restauração.
- Cache de jobs concluídos baseado no conteúdo e nas opções de processamento.
- Retry de jobs falhos.

## Arquitetura

```text
Navegador
   |
   | POST /api/jobs
   v
Flask + SQLite ---- Redis/RQ ---- Worker
   |                                      |
   | status, chunks, qualidade, export     | FFprobe, FFmpeg, VAD,
   |                                      | Demucs, Whisper/Qwen3
   v                                      v
Interface web                         uploads/ e artefatos
```

- `app/`: aplicação Flask, modelos, rotas, configuração e banco.
- `workers/`: publicação e execução das tarefas RQ.
- `pipeline/`: extração, VAD, separação vocal, chunking, merge, qualidade e exportação.
- `models/`: adaptadores do Whisper e Qwen3-ASR.
- `storage/`: cache e limpeza dos arquivos processados.
- `uploads/`: mídia original e artefatos locais dos jobs.
- `instance/`: banco SQLite local.

## Pré-requisitos

- Python 3.10 ou superior.
- FFmpeg e FFprobe no `PATH`.
- Redis.
- Docker e Docker Compose, opcionais para iniciar o Redis.

Dependências Python:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Execução local

Inicie o Redis:

```bash
docker compose up -d redis
```

Em um primeiro terminal, inicie a API:

```bash
python run.py
```

Em um segundo terminal, inicie o worker:

```bash
python -m workers.run_worker
```

Abra `http://localhost:5000`.

Para conferir se a API está disponível:

```bash
curl http://localhost:5000/health
```

## Configuração

As principais opções podem ser informadas em um arquivo `.env` na raiz do projeto:

| Variável                      |                              Padrão | Descrição                                     |
| ----------------------------- | ----------------------------------: | --------------------------------------------- |
| `APP_ENV`                     |                       `development` | Ambiente da aplicação                         |
| `SECRET_KEY`                  |                `dev-only-change-me` | Chave secreta; altere fora do desenvolvimento |
| `DATABASE_URL`                | `sqlite:///nice_transcript.sqlite3` | Banco SQLAlchemy                              |
| `UPLOAD_DIR`                  |                           `uploads` | Diretório de uploads e artefatos              |
| `REDIS_URL`                   |          `redis://localhost:6379/0` | Conexão Redis                                 |
| `RQ_QUEUE_NAME`               |                     `transcription` | Nome da fila RQ                               |
| `RQ_JOB_TIMEOUT_SECONDS`      |                              `7200` | Timeout máximo da tarefa                      |
| `MAX_CONTENT_LENGTH`          |                         `262144000` | Tamanho máximo do upload em bytes             |
| `MAX_MEDIA_DURATION_SECONDS`  |                              `7200` | Duração máxima da mídia                       |
| `MAX_JOB_RETRIES`             |                                 `2` | Tentativas manuais disponíveis                |
| `AUDIO_CHUNK_SECONDS`         |                                `45` | Tamanho padrão dos chunks                     |
| `AUDIO_CHUNK_OVERLAP_SECONDS` |                                 `2` | Sobreposição entre chunks                     |
| `WHISPER_MODEL`               |                             `large` | Modelo Whisper padrão                         |
| `WHISPER_DEVICE`              |                               `cpu` | Dispositivo de inferência                     |
| `WHISPER_COMPUTE_TYPE`        |                              `int8` | Tipo de cálculo do Whisper                    |
| `WHISPER_BEAM_SIZE`           |                                 `5` | Beam size do Whisper                          |
| `WHISPER_DOWNLOAD_ROOT`       |                      `models_cache` | Cache dos modelos Whisper                     |
| `QWEN3_MODEL_1_7B`            |               `Qwen/Qwen3-ASR-1.7B` | Modelo Qwen3 1.7B                             |
| `QWEN3_MODEL_0_6B`            |               `Qwen/Qwen3-ASR-0.6B` | Modelo Qwen3 0.6B                             |
| `QWEN3_ALIGNER_MODEL`         |     `Qwen/Qwen3-ForcedAligner-0.6B` | Modelo de alinhamento                         |
| `QWEN3_DEVICE`                |                               `cpu` | Dispositivo de inferência                     |
| `DEMUCS_MODEL`                |                          `htdemucs` | Modelo de separação vocal                     |
| `DEMUCS_DEVICE`               |                               `cpu` | Dispositivo do Demucs                         |
| `MUSIC_VAD_DEVICE`            |                               `cpu` | Dispositivo do detector vocal                 |

Também existem opções para ajustar limiares e padding do Silero VAD e do detector musical. Consulte `app/config.py`.

## Fluxo de processamento

1. A interface envia `POST /api/jobs`.
2. A aplicação valida extensão, tamanho e duração.
3. O FFprobe identifica formato, duração e faixa de áudio.
4. O Redis recebe a tarefa de preparação.
5. O worker extrai e normaliza o áudio.
6. Opcionalmente, aplica separação vocal e compactação de regiões relevantes.
7. O áudio é dividido em chunks.
8. Para jobs com revisão manual, o usuário seleciona os chunks e os intervalos.
9. O Whisper ou Qwen3 transcreve somente os trechos selecionados.
10. Os segmentos são unidos, deduplicados e convertidos para a linha do tempo original.
11. O job fica disponível para prévia, revisão, reprocessamento e exportação.

No novo upload, o campo **Reprocessamento final** pode ficar:

- **Desativado**: processa normalmente e não cria reprocessamentos automáticos.
- **Ativado**: ao concluir, identifica segmentos `attention` ou `critical` e agenda uma revisão automática limitada às regiões selecionadas.

## API

Todas as respostas usam JSON, exceto os endpoints de áudio e exportação.

### Criar job

```text
POST /api/jobs
Content-Type: multipart/form-data
```

Campos principais:

| Campo                | Valores                                     | Padrão       |
| -------------------- | ------------------------------------------- | ------------ |
| `file`               | arquivo compatível                          | obrigatório  |
| `mode`               | `speech`, `music`, `auto`                   | `speech`     |
| `asr_backend`        | `whisper`, `qwen3`                          | `whisper`    |
| `whisper_model`      | `tiny`, `small`, `medium`, `turbo`, `large` | configuração |
| `qwen_model`         | `0.6b`, `1.7b`                              | `1.7b`       |
| `language`           | `auto` ou código de idioma                  | `auto`       |
| `output_format`      | `srt`, `txt`, `lrc`                         | `srt`        |
| `sample_rate_mode`   | `16khz`, `original`                         | `16khz`      |
| `use_vad`            | `true`, `false`                             | `true`       |
| `chunk_seconds`      | `10`, `15`, `30`, `45`, `60`, `full`        | `45`         |
| `auto_select_chunks` | `true`, `false`                             | `false`      |
| `reprocess_at_end`   | `true`, `false`                             | `false`      |
| `separate_vocals`    | `true`, `false`                             | `false`      |
| `known_lyrics`       | texto, até 50000 caracteres                 | vazio        |

Exemplo:

```bash
curl -X POST http://localhost:5000/api/jobs \
  -F "file=@/caminho/media.mp4" \
  -F "mode=speech" \
  -F "asr_backend=whisper" \
  -F "whisper_model=medium" \
  -F "language=pt" \
  -F "chunk_seconds=45" \
  -F "reprocess_at_end=true"
```

### Principais endpoints

| Método | Endpoint                                  | Descrição                         |
| ------ | ----------------------------------------- | --------------------------------- |
| `GET`  | `/health`                                 | Estado da API                     |
| `GET`  | `/api/jobs/<job_id>`                      | Estado e progresso do job         |
| `POST` | `/api/jobs/<job_id>/retry`                | Retenta um job falho              |
| `GET`  | `/api/jobs/<job_id>/chunks`               | Lista os chunks disponíveis       |
| `GET`  | `/api/jobs/<job_id>/chunks/<index>/audio` | Baixa o áudio de um chunk         |
| `POST` | `/api/jobs/<job_id>/chunks/selection`     | Seleciona chunks e intervalos     |
| `GET`  | `/api/jobs/<job_id>/transcript`           | Lê os segmentos da transcrição    |
| `GET`  | `/api/jobs/<job_id>/quality`              | Lê o mapa de qualidade            |
| `POST` | `/api/jobs/<job_id>/reprocess`            | Reprocessa segmentos selecionados |
| `POST` | `/api/jobs/<job_id>/reprocess/accept`     | Aceita alternativas selecionadas  |
| `POST` | `/api/jobs/<job_id>/reprocess/restore`    | Restaura uma revisão anterior     |
| `GET`  | `/api/jobs/<job_id>/export?format=srt`    | Exporta TXT, SRT ou LRC           |

Exemplo de seleção de chunks:

```bash
curl -X POST http://localhost:5000/api/jobs/<job_id>/chunks/selection \
  -H "Content-Type: application/json" \
  -d '{"chunks":[{"index":0,"start_ms":0,"end_ms":45000}]}'
```

Exemplo de reprocessamento manual:

```bash
curl -X POST http://localhost:5000/api/jobs/<job_id>/reprocess \
  -H "Content-Type: application/json" \
  -d '{
    "segment_ids": [1, 3],
    "backend": "whisper",
    "whisper_model": "medium",
    "qwen_model": "1.7b",
    "context_ms": 1500
  }'
```

O reprocessamento cria um job filho. Depois de concluído, ele pode ser aceito ou rejeitado pela interface.

## Qualidade e reprocessamento

Os segmentos podem conter:

- `quality_score`: valor normalizado entre 0 e 1.
- `quality_level`: `good`, `attention`, `critical` ou `unknown`.
- `quality_reasons`: motivos do indicador.
- `quality_source`: `native` para sinais do Whisper ou `heuristic` para o Qwen.

No Whisper, o indicador usa `avg_logprob` e `no_speech_probability`. O Qwen não fornece uma métrica nativa equivalente; por isso, a aplicação usa heurísticas conservadoras e identifica claramente sua origem.

O reprocessamento limita a seleção a 20 segmentos e a 10 minutos totais por solicitação. As janelas próximas são agrupadas e recebem contexto adicional configurável entre 500 ms e 3000 ms.

## Cache

Um job concluído pode ser reutilizado quando o conteúdo da mídia e todas as opções relevantes forem compatíveis. O cache considera:

- versão do pipeline;
- modo e backend;
- modelos;
- idioma;
- taxa de amostragem;
- VAD;
- tamanho e sobreposição dos chunks;
- reprocessamento final;
- separação vocal;
- letra conhecida;
- parâmetros relevantes dos modelos.

O formato de exportação não altera a chave de cache.

## Testes

Execute a suíte de testes:

```bash
python -m unittest discover -s tests -t .
```

Para executar um grupo específico:

```bash
python -m unittest tests.test_processing_cache tests.test_reprocess_routes
```
