"""Post-simulation grounded AI situation analyst (ADR-010 compliant).

Primary analysis is 100% deterministic provenance + optimizer evaluation.
If an optional external LLM key (GEMINI_API_KEY / OPENAI_API_KEY) is configured,
it may paraphrase ONLY the structured evidence packet without inferring
undocumented causal facts or exercising tool/control privileges.
"""

from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from packages.domain import (
    DistrictModel,
    Intervention,
    LogicalState,
    ResourcePool,
    RunMetrics,
    Scenario,
    SimulationEvent,
    SolverStatus,
)
from packages.graph import build_graph, compute_node_analytics
from packages.simulation.engine import SimulationResult
from packages.simulation.explanation import build_causal_chain


@dataclass
class GroundedAnalysisOutput:
    run_id: str
    analysis_mode: str
    severity_level: str
    headline: str
    executive_summary: str
    affected_critical_assets: list[dict[str, Any]]
    root_cause_findings: list[dict[str, Any]]
    backup_exhaustion_events: list[dict[str, Any]]
    recommended_interventions: list[Intervention]
    recommended_solver_status: SolverStatus
    projected_nwsl_with_recommendations: float | None
    baseline_nwsl: float
    action_plan_summary: list[str]
    question_answer: str | None = None
    cited_event_ids: list[str] = field(default_factory=list)
    disclaimer: str = (
        "Analysis strictly grounded in persisted synthetic simulation events and "
        "simulator-verified optimization; not real-world emergency guidance."
    )


def _severity_from_nwsl(nwsl: float, csa_min: float) -> str:
    if nwsl >= 0.35 or csa_min <= 0.35:
        return "CRITICAL"
    if nwsl >= 0.15 or csa_min <= 0.65:
        return "HIGH"
    if nwsl >= 0.04 or csa_min < 0.9:
        return "MODERATE"
    return "LOW"


