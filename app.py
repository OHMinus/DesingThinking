from __future__ import annotations

from flask import Flask, jsonify

from config import AppConfig
from core.ai import get_ai_service
from core.ai.runtime_config import AIRuntimeConfig, UsageTracker
from core.pipeline import LearningPipeline
from core.rag.student_rag import StudentRAGManager
from core.seed_data import get_seed_units
from core.storage import get_repository
from routes.pages import pages_bp
from routes.student_api import student_api_bp
from routes.teacher_api import teacher_api_bp


def create_app(config: AppConfig | None = None) -> Flask:
    cfg = config or AppConfig()
    app = Flask(__name__)
    app.secret_key = cfg.flask_secret_key
    app.json.ensure_ascii = False

    repo, data_backend = get_repository(cfg)

    env_default_ai = AIRuntimeConfig.from_env(cfg)
    saved_ai = repo.get_ai_config()
    runtime_ai = (
        AIRuntimeConfig.from_dict(saved_ai, base=env_default_ai)
        if saved_ai
        else env_default_ai
    )
    usage_tracker = UsageTracker()

    ai_service, ai_backend = get_ai_service(
        cfg, runtime_config=runtime_ai, usage_tracker=usage_tracker
    )

    # Seed initial Phase 0 units on first boot
    if not repo.list_units():
        for unit in get_seed_units():
            repo.save_unit(unit)

    rag_manager = StudentRAGManager(repo=repo, ai_service=ai_service)
    pipeline = LearningPipeline(repo=repo, ai_service=ai_service, rag_manager=rag_manager)

    app.extensions["config"] = cfg
    app.extensions["repo"] = repo
    app.extensions["env_default_ai_config"] = env_default_ai
    app.extensions["ai_runtime_config"] = runtime_ai
    app.extensions["usage_tracker"] = usage_tracker
    app.extensions["ai_service"] = ai_service
    app.extensions["rag"] = rag_manager
    app.extensions["pipeline"] = pipeline
    app.extensions["backends"] = {"data": data_backend, "ai": ai_backend}

    @app.context_processor
    def inject_backends():
        return {"backends": app.extensions["backends"]}

    @app.route("/healthz")
    def healthz():
        return jsonify({"status": "ok", "backends": app.extensions["backends"]})

    app.register_blueprint(pages_bp)
    app.register_blueprint(teacher_api_bp)
    app.register_blueprint(student_api_bp)

    return app


if __name__ == "__main__":
    cfg = AppConfig()
    application = create_app(cfg)
    application.run(host="0.0.0.0", port=cfg.port, debug=True)
