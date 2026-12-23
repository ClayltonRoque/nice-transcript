"""Divisão de WAV PCM em trechos com overlap controlado."""

import os
import shutil
import wave


def crop_audio_chunk(audio_path: str, output_path: str, start_ms: int, end_ms: int) -> str:
    """Grava uma seleção local do WAV preservando o formato PCM original."""
    if start_ms < 0 or end_ms <= start_ms:
        raise ValueError("O início e fim do corte do chunk são inválidos")
    try:
        with wave.open(audio_path, "rb") as source:
            rate = source.getframerate()
            frame_count = source.getnframes()
            duration_ms = round(frame_count * 1000 / rate)
            if start_ms > duration_ms or end_ms > duration_ms:
                raise ValueError("O corte ultrapassa a duração do chunk")
            start_frame = round(start_ms * rate / 1000)
            end_frame = min(round(end_ms * rate / 1000), frame_count)
            if end_frame <= start_frame:
                raise ValueError("O corte ultrapassa a duração do chunk")
            source.setpos(start_frame)
            frames = source.readframes(end_frame - start_frame)
            with wave.open(output_path, "wb") as target:
                target.setnchannels(source.getnchannels())
                target.setsampwidth(source.getsampwidth())
                target.setframerate(rate)
                target.writeframes(frames)
    except (OSError, wave.Error) as exc:
        raise AudioChunkingError("Não foi possível cortar o chunk de áudio") from exc
    return os.path.abspath(output_path)


class AudioChunkingError(RuntimeError):
    """O WAV não está no formato esperado ou não pôde ser dividido."""


def chunk_audio(
    audio_path: str,
    output_dir: str,
    *,
    chunk_seconds: int | None = 45,
    overlap_seconds: int = 2,
) -> list[dict]:
    """Cria arquivos WAV sem recodificar e devolve offsets em milissegundos."""
    if chunk_seconds is not None and not 1 <= chunk_seconds <= 60:
        raise ValueError(
            f"A duração do chunk deve ficar entre 1 e 60 segundos (recebido: {chunk_seconds!r})"
        )
    if chunk_seconds is not None and (overlap_seconds < 0 or overlap_seconds >= chunk_seconds):
        raise ValueError("O overlap deve ser não negativo e menor que o chunk")

    try:
        with wave.open(audio_path, "rb") as source:
            channels = source.getnchannels()
            sample_width = source.getsampwidth()
            sample_rate = source.getframerate()
            frame_count = source.getnframes()
            compression = source.getcomptype()
    except (OSError, wave.Error) as exc:
        raise AudioChunkingError("O áudio preparado não é um WAV legível") from exc

    if channels != 1 or sample_width != 2 or sample_rate <= 0 or compression != "NONE":
        raise AudioChunkingError("O áudio precisa ser PCM mono com taxa válida")
    if frame_count <= 0:
        raise AudioChunkingError("O áudio não contém amostras")

    chunk_dir = os.path.join(output_dir, "chunks")
    if os.path.exists(chunk_dir):
        shutil.rmtree(chunk_dir)
    os.makedirs(chunk_dir, exist_ok=True)

    chunk_frames = frame_count if chunk_seconds is None else chunk_seconds * sample_rate
    overlap_frames = 0 if chunk_seconds is None else overlap_seconds * sample_rate
    stride_frames = chunk_frames - overlap_frames
    chunks = []

    try:
        with wave.open(audio_path, "rb") as source:
            start_frame = 0
            index = 0
            while start_frame < frame_count:
                end_frame = min(start_frame + chunk_frames, frame_count)
                source.setpos(start_frame)
                frames = source.readframes(end_frame - start_frame)
                chunk_path = os.path.join(chunk_dir, f"chunk_{index:04d}.wav")

                with wave.open(chunk_path, "wb") as target:
                    target.setnchannels(channels)
                    target.setsampwidth(sample_width)
                    target.setframerate(sample_rate)
                    target.writeframes(frames)

                chunks.append(
                    {
                        "index": index,
                        "path": os.path.abspath(chunk_path),
                        "start_frame": start_frame,
                        "end_frame": end_frame,
                        "start_ms": round(start_frame * 1000 / sample_rate),
                        "end_ms": round(end_frame * 1000 / sample_rate),
                        "duration_ms": round((end_frame - start_frame) * 1000 / sample_rate),
                    }
                )
                if end_frame == frame_count:
                    break
                start_frame += stride_frames
                index += 1
    except (OSError, wave.Error, EOFError) as exc:
        shutil.rmtree(chunk_dir, ignore_errors=True)
        raise AudioChunkingError("Não foi possível gravar os chunks de áudio") from exc

    return chunks