def _try_optional_llm_paraphrase(
    evidence_packet: dict[str, Any],
    question: str | None,
) -> str | None:
    """Optionally paraphrase structured evidence via external LLM if API key is configured.

    Never sends tool definitions; enforces strict evidence-only grounding.
    """
    gemini_key = os.environ.get("GEMINI_API_KEY")
    openai_key = os.environ.get("OPENAI_API_KEY")
    if not gemini_key and not openai_key:
        return None

    system_instruction = (
        "You are an analytical assistant summarizing a synthetic infrastructure "
        "resilience simulation. Use ONLY facts present in the JSON evidence packet. "
        "Do NOT invent asset IDs, ticks, probabilities, or real-world claims. "
        "Distinguish FEASIBLE from OPTIMAL exactly as stated."
    )
    user_payload = json.dumps(
        {
            "question": question or "Provide a concise post-simulation situation briefing.",
            "evidence_packet": evidence_packet,
        }
    )

    try:
        if openai_key:
            req = urllib.request.Request(
                "https://api.openai.com/v1/chat/completions",
                data=json.dumps(
                    {
                        "model": os.environ.get("AFTERSHOCK_OPENAI_MODEL", "gpt-4o-mini"),
                        "temperature": 0.1,
                        "messages": [
                            {"role": "system", "content": system_instruction},
                            {"role": "user", "content": user_payload},
                        ],
                    }
                ).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {openai_key}",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                return str(body["choices"][0]["message"]["content"]).strip()

        if gemini_key:
            model_name = os.environ.get("AFTERSHOCK_GEMINI_MODEL", "gemini-2.0-flash")
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_name}:generateContent?key={gemini_key}"
            )
            req = urllib.request.Request(
                url,
                data=json.dumps(
                    {
                        "contents": [
                            {"parts": [{"text": f"{system_instruction}\n\n{user_payload}"}]}
                        ],
                        "generationConfig": {"temperature": 0.1},
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                candidates = body.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts and "text" in parts[0]:
                        return str(parts[0]["text"]).strip()
    except Exception:
        return None
    return None


def analyze_simulation_outcome(
    run_id: str,
    model: DistrictModel,
    scenario: Scenario,
    events: list[SimulationEvent],
    metrics: RunMetrics,
    final_asset_states: dict[str, dict[str, Any]],
    resource_pool: ResourcePool | None = None,
    question: str | None = None,
) -> GroundedAnalysisOutput:
    """Analyze a completed simulation run using causal provenance + CP-SAT verification."""
    pool = resource_pool or ResourcePool(
        repair_crews=2,
        mobile_generators=2,
        temporary_pumps=1,
        budget_units=10,
    )
    graph = build_graph(model.assets, model.dependencies)
    centrality_rows = {row["asset_id"]: row for row in compute_node_analytics(graph)}

    severity = _severity_from_nwsl(
        metrics.normalized_weighted_service_loss,
        metrics.critical_service_availability_min,
    )

    # Identify affected critical & high-centrality assets
    affected_critical: list[dict[str, Any]] = []
    cited_ids: list[str] = []
    for asset in sorted(model.assets, key=lambda a: (-a.criticality_weight, a.asset_id)):
        st_info = final_asset_states.get(asset.asset_id, {})
        logical = str(st_info.get("logical_state", asset.logical_state.value))
        delivered = float(st_info.get("delivered_service_fraction", 1.0))
        damage = float(st_info.get("physical_damage", 0.0))
        was_disrupted = any(
            ev.asset_id == asset.asset_id
            and ev.event_type in ("asset_unavailable", "asset_degraded", "direct_damage")
            for ev in events
        )
        if was_disrupted or logical != LogicalState.OPERATIONAL.value or delivered < 0.99:
            if (
                asset.critical_service
                or damage > 0.1
                or delivered < asset.minimum_operational_service
            ):
                cent = centrality_rows.get(asset.asset_id, {})
                affected_critical.append(
                    {
                        "asset_id": asset.asset_id,
                        "name": asset.name,
                        "asset_type": asset.asset_type.value,
                        "critical_service": asset.critical_service,
                        "final_state": logical,
                        "final_delivered_service": round(delivered, 3),
                        "final_physical_damage": round(damage, 3),
                        "out_degree": cent.get("out_degree", 0),
                    }
                )

    # Trace causal root-cause chains for top 3 affected critical facilities
    root_findings: list[dict[str, Any]] = []
    for item in affected_critical[:4]:
        aid = str(item["asset_id"])
        chain, sentences = build_causal_chain(events, target_asset_id=aid)
        if chain:
            ev_ids = [ev.event_id for ev, _ in chain]
            cited_ids.extend(ev_ids)
            root_ev = chain[0][0]
            root_findings.append(
                {
                    "target_asset_id": aid,
                    "root_asset_id": root_ev.asset_id,
                    "root_tick": root_ev.tick,
                    "chain_length": len(chain),
                    "event_ids": ev_ids,
                    "explanation": " ".join(sentences[:4]),
                }
            )

    # Backup activation and exhaustion diagnostics
    backup_activated_tick: dict[str, int] = {}
    backup_exhaustion: list[dict[str, Any]] = []
    for ev in events:
        if ev.asset_id and ev.event_type == "backup_activated":
            backup_activated_tick[ev.asset_id] = ev.tick
        elif ev.asset_id and ev.event_type == "backup_depleted":
            cited_ids.append(ev.event_id)
            act_tick = backup_activated_tick.get(ev.asset_id)
            backup_exhaustion.append(
                {
                    "asset_id": ev.asset_id,
                    "activated_tick": act_tick,
                    "depleted_tick": ev.tick,
                    "duration_held_ticks": (ev.tick - act_tick) if act_tick is not None else None,
                    "event_id": ev.event_id,
                }
            )

    # Run simulator-verified CP-SAT optimization to generate actionable recommendations
    from packages.optimization import (
        build_default_defense_catalog,
        build_default_recovery_catalog,
        optimize_with_cpsat,
    )

    defense_catalog = build_default_defense_catalog(model, scenario)
    defense_opt = optimize_with_cpsat(
        actions=defense_catalog,
        pool=pool,
        model=model,
        scenario=scenario,
        seed=scenario.seed,
        max_time_seconds=2.5,
    )

    sim_snapshot_for_rec = SimulationResult(
        manifest=None,  # type: ignore[arg-type]
        events=events,
        snapshots=[],
        metrics=metrics,
        final_state={},
    )
    recovery_catalog = build_default_recovery_catalog(model, scenario, sim_snapshot_for_rec)
    recovery_opt = optimize_with_cpsat(
        actions=recovery_catalog,
        pool=pool,
        model=model,
        scenario=scenario,
        seed=scenario.seed,
        max_time_seconds=2.5,
    )

    best_opt = (
        defense_opt if defense_opt.optimized_nwsl <= recovery_opt.optimized_nwsl else recovery_opt
    )
    recommended_interventions = best_opt.selected_interventions

    action_summary: list[str] = []
    if defense_opt.selected_actions:
        names = ", ".join(
            f"{a.type.value} on {a.target_asset_id} (cost {a.resource_cost})"
            for a in defense_opt.selected_actions
        )
        delta_pct = (defense_opt.baseline_nwsl - defense_opt.optimized_nwsl) * 100.0
        action_summary.append(
            f"Preventive Defence [{defense_opt.solver_status.value}]: {names} "
            f"— reduces NWSL by {delta_pct:.2f} percentage points "
            f"(to {defense_opt.optimized_nwsl * 100:.2f}%)."
        )
    if recovery_opt.selected_actions:
        names = ", ".join(
            f"{a.type.value} on {a.target_asset_id} @ tick {a.start_tick}"
            for a in recovery_opt.selected_actions
        )
        delta_pct = (recovery_opt.baseline_nwsl - recovery_opt.optimized_nwsl) * 100.0
        action_summary.append(
            f"Recovery Dispatch [{recovery_opt.solver_status.value}]: {names} "
            f"— reduces NWSL by {delta_pct:.2f} percentage points."
        )
    if not action_summary:
        action_summary.append(
            "No further feasible interventions reduced NWSL within the current ResourcePool."
        )

    asset_names = {a.asset_id: a.name for a in model.assets}
    disaster_plain = {
        "synthetic_flood": "flood surge",
        "synthetic_earthquake": "earthquake",
        "synthetic_cyclone": "cyclone storm",
        "synthetic_wildfire": "wildfire",
        "synthetic_cyber_blackout": "power/telecom cyber fault",
    }.get(scenario.hazard_type, scenario.hazard_type)

    rec_status_text = (
        "still recovering when the simulation ended"
        if metrics.recovery_time_censored
        else f"stabilized by minute {metrics.recovery_time}"
    )
    city_health_pct = max(0.0, (1.0 - metrics.normalized_weighted_service_loss) * 100.0)
    headline = (
        f"{severity} Impact ({disaster_plain.title()}): "
        f"City Health {city_health_pct:.0f}%, "
        f"{metrics.cascade_size} Domino Failures, "
        f"Emergency Lowest {(metrics.critical_service_availability_min * 100):.0f}%"
    )
    summary_parts = [
        f"During the {disaster_plain} ('{scenario.name}'), overall city services stayed "
        f"{city_health_pct:.0f}% operational, with {metrics.cascade_size} buildings knocked "
        f"out indirectly by domino effects.",
        f"Essential services (hospitals, power & water) dropped to a low of "
        f"{(metrics.critical_service_availability_min * 100):.0f}% and finished at "
        f"{(metrics.critical_service_availability_final * 100):.0f}% ({rec_status_text}).",
    ]
    if backup_exhaustion:
        exhausted_list = ", ".join(
            f"{asset_names.get(b['asset_id'], b['asset_id'])} (minute {b['depleted_tick']})"
            for b in backup_exhaustion[:4]
        )
        summary_parts.append(f"Backup batteries/generators ran empty at: {exhausted_list}.")
    if root_findings:
        rf = root_findings[0]
        root_name = asset_names.get(rf["root_asset_id"], rf["root_asset_id"] or "the district")
        tgt_name = asset_names.get(rf["target_asset_id"], rf["target_asset_id"])
        summary_parts.append(
            f"What started the chain: {root_name} was hit at minute {rf['root_tick']}, "
            f"which rippled downstream to {tgt_name}."
        )

    executive_summary = " ".join(summary_parts)

    # Focused deterministic Q&A matching user question against structured facts
    qa_answer: str | None = None
    if question and question.strip():
        q_low = question.lower()
        matched_asset = next(
            (a.asset_id for a in model.assets if a.asset_id.lower() in q_low),
            None,
        )
        if matched_asset:
            chain, sents = build_causal_chain(events, target_asset_id=matched_asset)
            if sents:
                qa_answer = f"Causal trace for {matched_asset}: " + " ".join(sents)
            else:
                st = final_asset_states.get(matched_asset, {})
                qa_answer = (
                    f"{matched_asset} remained {st.get('logical_state', 'operational')} "
                    f"with delivered service {st.get('delivered_service_fraction', 1.0):.2f}."
                )
        elif "backup" in q_low or "inventory" in q_low or "battery" in q_low:
            if backup_exhaustion:
                qa_answer = "Backup depletion events: " + "; ".join(
                    f"{b['asset_id']} activated tick {b['activated_tick']} "
                    f"-> depleted tick {b['depleted_tick']}"
                    for b in backup_exhaustion
                )
            else:
                qa_answer = "No backup inventories were completely depleted during this simulation."
        elif (
            "recommend" in q_low
            or "fix" in q_low
            or "defend" in q_low
            or "repair" in q_low
            or "what" in q_low
        ):
            qa_answer = " ".join(action_summary)
        elif "recover" in q_low or "long" in q_low or "time" in q_low:
            qa_answer = (
                f"Critical service availability min was "
                f"{(metrics.critical_service_availability_min * 100):.1f}% "
                f"and recovery status is {rec_status_text}."
            )
        else:
            qa_answer = executive_summary + " Recommended actions: " + " ".join(action_summary)

    # Optional external LLM paraphrase (strictly evidence-grounded, zero tool access)
    evidence_packet = {
        "run_id": run_id,
        "scenario": scenario.model_dump(mode="json"),
        "severity": severity,
        "metrics": {
            "nwsl": metrics.normalized_weighted_service_loss,
            "cascade_size": metrics.cascade_size,
            "csa_min": metrics.critical_service_availability_min,
            "csa_final": metrics.critical_service_availability_final,
            "recovery_censored": metrics.recovery_time_censored,
            "recovery_time": metrics.recovery_time,
        },
        "affected_critical": affected_critical[:6],
        "root_findings": root_findings[:3],
        "backup_exhaustion": backup_exhaustion,
        "action_summary": action_summary,
    }
    llm_text = _try_optional_llm_paraphrase(evidence_packet, question)
    analysis_mode = "deterministic_grounded"
    if llm_text:
        analysis_mode = "llm_paraphrased_grounded"
        if question and question.strip():
            qa_answer = llm_text
        else:
            executive_summary = llm_text

    # Deduplicate cited event IDs preserving order
    unique_cited = list(dict.fromkeys(cited_ids))

    return GroundedAnalysisOutput(
        run_id=run_id,
        analysis_mode=analysis_mode,
        severity_level=severity,
        headline=headline,
        executive_summary=executive_summary,
        affected_critical_assets=affected_critical,
        root_cause_findings=root_findings,
        backup_exhaustion_events=backup_exhaustion,
        recommended_interventions=recommended_interventions,
        recommended_solver_status=best_opt.solver_status,
        projected_nwsl_with_recommendations=best_opt.optimized_nwsl,
        baseline_nwsl=metrics.normalized_weighted_service_loss,
        action_plan_summary=action_summary,
        question_answer=qa_answer,
        cited_event_ids=unique_cited,
    )
