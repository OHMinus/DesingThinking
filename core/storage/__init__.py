from __future__ import annotations

from config import AppConfig
from core.storage.base import BaseRepository
from core.storage.local_repo import LocalSQLiteRepository


def get_repository(config: AppConfig) -> tuple[BaseRepository, str]:
    """Instantiate the configured storage repository (Firestore or Local SQLite)."""
    backend = config.resolved_data_backend()
    if backend == "firestore":
        from core.storage.firestore_repo import FirestoreRepository

        repo = FirestoreRepository(
            credentials_path=config.firebase_credentials_path,
            project_id=config.firebase_project_id,
        )
        return repo, "firestore"

    return LocalSQLiteRepository(db_path=config.local_db_path), "local"
