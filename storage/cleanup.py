"""Limpeza segura dos diretórios locais de mídia de cada job."""

import shutil
from pathlib import Path


def cleanup_job_directory(job_id: str, media_path: str, upload_root: str, *, keep_source: bool) -> None:
    """Apaga derivados ou o diretório completo, limitado à raiz de uploads."""
    if not media_path:
        return
    root = Path(upload_root).resolve()
    source = Path(media_path).resolve()
    job_dir = source.parent
    if job_dir.parent != root or not job_dir.name.endswith(f"-{job_id}"):
        raise ValueError("O caminho do job está fora do diretório de uploads esperado")
    if not job_dir.exists():
        return

    if not keep_source:
        shutil.rmtree(job_dir)
        return

    for path in job_dir.iterdir():
        if path.resolve() == source:
            continue
        if path.is_symlink():
            path.unlink(missing_ok=True)
        elif path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
