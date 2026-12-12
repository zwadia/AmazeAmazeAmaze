"""Configuration for the Fable-led Space Race agent.

Every default below can be overridden by a JSON object in `agent/config.json`
(same keys). Credentials come from the environment or from an `.env` file and
are never written anywhere by this package.
"""
import json
import os
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parent
REPO_DIR = PKG_DIR.parent
DATA_DIR = PKG_DIR / "data"
LOG_DIR = PKG_DIR / "logs"
DB_PATH = DATA_DIR / "agent.db"
STOP_FILE = PKG_DIR / "STOP"
CONFIG_FILE = PKG_DIR / "config.json"
PLAYBOOK_FILE = PKG_DIR / "playbook.md"

ENV_CANDIDATES = [
    Path(os.environ.get("SPACERACE_ENV_FILE", "")) if os.environ.get("SPACERACE_ENV_FILE") else None,
    REPO_DIR / ".env",
    Path("/Users/zubinwadia/AmazeAmazeAmaze/.env"),
]
DOCS_CANDIDATES = [REPO_DIR / "spacerace-docs", Path("/Users/zubinwadia/AmazeAmazeAmaze/spacerace-docs")]

# The 48 documented action kinds (ACTIONS_REF.md section 4).
ALL_ACTION_KINDS = [
    "register_blueprint", "design_parametric_vehicle", "delete_blueprint",
    "upload_flight_software", "bind_flight_software", "delete_flight_software",
    "upload_site_autonomy", "bind_site_autonomy", "delete_site_autonomy",
    "build_earth_pad", "set_earth_pad_tariff", "earth_surface_transfer", "cancel_queued_command",
    "build_assembly", "deploy_kit", "repack_assembly", "scrap_assembly", "repair_assembly",
    "refuel_assembly", "transfer_propellant", "dock_assemblies", "undock_assembly",
    "commission_shipyard_build",
    "launch_transit", "fire_mass_driver", "scan_surface_swathe", "set_policy",
    "spot_trade", "post_market_order", "cancel_market_order", "draw_credit", "repay_credit",
    "submit_rfp_bid",
    "set_utility_tariff", "buy_depot_fuel", "subscribe_power_grid", "set_peering_policy",
    "publish_service_listing", "cancel_listing", "propose_p2p_contract", "accept_p2p_contract",
    "cancel_p2p_proposal", "propose_consortium", "claim_consortium_leg", "set_trusted_peers",
    "transfer_cargo", "transfer_power", "send_comms",
]

DEFAULTS = {
    # --- identity -------------------------------------------------------
    "company_id": "co-36922",
    "home_spaceport_id": "earth_cornwall",
    # --- Claude ---------------------------------------------------------
    "model": "claude-fable-5-2",
    "effort": "medium",
    "max_tokens": 16000,
    "max_tool_rounds": 8,
    "use_refusal_fallbacks": True,
    "request_timeout_s": 240,
    # USD per million tokens, used only for the cost estimate on the status page.
    "price_input_per_mtok": 8.0,
    "price_output_per_mtok": 40.0,
    "price_cache_write_per_mtok": 10.0,
    "price_cache_read_per_mtok": 0.20,
    # --- cadence --------------------------------------------------------
    "stream_poll_s": 2.0,
    "world_poll_s": 30.0,
    "wake_interval_s": 75.0,
    "min_wake_gap_s": 15.0,
    "status_port": 8787,
    # --- guardrails -----------------------------------------------------
    "cash_floor_usd": 2_500_000,
    # Below the floor everything is refused except these (they cannot spend cash).
    "cash_floor_exempt_kinds": ["repay_credit", "cancel_market_order", "cancel_queued_command",
                                "cancel_p2p_proposal", "cancel_listing", "set_policy", "scrap_assembly"],
    "denied_kinds": ["draw_credit", "send_comms", "set_trusted_peers",
                     "delete_blueprint", "delete_flight_software", "delete_site_autonomy"],
    "max_earth_launches": 2,
    "earth_launch_window_ticks": 600,
    "max_spot_buy_tonnes_per_batch": 600.0,
    "spot_trade_nodes": ["earth"],
    "max_p2p_payment_each_usd": 15_000,
    "max_p2p_payment_total_usd": 40_000,
    "max_flight_stand_runs": 3,
    # Track A sequencing: no factory inputs are bought until a reentry run has passed
    # on the flight stand. A human sets this to true in agent/config.json.
    "reentry_qualified": False,
    "factory_input_commodities": ["refined_rare", "silicon", "water_ice"],
    # Hook for the team's decision engine (branch catalina/logistics-optimization):
    # the first of these files that exists is passed to the strategist as `mission_ranking`.
    "mission_ranking_files": ["decision/ranked_missions.json", "logistics/ranked_missions.json",
                              "agent/mission_ranking.json"],
    "max_actions_per_batch": 64,
    "max_source_bytes": 24_576,
}


def load_env():
    """Load KEY=VALUE pairs from the first .env file found; the shell wins."""
    for path in ENV_CANDIDATES:
        if path and path.is_file():
            for line in path.read_text().splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
            return str(path)
    return None


def load_config(overrides=None):
    cfg = dict(DEFAULTS)
    if CONFIG_FILE.is_file():
        cfg.update(json.loads(CONFIG_FILE.read_text()))
    if overrides:
        cfg.update(overrides)
    return cfg


def docs_dir():
    for path in DOCS_CANDIDATES:
        if path.is_dir():
            return path
    return DOCS_CANDIDATES[0]
