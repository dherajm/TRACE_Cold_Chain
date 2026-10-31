"""Build the Decision Orchestrator from the settings (Technical Design §2.1, §3.10, §3.14; ADR-05).

Start-up wiring lives here because only the orchestrator may import the data
adapter, persistence, and the domain components (architecture §5.4). It opens
the SQLite database, loads and validates the simulated dataset (an invalid
dataset stops start-up), the production analyzer registry, the versioned rule
pack and keyword table, and the demo users from the environment (passwords
only from `TRACE_DEMO_PASSWORD_<USER_ID>`).
"""

import json
import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

from app.adapters.simulated import SimulatedDataAdapter
from app.auth.sessions import SessionStore
from app.auth.users import load_users
from app.config import Settings
from app.interpreter.keywords import _parse_keyword_table
from app.models.compliance import RulePackConfig
from app.orchestrator.orchestrator import DecisionOrchestrator
from app.orchestrator.persistence.database import Database
from app.router.registry import _build_production_registry

APP_DIR = Path(__file__).resolve().parents[1]
RULE_PACK = APP_DIR / "compliance" / "rule_packs" / "gdp_cold_chain_demo_v2.json"
KEYWORD_TABLE = APP_DIR / "interpreter" / "config" / "keyword_table_v1.json"


def build_orchestrator(settings: Settings, environ: Mapping[str, str]) -> DecisionOrchestrator:
    data_dir = settings.data_dir if settings.data_dir.is_absolute() else APP_DIR.parent / settings.data_dir
    return DecisionOrchestrator(
        db=Database(settings.db_path), adapter=SimulatedDataAdapter(data_dir), registry=_build_production_registry(),
        rule_pack=RulePackConfig.model_validate(json.loads(RULE_PACK.read_text(encoding="utf-8"))),
        keyword_table=_parse_keyword_table(json.loads(KEYWORD_TABLE.read_text(encoding="utf-8"))),
        users=load_users(environ), sessions=SessionStore(), clock=lambda: datetime.now(timezone.utc),
        ids=lambda: uuid.uuid4().hex)  # opaque server-generated IDs (ADR-25)


